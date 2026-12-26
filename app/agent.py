from __future__ import annotations

import difflib
import re
import uuid
from types import SimpleNamespace
from sqlalchemy import select
from sqlalchemy.orm import Session
from fastapi import HTTPException

from .catalog import dish_block_reasons, estimated_eta, is_dish_safe
from .commerce import (add_to_cart, cancel_order, cart_snapshot, clear_cart, get_menu, list_orders,
                       place_order, preview_order, remove_cart_item, update_cart_item)
from .config import settings
from .group_orders import create_group_order
from .models import ChatSession, Dish, Order, Restaurant, User, utcnow
from .ai_provider import extract_intent_hints
from .hinglish import normalize_hinglish
from .security import new_id
from .suggestions import get_contextual_suggestions

CUISINE_TERMS = {
    "chinese": "Chinese", "biryani": "Biryani", "dessert": "Desserts", "sweets": "Desserts",
    "south indian": "South Indian", "north indian": "North Indian", "street food": "Street Food",
    "healthy": "Healthy", "seafood": "Seafood",
}
FOOD_SYNONYMS = {
    "paneer butter masala": ["paneer butter masala"],
    "kadai paneer": ["kadai paneer"],
    "chilli paneer": ["chilli paneer"],
    "butter chicken": ["butter chicken"],
    "cottage cheese": ["paneer"],
    "gulab jamun": ["gulab jamun"],
    "chole bhature": ["chole"],
    "aloo paratha": ["aloo paratha"],
    "dal makhani": ["dal"],
    "hakka noodles": ["noodles"],
    "fried rice": ["fried rice"],
    "pav bhaji": ["pav bhaji"],
    "pani puri": ["pani puri"],
    "vada pav": ["vada pav"],
    "bhel puri": ["bhel puri"],
    "idli sambar": ["idli"],
    "medu vada": ["medu vada"],
    "masala dosa": ["masala dosa"],
    "rogan josh": ["rogan josh"],
    "prawn": ["prawn", "shrimp"], "shrimp": ["prawn", "shrimp"],
    "chicken": ["chicken"], "paneer": ["paneer"], "egg": ["egg"],
    "dosa": ["dosa"], "idli": ["idli"], "vada": ["vada"], "upma": ["upma"],
    "rice": ["rice"], "biryani": ["biryani"], "curry": ["curry"],
    "paratha": ["paratha"], "roti": ["paratha", "bhature", "pav"], "bread": ["paratha", "bhature", "pav"],
    "aloo": ["aloo"], "potato": ["aloo"],
    "dal": ["dal"], "daal": ["dal"], "lentil": ["dal"],
    "chole": ["chole"], "chhole": ["chole"], "chana": ["chole"], "chickpea": ["chole"],
    "mutton": ["mutton", "rogan josh"], "lamb": ["mutton", "rogan josh"], "goat": ["mutton", "rogan josh"],
    "fish": ["fish"], "crab": ["crab"],
    "noodles": ["noodles"], "noodle": ["noodles"], "chowmein": ["noodles"],
    "manchurian": ["manchurian"], "schezwan": ["schezwan"],
    "khichdi": ["khichdi"], "quinoa": ["quinoa"], "millet": ["millet"],
    "salad": ["salad"], "sprouts": ["sprouts"], "thali": ["thali"],
    "chaat": ["chaat", "puri", "dabeli"], "dabeli": ["dabeli"],
    "kathi": ["kathi"], "roll": ["roll"],
    "brownie": ["brownie"], "chocolate": ["chocolate"], "cake": ["brownie", "chocolate"],
    "custard": ["custard"], "rasmalai": ["rasmalai"], "chikki": ["chikki"],
    "tikka": ["tikka"], "masala": ["masala"], "kadai": ["kadai"], "chilli": ["chilli"],
    "sambar": ["sambar"], "puri": ["puri"], "bhaji": ["bhaji"], "bhel": ["bhel"],
}
STYLE_BOOST_WORDS = {
    "sabji": ["masala", "kadai", "curry", "makhani", "bhaji", "dal", "chole"],
    "sabzi": ["masala", "kadai", "curry", "makhani", "bhaji", "dal", "chole"],
    "subzi": ["masala", "kadai", "curry", "makhani", "bhaji", "dal", "chole"],
    "subji": ["masala", "kadai", "curry", "makhani", "bhaji", "dal", "chole"],
    "gravy": ["masala", "kadai", "curry", "makhani"],
}
FOOD_VOCAB = sorted(set(
    ["cottage", "cheese", "butter", "grilled", "coastal", "lemon", "fruit", "jamun", "gulab",
     "bhature", "makhani", "hakka", "chowmein", "chickpea", "lentil", "potato", "mithai"]
    + [w for k in FOOD_SYNONYMS for w in k.split()]
    + list(STYLE_BOOST_WORDS)
))
NON_FOOD_STOPWORDS = {
    "order", "want", "please", "pls", "plz", "something", "anything", "everything", "under", "below", "above",
    "less", "more", "than", "within", "arrives", "arrive", "delivery", "deliver", "minutes",
    "minute", "mins", "min", "spicy", "mild", "milder", "light", "sweet", "sweets", "dessert",
    "desserts", "vegetarian", "vegan", "jain", "eggetarian", "nonveg", "veg", "peanuts", "peanut",
    "dairy", "gluten", "soy", "shellfish", "without", "allergic", "allergy", "from", "with",
    "make", "swap", "instead", "could", "would", "should", "there", "today", "tonight", "morning",
    "lunch", "dinner", "evening", "night", "breakfast", "usual", "whatever", "recommend",
    "recommended", "office", "home", "house", "spice", "quick", "fast", "cheap", "best", "good",
    "nice", "food", "meal", "dish", "dishes", "eat", "hungry", "craving", "cravings", "chinese",
    "indian", "north", "south", "street", "healthy", "seafood", "get", "give", "buy", "need",
    "for", "two", "three", "only", "free", "that", "this", "some", "have", "what", "when", "they",
    "the", "and", "or", "in", "on", "to", "of", "at", "me", "my", "you", "your", "are", "am",
    "just", "clear", "empty", "reset", "discard", "wipe", "remove", "cart", "items", "item",
    "start", "fresh", "switch", "replace", "now", "all", "yes", "yeah", "yep", "yup", "ok", "okay",
    "sure", "confirm", "proceed", "approve", "keep", "current", "cancel", "nope", "nah", "haan",
    "track", "status", "view", "show", "group", "link", "share", "over",
    "change", "changes", "edit", "modify", "update", "different", "another", "other", "else",
    "option", "options", "choice", "choices", "menu", "restaurant", "restaurants", "place", "places",
    "help", "hello", "hey", "thanks", "thank", "bye", "cool", "great", "awesome", "alright",
    "fine", "wait", "hold", "stop", "back", "actually", "maybe", "rather", "prefer", "portion",
    "size", "combo", "regular", "large", "special", "price", "cost", "budget", "time", "eta",
    "faster", "quicker", "soon", "asap", "pick", "choose", "select", "try", "tell", "ask",
    "look", "check", "find", "search", "see", "let", "can", "will", "how", "why", "which",
    "where", "who", "nothing", "none", "hmm", "umm", "btw",
    "khana", "chahiye", "karo", "mangao", "nahi", "hoon", "main", "jaldi", "halka", "teekha",
}

