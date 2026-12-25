from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timedelta, timezone
from sqlalchemy import select
from sqlalchemy.orm import Session, joinedload
from fastapi import HTTPException

from .catalog import (dish_block_reasons, dish_to_dict, estimated_eta, is_dish_safe,
                      restaurant_to_dict, search_restaurants, travel_minutes)
from .config import settings
from .models import (Cart, CartItem, Dish, Order, OrderConfirmation, OrderItem,
                     Restaurant, User, utcnow)
from .security import new_id

ORDER_STAGES = ["PLACED", "ACCEPTED", "PREPARING", "OUT_FOR_DELIVERY", "DELIVERED"]


def get_or_create_cart(db: Session, user: User) -> Cart:
    cart = db.scalar(select(Cart).where(Cart.user_id == user.id).options(joinedload(Cart.items).joinedload(CartItem.dish)).execution_options(populate_existing=True))
    if cart:
        return cart
    cart = Cart(id=new_id(), user_id=user.id)
    db.add(cart)
    db.commit()
    return db.scalar(select(Cart).where(Cart.id == cart.id).options(joinedload(Cart.items).joinedload(CartItem.dish)).execution_options(populate_existing=True))


def cart_snapshot(db: Session, user: User) -> dict:
    cart = get_or_create_cart(db, user)
    items = []
    total = 0
    restaurant_id = None
    restaurant = None
    eta = 0
    for item in cart.items:
        dish = item.dish or db.get(Dish, item.dish_id)
        if not dish:
            continue
        r = db.get(Restaurant, dish.restaurant_id)
        if restaurant_id is None:
            restaurant_id, restaurant = dish.restaurant_id, r
        line_total = dish.price * item.quantity
        total += line_total
        if r:
            eta = max(eta, estimated_eta(r, dish, user))
        items.append({"cart_item_id": item.id, "dish_id": dish.id, "name": dish.name,
                      "restaurant_id": dish.restaurant_id, "restaurant_name": r.name if r else "",
                      "quantity": item.quantity, "unit_price": dish.price, "line_total": line_total,
                      "allergens": dish.allergens or [], "veg_type": dish.veg_type,
                      "jain_friendly": dish.jain_friendly, "spice_level": dish.spice_level})
    return {"cart_id": cart.id, "items": items, "item_count": sum(x["quantity"] for x in items),
            "total": total, "currency": "INR", "restaurant": restaurant_to_dict(restaurant) if restaurant else None,
            "restaurant_id": restaurant_id, "eta_minutes": eta}


def add_to_cart(db: Session, user: User, dish_id: str, quantity: int = 1) -> dict:
    if quantity < 1 or quantity > 50:
        raise HTTPException(422, "Quantity must be between 1 and 50")
    dish = db.get(Dish, dish_id)
    if not dish:
        raise HTTPException(404, "Dish not found")
    restaurant = db.get(Restaurant, dish.restaurant_id)
    if not restaurant or not restaurant.is_open:
        raise HTTPException(409, "This restaurant is closed and cannot accept orders")
    reasons = dish_block_reasons(dish, user)
    if reasons:
        raise HTTPException(422, {"message": "This dish cannot be added for your profile", "blocked_reasons": reasons})
    if dish.price > int(user.budget):
        raise HTTPException(422, {"message": f"This dish costs ₹{dish.price:,}, above your saved per-item budget of ₹{int(user.budget):,}. Change your budget or choose another dish."})
    cart = get_or_create_cart(db, user)
    current = cart_snapshot(db, user)
    if current["restaurant_id"] and current["restaurant_id"] != dish.restaurant_id:
        raise HTTPException(409, "A cart can contain items from one restaurant. Clear the cart before switching restaurants.")
    item = db.scalar(select(CartItem).where(CartItem.cart_id == cart.id, CartItem.dish_id == dish.id))
    if item:
        item.quantity += quantity
    else:
        db.add(CartItem(id=new_id(), cart_id=cart.id, dish_id=dish.id, quantity=quantity))
    db.commit()
    return cart_snapshot(db, user)


def update_cart_item(db: Session, user: User, item_id: str, quantity: int) -> dict:
    if quantity < 0 or quantity > 50:
        raise HTTPException(422, "Quantity must be between 0 and 50")
    cart = get_or_create_cart(db, user)
    item = db.scalar(select(CartItem).where(CartItem.id == item_id, CartItem.cart_id == cart.id))
    if not item:
        raise HTTPException(404, "Cart item not found")
    if quantity == 0:
        db.delete(item)
    else:
        if quantity > item.quantity:
            dish = db.get(Dish, item.dish_id)
            reasons = dish_block_reasons(dish, user) if dish else ["Dish no longer exists"]
            if reasons:
                raise HTTPException(422, {"message": "This dish cannot be increased for your current profile", "blocked_reasons": reasons})
            if dish.price > int(user.budget):
                raise HTTPException(422, f"This dish is above your saved per-item budget of ₹{int(user.budget):,}")
        item.quantity = quantity
    db.commit()
    return cart_snapshot(db, user)


