"""
Job executor.

In V1, handlers are built-in demo functions.
The handler string maps to a registered Python callable.

Architecture decision: We do NOT execute arbitrary user code in V1.
Dynamic/sandboxed execution is Phase 4+ (requires cgroups/namespace isolation).
For now, handlers are pre-registered in HANDLER_REGISTRY.
This gives us the full job lifecycle, queue, retry, logging story
without the security surface of arbitrary code execution.

ADR-001: Why pre-registered handlers in V1
- Security: no arbitrary code execution without sandbox
- Simplicity: proves the entire lifecycle works end-to-end
- Extensibility: registry pattern makes dynamic loading trivial to add later
"""

import asyncio
import importlib
import traceback
from typing import Any

from worker.logging import get_logger

logger = get_logger(__name__)

# ─── Handler Registry ────────────────────────────────────────────────────────
# Maps handler string → async callable(payload) → result
# Workers load this at startup.

HANDLER_REGISTRY: dict[str, Any] = {}


def register_handler(name: str):  # type: ignore[no-untyped-def]
    """Decorator to register a handler."""
    def decorator(fn):  # type: ignore[no-untyped-def]
        HANDLER_REGISTRY[name] = fn
        return fn
    return decorator


# ─── Built-in demo handlers ──────────────────────────────────────────────────

@register_handler("flowforge.demo.echo")
async def _handler_echo(payload: dict[str, Any]) -> dict[str, Any]:
    """Echo payload back - useful for testing the pipeline."""
    await asyncio.sleep(0.1)
    return {"echo": payload}


@register_handler("flowforge.demo.add")
async def _handler_add(payload: dict[str, Any]) -> dict[str, Any]:
    """Add two numbers."""
    a = payload.get("a", 0)
    b = payload.get("b", 0)
    await asyncio.sleep(0.05)
    return {"result": a + b}


@register_handler("flowforge.demo.slow")
async def _handler_slow(payload: dict[str, Any]) -> dict[str, Any]:
    """Simulate a slow job - used in timeout tests."""
    duration = payload.get("duration", 10)
    await asyncio.sleep(duration)
    return {"slept_for": duration}


@register_handler("flowforge.demo.fail")
async def _handler_fail(payload: dict[str, Any]) -> dict[str, Any]:
    """Always fails - used in retry/failure tests."""
    raise ValueError(payload.get("reason", "intentional failure"))


# ─── Dynamic handler loading ──────────────────────────────────────────────────

def _load_handler(handler: str) -> Any:
    """
    Resolve handler string to callable.
    First checks registry, then tries dynamic import (module:function).
    """
    if handler in HANDLER_REGISTRY:
        return HANDLER_REGISTRY[handler]

    # Try dynamic import: "mymodule.tasks:process_invoice"
    if ":" in handler:
        module_path, func_name = handler.rsplit(":", 1)
        try:
            module = importlib.import_module(module_path)
            fn = getattr(module, func_name)
            return fn
        except (ImportError, AttributeError) as e:
            raise ValueError(f"Cannot load handler '{handler}': {e}") from e

    raise ValueError(
        f"Handler '{handler}' not found in registry. "
        f"Registered: {list(HANDLER_REGISTRY.keys())}"
    )


# ─── Execution ────────────────────────────────────────────────────────────────

class ExecutionResult:
    __slots__ = ("success", "result", "error_message", "error_type")

    def __init__(
        self,
        success: bool,
        result: dict[str, Any] | None = None,
        error_message: str | None = None,
        error_type: str | None = None,
    ) -> None:
        self.success = success
        self.result = result
        self.error_message = error_message
        self.error_type = error_type


async def execute(
    handler: str,
    payload: dict[str, Any],
    timeout_seconds: int,
) -> ExecutionResult:
    """
    Execute a handler with timeout. Returns ExecutionResult - never raises.
    """
    logger.info("executor_start", handler=handler, timeout=timeout_seconds)

    try:
        fn = _load_handler(handler)
    except ValueError as e:
        return ExecutionResult(success=False, error_message=str(e), error_type="HandlerNotFound")

    try:
        result = await asyncio.wait_for(fn(payload), timeout=timeout_seconds)
        logger.info("executor_success", handler=handler)
        return ExecutionResult(success=True, result=result)

    except asyncio.TimeoutError:
        msg = f"Handler '{handler}' timed out after {timeout_seconds}s"
        logger.warning("executor_timeout", handler=handler, timeout=timeout_seconds)
        return ExecutionResult(success=False, error_message=msg, error_type="TimeoutError")

    except Exception as e:
        tb = traceback.format_exc()
        logger.warning("executor_error", handler=handler, error=str(e))
        return ExecutionResult(
            success=False,
            error_message=str(e),
            error_type=type(e).__name__,
        )
