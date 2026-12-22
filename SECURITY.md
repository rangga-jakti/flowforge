# Security

## Reporting a Vulnerability

If you discover a security vulnerability, please open a GitHub issue or contact the maintainer directly. Do not post sensitive details publicly.

## Authentication

FlowForge supports two authentication methods for users:

**JWT Bearer token**
- Issued on login, expires after 24 hours
- Signed with HS256 through PyJWT, using the `SECRET_KEY` environment variable
- There is no default secret. Outside production an unset `SECRET_KEY` falls back to an ephemeral per-process key, so tokens stop validating on restart. In production the API refuses to start without a secret of at least 32 characters that is not a known placeholder or older default.

**API keys**
- Format: `ff_<64 hex chars>`
- Stored as SHA-256 hash in the database, never plaintext
- Shown to the user exactly once on creation
- Revocable at any time via `DELETE /v1/auth/api-keys/{id}`

## Passwords

- Hashed with bcrypt directly (cost factor 12), in the standard `$2b$` format
- Truncated to 72 bytes before hashing (bcrypt hard limit)
- Never stored or logged in plaintext
- Hashes created by earlier versions keep verifying, because the stored format did not change. JWTs issued before the PyJWT swap also stay valid until expiry, as long as `SECRET_KEY` does not change.

## Internal API

The `/internal/*` endpoints are called by workers only. Every request must carry the shared `INTERNAL_API_TOKEN` value in the `X-Internal-Token` header. The API compares it in constant time and fails closed: a missing or wrong token gets 401, and an unconfigured token gets 503 instead of opening the endpoints. In production the API and the worker both refuse to start without a token of at least 32 characters.

The token is one shared secret for all workers. Treat it like a password, keep it in the environment or a secret manager, and still prefer a private network between workers and the API where possible.

## CORS

Browser cross-origin access is off by default. Set `CORS_ALLOWED_ORIGINS` to a comma-separated list of exact origins to enable it. A wildcard value is rejected at startup, because credentialed requests must never be combined with `*`.

## Environment Variables

No secret has a usable default in code, in `docker-compose.yml`, or in the example env files. Copy `.env.example` to `.env`, replace every placeholder with a generated value (for example `openssl rand -hex 32`), and never commit `.env`.

| Variable | Notes |
|---|---|
| `SECRET_KEY` | Required. Signs JWTs. Production rejects missing, short, placeholder, and known default values. |
| `INTERNAL_API_TOKEN` | Required. Same value on the API and every worker. Production rejects missing, short, and placeholder values. |
| `POSTGRES_PASSWORD` | Required by Compose. Use a URL-safe value, it is embedded in the API `DATABASE_URL`. |
| `DATABASE_URL` | Required when running the API outside Compose. Production rejects a missing value and URLs still carrying a default or placeholder password. |
| `GRAFANA_ADMIN_PASSWORD` | Required by Compose. There is no default Grafana password. |
| `ENVIRONMENT` | Set to `production` to enable the fail-fast checks above. `DEBUG=true` is also rejected in production. |
| `REDIS_URL` | Local Redis by default. Use an authenticated, TLS-enabled Redis outside local development. |

## Known Limits

- `/metrics` and `/health` are unauthenticated for Prometheus scraping. Keep them on a private network in production.
- The Compose stack publishes PostgreSQL, Redis, Prometheus, and Grafana ports on the host and uses no TLS. It is a local development setup, not a public deployment recipe.
- Handlers execute in the worker process without sandboxing. Only register handler code you trust.

## Threat Model

See `docs/decisions/ADR-004-Worker-Recovery.md` for the distributed systems threat model covering worker crash scenarios and at-least-once delivery semantics.