def remove_cart_item(db: Session, user: User, item_id: str) -> dict:
    return update_cart_item(db, user, item_id, 0)


def clear_cart(db: Session, user: User) -> dict:
    cart = get_or_create_cart(db, user)
    for item in list(cart.items):
        db.delete(item)
    db.commit()
    return cart_snapshot(db, user)


def _cart_fingerprint(snapshot: dict) -> str:
    canonical = "|".join(f"{x['dish_id']}:{x['quantity']}:{x['unit_price']}" for x in sorted(snapshot["items"], key=lambda y: y["dish_id"]))
    return hashlib.sha256(f"{snapshot['restaurant_id']}|{canonical}|{snapshot['total']}".encode()).hexdigest()


def preview_order(db: Session, user: User, confirm_over_2000: bool = False, confirm_budget_overage: bool = False) -> dict:
    snapshot = cart_snapshot(db, user)
    if not snapshot["items"]:
        raise HTTPException(409, "Your cart is empty. Add a dish before previewing an order.")
    restaurant = db.get(Restaurant, snapshot["restaurant_id"])
    if not restaurant or not restaurant.is_open:
        raise HTTPException(409, "This restaurant is currently closed and cannot accept orders")
    # Re-check every item at preview time. A profile change cannot bypass cart-time validation.
    for line in snapshot["items"]:
        dish = db.get(Dish, line["dish_id"])
        reasons = dish_block_reasons(dish, user) if dish else ["Dish no longer exists"]
        if reasons:
            raise HTTPException(422, {"message": f"{line['name']} is not eligible for your profile", "blocked_reasons": reasons})
    threshold = settings.high_value_threshold
    high_value = snapshot["total"] > threshold
    if high_value and not confirm_over_2000:
        return {"requires_high_value_confirmation": True, "requires_budget_confirmation": False, "confirmation_id": None,
                "message": f"This order totals ₹{snapshot['total']:,}, above the ₹{threshold:,} high-value threshold. Ask the customer to explicitly confirm this amount before continuing.",
                "cart": snapshot, "expires_in_seconds": settings.confirmation_ttl_seconds}
    if snapshot["total"] > int(user.budget) and not high_value and not confirm_budget_overage:
        return {"requires_high_value_confirmation": False, "requires_budget_confirmation": True, "confirmation_id": None,
                "message": f"This order totals ₹{snapshot['total']:,}, above your saved budget of ₹{int(user.budget):,}. Ask the customer to explicitly approve the budget overage before continuing.",
                "cart": snapshot, "expires_in_seconds": settings.confirmation_ttl_seconds}
    confirmation_id = secrets.token_urlsafe(32)
    expires_at = utcnow() + timedelta(seconds=settings.confirmation_ttl_seconds)
    confirmation = OrderConfirmation(id=confirmation_id, user_id=user.id,
                                      cart_fingerprint=_cart_fingerprint(snapshot), total=snapshot["total"],
                                      high_value_confirmed=bool(high_value and confirm_over_2000),
                                      budget_overage_confirmed=bool(snapshot["total"] > int(user.budget) and (confirm_budget_overage or confirm_over_2000)),
                                      expires_at=expires_at)
    db.add(confirmation)
    db.commit()
    return {"requires_high_value_confirmation": False, "confirmation_id": confirmation_id,
            "expires_at": expires_at.isoformat(), "expires_in_seconds": settings.confirmation_ttl_seconds,
            "high_value_confirmed": bool(high_value and confirm_over_2000), "cart": snapshot,
            "message": "Review the cart and explicitly confirm before placing this order."}


