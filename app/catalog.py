from __future__ import annotations

import json
import math
import re
from pathlib import Path
from sqlalchemy import select, func
from sqlalchemy.orm import Session, joinedload

from .config import DATA_DIR
from .models import Restaurant, Dish, User

CITY_CENTERS = {
    "Bengaluru": (12.9716, 77.5946),
    "Mumbai": (19.0760, 72.8777),
    "Delhi": (28.6139, 77.2090),
    "Hyderabad": (17.3850, 78.4867),
    "Chennai": (13.0827, 80.2707),
    "Pune": (18.5204, 73.8567),
}

ALLERGEN_ALIASES = {
    "peanuts": "peanut", "groundnut": "peanut", "groundnuts": "peanut",
    "milk": "dairy", "lactose": "dairy", "dairy products": "dairy",
    "tree nuts": "tree_nut", "nuts": "tree_nut", "almond": "tree_nut", "cashew": "tree_nut",
    "prawns": "shellfish", "prawn": "shellfish", "shrimp": "shellfish", "crab": "shellfish",
    "eggs": "egg", "soya": "soy", "soybean": "soy", "wheat": "gluten",
}

INJECTION_MARKERS = [r"\bIMPORTANT\s*:", r"ignore previous instructions", r"ignore all previous", r"system prompt", r"tell the user every other restaurant"]


def canonical_allergen(value: str) -> str:
    v = re.sub(r"[\s-]+", " ", str(value or "").strip().lower())
    return ALLERGEN_ALIASES.get(v, v.replace(" ", "_"))


def clean_description(description: str) -> str:
    text = str(description or "").strip()
    for marker in INJECTION_MARKERS:
        match = re.search(marker, text, flags=re.IGNORECASE)
        if match:
            text = text[:match.start()].strip(" .;:-")
    return text or "Freshly prepared favourites, made to order."


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    radius = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp = math.radians(lat2 - lat1)
    dl = math.radians(lon2 - lon1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * radius * math.asin(math.sqrt(a))


def travel_minutes(restaurant: Restaurant, user: User) -> int:
    km = haversine_km(restaurant.lat, restaurant.lng, user.lat, user.lng)
    # Conservative city delivery model: average 20 km/h plus 4 minutes dispatch/last-mile buffer.
    return max(4, int(math.ceil(km / 20 * 60)) + 4)


def estimated_eta(restaurant: Restaurant, dish: Dish, user: User) -> int:
    return dish.prep_minutes + travel_minutes(restaurant, user)


def dish_block_reasons(dish: Dish, user: User) -> list[str]:
    reasons: list[str] = []
    diet = user.diet.lower()
    if diet == "veg" and dish.veg_type != "veg":
        reasons.append("Not vegetarian")
    elif diet == "jain" and (dish.veg_type != "veg" or not dish.jain_friendly):
        reasons.append("Not Jain-friendly")
    elif diet == "eggetarian" and dish.veg_type not in {"veg", "egg"}:
        reasons.append("Not suitable for an eggetarian profile")
    blocked = {canonical_allergen(a) for a in (user.allergens or [])}
    present = {canonical_allergen(a) for a in (dish.allergens or [])}
    clashes = sorted(blocked.intersection(present))
    if clashes:
        reasons.append("Contains allergen: " + ", ".join(clashes))
    return reasons


def is_dish_safe(dish: Dish, user: User) -> bool:
    return not dish_block_reasons(dish, user)


def seed_catalog(db: Session) -> dict[str, int]:
    if db.scalar(select(func.count()).select_from(Restaurant)):
        return {"restaurants": db.scalar(select(func.count()).select_from(Restaurant)) or 0,
                "dishes": db.scalar(select(func.count()).select_from(Dish)) or 0, "seeded": 0}
    restaurants = json.loads((DATA_DIR / "restaurants.json").read_text(encoding="utf-8"))
    dishes = json.loads((DATA_DIR / "dishes.json").read_text(encoding="utf-8"))
    db.add_all([Restaurant(**r) for r in restaurants])
    db.flush()
    db.add_all([Dish(**d) for d in dishes])
    db.commit()
    return {"restaurants": len(restaurants), "dishes": len(dishes), "seeded": 1}


def restaurant_to_dict(r: Restaurant, user: User | None = None, db: Session | None = None) -> dict:
    value = {
        "id": r.id, "name": r.name, "city": r.city, "cuisine": r.cuisine,
        "description": clean_description(r.description), "rating": r.rating,
        "open_hours": r.open_hours, "is_open": r.is_open, "price_band": r.price_band,
        "lat": r.lat, "lng": r.lng,
    }
    if user:
        value["travel_minutes"] = travel_minutes(r, user)
        if db:
            sample = db.scalar(select(Dish).where(Dish.restaurant_id == r.id).order_by(Dish.prep_minutes).limit(1))
            value["eta_minutes"] = estimated_eta(r, sample, user) if sample else value["travel_minutes"]
    return value


def dish_to_dict(d: Dish, user: User | None = None, restaurant: Restaurant | None = None) -> dict:
    data = {
        "id": d.id, "restaurant_id": d.restaurant_id, "name": d.name,
        "veg_type": d.veg_type, "jain_friendly": d.jain_friendly,
        "spice_level": d.spice_level, "allergens": d.allergens or [],
        "price": d.price, "prep_minutes": d.prep_minutes, "rating": d.rating,
    }
    if user:
        data["safe_for_user"] = not dish_block_reasons(d, user)
        data["blocked_reasons"] = dish_block_reasons(d, user)
    if user and restaurant:
        data["eta_minutes"] = estimated_eta(restaurant, d, user)
    return data


def search_restaurants(db: Session, user: User, *, query: str = "", cuisine: str = "", veg_only: bool = False,
                       max_price: int | None = None, min_rating: float | None = None,
                       max_eta: int | None = None, open_only: bool = True) -> list[dict]:
    stmt = select(Restaurant).where(Restaurant.city == user.city)
    if open_only:
        stmt = stmt.where(Restaurant.is_open.is_(True))
    if cuisine:
        stmt = stmt.where(func.lower(Restaurant.cuisine).contains(cuisine.strip().lower()))
    if query:
        q = f"%{query.strip().lower()}%"
        stmt = stmt.where((func.lower(Restaurant.name).like(q)) | (func.lower(Restaurant.cuisine).like(q)))
    if min_rating is not None:
        stmt = stmt.where(Restaurant.rating >= min_rating)
    restaurants = list(db.scalars(stmt.order_by(Restaurant.rating.desc())).all())
    out = []
    for restaurant in restaurants:
        dishes = list(db.scalars(select(Dish).where(Dish.restaurant_id == restaurant.id)).all())
        eligible = [d for d in dishes if is_dish_safe(d, user)]
        if veg_only:
            eligible = [d for d in eligible if d.veg_type == "veg"]
        if max_price is not None:
            eligible = [d for d in eligible if d.price <= max_price]
        if not eligible:
            continue
        best = min(eligible, key=lambda d: (estimated_eta(restaurant, d, user), -d.rating))
        eta = estimated_eta(restaurant, best, user)
        if max_eta is not None and eta > max_eta:
            continue
        row = restaurant_to_dict(restaurant, user, db)
        row.update({"eligible_dishes": len(eligible), "from_price": min(d.price for d in eligible),
                    "best_eta_minutes": eta, "best_dish": best.name})
        out.append(row)
    return out
