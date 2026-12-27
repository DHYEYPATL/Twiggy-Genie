"""Shared-link group ordering with per-participant safety checks and host checkout."""
from __future__ import annotations

import secrets
from types import SimpleNamespace
from typing import Any

from fastapi import HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload

from .catalog import dish_block_reasons, estimated_eta, restaurant_to_dict
from .commerce import add_to_cart, cart_snapshot, clear_cart
from .models import Dish, GroupOrder, GroupOrderItem, Restaurant, User, utcnow
from .security import new_id

VALID_DIETS = {"veg", "jain", "eggetarian", "nonveg"}


def _generate_code(db: Session) -> str:
    for _ in range(8):
        raw = "".join(ch for ch in secrets.token_urlsafe(8).upper() if ch.isalnum())[:8]
        if len(raw) >= 6 and not db.scalar(select(GroupOrder.id).where(GroupOrder.code == raw)):
            return raw
    return secrets.token_hex(4).upper()


def _get_group_or_404(db: Session, code: str) -> GroupOrder:
    normalized = (code or "").strip().upper()
    group = db.scalar(
        select(GroupOrder)
        .where(GroupOrder.code == normalized)
        .options(joinedload(GroupOrder.items).joinedload(GroupOrderItem.dish))
        .execution_options(populate_existing=True)
    )
    if not group:
        raise HTTPException(404, "Group order link not found or expired")
    return group


def group_snapshot(db: Session, code: str) -> dict[str, Any]:
    group = _get_group_or_404(db, code)
    restaurant = db.get(Restaurant, group.restaurant_id) if group.restaurant_id else None
    items_out: list[dict[str, Any]] = []
    by_person: dict[str, dict[str, Any]] = {}
    total = 0
    eta = 0
    for row in group.items:
        dish = row.dish or db.get(Dish, row.dish_id)
        if not dish:
            continue
        r = restaurant or db.get(Restaurant, dish.restaurant_id)
        line_total = dish.price * row.quantity
        total += line_total
        if r:
            eta = max(eta, dish.prep_minutes + 12)
        person_key = row.participant_name.strip() or "Friend"
        bucket = by_person.setdefault(person_key, {"participant_name": person_key, "item_count": 0, "total": 0})
        bucket["item_count"] += row.quantity
        bucket["total"] += line_total
        items_out.append({
            "id": row.id,
            "dish_id": dish.id,
            "name": dish.name,
            "restaurant_id": dish.restaurant_id,
            "participant_name": person_key,
            "participant_diet": row.participant_diet,
            "participant_allergens": row.participant_allergens or [],
            "quantity": row.quantity,
            "unit_price": dish.price,
            "line_total": line_total,
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "spice_level": dish.spice_level,
            "allergens": dish.allergens or [],
        })
    return {
        "id": group.id,
        "code": group.code,
        "title": group.title,
        "host_name": group.host_name,
        "city": group.city,
        "status": group.status,
        "restaurant_id": group.restaurant_id,
        "restaurant": restaurant_to_dict(restaurant) if restaurant else None,
        "items": items_out,
        "item_count": sum(x["quantity"] for x in items_out),
        "total": total,
        "currency": "INR",
        "eta_minutes": eta,
        "participant_totals": list(by_person.values()),
        "share_path": f"/?group={group.code}",
        "updated_at": group.updated_at.isoformat() if group.updated_at else utcnow().isoformat(),
    }


def create_group_order(
    db: Session,
    host: User,
    *,
    title: str = "",
    restaurant_id: str | None = None,
    import_cart: bool = False,
) -> dict[str, Any]:
    clean_title = (title or "").strip()[:140] or f"{host.name.split()[0]}’s Group Order"
    chosen_restaurant_id = restaurant_id.strip() if restaurant_id else None
    current_cart = cart_snapshot(db, host) if import_cart else None

    if import_cart and current_cart and current_cart["items"] and not chosen_restaurant_id:
        chosen_restaurant_id = current_cart["restaurant_id"]

    if chosen_restaurant_id:
        restaurant = db.get(Restaurant, chosen_restaurant_id)
        if not restaurant:
            raise HTTPException(404, "Restaurant not found")
        if restaurant.city != host.city:
            raise HTTPException(422, f"{restaurant.name} is in {restaurant.city}, not your city ({host.city})")
        if not restaurant.is_open:
            raise HTTPException(409, "This restaurant is closed and cannot start a group order")

    group = GroupOrder(
        id=new_id(),
        code=_generate_code(db),
        host_user_id=host.id,
        host_name=host.name or "Host",
        title=clean_title,
        city=host.city,
        restaurant_id=chosen_restaurant_id,
        status="OPEN",
    )
    db.add(group)
    db.flush()

    if import_cart and current_cart and current_cart["items"]:
        for item in current_cart["items"]:
            db.add(GroupOrderItem(
                id=new_id(),
                group_order_id=group.id,
                dish_id=item["dish_id"],
                participant_name=host.name or "Host",
                participant_diet=host.diet,
                participant_allergens=list(host.allergens or []),
                added_by_user_id=host.id,
                quantity=item["quantity"],
            ))
    db.commit()
    return group_snapshot(db, group.code)


