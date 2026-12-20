"""
JWT session utilities for Discord OAuth2 authentication.

Creates and verifies revocable JWT tokens stored in HttpOnly cookies or
passed via an Authorization Bearer header (mobile clients).

Token resolution order for incoming requests:
  1. ``dsa_session`` HttpOnly cookie  — web / browser sessions.
  2. ``Authorization: Bearer <token>`` header — mobile app sessions.

The same ``_verified_session`` validator is used for both sources so
all expiry, signature, and algorithm checks are applied uniformly.
"""

import logging
import time
from hashlib import sha256
from uuid import uuid4
from typing import Optional

from jose import JWTError, jwt
from fastapi import Request
from pydantic import BaseModel

import config
from db import database

logger = logging.getLogger("dsa_bot.api.auth")

ALGORITHM = "HS256"
TOKEN_EXPIRE_SECONDS = 60 * 60 * 24 * 30  # 30 days — long-lived session

_BEARER_PREFIX = "Bearer "


class SessionUser(BaseModel):
    """Decoded JWT payload representing the logged-in Discord user."""
    id: str
    username: str
    avatar: Optional[str] = None
    discriminator: str = "0"


def create_session_token(user: dict) -> str:
    """Create a JWT token from Discord user info."""
    payload = {
        "sub": str(user["id"]),
        "jti": str(uuid4()),
        "username": user.get("username", ""),
        "avatar": user.get("avatar"),
        "discriminator": user.get("discriminator", "0"),
        "iat": int(time.time()),
        "exp": int(time.time()) + TOKEN_EXPIRE_SECONDS,
    }
    return jwt.encode(payload, config.SESSION_SECRET, algorithm=ALGORITHM)


def _verified_session(token: str) -> tuple[SessionUser, str] | None:
    """Verify signature and expiry before deriving any revocation key."""
    try:
        payload = jwt.decode(token, config.SESSION_SECRET, algorithms=[ALGORITHM],
                             options={"require_exp": True, "require_sub": True})
        user = SessionUser(
            id=payload["sub"],
            username=payload.get("username", ""),
            avatar=payload.get("avatar"),
            discriminator=payload.get("discriminator", "0"),
        )
        key = payload.get("jti")
        if key is None:
            # Pre-jti tokens: fingerprint the verified signed header and payload.
            signed = token.rsplit(".", 1)[0]
            key = "legacy:" + sha256(signed.encode("ascii")).hexdigest()
        return user, key
    except (JWTError, KeyError, TypeError, ValueError):
        return None


def decode_session_token(token: str) -> Optional[SessionUser]:
    """Signature-only identity for rate limiting. Never use for authorization."""
    session = _verified_session(token)
    return session[0] if session else None


def _extract_token(request: Request) -> Optional[str]:
    """Resolve a raw JWT string from the request, checking both auth sources.

    Priority:
      1. ``dsa_session`` cookie  — set by the web OAuth callback.
      2. ``Authorization`` header — injected by the mobile ``ApiClient``.

    Returns the raw token string, or ``None`` if neither source is present.
    """
    # ── 1. Cookie (web sessions) ─────────────────────────────────────────
    cookie_token = request.cookies.get("dsa_session")
    if cookie_token:
        return cookie_token

    # ── 2. Authorization Bearer header (mobile sessions) ─────────────────
    auth_header = request.headers.get("Authorization", "")
    if auth_header.startswith(_BEARER_PREFIX):
        return auth_header[len(_BEARER_PREFIX):]

    return None


async def get_current_user(request: Request) -> Optional[SessionUser]:
    """Check every protected request. A failed lookup must not mean signed out."""
    token = _extract_token(request)
    session = _verified_session(token) if token else None
    if not session:
        return None
    user, key = session
    return None if await database.is_session_revoked(key) else user


async def revoke_current_session(request: Request) -> None:
    token = _extract_token(request)
    session = _verified_session(token) if token else None
    if session:
        await database.revoke_session(session[1])
