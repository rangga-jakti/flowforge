import sys
import os

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "../../apps/worker"))

import pytest
from worker.executor import execute


class TestExecutor:
    async def test_echo_handler(self):
        result = await execute("flowforge.demo.echo", {"msg": "hello"}, timeout_seconds=5)
        assert result.success is True
        assert result.result == {"echo": {"msg": "hello"}}

    async def test_add_handler(self):
        result = await execute("flowforge.demo.add", {"a": 3, "b": 7}, timeout_seconds=5)
        assert result.success is True
        assert result.result == {"result": 10}

    async def test_fail_handler(self):
        result = await execute("flowforge.demo.fail", {"reason": "test error"}, timeout_seconds=5)
        assert result.success is False
        assert "test error" in result.error_message
        assert result.error_type == "ValueError"

    async def test_timeout(self):
        result = await execute("flowforge.demo.slow", {"duration": 10}, timeout_seconds=1)
        assert result.success is False
        assert result.error_type == "TimeoutError"
        assert "timed out" in result.error_message

    async def test_unknown_handler(self):
        result = await execute("does.not.exist", {}, timeout_seconds=5)
        assert result.success is False
        assert result.error_type == "HandlerNotFound"

    async def test_add_with_missing_keys(self):
        # Default to 0 for missing keys
        result = await execute("flowforge.demo.add", {}, timeout_seconds=5)
        assert result.success is True
        assert result.result == {"result": 0}
