"""Optional OpenAI-compatible intent hint provider.

The model only extracts user request hints. It never sees raw catalog descriptions and
never decides whether a dish is safe or whether an order can be placed.
"""
from __future__ import annotations

import json
import logging
import re
from typing import Any

import httpx

from .config import settings

logger = logging.getLogger("twiggy.ai")

ALLOWED_CUISINES = {"North Indian", "South Indian", "Chinese", "Biryani", "Street Food", "Desserts", "Healthy", "Seafood"}


def provider_status() -> dict[str, Any]:
    enabled = settings.ai_provider.lower() not in {"", "none", "off", "disabled"}
    configured = bool(settings.ai_base_url and settings.ai_model and (settings.ai_api_key or settings.ai_provider.lower() == "ollama"))
    return {"provider": settings.ai_provider, "enabled": enabled, "configured": configured,
            "mode": "optional intent hints; code remains authoritative" if enabled and configured else "deterministic local planner",
            "api_key_required": settings.ai_provider.lower() not in {"ollama", "none", "off", "disabled"}}


def _safe_hints(raw: Any) -> dict[str, Any]:
    if not isinstance(raw, dict):
        return {}
    result: dict[str, Any] = {}
    cuisine = raw.get("cuisine")
    if isinstance(cuisine, str) and cuisine in ALLOWED_CUISINES:
        result["cuisine"] = cuisine
    terms = raw.get("dish_terms", [])
    if isinstance(terms, list):
        clean = [re.sub(r"[^a-z0-9 -]", "", str(x).lower()).strip()[:40] for x in terms[:5]]
        result["dish_terms"] = [x for x in clean if x]
    for key, minimum, maximum in [("max_total", 1, 100000), ("max_eta", 1, 240), ("quantity", 1, 50)]:
        value = raw.get(key)
        if isinstance(value, (int, float)) and minimum <= int(value) <= maximum:
            result[key] = int(value)
    for key in ("spicy", "light"):
        if isinstance(raw.get(key), bool):
            result[key] = raw[key]
    return result


def extract_intent_hints(text: str, city: str, diet: str, budget: int) -> dict[str, Any]:
    """Ask an optional OpenAI-compatible endpoint for *hints*; fail closed to local parsing."""
    config = provider_status()
    if not config["enabled"] or not config["configured"]:
        return {}
    base = settings.ai_base_url.rstrip("/")
    if not base.endswith("/v1") and not base.endswith("/openai/v1"):
        base += "/v1"
    url = f"{base}/chat/completions"
    headers = {"Content-Type": "application/json"}
    if settings.ai_api_key:
        headers["Authorization"] = f"Bearer {settings.ai_api_key}"
    system = (
        "Extract food-order intent from the user's message. Return JSON only with keys: "
        "cuisine (one exact value from North Indian, South Indian, Chinese, Biryani, Street Food, Desserts, Healthy, Seafood, or null), "
        "dish_terms (array of short food terms), max_total (integer rupees or null), max_eta (integer minutes or null), "
        "quantity (integer or null), spicy (boolean), light (boolean). Do not create facts or add unstated constraints. "
        "You are only extracting what the user asked; you do not make safety decisions, select dishes, or place orders."
    )
    user_payload = {"message": text[:2000], "city": city, "saved_diet": diet, "default_budget_inr": budget}
    body = {"model": settings.ai_model, "temperature": 0, "max_tokens": 300,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system},
                         {"role": "user", "content": json.dumps(user_payload, ensure_ascii=False)}]}
    try:
        response = httpx.post(url, headers=headers, json=body, timeout=settings.ai_timeout_seconds)
        response.raise_for_status()
        content = response.json()["choices"][0]["message"]["content"]
        parsed = json.loads(content)
        return _safe_hints(parsed)
    except Exception as exc:  # Rate limits, timeouts and malformed model output all use local rules.
        logger.warning("Optional AI provider unavailable; using deterministic parser: %s", type(exc).__name__)
        return {}