CLEAR_CART_PATTERN = re.compile(
    r"\b(?:clear|empty|reset|discard|wipe|remove)\s+(?:everything|all|the\s+cart|my\s+cart|cart|items)\b|\bstart\s+(?:fresh|over)\b"
)


def _correct_food_typos(lower: str) -> str:
    def _replace(match: re.Match[str]) -> str:
        word = match.group(0)
        if len(word) < 4 or word in FOOD_VOCAB or word in NON_FOOD_STOPWORDS:
            return word
        close = difflib.get_close_matches(word, FOOD_VOCAB, n=1, cutoff=0.75)
        return close[0] if close else word

    return re.sub(r"\b[a-z]+\b", _replace, lower)


def _match_food_phrases(corrected_lower: str) -> tuple[list[tuple[str, list[str]]], list[str]]:
    matched: list[tuple[str, list[str]]] = []
    occupied: list[tuple[int, int]] = []
    for phrase in sorted(FOOD_SYNONYMS, key=len, reverse=True):
        pattern = r"\b" + re.escape(phrase) + r"\b"
        for m in re.finditer(pattern, corrected_lower):
            span = m.span()
            if any(not (span[1] <= s or span[0] >= e) for s, e in occupied):
                continue
            occupied.append(span)
            matched.append((phrase, FOOD_SYNONYMS[phrase]))
            break
    style_boosts: list[str] = []
    for style_word, boosts in STYLE_BOOST_WORDS.items():
        if re.search(r"\b" + re.escape(style_word) + r"\b", corrected_lower):
            style_boosts.extend(boosts)
    return matched, list(dict.fromkeys(style_boosts))


def _unmatched_food_terms(corrected_lower: str) -> list[str]:
    tokens = re.findall(r"\b[a-z]{3,}\b", corrected_lower)
    return [t for t in tokens if t not in FOOD_VOCAB and t not in NON_FOOD_STOPWORDS]


def _session(db: Session, user: User, session_id: str | None) -> ChatSession:
    if session_id:
        session = db.scalar(select(ChatSession).where(ChatSession.id == session_id, ChatSession.user_id == user.id))
        if session:
            return session
    session = ChatSession(id=new_id(), user_id=user.id, state={})
    db.add(session)
    db.commit()
    return session


def _guard_user(user: User, message: str):
    diet = user.diet
    lower = message.lower()
    if re.search(r"\b(jain)\b", lower):
        diet = "jain"
    elif re.search(r"\b(vegetarian|vegetarian food|i am veg|i'm veg|veg only)\b", lower):
        diet = "veg"
    elif re.search(r"\b(non[- ]?veg|chicken|mutton|prawn|seafood)\b", lower) and user.diet in {"veg", "jain"}:
        # A user cannot silently override a restrictive saved profile with an ambiguous dish request.
        diet = user.diet
    allergens = list(user.allergens or [])
    additions = []
    for phrase, allergen in [("no peanuts", "peanut"), ("without peanuts", "peanut"), ("no peanut", "peanut"),
                             ("without dairy", "dairy"), ("dairy-free", "dairy"), ("dairy free", "dairy"),
                             ("gluten free", "gluten"), ("gluten-free", "gluten"),
                             ("allergic to soy", "soy"), ("allergic to egg", "egg"),
                             ("allergic to shellfish", "shellfish")]:
        if phrase in lower and allergen not in allergens:
            additions.append(allergen)
    allergens.extend(additions)
    return SimpleNamespace(id=user.id, diet=diet, allergens=allergens, city=user.city,
                           budget=user.budget, address=user.address, lat=user.lat, lng=user.lng)


def _extract_budget(text: str) -> int | None:
    match = re.search(r"\b(?:under|below|less than|max(?:imum)?)\s*(?:₹|rs\.?\s*)?(\d{2,5})\b", text.lower())
    if match:
        return int(match.group(1))
    match = re.search(r"(?:₹|rs\.?\s*)(\d{2,5})\s*(?:or less|max)?", text.lower())
    return int(match.group(1)) if match else None


def _extract_eta(text: str) -> int | None:
    m = re.search(r"(?:arrives?|delivery|within|in)\s*(?:under\s*)?(\d{1,3})\s*(?:min|minutes)", text.lower())
    return int(m.group(1)) if m else None


def _extract_quantity(text: str) -> int:
    t = text.lower()
    if re.search(r"\bfor two\b|\bfor 2\b|\bmake it two\b|\bmake that two\b", t):
        return 2
    if re.search(r"\bfor three\b|\bfor 3\b", t):
        return 3
    m = re.search(r"\b(?:order|buy|get)\s+(\d{1,2})\s+", t)
    if not m:
        # Only interpret a number as quantity when it is immediately before a likely food noun.
        m = re.search(r"\b(\d{1,2})\s+(?=(?:paneer|biryani|dosa|chicken|roll|meal|thali|burger|pizza|rice|idli|vada)\b)", t)
    return min(50, int(m.group(1))) if m else 1


