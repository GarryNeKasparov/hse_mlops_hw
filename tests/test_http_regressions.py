import asyncio
import threading
import unittest
from unittest.mock import patch
import httpx
import numpy as np

from app import app, lifespan


MODEL_URL = "/v2/models/mnist-8/infer"
PAYLOAD = {"inputs": [{
    "name": "Input3", "datatype": "FP32", "shape": [1, 1, 28, 28], "data": [0.0] * 784,
}]}


class HttpInferenceRegressions(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.life = lifespan(app)
        await self.life.__aenter__()
        self.original_state = (app.state.model, app.state.db, app.state.inputs)
        self.client = httpx.AsyncClient(transport=httpx.ASGITransport(app=app, raise_app_exceptions=False), base_url="http://test")

    async def asyncTearDown(self):
        await self.client.aclose()
        app.state.model, app.state.db, app.state.inputs = self.original_state
        await self.life.__aexit__(None, None, None)

    async def test_brightness_cannot_turn_finite_input_nonfinite(self):
        class Cursor:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def execute(self, *args):
                pass

            async def fetchone(self):
                return (float("inf"),)

        class Database:
            def cursor(self):
                return Cursor()

        app.state.db = Database()
        response = await self.client.post(MODEL_URL, json=PAYLOAD)
        self.assertEqual(response.status_code, 503)

    async def test_nonfinite_model_output_is_not_returned_as_success(self):
        class Model:
            def run(self, *args):
                return [np.full((1, 10), np.nan, dtype=np.float32)]

        app.state.model = Model()
        response = await self.client.post(MODEL_URL, json=PAYLOAD)
        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json(), {"detail": "model produced non-finite output"})

    async def test_oversized_input_is_rejected_before_evaluation(self):
        class Model:
            called = False

            def run(self, *args):
                self.called = True
                return [np.zeros((1, 10), dtype=np.float32)]

        model = Model()
        app.state.model = model
        payload = {"inputs": [{**PAYLOAD["inputs"][0], "data": [0.0] * 785}]}
        with patch("app.np.asarray", wraps=np.asarray) as asarray:
            response = await self.client.post(MODEL_URL, json=payload)
        self.assertEqual(response.status_code, 400)
        asarray.assert_not_called()
        self.assertFalse(model.called)

    async def test_live_http_route_responds_while_model_evaluation_waits(self):
        entered = threading.Event()
        release = threading.Event()

        class Model:
            def run(self, *args):
                entered.set()
                if not release.wait(5):
                    raise RuntimeError("test evaluation release timed out")
                return [np.zeros((1, 10), dtype=np.float32)]

        app.state.model = Model()
        infer_task = asyncio.create_task(self.client.post(MODEL_URL, json=PAYLOAD))
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            try:
                live = await asyncio.wait_for(self.client.get("/v2/health/live"), timeout=0.2)
            except TimeoutError:
                live = None
        finally:
            release.set()
        await infer_task
        self.assertIsNotNone(live, "health route stalled behind model evaluation")
        self.assertEqual(live.status_code, 200)


if __name__ == "__main__":
    unittest.main()
