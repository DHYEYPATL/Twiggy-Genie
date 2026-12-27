"""Time-of-day and weather-aware food suggestions built on backend safety checks."""
from __future__ import annotations

import time
from datetime import datetime, timedelta, timezone
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.orm import Session

from .catalog import CITY_CENTERS, estimated_eta, is_dish_safe
from .models import Dish, Restaurant, User

IST = timezone(timedelta(hours=5, minutes=30))
_WEATHER_CACHE: dict[str, tuple[float, dict[str, Any]]] = {}
_CACHE_TTL_SECONDS = 900  # 15 minutes


def _time_slot_info(now: datetime | None = None) -> dict[str, Any]:
    current = (now or datetime.now(IST)).astimezone(IST)
    hour = current.hour
    if 5 <= hour < 11:
        return {
            "slot": "morning",
            "label": "Morning",
            "icon": "🌅",
            "greeting": "Good morning",
            "cue": "Light, quick breakfast and tiffin picks to start easy.",
            "preferred_cuisines": ["South Indian", "Healthy", "Street Food"],
            "prefer_light": True,
            "prefer_spicy": False,
            "prefer_sweet": False,
            "max_eta_target": 32,
        }
    if 11 <= hour < 16:
        return {
            "slot": "lunch",
            "label": "Lunch",
            "icon": "☀️",
            "greeting": "Lunchtime",
            "cue": "Satisfying midday bowls, biryanis, and crisp meals.",
            "preferred_cuisines": ["North Indian", "South Indian", "Biryani", "Healthy"],
            "prefer_light": False,
            "prefer_spicy": False,
            "prefer_sweet": False,
            "max_eta_target": 36,
        }
    if 16 <= hour < 19:
        return {
            "slot": "evening",
            "label": "Chai-time",
            "icon": "🫖",
            "greeting": "Evening snack hour",
            "cue": "Crisp street bites, warm snacks, and sweet pick-me-ups.",
            "preferred_cuisines": ["Street Food", "Desserts", "South Indian", "Chinese"],
            "prefer_light": False,
            "prefer_spicy": True,
            "prefer_sweet": True,
            "max_eta_target": 30,
        }
    if 19 <= hour < 23:
        return {
            "slot": "dinner",
            "label": "Dinner",
            "icon": "🌙",
            "greeting": "Dinner time",
            "cue": "Hearty dinner favourites from top-rated kitchens near you.",
            "preferred_cuisines": ["North Indian", "Biryani", "Chinese", "Seafood"],
            "prefer_light": False,
            "prefer_spicy": False,
            "prefer_sweet": False,
            "max_eta_target": 40,
        }
    return {
        "slot": "late_night",
        "label": "Late Night",
        "icon": "✨",
        "greeting": "Late-night cravings",
        "cue": "Fast-prep comfort plates and late-evening sweet treats.",
        "preferred_cuisines": ["Chinese", "Street Food", "Desserts", "Biryani"],
        "prefer_light": False,
        "prefer_spicy": False,
        "prefer_sweet": True,
        "max_eta_target": 30,
    }


def _classify_weather_code(code: int, temp_c: float) -> dict[str, Any]:
    if code in {51, 53, 55, 56, 57, 61, 63, 65, 66, 67, 80, 81, 82, 95, 96, 99}:
        return {"condition": "rainy", "label": "Rainy", "icon": "🌧️", "temp_c": round(temp_c, 1),
                "mood": "Warm, comforting & spiced plates for rainy weather"}
    if temp_c >= 31:
        return {"condition": "hot", "label": "Warm", "icon": "🌤️", "temp_c": round(temp_c, 1),
                "mood": "Lighter, refreshing dishes & cool desserts for warm weather"}
    if temp_c <= 20:
        return {"condition": "cool", "label": "Cool", "icon": "🌬️", "temp_c": round(temp_c, 1),
                "mood": "Hot, comforting dishes to warm up a cool evening"}
    return {"condition": "pleasant", "label": "Pleasant", "icon": "⛅", "temp_c": round(temp_c, 1),
            "mood": "Balanced chef favourites matched to the moment"}


def _fallback_weather(city: str, slot: str) -> dict[str, Any]:
    base_temp = {"Bengaluru": 23.0, "Mumbai": 28.0, "Delhi": 18.0, "Hyderabad": 25.0, "Chennai": 29.0, "Pune": 22.0}.get(city, 24.0)
    if slot in {"morning", "late_night"}:
        base_temp -= 3.0
    elif slot == "lunch":
        base_temp += 3.0
    if base_temp <= 20:
        return {"condition": "cool", "label": "Cool", "icon": "🌬️", "temp_c": round(base_temp, 1),
                "mood": "Warm, comforting plates for a cool breeze", "source": "estimate"}
    if base_temp >= 31:
        return {"condition": "hot", "label": "Warm", "icon": "🌤️", "temp_c": round(base_temp, 1),
                "mood": "Light, fresh picks for warm weather", "source": "estimate"}
    return {"condition": "pleasant", "label": "Pleasant", "icon": "⛅", "temp_c": round(base_temp, 1),
            "mood": "Freshly curated dishes for right now", "source": "estimate"}


