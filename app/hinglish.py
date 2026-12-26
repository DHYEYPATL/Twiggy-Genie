"""Small, transparent Hinglish normalization for common food-order phrases."""
from __future__ import annotations

import re


def normalize_hinglish(message: str) -> tuple[str, bool]:
    text = message
    lower = text.lower()
    patterns = [
        (r"\bkuch\s+(?:teekha|tikha|masaledar)\b", "something spicy"),
        (r"\bkuch\s+(?:acha|achha)\b", "something nice"),
        (r"\b(jain\s+khana|jain\s+food)\b", "jain food"),
        (r"\b(jain\s+lunch|jain\s+meal)\b", "light jain lunch"),
        (r"\b(main|mai|mein)\s+(?:pure\s+)?veg\s+(?:hoon|hu|hun)\b", "I am vegetarian"),
        (r"\b(shakahari|shaakahari)\b", "vegetarian"),
        (r"\b(moongfali|mungfali)\s+nahi\b", "no peanuts"),
        (r"\b(peanut|peanuts)\s+nahi\b", "no peanuts"),
        (r"\b(doodh|dairy)\s+(?:ke\s+)?bina\b", "without dairy"),
        (r"\b(soya|soy)\s+allergy\b", "allergic to soy"),
        (r"\b(anda|egg)\s+allergy\b", "allergic to egg"),
        (r"\b(order|manga|mangao)\s+(?:kar\s+)?do\b", "order"),
        (r"\bkhana\b", "food"),
        (r"\bjaldi\b", "quick delivery"),
        (r"\bhalka\b", "light"),
        (r"\bkam\s+teekha\b", "less spicy"),
    ]
    is_hinglish = any(re.search(pattern, lower) for pattern, _ in patterns)
    normalized = text
    for pattern, replacement in patterns:
        normalized = re.sub(pattern, replacement, normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\b(\d{2,5})\s+ke\s+andar\b", r"under \1", normalized, flags=re.IGNORECASE)
    normalized = re.sub(r"\b(\d{2,5})\s+se\s+kam\b", r"under \1", normalized, flags=re.IGNORECASE)
    return normalized, is_hinglish
