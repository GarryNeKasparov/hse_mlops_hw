import asyncio
import sys
import types
import unittest
from unittest.mock import AsyncMock, patch

from fastapi import HTTPException
import httpx
import onnx

import app as service


class DatabaseRegressions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        service.app.state.db_lock = asyncio.Lock()
        service.app.state.db = None
        service.app.state.model = object()

    async def test_readiness_fails_when_brightness_feature_is_missing(self):
        service.app.state.db = object()
        with patch.object(service, "DATABASE_URL", "postgres://test"), patch.object(
            service, "database_query", new=AsyncMock(return_value=None)
        ):
            with self.assertRaises(HTTPException) as error:
                await service.ready()
        self.assertEqual(error.exception.status_code, 503)

    async def test_http_model_ready_is_not_200_when_brightness_is_missing(self):
        service.app.state.db = object()
        with patch.object(service, "DATABASE_URL", "postgres://test"), patch.object(
            service, "database_query", new=AsyncMock(return_value=None)
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=service.app), base_url="http://test"
            ) as client:
                response = await client.get("/v2/models/mnist-8/ready")
        self.assertEqual(response.status_code, 503)

    async def test_http_infer_reports_missing_brightness_as_server_unavailable(self):
        model = onnx.load("model.onnx")
        initializers = {item.name for item in model.graph.initializer}
        service.app.state.inputs = [item for item in model.graph.input if item.name not in initializers]
        service.app.state.outputs = model.graph.output
        service.app.state.db = object()
        payload = {"inputs": [{
            "name": "Input3", "datatype": "FP32", "shape": [1, 1, 28, 28], "data": [0.0] * 784,
        }]}
        with patch.object(service, "DATABASE_URL", "postgres://test"), patch.object(
            service, "database_query", new=AsyncMock(return_value=None)
        ):
            async with httpx.AsyncClient(
                transport=httpx.ASGITransport(app=service.app), base_url="http://test"
            ) as client:
                response = await client.post("/v2/models/mnist-8/infer", json=payload)
        self.assertEqual(response.status_code, 503)

    async def test_connection_is_closed_when_initialization_fails(self):
        connection = types.SimpleNamespace(execute=AsyncMock(side_effect=RuntimeError("DDL failed")), close=AsyncMock())
        psycopg = types.SimpleNamespace(AsyncConnection=types.SimpleNamespace(connect=AsyncMock(return_value=connection)))
        with patch.object(service, "DATABASE_URL", "postgres://test"), patch.dict(sys.modules, {"psycopg": psycopg}):
            with self.assertRaises(RuntimeError):
                await service.connect_database()
        connection.close.assert_awaited_once()
        self.assertIsNone(service.app.state.db)

    async def test_failed_reconnect_closes_the_new_connection(self):
        old = types.SimpleNamespace(close=AsyncMock())
        new = types.SimpleNamespace(close=AsyncMock())
        service.app.state.db = old

        async def failed_reconnect():
            service.app.state.db = new
            raise RuntimeError("initialization failed")

        with patch.object(service, "DATABASE_URL", "postgres://test"), patch.object(
            service, "connect_database", new=AsyncMock(side_effect=failed_reconnect)
        ):
            with self.assertRaises(HTTPException):
                await service.database_query("SELECT 1")
        old.close.assert_awaited_once()
        new.close.assert_awaited_once()

    async def test_slow_db_does_not_leave_waiters_queued_indefinitely(self):
        entered = asyncio.Event()
        release = asyncio.Event()

        class Cursor:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def execute(self, statement):
                entered.set()
                await release.wait()

            async def fetchone(self):
                return (1,)

        service.app.state.db = types.SimpleNamespace(cursor=lambda: Cursor())
        with patch.object(service, "DATABASE_URL", ""), patch.object(service, "DB_TIMEOUT", 1), patch.object(service, "DB_QUEUE_TIMEOUT", 0.05):
            first = asyncio.create_task(service.database_query("SELECT 1"))
            await entered.wait()
            try:
                with self.assertRaises(HTTPException) as error:
                    await asyncio.wait_for(service.database_query("SELECT 1"), timeout=0.2)
                self.assertEqual(error.exception.status_code, 503)
            finally:
                release.set()
            await first

    async def test_empty_db_connect_attempt_is_not_repeated_after_initial_failure(self):
        connect = AsyncMock(side_effect=RuntimeError("database unavailable"))
        with patch.object(service, "DATABASE_URL", "postgres://test"), patch.object(service, "connect_database", new=connect):
            with self.assertRaises(HTTPException):
                await service.database_query("SELECT 1")
        connect.assert_awaited_once()

    async def test_redis_brightness_reads_current_value_and_handles_invalid_values(self):
        client = types.SimpleNamespace(get=AsyncMock(side_effect=[None, b"1", b"2", b"nan"]), set=AsyncMock())
        with patch.object(service, "REDIS_HOST", "redis"), patch.object(service.app.state, "redis", client, create=True):
            self.assertEqual(await service.brightness(), 1)
            client.set.assert_awaited_once_with("brightness", "1", nx=True)
            self.assertEqual(await service.brightness(), 2)
            with self.assertRaises(HTTPException) as error:
                await service.brightness()
            self.assertEqual(error.exception.status_code, 503)


if __name__ == "__main__":
    unittest.main()
