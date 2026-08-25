"""
Auth domain models.

User       — human account (JWT login)
APIKey     — machine access token (hashed, prefix-based)

Design:
- Passwords hashed with bcrypt
- API keys stored as SHA-256 hash, never plaintext
- API key format: ff_{random_32_bytes_hex}  (prefix makes them identifiable in logs)
"""

import hashlib
import secrets
import uuid
from datetime import datetime

from sqlalchemy import Boolean, DateTime, ForeignKey, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship
from sqlalchemy.types import Uuid

from app.db.base import Base, TimestampMixin, UUIDMixin


class User(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "users"

    email: Mapped[str] = mapped_column(String(255), unique=True, nullable=False, index=True)
    hashed_password: Mapped[str] = mapped_column(String(255), nullable=False)
    full_name: Mapped[str | None] = mapped_column(String(255), nullable=True)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    is_superuser: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    api_keys: Mapped[list["APIKey"]] = relationship("APIKey", back_populates="user", lazy="select")

    def __repr__(self) -> str:
        return f"<User email={self.email!r}>"


class APIKey(Base, UUIDMixin, TimestampMixin):
    __tablename__ = "api_keys"

    user_id: Mapped[uuid.UUID] = mapped_column(
        Uuid(), ForeignKey("users.id", ondelete="CASCADE"), nullable=False, index=True
    )
    name: Mapped[str] = mapped_column(String(255), nullable=False)

    # Stored as SHA-256 hash — never store plaintext
    key_hash: Mapped[str] = mapped_column(String(64), unique=True, nullable=False, index=True)

    # First 8 chars of key for identification in logs (e.g. "ff_a1b2c3")
    key_prefix: Mapped[str] = mapped_column(String(16), nullable=False)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    last_used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    expires_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)

    user: Mapped["User"] = relationship("User", back_populates="api_keys")

    def __repr__(self) -> str:
        return f"<APIKey prefix={self.key_prefix!r} user_id={self.user_id}>"

    @staticmethod
    def generate() -> tuple[str, str, str]:
        """
        Generate a new API key.
        Returns: (plaintext_key, key_hash, key_prefix)
        Caller shows plaintext_key to user ONCE, stores only hash.
        """
        raw = secrets.token_hex(32)
        plaintext = f"ff_{raw}"
        key_hash = hashlib.sha256(plaintext.encode()).hexdigest()
        key_prefix = plaintext[:10]
        return plaintext, key_hash, key_prefix

    @staticmethod
    def hash_key(plaintext: str) -> str:
        return hashlib.sha256(plaintext.encode()).hexdigest()
