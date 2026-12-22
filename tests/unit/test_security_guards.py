import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../apps/api"))
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../apps/worker"))

import jwt
import pytest
from pydantic import ValidationError

from app.core.config import Settings
from app.core.security import (
    create_access_token,
    decode_access_token,
    hash_password,
    verify_password,
)
from worker.config import WorkerSettings, internal_headers
from worker import config as worker_config

GOOD_SECRET = "s" * 48
GOOD_INTERNAL_TOKEN = "i" * 48
GOOD_DATABASE_URL = (
    "postgresql+asyncpg://flowforge:a-real-password@db:5432/flowforge"
)


def production_settings(**overrides):
    values = {
        "ENVIRONMENT": "production",
        "DEBUG": False,
        "SECRET_KEY": GOOD_SECRET,
        "DATABASE_URL": GOOD_DATABASE_URL,
        "INTERNAL_API_TOKEN": GOOD_INTERNAL_TOKEN,
        "CORS_ALLOWED_ORIGINS": "",
    }
    values.update(overrides)
    return Settings(**values)


class TestProductionFailFast:
    def test_valid_production_config_starts(self):
        settings = production_settings()
        assert settings.is_production

    def test_missing_secrets_rejected(self):
        with pytest.raises(ValidationError):
            production_settings(
                SECRET_KEY="", DATABASE_URL="", INTERNAL_API_TOKEN=""
            )

    def test_default_secret_key_rejected(self):
        with pytest.raises(ValidationError):
            production_settings(SECRET_KEY="change-me-in-production")

    def test_placeholder_secret_key_rejected(self):
        with pytest.raises(ValidationError):
            production_settings(
                SECRET_KEY="replace-with-a-long-random-string"
            )

    def test_short_secret_key_rejected(self):
        with pytest.raises(ValidationError):
            production_settings(SECRET_KEY="too-short")

    def test_default_database_password_rejected(self):
        with pytest.raises(ValidationError):
            production_settings(
                DATABASE_URL=(
                    "postgresql+asyncpg://flowforge:flowforge"
                    "@db:5432/flowforge"
                )
            )

    def test_missing_internal_token_rejected(self):
        with pytest.raises(ValidationError):
            production_settings(INTERNAL_API_TOKEN="")

    def test_debug_rejected_in_production(self):
        with pytest.raises(ValidationError):
            production_settings(DEBUG=True)

    def test_development_gets_ephemeral_secret(self):
        first = Settings(
            ENVIRONMENT="development", SECRET_KEY="", DATABASE_URL=""
        )
        second = Settings(
            ENVIRONMENT="development", SECRET_KEY="", DATABASE_URL=""
        )
        assert len(first.SECRET_KEY) >= 32
        assert first.SECRET_KEY != second.SECRET_KEY


class TestCorsConfig:
    def test_empty_means_no_origins(self):
        settings = Settings(ENVIRONMENT="test", CORS_ALLOWED_ORIGINS="")
        assert settings.cors_allowed_origins == []

    def test_exact_origins_are_parsed(self):
        settings = Settings(
            ENVIRONMENT="test",
            CORS_ALLOWED_ORIGINS=(
                "https://app.example.com, http://localhost:5173"
            ),
        )
        assert settings.cors_allowed_origins == [
            "https://app.example.com",
            "http://localhost:5173",
        ]

    def test_wildcard_rejected(self):
        with pytest.raises(ValidationError):
            Settings(ENVIRONMENT="test", CORS_ALLOWED_ORIGINS="*")

    def test_wildcard_rejected_in_production(self):
        with pytest.raises(ValidationError):
            production_settings(CORS_ALLOWED_ORIGINS="*")


class TestPasswordHashing:
    def test_hash_and_verify_roundtrip(self):
        hashed = hash_password("correct horse battery staple")
        assert hashed.startswith("$2b$12$")
        assert verify_password("correct horse battery staple", hashed)
        assert not verify_password("wrong password", hashed)

    def test_legacy_bcrypt_hash_still_verifies(self):
        # Test-only fixture: a $2b$ hash of "legacy-password-123" in the
        # format produced before the hashing library swap.
        legacy = (
            "$2b$12$rOLNrFtBvpyX9.tJLZB6t.dB2PRsgi6bAJZ6F9dLUOfhFqC7YOEBS"
        )
        assert verify_password("legacy-password-123", legacy)
        assert not verify_password("not-the-password", legacy)

    def test_malformed_hash_fails_closed(self):
        assert not verify_password("anything", "not-a-bcrypt-hash")


class TestAccessTokens:
    def test_roundtrip(self):
        token = create_access_token("user-123")
        assert decode_access_token(token)["sub"] == "user-123"

    def test_legacy_hs256_token_still_decodes(self):
        # Test-only fixture: an HS256 token for "legacy-user" signed
        # with the test SECRET_KEY before the JWT library swap.
        legacy = (
            "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9."
            "eyJzdWIiOiJsZWdhY3ktdXNlciIsImV4cCI6NDEwMjQ0NDgwMCwiaWF0Ijox"
            "NzY3MjI1NjAwfQ.NWYMrXA0tNLSeNVdIMwVZ6XjCCUFaMO-uAlpTsdBHdw"
        )
        assert decode_access_token(legacy)["sub"] == "legacy-user"

    def test_tampered_token_rejected(self):
        token = create_access_token("user-123")
        header, payload, signature = token.split(".")
        tampered = f"{header}.{payload}.{'A' * len(signature)}"
        with pytest.raises(jwt.PyJWTError):
            decode_access_token(tampered)


class TestWorkerInternalToken:
    def test_worker_production_requires_token(self):
        with pytest.raises(ValidationError):
            WorkerSettings(ENVIRONMENT="production", INTERNAL_API_TOKEN="")

    def test_worker_production_accepts_long_token(self):
        settings = WorkerSettings(
            ENVIRONMENT="production",
            INTERNAL_API_TOKEN=GOOD_INTERNAL_TOKEN,
        )
        assert settings.INTERNAL_API_TOKEN == GOOD_INTERNAL_TOKEN

    def test_internal_headers_carry_token(self, monkeypatch):
        monkeypatch.setattr(
            worker_config.settings, "INTERNAL_API_TOKEN", "worker-token"
        )
        assert internal_headers() == {"X-Internal-Token": "worker-token"}

    def test_internal_headers_empty_without_token(self, monkeypatch):
        monkeypatch.setattr(
            worker_config.settings, "INTERNAL_API_TOKEN", ""
        )
        assert internal_headers() == {}