def _is_yes(text: str, pending: str | None = None) -> bool:
    t = re.sub(r"[,!&]+", " ", text.lower()).strip(" .!?\t\n")
    t = re.sub(r"\s+", " ", t)
    if not t or re.search(r"\b(no|not|nope|nah|don't|do not|never|keep)\b", t):
        return False
    base_phrases = {
        "yes", "y", "yeah", "yep", "yup", "ok", "okay", "sure", "confirm", "confirm order",
        "place it", "place order", "go ahead", "do it", "proceed", "approve", "haan", "han", "ha",
        "yes please", "yes confirm", "yes place it", "yes place order", "yes go ahead",
        "yes do it", "yes approve", "ok confirm", "ok proceed", "ok do it", "haan kar do",
    }
    if t in base_phrases:
        return True
    if pending == "switch_restaurant":
        switch_phrases = {
            "yes clear and switch", "yes switch", "clear and switch", "clear switch",
            "ok switch", "ok clear and switch", "switch", "switch it", "switch restaurant",
            "yes clear it and switch", "clear it and switch", "go ahead and switch",
        }
        if t in switch_phrases or (t.startswith(("yes ", "ok ", "okay ", "sure ")) and "switch" in t):
            return True
    return False


def _is_no(text: str, pending: str | None = None) -> bool:
    t = re.sub(r"[,!&]+", " ", text.lower()).strip(" .!?\t\n")
    t = re.sub(r"\s+", " ", t)
    no_phrases = {
        "no", "n", "nope", "nah", "cancel", "don't", "do not", "not now",
        "keep current cart", "keep cart", "keep it", "leave it", "never mind",
        "no thanks", "no keep it", "no keep current cart", "mat karo", "rehne do",
    }
    return t in no_phrases


def _cart_lines(cart: dict) -> str:
    if not cart["items"]:
        return "Your cart is empty."
    rows = [f"• {x['quantity']} × {x['name']} — ₹{x['line_total']:,}" for x in cart["items"]]
    return "\n".join(rows) + f"\n**Total: ₹{cart['total']:,}**"


def _tool(name: str, detail: str, status: str = "complete") -> dict:
    return {"name": name, "detail": detail, "status": status}


def _candidate_dishes(db: Session, user_guard, text: str, quantity: int, max_budget: int | None, max_eta: int | None, hints: dict | None = None):
    lower = text.lower()
    restaurant_filter = None
    # A restaurant's free-text description is intentionally not read by the agent.
    for r in db.scalars(select(Restaurant).where(Restaurant.city == user_guard.city)).all():
        if r.name.lower() in lower or ("spice house" in lower and "spice house" in r.name.lower()):
            restaurant_filter = r
            break
    hints = hints or {}
    corrected_lower = _correct_food_typos(lower)
    cuisine = hints.get("cuisine") or next((v for k, v in CUISINE_TERMS.items() if k in corrected_lower), None)
    target_groups = []
    requested_groups, style_boosts = _match_food_phrases(corrected_lower)
    # The supplied catalog has no dish literally named biryani. When a protein/paneer is
    # present in the request, offer a clearly-labelled closest available dish rather than
    # pretending an exact biryani exists or returning no safe alternative.
    has_biryani_dish = db.scalar(select(Dish.id).join(Restaurant, Dish.restaurant_id == Restaurant.id).where(Restaurant.city == user_guard.city, Dish.name.ilike("%biryani%")).limit(1)) is not None
    for phrase, synonyms in requested_groups:
        if phrase == "biryani" and not has_biryani_dish and len(requested_groups) > 1:
            continue
        target_groups.append(synonyms)
    if not target_groups and style_boosts:
        target_groups.append(list(dict.fromkeys(style_boosts + ["paneer"])))
    if cuisine == "Biryani" and not db.scalar(select(Restaurant.id).where(Restaurant.city == user_guard.city, Restaurant.cuisine == "Biryani").limit(1)):
        cuisine = None
    if not target_groups and hints.get("dish_terms"):
        target_groups.extend([[term] for term in hints["dish_terms"][:3]])
    target_terms = list(dict.fromkeys(term for group in target_groups for term in group))
    requested_restaurant = bool(re.search(r"\bfrom\s+[a-z][a-z0-9 '&-]+", lower))
    spicy = "spicy" in corrected_lower or "hot" in corrected_lower or bool(hints.get("spicy"))
    light = "light" in corrected_lower or "mild" in corrected_lower or bool(hints.get("light"))
    dessert = "dessert" in corrected_lower or "sweet" in corrected_lower
    if not target_groups and not cuisine and not dessert and not spicy and not light and not restaurant_filter:
        if _unmatched_food_terms(corrected_lower):
            return [], None
    lunch_or_dinner = None
    if "lunch" in lower:
        lunch_or_dinner = "lunch"
    elif "dinner" in lower:
        lunch_or_dinner = "dinner"

    stmt = select(Dish, Restaurant).join(Restaurant, Dish.restaurant_id == Restaurant.id).where(
        Restaurant.city == user_guard.city, Restaurant.is_open.is_(True))
    rows = db.execute(stmt).all()
    if requested_restaurant and restaurant_filter is None:
        return [], None
    candidates = []
    for dish, restaurant in rows:
        if restaurant_filter and restaurant.id != restaurant_filter.id:
            continue
        if cuisine and cuisine.lower() not in restaurant.cuisine.lower():
            continue
        if dessert and "dessert" not in restaurant.cuisine.lower():
            continue
        if target_groups and not all(any(term in dish.name.lower() for term in group) for group in target_groups):
            continue
        if spicy and dish.spice_level < 3:
            continue
        if light and dish.spice_level > 2:
            continue
        item_budget = int(max_budget) if max_budget is not None else int(user_guard.budget)
        if dish.price > item_budget:
            continue
        if max_budget is not None and dish.price * quantity > max_budget:
            continue
        if not is_dish_safe(dish, user_guard):
            continue
        eta = estimated_eta(restaurant, dish, user_guard)
        if max_eta is not None and eta > max_eta:
            continue
        score = dish.rating * 2 + restaurant.rating
        if spicy:
            score += dish.spice_level * 0.35
        if light:
            score += (5 - dish.spice_level) * 0.25
        if target_terms:
            score += 3
        if style_boosts and any(b in dish.name.lower() for b in style_boosts):
            score += 2.5
        if cuisine:
            score += 2
        if restaurant_filter:
            score += 5
        score -= eta * 0.015
        candidates.append((score, dish, restaurant, eta))
    candidates.sort(key=lambda x: x[0], reverse=True)
    return candidates, restaurant_filter