def get_city_weather(city: str, slot: str, override: str | None = None) -> dict[str, Any]:
    if override:
        ov = override.strip().lower()
        presets = {
            "rainy": {"condition": "rainy", "label": "Rainy", "icon": "🌧️", "temp_c": 22.0, "mood": "Warm, comforting & spiced dishes for rainy weather", "source": "override"},
            "hot": {"condition": "hot", "label": "Warm", "icon": "🌤️", "temp_c": 34.0, "mood": "Light, refreshing plates & cool desserts for warm weather", "source": "override"},
            "cool": {"condition": "cool", "label": "Cool", "icon": "🌬️", "temp_c": 17.0, "mood": "Hot, hearty dishes to warm up a cool breeze", "source": "override"},
            "pleasant": {"condition": "pleasant", "label": "Pleasant", "icon": "⛅", "temp_c": 24.0, "mood": "Balanced chef favourites matched to right now", "source": "override"},
        }
        if ov in presets:
            return presets[ov]

    now_ts = time.monotonic()
    cached = _WEATHER_CACHE.get(city)
    if cached and (now_ts - cached[0]) < _CACHE_TTL_SECONDS:
        return dict(cached[1])

    lat, lng = CITY_CENTERS.get(city, CITY_CENTERS["Bengaluru"])
    try:
        resp = httpx.get(
            "https://api.open-meteo.com/v1/forecast",
            params={"latitude": lat, "longitude": lng, "current": "temperature_2m,weather_code"},
            timeout=1.8,
        )
        if resp.status_code == 200:
            current = resp.json().get("current") or {}
            temp_c = float(current.get("temperature_2m", 24.0))
            code = int(current.get("weather_code", 1))
            parsed = _classify_weather_code(code, temp_c)
            parsed["source"] = "open-meteo"
            _WEATHER_CACHE[city] = (now_ts, parsed)
            return dict(parsed)
    except Exception:
        pass

    fallback = _fallback_weather(city, slot)
    _WEATHER_CACHE[city] = (now_ts, fallback)
    return dict(fallback)


def get_contextual_suggestions(
    db: Session,
    user: User,
    *,
    weather_override: str | None = None,
    now: datetime | None = None,
    limit: int = 3,
) -> dict[str, Any]:
    """Return time-of-day and weather-aware dish picks filtered by user safety rules."""
    slot_info = _time_slot_info(now)
    weather = get_city_weather(user.city, slot_info["slot"], override=weather_override)
    cond = weather["condition"]

    rows = db.execute(
        select(Dish, Restaurant)
        .join(Restaurant, Dish.restaurant_id == Restaurant.id)
        .where(Restaurant.city == user.city, Restaurant.is_open.is_(True))
    ).all()

    scored: list[tuple[float, Dish, Restaurant, int]] = []
    for dish, restaurant in rows:
        if dish.price > int(user.budget):
            continue
        if not is_dish_safe(dish, user):
            continue
        eta = estimated_eta(restaurant, dish, user)
        score = dish.rating * 2.0 + restaurant.rating
        if restaurant.cuisine in slot_info["preferred_cuisines"]:
            score += 2.2
        if cond == "rainy":
            if dish.spice_level >= 3 or restaurant.cuisine in {"North Indian", "Street Food", "Biryani", "Chinese"}:
                score += 1.8
        elif cond == "hot":
            if dish.spice_level <= 2 or restaurant.cuisine in {"Healthy", "Desserts", "South Indian"}:
                score += 1.8
        elif cond == "cool":
            if dish.spice_level >= 2 or restaurant.cuisine in {"North Indian", "Biryani", "Chinese"}:
                score += 1.5
        if slot_info["prefer_light"] and dish.spice_level <= 2:
            score += 1.0
        if slot_info["prefer_sweet"] and restaurant.cuisine == "Desserts":
            score += 0.9
        if eta <= slot_info["max_eta_target"]:
            score += 0.6
        score -= eta * 0.015
        scored.append((score, dish, restaurant, eta))

    scored.sort(key=lambda item: item[0], reverse=True)

    # Pick diverse restaurants so the top 3 cards feel rich and varied.
    picks: list[dict[str, Any]] = []
    seen_restaurants: set[str] = set()
    for _score, dish, restaurant, eta in scored:
        if restaurant.id in seen_restaurants and len(scored) > limit * 2:
            continue
        seen_restaurants.add(restaurant.id)
        picks.append({
            "dish_id": dish.id,
            "dish_name": dish.name,
            "price": dish.price,
            "veg_type": dish.veg_type,
            "jain_friendly": dish.jain_friendly,
            "spice_level": dish.spice_level,
            "allergens": dish.allergens or [],
            "rating": dish.rating,
            "restaurant_id": restaurant.id,
            "restaurant_name": restaurant.name,
            "cuisine": restaurant.cuisine,
            "eta_minutes": eta,
        })
        if len(picks) >= limit:
            break

    headline = f"{slot_info['greeting']} in {user.city} · {weather['temp_c']}°C {weather['label']}"
    reason = f"{weather['mood']}. {slot_info['cue']}"

    budget_cap = min(int(user.budget), 350)
    prompts = [
        f"Suggest something for {slot_info['label'].lower()} in {weather['label'].lower()} weather",
        f"Something spicy under ₹{budget_cap}" if cond in {"rainy", "cool"} else f"Something light under ₹{budget_cap}",
        "Order my usual",
    ]
    return {
        "time_slot": slot_info["slot"],
        "time_label": slot_info["label"],
        "time_icon": slot_info["icon"],
        "greeting": slot_info["greeting"],
        "headline": headline,
        "reason": reason,
        "weather": weather,
        "prompts": prompts,
        "picks": picks,
    }
