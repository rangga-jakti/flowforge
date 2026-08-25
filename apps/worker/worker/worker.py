"""
FlowForge Worker — Phase 2 (fixed)

Fixes vs previous:
- Signal handlers use asyncio.get_running_loop() (not deprecated get_event_loop)
- Poll loop runs in a clean while-True with proper exception handling
- Heartbeat and delayed promotion are background tasks that don't block polling
"""

import asyncio
import json
import signal
import socket
from typing import Any

import redis.asyncio as aioredis

from worker.api_client import (
    append_log,
    close_client,
    promote_delayed,
    report_failed,
    report_heartbeat,
    report_started,
    report_success,
    report_timeout,
)
from worker.config import settings
from worker.executor import execute
from worker.logging import configure_logging, get_logger
from worker.recovery import StaleRunRecovery

logger = get_logger(__name__)

WORKER_ID = settings.WORKER_ID or socket.gethostname()


class Worker:
    def __init__(self) -> None:
        self.worker_id = WORKER_ID
        self.running = True
        self._current_run_id: str | None = None
        self._redis: aioredis.Redis | None = None

    async def _get_redis(self) -> aioredis.Redis:
        if self._redis is None:
            self._redis = aioredis.from_url(
                settings.REDIS_URL, encoding="utf-8", decode_responses=True
            )
        return self._redis

    async def _close_redis(self) -> None:
        if self._redis is not None:
            await self._redis.aclose()
            self._redis = None

    def _setup_signal_handlers(self) -> None:
        loop = asyncio.get_running_loop()

        def _shutdown() -> None:
            logger.info("worker_shutdown_signal", worker_id=self.worker_id)
            self.running = False

        for sig in (signal.SIGTERM, signal.SIGINT):
            try:
                loop.add_signal_handler(sig, _shutdown)
            except (NotImplementedError, RuntimeError):
                # Windows doesn't support add_signal_handler for all signals
                signal.signal(sig, lambda s, f: _shutdown())

    async def run(self) -> None:
        configure_logging()
        self._setup_signal_handlers()

        logger.info(
            "worker_started",
            worker_id=self.worker_id,
            queue=settings.QUEUE_NAME,
        )

        redis = await self._get_redis()

        running_flag = [True]
        recovery = StaleRunRecovery(self.worker_id)

        tasks = [
            asyncio.create_task(self._heartbeat_loop(), name="heartbeat"),
            asyncio.create_task(self._delayed_promotion_loop(), name="delayed"),
            asyncio.create_task(recovery.run_loop(running_flag), name="recovery"),
        ]

        try:
            while self.running:
                await self._poll_and_execute(redis)
        except Exception as e:
            logger.error("worker_fatal_error", error=str(e))
        finally:
            running_flag[0] = False
            for t in tasks:
                t.cancel()
            await asyncio.gather(*tasks, return_exceptions=True)
            logger.info("worker_stopped", worker_id=self.worker_id)
            await self._close_redis()
            await close_client()

    # ─── Background tasks ─────────────────────────────────────────────────────

    async def _heartbeat_loop(self) -> None:
        while True:
            try:
                status = "busy" if self._current_run_id else "idle"
                await report_heartbeat(
                    worker_id=self.worker_id,
                    status=status,
                    current_run_id=self._current_run_id,
                )
            except Exception as e:
                logger.warning("heartbeat_failed", error=str(e))
            await asyncio.sleep(settings.WORKER_HEARTBEAT_INTERVAL)

    async def _delayed_promotion_loop(self) -> None:
        while True:
            try:
                await promote_delayed()
            except Exception as e:
                logger.warning("delayed_promotion_failed", error=str(e))
            await asyncio.sleep(1)

    # ─── Main poll loop ───────────────────────────────────────────────────────

    async def _poll_and_execute(self, redis: aioredis.Redis) -> None:
        try:
            result = await redis.brpop(settings.QUEUE_NAME, timeout=settings.POLL_TIMEOUT)
        except asyncio.CancelledError:
            raise
        except Exception as e:
            logger.error("worker_redis_poll_error", error=str(e))
            await asyncio.sleep(1)
            return

        if result is None:
            # Timeout — normal, loop again
            return

        _, raw_message = result

        try:
            message: dict[str, Any] = json.loads(raw_message)
        except json.JSONDecodeError as e:
            logger.error("worker_invalid_message", error=str(e))
            return

        run_id: str = message.get("run_id", "")
        job_id: str = message.get("job_id", "")
        handler: str = message.get("handler", "")
        payload: dict[str, Any] = message.get("payload", {})
        timeout_seconds: int = message.get("timeout_seconds", 300)
        attempt: int = message.get("attempt", 1)

        self._current_run_id = run_id

        logger.info(
            "worker_job_received",
            worker_id=self.worker_id,
            job_id=job_id,
            run_id=run_id,
            handler=handler,
            attempt=attempt,
        )

        # Report RUNNING
        try:
            await report_started(run_id, self.worker_id)
        except Exception as e:
            logger.error("report_started_failed", run_id=run_id, error=str(e))

        await self._safe_append_log(
            run_id, "INFO", f"[Worker {self.worker_id}] Starting attempt {attempt}"
        )

        # Execute
        result_obj = await execute(handler, payload, timeout_seconds)

        if result_obj.success:
            await self._safe_append_log(run_id, "INFO", "Job completed successfully")
            try:
                await report_success(run_id, result_obj.result)
            except Exception as e:
                logger.error("report_success_failed", run_id=run_id, error=str(e))

        elif result_obj.error_type == "TimeoutError":
            await self._safe_append_log(
                run_id, "ERROR", f"Job timed out after {timeout_seconds}s"
            )
            try:
                await report_timeout(run_id)
            except Exception as e:
                logger.error("report_timeout_failed", run_id=run_id, error=str(e))

        else:
            await self._safe_append_log(
                run_id, "ERROR",
                f"Job failed: {result_obj.error_message}",
                {"error_type": result_obj.error_type},
            )
            try:
                await report_failed(
                    run_id,
                    result_obj.error_message or "Unknown",
                    result_obj.error_type,
                )
            except Exception as e:
                logger.error("report_failed_failed", run_id=run_id, error=str(e))

        logger.info(
            "worker_job_done",
            worker_id=self.worker_id,
            run_id=run_id,
            success=result_obj.success,
        )
        self._current_run_id = None

    async def _safe_append_log(
        self,
        run_id: str,
        level: str,
        message: str,
        extra: dict[str, Any] | None = None,
    ) -> None:
        try:
            await append_log(run_id, level, message, extra)
        except Exception as e:
            logger.warning("append_log_failed", run_id=run_id, error=str(e))


async def main() -> None:
    worker = Worker()
    await worker.run()


if __name__ == "__main__":
    asyncio.run(main())
