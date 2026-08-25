"""
Auth dependencies injected into route handlers.

Two authentication methods, both resolve to a User:
  1. JWT Bearer token   → Authorization: Bearer <jwt>
  2. API Key            → Authorization: Bearer ff_<hex>  OR  X-API-Key: ff_<hex>

Usage:
    @router.get("/protected")
    async def protected(current_user: User = Depends(get_current_user)):
        ...
"""

from datetime import datetime, timezone

from fastapi import Depends, HTTPException, Security, status
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer, APIKeyHeader
from jose import JWTError
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.security import decode_access_token
from app.db.session import get_db
from app.models.auth import APIKey, User

bearer_scheme = HTTPBearer(auto_error=False)
api_key_header = APIKeyHeader(name="X-API-Key", auto_error=False)


async def _get_user_by_id(db: AsyncSession, user_id: str) -> User | None:
    import uuid as _uuid
    try:
        uid = _uuid.UUID(user_id)
    except (ValueError, AttributeError):
        return None
    result = await db.execute(select(User).where(User.id == uid, User.is_active == True))
    return result.scalar_one_or_none()


async def _get_user_by_api_key(db: AsyncSession, raw_key: str) -> User | None:
    key_hash = APIKey.hash_key(raw_key)
    result = await db.execute(
        select(APIKey)
        .where(APIKey.key_hash == key_hash, APIKey.is_active == True)
    )
    api_key = result.scalar_one_or_none()
    if api_key is None:
        return None

    # Check expiry
    if api_key.expires_at and api_key.expires_at < datetime.now(timezone.utc):
        return None

    # Update last_used_at (best-effort, don't fail request if this fails)
    try:
        api_key.last_used_at = datetime.now(timezone.utc)
        await db.flush()
    except Exception:
        pass

    user_result = await db.execute(
        select(User).where(User.id == api_key.user_id, User.is_active == True)
    )
    return user_result.scalar_one_or_none()


async def get_current_user(
    credentials: HTTPAuthorizationCredentials | None = Security(bearer_scheme),
    x_api_key: str | None = Security(api_key_header),
    db: AsyncSession = Depends(get_db),
) -> User:
    """
    Resolve current user from JWT Bearer token or API key.
    Raises 401 if neither is valid.
    """
    # Try X-API-Key header first
    if x_api_key:
        user = await _get_user_by_api_key(db, x_api_key)
        if user:
            return user

    if credentials is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Not authenticated",
            headers={"WWW-Authenticate": "Bearer"},
        )

    token = credentials.credentials

    # API key via Bearer header (starts with ff_)
    if token.startswith("ff_"):
        user = await _get_user_by_api_key(db, token)
        if user:
            return user
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired API key",
        )

    # JWT token
    try:
        payload = decode_access_token(token)
        user_id: str = payload.get("sub", "")
    except JWTError:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid or expired token",
            headers={"WWW-Authenticate": "Bearer"},
        )

    user = await _get_user_by_id(db, user_id)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="User not found or inactive",
        )
    return user


async def get_current_superuser(
    current_user: User = Depends(get_current_user),
) -> User:
    if not current_user.is_superuser:
        raise HTTPException(status_code=status.HTTP_403_FORBIDDEN, detail="Superuser required")
    return current_user
