# Security

## Reporting a Vulnerability

If you discover a security vulnerability, please open a GitHub issue or contact the maintainer directly. Do not post sensitive details publicly.

## Authentication

FlowForge supports two authentication methods:

**JWT Bearer token**
- Issued on login, expires after 24 hours
- Signed with HS256 using a configurable `SECRET_KEY`
- Change `SECRET_KEY` in production via environment variable

**API keys**
- Format: `ff_<64 hex chars>`
- Stored as SHA-256 hash in the database, never plaintext
- Shown to the user exactly once on creation
- Revocable at any time via `DELETE /v1/auth/api-keys/{id}`

## Passwords

- Hashed with bcrypt (cost factor 12)
- Truncated to 72 bytes before hashing (bcrypt hard limit)
- Never stored or logged in plaintext

## Internal API

The `/internal/*` endpoints are called by workers only. In production, these should be protected by network policy or an internal API key. Phase 3 of the roadmap adds internal auth.

## Environment Variables

Change these before going to production:

| Variable | Default | Notes |
|---|---|---|
| `SECRET_KEY` | `local-dev-secret-change-in-prod` | Must be changed |
| `DATABASE_URL` | local postgres | Use managed DB in prod |
| `REDIS_URL` | local redis | Use managed Redis in prod |

## Threat Model

See `docs/decisions/ADR-004-Worker-Recovery.md` for the distributed systems threat model covering worker crash scenarios and at-least-once delivery semantics.
