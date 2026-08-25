import sys, os
sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../apps/api"))

import pytest
from httpx import AsyncClient


class TestRegisterLogin:
    async def test_register(self, client: AsyncClient):
        resp = await client.post("/v1/auth/register", json={
            "email": "new@example.com",
            "password": "securepass123",
            "full_name": "New User",
        })
        assert resp.status_code == 201
        data = resp.json()
        assert data["email"] == "new@example.com"
        assert "id" in data
        assert "hashed_password" not in data

    async def test_register_duplicate_email(self, client: AsyncClient):
        await client.post("/v1/auth/register", json={
            "email": "dup@example.com", "password": "pass12345"
        })
        resp = await client.post("/v1/auth/register", json={
            "email": "dup@example.com", "password": "pass12345"
        })
        assert resp.status_code == 409

    async def test_login_success(self, client: AsyncClient):
        await client.post("/v1/auth/register", json={
            "email": "login@example.com", "password": "mypassword"
        })
        resp = await client.post("/v1/auth/login", json={
            "email": "login@example.com", "password": "mypassword"
        })
        assert resp.status_code == 200
        assert "access_token" in resp.json()
        assert resp.json()["token_type"] == "bearer"

    async def test_login_wrong_password(self, client: AsyncClient):
        await client.post("/v1/auth/register", json={
            "email": "wrong@example.com", "password": "correctpass"
        })
        resp = await client.post("/v1/auth/login", json={
            "email": "wrong@example.com", "password": "wrongpass"
        })
        assert resp.status_code == 401

    async def test_me_authenticated(self, auth_client: AsyncClient):
        resp = await auth_client.get("/v1/auth/me")
        assert resp.status_code == 200
        assert resp.json()["email"] == "test@flowforge.dev"

    async def test_me_unauthenticated(self, client: AsyncClient):
        resp = await client.get("/v1/auth/me")
        assert resp.status_code == 401


class TestAPIKeys:
    async def test_create_api_key(self, auth_client: AsyncClient):
        resp = await auth_client.post("/v1/auth/api-keys", json={"name": "my-key"})
        assert resp.status_code == 201
        data = resp.json()
        assert "plaintext_key" in data
        assert data["plaintext_key"].startswith("ff_")
        assert data["key_prefix"].startswith("ff_")
        assert "key_hash" not in data  # never exposed

    async def test_list_api_keys(self, auth_client: AsyncClient):
        await auth_client.post("/v1/auth/api-keys", json={"name": "key-1"})
        await auth_client.post("/v1/auth/api-keys", json={"name": "key-2"})
        resp = await auth_client.get("/v1/auth/api-keys")
        assert resp.status_code == 200
        assert len(resp.json()) >= 2

    async def test_api_key_auth(self, auth_client: AsyncClient, client: AsyncClient):
        # Create API key
        create_resp = await auth_client.post("/v1/auth/api-keys", json={"name": "test-key"})
        plaintext = create_resp.json()["plaintext_key"]

        # Use API key to authenticate (no JWT)
        resp = await client.get(
            "/v1/auth/me",
            headers={"Authorization": f"Bearer {plaintext}"}
        )
        assert resp.status_code == 200
        assert resp.json()["email"] == "test@flowforge.dev"

    async def test_revoke_api_key(self, auth_client: AsyncClient, client: AsyncClient):
        create_resp = await auth_client.post("/v1/auth/api-keys", json={"name": "revoke-me"})
        key_id = create_resp.json()["id"]
        plaintext = create_resp.json()["plaintext_key"]

        # Revoke it
        del_resp = await auth_client.delete(f"/v1/auth/api-keys/{key_id}")
        assert del_resp.status_code == 204

        # Key should no longer work
        resp = await client.get(
            "/v1/auth/me",
            headers={"Authorization": f"Bearer {plaintext}"}
        )
        assert resp.status_code == 401


class TestJobsRequireAuth:
    async def test_jobs_without_auth_rejected(self, client: AsyncClient):
        resp = await client.get("/v1/jobs")
        assert resp.status_code == 401

    async def test_jobs_with_auth_works(self, auth_client: AsyncClient):
        resp = await auth_client.get("/v1/jobs")
        assert resp.status_code == 200