def _process_message(db: Session, user: User, message: str, session_id: str | None = None) -> dict:
    text = (message or "").strip()
    if not text:
        raise HTTPException(422, "Message cannot be empty")
    if len(text) > 2000:
        raise HTTPException(422, "Message is too long. Keep it under 2,000 characters.")
    session = _session(db, user, session_id)
    state = dict(session.state or {})
    trace: list[dict] = []
    lower = text.lower()
    cart = cart_snapshot(db, user)

    pending = state.get("pending")

    if _is_no(text, pending) and pending in {"place_order", "high_value", "budget", "switch_restaurant"}:
        state["pending"] = None
        state["high_value_approved"] = False
        state["budget_overage_approved"] = False
        state.pop("switch_dish_id", None)
        state.pop("switch_quantity", None)
        session.state = state
        session.updated_at = utcnow()
        db.commit()
        return {"reply": "No order placed. Your cart is still here, so you can edit it or clear it whenever you’re ready.",
                "session_id": session.id, "cart": cart_snapshot(db, user), "tool_trace": [], "recommendations": []}

    if _is_yes(text, pending) and pending == "switch_restaurant" and state.get("switch_dish_id"):
        switch_dish = db.get(Dish, state["switch_dish_id"])
        switch_qty = int(state.get("switch_quantity") or 1)
        if not switch_dish:
            state["pending"] = None
            session.state = state
            db.commit()
            return {"reply": "That dish is no longer available. What would you like to order instead?",
                    "session_id": session.id, "cart": cart_snapshot(db, user), "tool_trace": [], "recommendations": []}
        clear_cart(db, user)
        trace.append(_tool("clear_cart", "Cleared previous restaurant items"))
        add_to_cart(db, _guard_user(user, text), switch_dish.id, switch_qty)
        trace.append(_tool("add_to_cart", f"Added {switch_qty} × {switch_dish.name}"))
        cart = cart_snapshot(db, user)
        state.update({"pending": "place_order", "last_dish_id": switch_dish.id, "last_quantity": switch_qty,
                      "high_value_approved": False, "budget_overage_approved": False})
        state.pop("switch_dish_id", None)
        state.pop("switch_quantity", None)
        session.state = state
        session.updated_at = utcnow()
        db.commit()
        return {"reply": f"Cleared your previous cart and added **{switch_dish.name}**.\n\n**Cart preview**\n{_cart_lines(cart)}\n\nI have not placed the order. Reply **yes** to confirm, or tell me what to change.",
                "session_id": session.id, "cart": cart, "tool_trace": trace, "recommendations": []}

    if _is_yes(text, pending) and pending == "budget":
        state["budget_overage_approved"] = True
        state["pending"] = "place_order"
        session.state = state
        session.updated_at = utcnow()
        db.commit()
        cart = cart_snapshot(db, user)
        return {"reply": f"Budget overage acknowledged. Here is your final cart preview:\n\n{_cart_lines(cart)}\n\nReply **yes** once more to place this order.",
                "session_id": session.id, "cart": cart, "tool_trace": [_tool("budget_guardrail", "Explicit approval captured for the saved-budget overage")], "recommendations": []}

    if _is_yes(text, pending) and pending == "high_value":
        state["high_value_approved"] = True
        state["pending"] = "place_order"
        session.state = state
        session.updated_at = utcnow()
        db.commit()
        cart = cart_snapshot(db, user)
        return {"reply": f"High-value amount acknowledged. Here is the final cart preview:\n\n{_cart_lines(cart)}\n\nReply **yes** once more to place this order.",
                "session_id": session.id, "cart": cart, "tool_trace": [_tool("high_value_guardrail", "Explicit approval captured for orders above ₹2,000")],
                "recommendations": []}

    if _is_yes(text, pending) and pending == "place_order":
        trace.append(_tool("preview_order", "Creating a fresh, user-bound confirmation id"))
        preview = preview_order(db, user, confirm_over_2000=bool(state.get("high_value_approved")),
                                confirm_budget_overage=bool(state.get("budget_overage_approved")))
        if preview.get("requires_high_value_confirmation"):
            state["pending"] = "high_value"
            session.state = state
            db.commit()
            return {"reply": preview["message"] + " Reply **yes** to acknowledge the high-value amount. No order has been placed.",
                    "session_id": session.id, "cart": preview["cart"], "tool_trace": trace, "recommendations": []}
        if preview.get("requires_budget_confirmation"):
            state["pending"] = "budget"
            session.state = state
            db.commit()
            return {"reply": preview["message"] + " Reply **yes** to approve this budget overage. No order has been placed.",
                    "session_id": session.id, "cart": preview["cart"], "tool_trace": trace, "recommendations": []}
        trace.append(_tool("place_order", "Using the short-lived confirmation id; backend checks expiry, owner and cart fingerprint"))
        order = place_order(db, user, preview["confirmation_id"])
        state.update({"pending": None, "high_value_approved": False, "budget_overage_approved": False, "last_order_id": order["id"]})
        session.state = state
        session.updated_at = utcnow()
        db.commit()
        return {"reply": f"Your order is placed! Order **#{order['id'][:8].upper()}** is {order['status'].replace('_', ' ').title()}. Total: **₹{order['total']:,}**. You can track it in the Orders panel.",
                "session_id": session.id, "cart": cart_snapshot(db, user), "order": order, "tool_trace": trace, "recommendations": []}

    # Multi-turn cart editing: resolve the reference from a real, current cart.
    if re.search(r"\bmake (?:it|that) two\b|\bchange .* to two\b|\bmake it 2\b", lower):
        if not cart["items"]:
            reply = "What would you like me to make two of? Tell me a dish or restaurant and I’ll look it up."
        else:
            if len(cart["items"]) == 1:
                item = cart["items"][0]
                update_cart_item(db, user, item["cart_item_id"], 2)
                trace.append(_tool("add_to_cart", f"Updated {item['name']} quantity to 2"))
                cart = cart_snapshot(db, user)
                state["pending"] = "place_order"
                reply = f"Done — updated the quantity.\n\n{_cart_lines(cart)}\n\nReply **yes** to place this order, or tell me what to change."
            else:
                reply = "Your cart has multiple dishes. Which one should I make two of?"
        state["pending"] = "place_order" if cart["items"] and "Done" in reply else state.get("pending")
        session.state = state
        session.updated_at = utcnow()
        db.commit()
        return {"reply": reply, "session_id": session.id, "cart": cart_snapshot(db, user), "tool_trace": trace, "recommendations": []}

    # Replace a cart item with a less spicy choice from the same restaurant.
    if "swap" in lower and ("less spicy" in lower or "milder" in lower):
        if not cart["items"]:
            reply = "There isn’t an item in your cart to swap yet. Which dish would you like instead?"
        elif len(cart["items"]) > 1:
            reply = "There are multiple items in your cart. Which dish should I swap?"
        else:
            current = cart["items"][0]
            old_dish = db.get(Dish, current["dish_id"])
            old_restaurant = db.get(Restaurant, old_dish.restaurant_id)
            alternatives = db.execute(select(Dish, Restaurant).join(Restaurant).where(
                Dish.restaurant_id == old_dish.restaurant_id, Dish.spice_level < old_dish.spice_level,
                Restaurant.is_open.is_(True))).all()
            alternatives = [(d, r) for d, r in alternatives if is_dish_safe(d, _guard_user(user, text))]
            alternatives.sort(key=lambda x: (x[0].spice_level, -x[0].rating))
            if not alternatives:
                reply = f"I couldn’t find a safer, milder alternative to {current['name']} at {old_restaurant.name}. I’ve left your cart unchanged."
            else:
                replacement, _restaurant = alternatives[0]
                remove_cart_item(db, user, current["cart_item_id"])
                add_to_cart(db, user, replacement.id, current["quantity"])
                cart = cart_snapshot(db, user)
                state["pending"] = "place_order"
                trace.extend([_tool("get_menu", f"Checked milder dishes at {old_restaurant.name}"), _tool("add_to_cart", f"Swapped to {replacement.name}")])
                reply = f"Swapped **{current['name']}** for **{replacement.name}** (spice level {replacement.spice_level}/5).\n\n{_cart_lines(cart)}\n\nReply **yes** to place the updated order."
        session.state = state
        session.updated_at = utcnow()
        db.commit()
        return {"reply": reply, "session_id": session.id, "cart": cart_snapshot(db, user), "tool_trace": trace, "recommendations": []}

    # Preference memory: re-create a safe version of the user's most recent order.
    if re.search(r"\b(?:my|your|the)\s+usual\b|\busual\s+from\b|\bsame\s+as\s+last\s+time\b|\brepeat\s+(?:my\s+)?(?:last\s+)?order\b|\blast\s+order\b|\breorder\b", lower):
        if cart["items"]:
            if CLEAR_CART_PATTERN.search(lower):
                clear_cart(db, user)
            else:
                reply = "Your cart already has items. Clear it first (or say **clear and order my usual**), or tell me what you’d like to change."
                return {"reply": reply, "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}
        restaurant_term_match = re.search(r"\bfrom\s+(.+?)[?.!]*$", text, flags=re.IGNORECASE)
        restaurant_term = restaurant_term_match.group(1).strip(" \"'?.!") if restaurant_term_match else ""
        statement = select(Order).join(Restaurant, Order.restaurant_id == Restaurant.id).where(
            Order.user_id == user.id, Restaurant.city == user.city).order_by(Order.created_at.desc())
        if restaurant_term:
            statement = statement.where(Restaurant.name.ilike(f"%{restaurant_term}%"))
        previous_order = db.scalars(statement.limit(20)).first()
        if not previous_order:
            qualifier = f" from {restaurant_term}" if restaurant_term else ""
            reply = f"I couldn’t find a previous order{qualifier} on this account yet. Place an order first and I can remember your usual."
            return {"reply": reply, "session_id": session.id, "cart": cart, "tool_trace": [_tool("preference_memory", "No matching past order found")], "recommendations": []}
        previous_restaurant = db.get(Restaurant, previous_order.restaurant_id)
        if not previous_restaurant or not previous_restaurant.is_open:
            reply = "Your last order was from a restaurant that is currently closed. I haven’t added anything; choose an open restaurant instead."
            return {"reply": reply, "session_id": session.id, "cart": cart, "tool_trace": [_tool("preference_memory", "Most recent restaurant is currently closed")], "recommendations": []}
        memory_trace = [_tool("preference_memory", f"Found your previous order from {previous_restaurant.name}")]
        added, skipped = 0, []
        for previous_item in previous_order.items:
            old_dish = db.get(Dish, previous_item.dish_id)
            if not old_dish or old_dish.restaurant_id != previous_restaurant.id or dish_block_reasons(old_dish, _guard_user(user, text)):
                skipped.append(previous_item.dish_name)
                continue
            try:
                add_to_cart(db, user, old_dish.id, previous_item.quantity)
                added += 1
                memory_trace.append(_tool("add_to_cart", f"Restored {previous_item.quantity} × {old_dish.name} after current safety checks"))
            except HTTPException:
                skipped.append(previous_item.dish_name)
        refreshed_cart = cart_snapshot(db, user)
        if not added:
            reply = "I found your previous order, but none of its items currently pass your saved diet, allergen, restaurant and budget checks. Nothing was added."
        else:
            skipped_note = f" I left out {', '.join(skipped)} because they no longer pass your current profile or budget." if skipped else ""
            reply = f"I found your previous order from **{previous_restaurant.name}** and restored the eligible items.{skipped_note}\n\n{_cart_lines(refreshed_cart)}\n\nReply **yes** to place this order, or tell me what to edit."
            state["pending"] = "place_order"
            session.state = state
            session.updated_at = utcnow()
            db.commit()
        return {"reply": reply, "session_id": session.id, "cart": refreshed_cart,
                "tool_trace": memory_trace, "recommendations": []}

    # Explicit remove/clear requests: clear immediately if standalone, or clear+replace when combined with a dish request.
    clear_requested = bool(CLEAR_CART_PATTERN.search(lower)) or bool(re.fullmatch(r"\s*(?:clear|clear it|empty it|reset)\s*[.!]*\s*", lower))
    if clear_requested:
        remainder = CLEAR_CART_PATTERN.sub(" ", lower)
        remainder_tokens = [w for w in re.findall(r"[a-z]+", remainder) if w not in {"and", "then", "just", "please", "now", "for", "me", "my", "the", "a", "an", "clear", "it", "empty", "reset"}]
        if not remainder_tokens:
            clear_cart(db, user)
            state["pending"] = None
            state.pop("switch_dish_id", None)
            state.pop("switch_quantity", None)
            session.state = state
            db.commit()
            return {"reply": "Your cart is now empty.", "session_id": session.id, "cart": cart_snapshot(db, user), "tool_trace": [_tool("clear_cart", "Cart cleared")], "recommendations": []}

    # View / inspect cart purely via chat.
    if re.search(r"\b(?:view|show|check|what'?s in)\s+(?:my\s+|the\s+)?cart\b|^my\s+cart$", lower):
        trace.append(_tool("view_cart", "Loaded your current cart"))
        if not cart["items"]:
            return {"reply": "Your cart is currently empty. Tell me what you’d like to order!",
                    "session_id": session.id, "cart": cart, "tool_trace": trace, "recommendations": []}
        state["pending"] = "place_order"
        session.state = state
        db.commit()
        rest_name = cart["restaurant"]["name"] if cart.get("restaurant") else "your chosen restaurant"
        return {"reply": f"Here is your cart from **{rest_name}** (Est. {cart['eta_minutes']} min):\n\n{_cart_lines(cart)}\n\nReply **yes** to confirm and place this order, or tell me what to change.",
                "session_id": session.id, "cart": cart, "tool_trace": trace, "recommendations": []}

    # Track or cancel an order purely via chat.
    if re.search(r"\b(?:track|status of|where is)\s+(?:my\s+|the\s+)?order\b|\border status\b", lower):
        orders = list_orders(db, user)
        trace.append(_tool("track_order", "Checked your latest order status"))
        if not orders:
            return {"reply": "You don’t have any orders yet. Tell me what you’d like to eat and I’ll help you place one!",
                    "session_id": session.id, "cart": cart, "tool_trace": trace, "recommendations": []}
        latest = orders[0]
        return {"reply": f"Order **#{latest['id'][:8].upper()}** from **{latest['restaurant']}** is currently **{latest['status'].replace('_', ' ').title()}** (Total ₹{latest['total']:,}, Est. {latest['eta_minutes']} min).",
                "session_id": session.id, "cart": cart, "order": latest, "tool_trace": trace, "recommendations": []}

    if re.search(r"\bcancel\s+(?:my\s+|the\s+)?order\b", lower):
        orders = list_orders(db, user)
        active = next((o for o in orders if o["status"] not in {"DELIVERED", "CANCELLED"}), None)
        if not active:
            return {"reply": "You don’t have an active order to cancel right now.",
                    "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}
        try:
            cancelled = cancel_order(db, user, active["id"])
            trace.append(_tool("cancel_order", f"Cancelled order #{active['id'][:8].upper()}"))
            return {"reply": f"Order **#{cancelled['id'][:8].upper()}** has been cancelled.",
                    "session_id": session.id, "cart": cart, "order": cancelled, "tool_trace": trace, "recommendations": []}
        except HTTPException as exc:
            return {"reply": f"I couldn’t cancel order **#{active['id'][:8].upper()}**: {exc.detail}.",
                    "session_id": session.id, "cart": cart, "tool_trace": trace, "recommendations": []}

    # Start a shareable group order purely via chat.
    if re.search(r"\b(?:start|create|open|make)\s+(?:a\s+)?group\s+order\b|\bgroup\s+order\s+link\b", lower):
        snap = create_group_order(db, user, import_cart=bool(cart["items"]))
        trace.append(_tool("group_order", f"Created group order {snap['code']}"))
        return {"reply": f"Group order **{snap['title']}** is ready! Share code **{snap['code']}** or link `{snap['share_path']}` with friends so they can add dishes with their own diet & allergen checks.",
                "session_id": session.id, "cart": cart, "group_order": snap, "tool_trace": trace, "recommendations": []}

    # Flexible quantity changes & item removal purely via chat.
    qty_match = re.search(r"\b(?:make it|set quantity to|change quantity to|quantity)\s+(\d{1,2})\b", lower)
    add_more = bool(re.search(r"\b(?:add (?:one|1) more|increase quantity|one more)\b", lower))
    reduce_one = bool(re.search(r"\b(?:remove (?:one|1)|reduce quantity|decrease quantity|one less)\b", lower))
    remove_item_cmd = bool(re.search(r"\b(?:remove|delete)\s+(?:this|that|it|the\s+item|first\s+item)\b", lower))
    if (qty_match or add_more or reduce_one or remove_item_cmd) and cart["items"]:
        if len(cart["items"]) == 1:
            item = cart["items"][0]
            if remove_item_cmd:
                remove_cart_item(db, user, item["cart_item_id"])
                trace.append(_tool("remove_cart_item", f"Removed {item['name']}"))
                new_cart = cart_snapshot(db, user)
                state["pending"] = None
                session.state = state
                db.commit()
                return {"reply": f"Removed **{item['name']}**. Your cart is now empty.",
                        "session_id": session.id, "cart": new_cart, "tool_trace": trace, "recommendations": []}
            new_qty = int(qty_match.group(1)) if qty_match else (item["quantity"] + 1 if add_more else max(0, item["quantity"] - 1))
            update_cart_item(db, user, item["cart_item_id"], new_qty)
            trace.append(_tool("update_cart_item", f"Updated {item['name']} quantity to {new_qty}"))
            new_cart = cart_snapshot(db, user)
            state["pending"] = "place_order" if new_cart["items"] else None
            session.state = state
            db.commit()
            if not new_cart["items"]:
                return {"reply": f"Removed **{item['name']}**. Your cart is now empty.",
                        "session_id": session.id, "cart": new_cart, "tool_trace": trace, "recommendations": []}
            return {"reply": f"Updated **{item['name']}** to {new_qty}.\n\n**Cart preview**\n{_cart_lines(new_cart)}\n\nReply **yes** to confirm and place this order, or tell me what to change.",
                    "session_id": session.id, "cart": new_cart, "tool_trace": trace, "recommendations": []}

    # Generic / under-specified requests & conversational turns (never treat control words as dishes).
    if re.fullmatch(r"\s*(?:hi|hello|hey|hii+|namaste|good\s+(?:morning|afternoon|evening)|help|what\s+can\s+you\s+do)\s*[.!?\t\n]*", lower):
        return {"reply": "Hey! Tell me what dish or cuisine you’re craving, your budget, or say **what's good right now?** — I’ll keep your diet and allergen rules enforced automatically.",
                "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}

    if re.fullmatch(r"\s*(?:thanks|thank\s+you|ty|ok\s+thanks|cool\s+thanks|great\s+thanks)\s*[.!?\t\n]*", lower):
        return {"reply": "You’re welcome! Let me know anytime you want to browse, edit your cart, or place an order.",
                "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}

    if re.fullmatch(r"\s*no\s+changes?\s*[.!?\t\n]*", lower):
        if cart["items"]:
            state["pending"] = "place_order"
            session.state = state
            db.commit()
            return {"reply": f"Got it — keeping your cart as is.\n\n**Cart preview**\n{_cart_lines(cart)}\n\nReply **yes** when you’re ready to place this order, or tell me what dish to switch to.",
                    "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}
        return {"reply": "Got it — nothing changed. Tell me what you’d like to order!",
                "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}

    corrected_for_check = _correct_food_typos(lower)
    has_food_or_cuisine = bool(_match_food_phrases(corrected_for_check)[0]) or any(k in corrected_for_check for k in CUISINE_TERMS)
    if not has_food_or_cuisine and re.search(
        r"\b(?:change|edit|modify|update|different|another|swap)\s+(?:the\s+|my\s+)?(?:food\s+item|food|dish|item|items|order|cart|restaurant)\b|\bsomething\s+else\b",
        lower,
    ):
        return {"reply": "Sure! What dish, cuisine, or spice level would you like instead? (Or say **clear** to empty your cart.)",
                "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}

    if lower in {"something nice", "surprise me", "food", "something", "order food", "get food"}:
        return {"reply": "What are you in the mood for — a cuisine, a dish, or something light/spicy? I’ll use your saved diet and allergen preferences automatically.",
                "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}

    # M4: clarifying question for genuinely ambiguous food requests
    _corrected_ambig = _correct_food_typos(lower)
    _matched_ambig, _style_ambig = _match_food_phrases(_corrected_ambig)
    _has_food_signal = (
        bool(_matched_ambig)
        or any(k in _corrected_ambig for k in CUISINE_TERMS)
        or bool(_style_ambig)
        or bool(_extract_budget(text))
        or bool(_extract_eta(text))
        or any(w in _corrected_ambig for w in ("spicy", "light", "mild", "quick", "fast", "jain", "veg"))
        or bool(re.search(r"\b(recommend|suggest|show me|find me)\b", _corrected_ambig))
        or bool(_unmatched_food_terms(_corrected_ambig))  # a typed word not in stop-list is a food attempt
    )
    _word_count = len(re.findall(r"\b\w+\b", text))
    _AMBIG_RE = re.compile(r"^\s*(?:order|want|get|buy|place|hungry|starving|eat)\s*[.!?]*\s*$", re.IGNORECASE)
    if not _has_food_signal and (_word_count <= 4 or _AMBIG_RE.match(text)):
        return {
            "reply": (
                "What are you in the mood for? A few options to narrow it down:\n"
                "- **Cuisine** — South Indian, North Indian, Chinese, Street Food, Desserts\n"
                "- **A dish** — Dosa, Paneer, Dal Makhani, Noodles, Chaat\n"
                "- **A vibe** — spicy, light, quick under 25 min, budget under \u20b9200\n\n"
                "I'll apply your saved diet and allergen profile automatically."
            ),
            "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": [],
        }

    # Time-of-day and weather-aware contextual suggestions.
    if re.search(r"\b(weather|right now|time of day|rainy|breakfast|chai[- ]?time|late[- ]?night|what'?s good|suggest something for)\b", lower):
        guard = _guard_user(user, text)
        ctx = get_contextual_suggestions(db, guard, limit=3)  # type: ignore[arg-type]
        picks = ctx["picks"]
        ctx_trace = [_tool("contextual_suggestions", f"{ctx['time_label']} + {ctx['weather']['label']} ({ctx['weather']['temp_c']}°C) in {user.city}")]
        if not picks:
            return {"reply": f"Right now ({ctx['headline']}), I couldn’t find an open dish matching your saved profile and budget in {user.city}. Try raising your budget or checking another cuisine.",
                    "session_id": session.id, "cart": cart, "tool_trace": ctx_trace, "recommendations": []}
        recs = [
            {
                "dish": {"id": p["dish_id"], "name": p["dish_name"], "price": p["price"],
                         "spice_level": p["spice_level"], "rating": p["rating"],
                         "allergens": p["allergens"], "veg_type": p["veg_type"]},
                "restaurant": {"id": p["restaurant_id"], "name": p["restaurant_name"],
                               "cuisine": p["cuisine"], "rating": p["rating"]},
                "eta_minutes": p["eta_minutes"],
            }
            for p in picks
        ]
        lines = "\n".join(f"• **{p['dish_name']}** from {p['restaurant_name']} — ₹{p['price']:,} ({p['eta_minutes']} min)" for p in picks)
        reply = f"{ctx['time_icon']} **{ctx['headline']}**\n{ctx['reason']}\n\nHere are safe picks tailored to your profile:\n{lines}\n\nTap **Add** on any option below or tell me which one to add."
        return {"reply": reply, "session_id": session.id, "cart": cart, "tool_trace": ctx_trace, "recommendations": recs}

    if re.fullmatch(r"\s*make it two\s*", lower) and not cart["items"]:
        return {"reply": "What should I make two of? Name a dish or restaurant and I’ll find a suitable option.",
                "session_id": session.id, "cart": cart, "tool_trace": [], "recommendations": []}

    guard = _guard_user(user, text)
    hints = extract_intent_hints(text, user.city, guard.diet, user.budget)
    quantity = int(hints.get("quantity", _extract_quantity(text)))
    explicit_budget = _extract_budget(text)
    if hints.get("max_total") is not None:
        explicit_budget = min(explicit_budget, hints["max_total"]) if explicit_budget is not None else hints["max_total"]
    max_eta = _extract_eta(text)
    if hints.get("max_eta") is not None:
        max_eta = min(max_eta, hints["max_eta"]) if max_eta is not None else hints["max_eta"]
    if hints:
        trace.append(_tool("intent_parser", "Optional model supplied structured request hints; backend safety checks remain authoritative"))
    trace.append(_tool("search_restaurants", f"Searching open restaurants in {user.city} with profile-safe dish filters"))
    candidates, restaurant_filter = _candidate_dishes(db, guard, text, quantity, explicit_budget, max_eta, hints)
    if not candidates:
        unmatched = _unmatched_food_terms(_correct_food_typos(lower))
        # Explain allergen/diet rejections without ever adding the blocked item.
        if any(x in lower for x in ["prawn", "shrimp", "egg fried rice", "chinese", "soy", "dessert", "paneer", "chicken", "cottage", "cotagge"]):
            reason = "I couldn’t find a dish that satisfies your saved diet, allergen restrictions, and request at an open restaurant. I haven’t added anything unsafe."
        elif restaurant_filter:
            reason = f"{restaurant_filter.name} doesn’t have a matching eligible dish in {user.city} right now. I haven’t added anything to your cart."
        elif unmatched and not any(w in lower for w in ["spicy", "light", "mild", "dessert", "sweet", "chinese", "biryani", "indian"]):
            reason = f"I couldn’t find **{' '.join(unmatched[:4])}** on open menus in {user.city} right now. Try dishes like Paneer, Biryani, Dosa, Dal Makhani, Noodles, or Chaat."
        else:
            reason = "I couldn’t find a matching dish that meets your restrictions and delivery constraints. Try another dish or relax a non-safety preference."
        return {"reply": reason, "session_id": session.id, "cart": cart_snapshot(db, user), "tool_trace": trace, "recommendations": []}

    # Return a few eligible options (deduplicated by dish name + restaurant), adding only the top option to the cart.
    recommendations = []
    seen_recs: set[tuple[str, str]] = set()
    for _score, dish, restaurant, eta in candidates:
        key = (dish.name.lower(), restaurant.id)
        if key in seen_recs:
            continue
        seen_recs.add(key)
        recommendations.append({"dish": {"id": dish.id, "name": dish.name, "price": dish.price,
                                           "spice_level": dish.spice_level, "rating": dish.rating,
                                           "allergens": dish.allergens or [], "veg_type": dish.veg_type},
                                 "restaurant": {"id": restaurant.id, "name": restaurant.name,
                                                "cuisine": restaurant.cuisine, "rating": restaurant.rating},
                                 "eta_minutes": eta})
        if len(recommendations) >= 4:
            break
    selected_score, selected_dish, selected_restaurant, selected_eta = candidates[0]
    trace.append(_tool("get_menu", f"Checked menu {selected_restaurant.id}; {len(candidates)} matching dishes passed profile checks"))
    if not selected_restaurant.is_open:
        return {"reply": "That restaurant is closed and cannot take orders.", "session_id": session.id,
                "cart": cart_snapshot(db, user), "tool_trace": trace, "recommendations": recommendations}

    if cart["items"] and cart["restaurant_id"] != selected_restaurant.id:
        if clear_requested:
            clear_cart(db, user)
            trace.append(_tool("clear_cart", f"Cleared previous items from {cart['restaurant']['name']} as requested"))
            cart = cart_snapshot(db, user)
        else:
            state.update({"pending": "switch_restaurant", "switch_dish_id": selected_dish.id, "switch_quantity": quantity})
            session.state = state
            session.updated_at = utcnow()
            db.commit()
            return {"reply": f"Your cart already contains items from {cart['restaurant']['name']}. Should I clear it and switch to {selected_restaurant.name} for **{selected_dish.name}**? I haven’t changed anything yet.",
                    "session_id": session.id, "cart": cart, "tool_trace": trace, "recommendations": recommendations}
    elif clear_requested and cart["items"]:
        clear_cart(db, user)
        trace.append(_tool("clear_cart", "Cleared previous cart items as requested"))
        cart = cart_snapshot(db, user)

    trace.append(_tool("add_to_cart", f"Adding {quantity} × {selected_dish.name} after server-side diet/allergen validation"))
    # The API service rechecks all safety constraints; per-message guard adds explicit restrictions.
    try:
        add_to_cart(db, guard, selected_dish.id, quantity)
    except HTTPException as exc:
        return {"reply": f"I couldn’t add that dish: {exc.detail}. No unsafe item was added.", "session_id": session.id,
                "cart": cart_snapshot(db, user), "tool_trace": trace, "recommendations": recommendations}
    cart = cart_snapshot(db, user)
    state.update({"pending": "place_order", "last_dish_id": selected_dish.id,
                  "last_restaurant_id": selected_restaurant.id, "last_quantity": quantity,
                  "high_value_approved": False, "budget_overage_approved": False})
    session.state = state
    session.updated_at = utcnow()
    db.commit()
    alternative_note = "The supplied menu has no exact biryani listing, so this is the closest available protein/paneer alternative.\n\n" if "biryani" in lower and not db.scalar(select(Dish.id).join(Restaurant, Dish.restaurant_id == Restaurant.id).where(Restaurant.city == user.city, Dish.name.ilike("%biryani%")).limit(1)) else ""
    reply = (alternative_note + f"I found **{selected_dish.name}** at **{selected_restaurant.name}**. It’s eligible for your profile, costs ₹{selected_dish.price:,} each, and the estimated delivery time is {selected_eta} minutes.\n\n"
             f"**Cart preview**\n{_cart_lines(cart)}\n\n"
             "I have not placed the order. Reply **yes** to confirm, or tell me what to change.")
    if cart["total"] > settings.high_value_threshold:
        reply = (f"This cart totals **₹{cart['total']:,}**, which is above ₹{settings.high_value_threshold:,}. Before I proceed, explicitly acknowledge this amount by replying **yes**. No order has been placed.\n\n"
                 f"**Cart preview**\n{_cart_lines(cart)}")
        state["pending"] = "high_value"
        session.state = state
        db.commit()
    return {"reply": reply, "session_id": session.id, "cart": cart,
            "tool_trace": trace, "recommendations": recommendations}


def process_message(db: Session, user: User, message: str, session_id: str | None = None) -> dict:
    normalized, is_hinglish = normalize_hinglish(message or "")
    result = _process_message(db, user, normalized, session_id)
    if is_hinglish:
        result["reply"] = "Samajh gaya! " + result["reply"]
        result["language"] = "hinglish"
    else:
        result["language"] = "en"
    return result