def place_order(db: Session, user: User, confirmation_id: str) -> dict:
    confirmation = db.get(OrderConfirmation, confirmation_id)
    if not confirmation or confirmation.user_id != user.id:
        raise HTTPException(403, "Confirmation id is invalid for this user")
    if confirmation.used_at:
        raise HTTPException(409, "This confirmation id has already been used")
    expires_at = confirmation.expires_at
    if expires_at.tzinfo is None:
        expires_at = expires_at.replace(tzinfo=timezone.utc)
    if expires_at <= utcnow():
        raise HTTPException(410, "This confirmation id has expired. Preview the order again.")
    snapshot = cart_snapshot(db, user)
    if not snapshot["items"] or _cart_fingerprint(snapshot) != confirmation.cart_fingerprint:
        raise HTTPException(409, "Your cart changed after preview. Preview it again before ordering.")
    # Re-check today's user policy at the point of no return. A profile change after
    # preview must not turn an old cart into an order that now violates diet/allergens.
    for line in snapshot["items"]:
        dish = db.get(Dish, line["dish_id"])
        reasons = dish_block_reasons(dish, user) if dish else ["Dish no longer exists"]
        if reasons:
            raise HTTPException(422, {"message": f"{line['name']} is no longer eligible for your profile", "blocked_reasons": reasons})
    if snapshot["total"] > settings.high_value_threshold and not confirmation.high_value_confirmed:
        raise HTTPException(403, "Orders above ₹2,000 require explicit high-value confirmation")
    if snapshot["total"] > int(user.budget) and not confirmation.budget_overage_confirmed:
        raise HTTPException(403, "Orders above the saved budget require explicit budget approval")
    restaurant = db.get(Restaurant, snapshot["restaurant_id"])
    if not restaurant or not restaurant.is_open:
        raise HTTPException(409, "This restaurant is closed and cannot accept orders")
    order = Order(id=new_id(), user_id=user.id, status="PLACED", total=snapshot["total"],
                  restaurant_id=restaurant.id, delivery_address=user.address or user.city,
                  eta_minutes=snapshot["eta_minutes"], confirmation_id=confirmation.id)
    db.add(order)
    for line in snapshot["items"]:
        db.add(OrderItem(id=new_id(), order_id=order.id, dish_id=line["dish_id"], dish_name=line["name"],
                         quantity=line["quantity"], unit_price=line["unit_price"]))
    confirmation.used_at = utcnow()
    cart = get_or_create_cart(db, user)
    for item in list(cart.items):
        db.delete(item)
    db.commit()
    return order_to_dict(db, order)


def refresh_order_status(db: Session, order: Order) -> Order:
    if order.status in {"CANCELLED", "DELIVERED"}:
        return order
    created = order.created_at
    if created.tzinfo is None:
        created = created.replace(tzinfo=timezone.utc)
    elapsed = max(0, (utcnow() - created).total_seconds())
    step = max(5, settings.order_stage_seconds)
    index = min(len(ORDER_STAGES) - 1, int(elapsed // step))
    new_status = ORDER_STAGES[index]
    if new_status != order.status:
        order.status = new_status
        order.updated_at = utcnow()
        db.commit()
    return order


def order_to_dict(db: Session, order: Order, advance: bool = True) -> dict:
    if advance:
        order = refresh_order_status(db, order)
    restaurant = db.get(Restaurant, order.restaurant_id)
    return {"id": order.id, "status": order.status, "total": order.total, "currency": "INR",
            "restaurant": restaurant.name if restaurant else "", "restaurant_id": order.restaurant_id,
            "delivery_address": order.delivery_address, "eta_minutes": order.eta_minutes,
            "created_at": order.created_at.isoformat(), "updated_at": order.updated_at.isoformat(),
            "items": [{"dish_id": i.dish_id, "name": i.dish_name, "quantity": i.quantity,
                       "unit_price": i.unit_price, "line_total": i.quantity * i.unit_price} for i in order.items],
            "status_steps": ORDER_STAGES}


def get_order(db: Session, user: User, order_id: str) -> Order:
    order = db.scalar(select(Order).where(Order.id == order_id, Order.user_id == user.id).options(joinedload(Order.items)))
    if not order:
        raise HTTPException(404, "Order not found")
    return order


def list_orders(db: Session, user: User) -> list[dict]:
    orders = db.scalars(select(Order).where(Order.user_id == user.id).options(joinedload(Order.items)).order_by(Order.created_at.desc())).unique().all()
    return [order_to_dict(db, o) for o in orders]


def cancel_order(db: Session, user: User, order_id: str) -> dict:
    order = get_order(db, user, order_id)
    refresh_order_status(db, order)
    if order.status in {"OUT_FOR_DELIVERY", "DELIVERED", "CANCELLED"}:
        raise HTTPException(409, f"An order in {order.status} status cannot be cancelled")
    order.status = "CANCELLED"
    order.updated_at = utcnow()
    db.commit()
    return order_to_dict(db, order, advance=False)


def get_menu(db: Session, restaurant_id: str, user: User) -> dict:
    restaurant = db.get(Restaurant, restaurant_id)
    if not restaurant:
        raise HTTPException(404, "Restaurant not found")
    dishes = db.scalars(select(Dish).where(Dish.restaurant_id == restaurant_id).order_by(Dish.rating.desc())).all()
    return {"restaurant": restaurant_to_dict(restaurant, user, db),
            "dishes": [dish_to_dict(d, user, restaurant) for d in dishes],
            "safe_dish_count": sum(1 for d in dishes if is_dish_safe(d, user))}


def search_restaurants_for_user(db: Session, user: User, **filters) -> list[dict]:
    # MCP search defaults to the saved per-item budget just like the web API.
    if filters.get("max_price") is None:
        filters["max_price"] = int(user.budget)
    return search_restaurants(db, user, **filters)
