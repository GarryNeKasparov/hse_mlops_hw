import asyncio
import copy
import json
import random
import threading
import unittest
from unittest.mock import AsyncMock, patch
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
        self.assertEqual(response.json(), {"error": "model produced non-finite output"})

    async def test_protocol_rejects_malformed_requests_with_json_error(self):
        requests = [
            {"id": 123}, {"id": None}, {"id": float("nan")}, {"id": "\ud800"},
            {"parameters": []}, {"parameters": {"x": []}},
            {"outputs": [{"name": "missing"}]}, {"outputs": ["Plus214_Output_0"]},
            {"outputs": [{"name": "Plus214_Output_0", "parameters": []}]},
            {"inputs": [{**PAYLOAD["inputs"][0], "parameters": {"x": None}}]},
            {"inputs": [{**PAYLOAD["inputs"][0], "data": [3e38] * 784}]},
        ]
        bodies = [json.dumps({**PAYLOAD, **fields}) for fields in requests]
        bodies.extend(["{", "[NaN]", "[" * 1100 + "0" + "]" * 1100])
        for body in bodies:
            with self.subTest(body=body[:80]):
                response = await self.client.post(MODEL_URL, content=body,
                                                  headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 400, response.text)
                self.assertIsInstance(response.json()["error"], str)

    async def test_valid_id_and_requested_outputs(self):
        payload = {**PAYLOAD, "id": "request-42", "parameters": {"flag": True},
                   "outputs": [{"name": "Plus214_Output_0"}]}
        response = await self.client.post(MODEL_URL, json=payload)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["id"], "request-42")
        self.assertEqual([x["name"] for x in response.json()["outputs"]], ["Plus214_Output_0"])
        response = await self.client.post(MODEL_URL, json={**payload, "outputs": []})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json()["outputs"], [])

    async def test_nested_tensor_matches_flat_tensor(self):
        nested = np.zeros((1, 1, 28, 28)).tolist()
        response = await self.client.post(MODEL_URL, json={
            "inputs": [{**PAYLOAD["inputs"][0], "data": nested}]})
        flat = await self.client.post(MODEL_URL, json=PAYLOAD)
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json(), flat.json())

    async def test_seeded_fuzzing_rejects_bad_types_and_shapes(self):
        rng = random.Random(222)
        mutants = [
            ("id", [None, True, 27, [], {}, float("inf")]),
            ("parameters", [{"x": value} for value in (None, [], {}, float("inf"))]),
            ("outputs", [[{"name": "unknown"}], [None], {}, None]),
            ("shape", [[1, 1, 28, 0], [1, 1, 28, True], [1, 1, 28, 29], [1, 28, 28]]),
            ("data", [[0] * size for size in (0, 1, 783, 785, 1000)]),
            ("name", [[], {}, None, 23, "unknown"]),
            ("datatype", [None, "INT8", [], 32]),
        ]
        for field, values in mutants:
            for _ in range(15):
                payload = copy.deepcopy(PAYLOAD)
                target = payload if field in ("id", "parameters", "outputs") else payload["inputs"][0]
                target[field] = rng.choice(values)
                response = await self.client.post(MODEL_URL, content=json.dumps(payload),
                                                  headers={"Content-Type": "application/json"})
                self.assertEqual(response.status_code, 400, response.text)
                self.assertIsInstance(response.json()["error"], str)
        response = await self.client.post(MODEL_URL, json=PAYLOAD)
        self.assertEqual(response.status_code, 200)

    async def test_brightness_change_affects_real_model_output(self):
        with open("request.json", encoding="utf-8") as file:
            payload = json.load(file)
        results = []
        with patch("app.DATABASE_URL", "postgresql://test"):
            for brightness in (1, 2):
                with patch("app.database_query", new=AsyncMock(return_value=(brightness,))):
                    response = await self.client.post(MODEL_URL, json=payload)
                self.assertEqual(response.status_code, 200, response.text)
                results.append(response.json()["outputs"][0]["data"])
        self.assertAlmostEqual(max(abs(a - b) for a, b in zip(*results)), 10.255628, places=4)

    async def test_cancellation_keeps_model_evaluation_serial(self):
        entered = threading.Event()
        second_entered = threading.Event()
        release = threading.Event()

        class Model:
            def run(self, *args):
                if entered.is_set():
                    second_entered.set()
                else:
                    entered.set()
                    release.wait(5)
                return [np.zeros((1, 10), dtype=np.float32)]

        app.state.model = Model()
        first = asyncio.create_task(self.client.post(MODEL_URL, json=PAYLOAD))
        second = None
        try:
            self.assertTrue(await asyncio.to_thread(entered.wait, 1))
            first.cancel()
            with self.assertRaises(asyncio.CancelledError):
                await first
            second = asyncio.create_task(self.client.post(MODEL_URL, json=PAYLOAD))
            self.assertFalse(await asyncio.to_thread(second_entered.wait, 0.1))
        finally:
            release.set()
            if second:
                await second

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
