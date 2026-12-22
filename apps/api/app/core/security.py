"""
Security utilities: password hashing, JWT creation/verification.

Passwords are hashed with bcrypt directly (cost factor 12). Hashes use
the standard $2b$ bcrypt format, so hashes created by earlier versions
of this project keep verifying unchanged.

JWTs are signed with HS256 through PyJWT. The token format is plain
RFC 7519, so tokens issued before the library swap stay valid until
they expire, as long as SECRET_KEY does not change.
"""

from datetime import datetime, timedelta, timezone
from typing import Any

import bcrypt
import jwt

from app.core.config import settings

_BCRYPT_MAX_BYTES = 72
_BCRYPT_ROUNDS = 12


def _password_bytes(password: str) -> bytes:
    """Encode and truncate to 72 bytes, bcrypt's hard limit."""
    return password.encode("utf-8")[:_BCRYPT_MAX_BYTES]


def hash_password(password: str) -> str:
    hashed = bcrypt.hashpw(
        _password_bytes(password), bcrypt.gensalt(rounds=_BCRYPT_ROUNDS)
    )
    return hashed.decode("ascii")


def verify_password(plain: str, hashed: str) -> bool:
    try:
        return bcrypt.checkpw(
            _password_bytes(plain), hashed.encode("ascii")
        )
    except (ValueError, UnicodeEncodeError):
        # Malformed stored hash. Treat as a failed login, not a 500.
        return False


# --- JWT ---------------------------------------------------------------------

ALGORITHM = "HS256"


def create_access_token(subject: str, extra: dict[str, Any] | None = None) -> str:
    now = datetime.now(timezone.utc)
    payload: dict[str, Any] = {
        "sub": subject,
        "exp": now + timedelta(minutes=settings.ACCESS_TOKEN_EXPIRE_MINUTES),
        "iat": now,
        **(extra or {}),
    }
    return jwt.encode(payload, settings.SECRET_KEY, algorithm=ALGORITHM)


def decode_access_token(token: str) -> dict[str, Any]:
    """Raises jwt.PyJWTError if invalid or expired."""
    return jwt.decode(token, settings.SECRET_KEY, algorithms=[ALGORITHM])
