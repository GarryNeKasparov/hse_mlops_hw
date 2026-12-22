import json
import unittest

import httpx

from app import app, lifespan


MODEL_URL = "/v2/models/mnist-8/infer"
BODY_LIMIT = 64 * 1024
PAYLOAD = {"inputs": [{
    "name": "Input3", "datatype": "FP32", "shape": [1, 1, 28, 28], "data": [0.0] * 784,
}]}


class HttpBodyLimitTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.life = lifespan(app)
        await self.life.__aenter__()
        self.original_state = (app.state.model, app.state.db, app.state.inputs)
        self.client = httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app, raise_app_exceptions=False),
            base_url="http://test",
        )

    async def asyncTearDown(self):
        await self.client.aclose()
        app.state.model, app.state.db, app.state.inputs = self.original_state
        await self.life.__aexit__(None, None, None)

    async def test_oversized_content_length_is_rejected_before_json_parsing(self):
        body = b"{" + b"x" * BODY_LIMIT
        response = await self.client.post(
            MODEL_URL,
            content=body,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json(), {"error": "request body too large"})

    async def test_oversized_stream_without_content_length_is_rejected(self):
        async def chunks():
            for _ in range(9):
                yield b"x" * (8 * 1024)

        response = await self.client.post(
            MODEL_URL,
            content=chunks(),
            headers={"Content-Type": "application/json"},
        )
        self.assertNotIn("content-length", response.request.headers)
        self.assertEqual(response.status_code, 413)
        self.assertEqual(response.json(), {"error": "request body too large"})

    async def test_request_within_limit_still_infers(self):
        body = json.dumps(PAYLOAD).encode()
        self.assertLessEqual(len(body), BODY_LIMIT)
        response = await self.client.post(
            MODEL_URL,
            content=body,
            headers={"Content-Type": "application/json"},
        )
        self.assertEqual(response.status_code, 200, response.text)
        self.assertEqual(response.json()["outputs"][0]["shape"], [1, 10])


if __name__ == "__main__":
    unittest.main()
