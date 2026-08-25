.PHONY: up down build logs test test-unit test-integration migrate shell-api shell-worker lint

# ─── Docker ───────────────────────────────────────────────────────────────────

up:
	docker compose up --build -d

down:
	docker compose down

build:
	docker compose build

logs:
	docker compose logs -f

logs-api:
	docker compose logs -f api

logs-worker:
	docker compose logs -f worker

scale-workers:
	docker compose up --scale worker=4 -d

# ─── Testing ──────────────────────────────────────────────────────────────────

test:
	PYTHONPATH=apps/api:apps/worker python -m pytest tests/ -v

test-unit:
	PYTHONPATH=apps/api:apps/worker python -m pytest tests/unit/ -v

test-integration:
	PYTHONPATH=apps/api:apps/worker python -m pytest tests/integration/ -v

test-watch:
	PYTHONPATH=apps/api:apps/worker python -m pytest tests/ -v --tb=short -f

# ─── Database ─────────────────────────────────────────────────────────────────

migrate:
	docker compose exec api alembic upgrade head

migrate-create:
	docker compose exec api alembic revision --autogenerate -m "$(MSG)"

migrate-history:
	docker compose exec api alembic history

# ─── Shells ───────────────────────────────────────────────────────────────────

shell-api:
	docker compose exec api bash

shell-worker:
	docker compose exec worker bash

shell-db:
	docker compose exec postgres psql -U flowforge -d flowforge

shell-redis:
	docker compose exec redis redis-cli

# ─── Lint ─────────────────────────────────────────────────────────────────────

lint:
	cd apps/api && python -m ruff check app/
	cd apps/worker && python -m ruff check worker/

lint-fix:
	cd apps/api && python -m ruff check --fix app/
	cd apps/worker && python -m ruff check --fix worker/

# ─── Quick smoke test (no Docker needed) ─────────────────────────────────────

smoke:
	@echo "Creating job..."
	@curl -s -X POST http://localhost:8000/v1/jobs \
	  -H "Content-Type: application/json" \
	  -d '{"name":"smoke-test","handler":"flowforge.demo.add","default_payload":{"a":10,"b":32}}' | python -m json.tool
	@echo ""
	@echo "Health check..."
	@curl -s http://localhost:8000/health/ready | python -m json.tool