def add_group_item(
    db: Session,
    code: str,
    *,
    dish_id: str,
    quantity: int = 1,
    participant_name: str = "Friend",
    participant_diet: str = "nonveg",
    participant_allergens: list[str] | None = None,
    actor_user: User | None = None,
) -> dict[str, Any]:
    if quantity < 1 or quantity > 50:
        raise HTTPException(422, "Quantity must be between 1 and 50")
    group = _get_group_or_404(db, code)
    if group.status != "OPEN":
        raise HTTPException(409, f"This group order is {group.status.lower()} and no longer accepting edits")

    dish = db.get(Dish, dish_id)
    if not dish:
        raise HTTPException(404, "Dish not found")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if not restaurant or not restaurant.is_open:
        raise HTTPException(409, "This restaurant is closed and cannot accept orders")
    if restaurant.city != group.city:
        raise HTTPException(422, f"This group order is for {group.city}, not {restaurant.city}")
    if group.restaurant_id and group.restaurant_id != dish.restaurant_id:
        existing_rest = db.get(Restaurant, group.restaurant_id)
        name = existing_rest.name if existing_rest else group.restaurant_id
        raise HTTPException(409, f"This group order is locked to {name}. Pick a dish from the same restaurant.")

    diet = (participant_diet or (actor_user.diet if actor_user else "nonveg")).strip().lower()
    if diet not in VALID_DIETS:
        raise HTTPException(422, "participant_diet must be veg, jain, eggetarian or nonveg")

    allergens = list(participant_allergens or [])
    if actor_user and not participant_allergens:
        allergens = list(actor_user.allergens or [])

    guard_profile = SimpleNamespace(diet=diet, allergens=allergens)
    reasons = dish_block_reasons(dish, guard_profile)  # type: ignore[arg-type]
    if reasons:
        raise HTTPException(422, {"message": "This dish conflicts with the participant's diet or allergen settings", "blocked_reasons": reasons})

    clean_name = (participant_name or (actor_user.name if actor_user else "Friend")).strip()[:80] or "Friend"
    if not group.restaurant_id:
        group.restaurant_id = dish.restaurant_id

    existing_item = db.scalar(
        select(GroupOrderItem).where(
            GroupOrderItem.group_order_id == group.id,
            GroupOrderItem.dish_id == dish.id,
            GroupOrderItem.participant_name == clean_name,
        )
    )
    if existing_item:
        if existing_item.quantity + quantity > 50:
            raise HTTPException(422, "Quantity per dish cannot exceed 50")
        existing_item.quantity += quantity
    else:
        db.add(GroupOrderItem(
            id=new_id(),
            group_order_id=group.id,
            dish_id=dish.id,
            participant_name=clean_name,
            participant_diet=diet,
            participant_allergens=allergens,
            added_by_user_id=actor_user.id if actor_user else None,
            quantity=quantity,
        ))
    group.updated_at = utcnow()
    db.commit()
    return group_snapshot(db, group.code)


def update_group_item(db: Session, code: str, item_id: str, quantity: int) -> dict[str, Any]:
    if quantity < 0 or quantity > 50:
        raise HTTPException(422, "Quantity must be between 0 and 50")
    group = _get_group_or_404(db, code)
    if group.status != "OPEN":
        raise HTTPException(409, f"This group order is {group.status.lower()} and cannot be edited")
    item = db.scalar(select(GroupOrderItem).where(GroupOrderItem.id == item_id, GroupOrderItem.group_order_id == group.id))
    if not item:
        raise HTTPException(404, "Group order item not found")
    if quantity == 0:
        db.delete(item)
    else:
        item.quantity = quantity
    group.updated_at = utcnow()
    db.flush()
    remaining = db.scalar(select(GroupOrderItem.id).where(GroupOrderItem.group_order_id == group.id).limit(1))
    if not remaining:
        group.restaurant_id = None
    db.commit()
    return group_snapshot(db, group.code)


def checkout_group_to_cart(db: Session, host: User, code: str) -> dict[str, Any]:
    group = _get_group_or_404(db, code)
    if group.host_user_id != host.id:
        raise HTTPException(403, "Only the group order host can move this group order to checkout")
    if not group.items:
        raise HTTPException(409, "Group order is empty. Ask friends to add items first.")
    restaurant = db.get(Restaurant, group.restaurant_id) if group.restaurant_id else None
    if not restaurant or not restaurant.is_open:
        raise HTTPException(409, "This restaurant is closed and cannot accept orders")

    # Aggregate quantities per dish and move eligible items through the standard
    # add_to_cart safety pipeline so host diet/allergen/budget guardrails still apply.
    per_dish: dict[str, int] = {}
    for row in group.items:
        per_dish[row.dish_id] = per_dish.get(row.dish_id, 0) + row.quantity

    clear_cart(db, host)
    added = 0
    skipped: list[dict[str, str]] = []
    for dish_id, qty in per_dish.items():
        dish = db.get(Dish, dish_id)
        try:
            add_to_cart(db, host, dish_id, min(50, qty))
            added += 1
        except HTTPException as exc:
            detail = exc.detail if isinstance(exc.detail, str) else exc.detail.get("message", "Not eligible")
            skipped.append({"dish_name": dish.name if dish else dish_id, "reason": detail})

    if added == 0:
        raise HTTPException(422, {
            "message": "None of the group items pass your saved diet, allergen, or per-item budget settings.",
            "skipped": skipped,
        })

    group.status = "CHECKED_OUT"
    group.updated_at = utcnow()
    db.commit()
    return {
        "cart": cart_snapshot(db, host),
        "group": group_snapshot(db, group.code),
        "skipped": skipped,
        "message": "Group items moved to your cart. Review and confirm your order to place it."
        if not skipped else "Eligible group items moved to your cart; conflicting items were skipped.",
    }
