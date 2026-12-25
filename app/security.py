from __future__ import annotations

import base64
import hashlib
import hmac
import json
import secrets
import time
import uuid
from typing import Any

from fastapi import HTTPException, status
from sqlalchemy.orm import Session

from .config import settings
from .models import User


def hash_password(password: str) -> str:
    salt = secrets.token_bytes(16)
    iterations = 310_000
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, iterations)
    return f"pbkdf2_sha256${iterations}${base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(digest).decode()}"


def verify_password(password: str, encoded: str) -> bool:
    try:
        algorithm, iterations, salt_b64, digest_b64 = encoded.split("$", 3)
        if algorithm != "pbkdf2_sha256":
            return False
        salt = base64.urlsafe_b64decode(salt_b64.encode())
        expected = base64.urlsafe_b64decode(digest_b64.encode())
        actual = hashlib.pbkdf2_hmac("sha256", password.encode(), salt, int(iterations))
        return hmac.compare_digest(actual, expected)
    except Exception:
        return False


def _b64(data: bytes) -> str:
    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def issue_token(user_id: str, ttl_seconds: int | None = None) -> str:
    now = int(time.time())
    payload = {"sub": user_id, "iat": now, "exp": now + (ttl_seconds or settings.token_ttl_seconds), "iss": "twiggy-genie"}
    header = {"alg": "HS256", "typ": "JWT"}
    body = f"{_b64(json.dumps(header, separators=(',', ':')).encode())}.{_b64(json.dumps(payload, separators=(',', ':')).encode())}"
    sig = hmac.new(settings.jwt_secret.encode(), body.encode(), hashlib.sha256).digest()
    return f"{body}.{_b64(sig)}"


def user_from_token(db: Session, token: str) -> User:
    try:
        header_b64, payload_b64, signature = token.split(".", 2)
        body = f"{header_b64}.{payload_b64}"
        expected = _b64(hmac.new(settings.jwt_secret.encode(), body.encode(), hashlib.sha256).digest())
        if not hmac.compare_digest(signature, expected):
            raise ValueError("invalid signature")
        payload: dict[str, Any] = json.loads(base64.urlsafe_b64decode(payload_b64 + "=" * (-len(payload_b64) % 4)))
        if payload.get("iss") != "twiggy-genie" or int(payload.get("exp", 0)) <= int(time.time()):
            raise ValueError("expired token")
        user = db.get(User, payload.get("sub"))
        if not user:
            raise ValueError("unknown user")
        return user
    except Exception:
        raise HTTPException(status_code=status.HTTP_401_UNAUTHORIZED, detail="Invalid or expired bearer token. Sign in again or request a fresh eval token.")


def current_user_from_header(db: Session, authorization: str | None) -> User:
    if not authorization or not authorization.lower().startswith("bearer "):
        raise HTTPException(status_code=401, detail="Bearer token required")
    return user_from_token(db, authorization.split(" ", 1)[1].strip())


def new_id() -> str:
    return str(uuid.uuid4())
