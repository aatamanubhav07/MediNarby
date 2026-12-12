"""Small shared helpers."""

from __future__ import annotations

import hashlib
import secrets
from datetime import datetime, timezone


def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def iso(moment: datetime | None = None) -> str:
    return (moment or utcnow()).isoformat()


def new_token() -> str:
    """A URL-safe, cryptographically random token (256 bits)."""
    return secrets.token_urlsafe(32)


def token_hash(token: str) -> str:
    return hashlib.sha256(token.encode("utf-8")).hexdigest()


def error_response(message: str, status: int, code: str, **extra):
    """The one API error format: {"error": human message, "code": stable_id}.

    The website shows ``error``; a mobile app should branch on ``code``.
    """
    from flask import jsonify
    return jsonify(error=message, code=code, **extra), status
