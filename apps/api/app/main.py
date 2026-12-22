from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse

from app.core.config import settings
from app.core.middleware import MetricsMiddleware
from app.core.logging import configure_logging, get_logger
from app.db.session import engine
from app.queue.client import close_redis
from app.routers import auth, health, internal, jobs, metrics

logger = get_logger(__name__)


@asynccontextmanager
async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
    configure_logging()
    logger.info("flowforge_starting", environment=settings.ENVIRONMENT)

    yield

    logger.info("flowforge_shutting_down")
    await close_redis()
    await engine.dispose()


app = FastAPI(
    title="FlowForge API",
    version=settings.APP_VERSION,
    description="Reliable Python Job Execution Platform",
    lifespan=lifespan,
    docs_url="/docs",
    redoc_url="/redoc",
)

app.add_middleware(MetricsMiddleware)
# Exact origins only, configured through CORS_ALLOWED_ORIGINS.
# Empty by default, so browsers get no cross-origin access until
# an origin is listed. A wildcard is rejected in settings because
# credentialed requests must never be combined with "*".
_cors_origins = settings.cors_allowed_origins
app.add_middleware(
    CORSMiddleware,
    allow_origins=_cors_origins,
    allow_credentials=bool(_cors_origins),
    allow_methods=["*"],
    allow_headers=["*"],
)


@app.exception_handler(Exception)
async def unhandled_exception_handler(request: Request, exc: Exception) -> JSONResponse:
    logger.exception("unhandled_exception", path=request.url.path, error=str(exc))
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error"},
    )


app.include_router(health.router)
app.include_router(metrics.router)
app.include_router(auth.router)
app.include_router(jobs.router)
app.include_router(internal.router)


@app.get("/")
async def root() -> dict[str, str]:
    return {
        "name": settings.APP_NAME,
        "version": settings.APP_VERSION,
        "docs": "/docs",
    }
