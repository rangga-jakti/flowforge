import uuid
from datetime import datetime, timezone

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import get_logger
from app.core.metrics import auth_registrations_total, auth_logins_total, api_keys_created_total
from app.core.security import hash_password, verify_password, create_access_token
from app.models.auth import APIKey, User
from app.schemas.auth import RegisterRequest, APIKeyCreate

logger = get_logger(__name__)


class EmailAlreadyExistsError(Exception):
    pass


class InvalidCredentialsError(Exception):
    pass


class AuthService:
    def __init__(self, db: AsyncSession) -> None:
        self.db = db

    async def register(self, data: RegisterRequest) -> User:
        # Check email uniqueness
        existing = await self.db.execute(
            select(User).where(User.email == data.email)
        )
        if existing.scalar_one_or_none():
            raise EmailAlreadyExistsError(f"Email {data.email} already registered")

        user = User(
            email=data.email,
            hashed_password=hash_password(data.password),
            full_name=data.full_name,
        )
        self.db.add(user)
        await self.db.flush()
        logger.info("user_registered", user_id=str(user.id), email=user.email)
        auth_registrations_total.inc()
        return user

    async def login(self, email: str, password: str) -> str:
        result = await self.db.execute(
            select(User).where(User.email == email, User.is_active == True)
        )
        user = result.scalar_one_or_none()
        if not user or not verify_password(password, user.hashed_password):
            raise InvalidCredentialsError("Invalid email or password")

        token = create_access_token(subject=str(user.id))
        logger.info("user_login", user_id=str(user.id))
        auth_logins_total.labels(success="true").inc()
        return token

    async def create_api_key(self, user: User, data: APIKeyCreate) -> tuple[APIKey, str]:
        """Returns (APIKey ORM obj, plaintext_key). Show plaintext only once."""
        plaintext, key_hash, key_prefix = APIKey.generate()
        api_key = APIKey(
            user_id=user.id,
            name=data.name,
            key_hash=key_hash,
            key_prefix=key_prefix,
        )
        self.db.add(api_key)
        await self.db.flush()
        logger.info("api_key_created", user_id=str(user.id), key_prefix=key_prefix)
        api_keys_created_total.inc()
        return api_key, plaintext

    async def list_api_keys(self, user: User) -> list[APIKey]:
        result = await self.db.execute(
            select(APIKey)
            .where(APIKey.user_id == user.id, APIKey.is_active == True)
            .order_by(APIKey.created_at.desc())
        )
        return list(result.scalars().all())

    async def revoke_api_key(self, user: User, key_id: uuid.UUID) -> None:
        result = await self.db.execute(
            select(APIKey).where(APIKey.id == key_id, APIKey.user_id == user.id)
        )
        api_key = result.scalar_one_or_none()
        if api_key is None:
            from app.services.job_service import JobNotFoundError
            raise JobNotFoundError(f"API key {key_id} not found")
        api_key.is_active = False
        await self.db.flush()
        logger.info("api_key_revoked", key_id=str(key_id), user_id=str(user.id))
