import asyncio
import unittest

from fastapi import HTTPException

from app import MODEL_VERSION, app, infer, lifespan, metadata, model_ready


class InferenceContractTest(unittest.TestCase):
    def test_metadata_inference_and_shape_validation(self):
        async def run():
            async with lifespan(app):
                self.assertEqual(metadata("mnist-8")["inputs"][0]["shape"], [1, 1, 28, 28])
                self.assertTrue((await model_ready("mnist-8"))["ready"])
                result = await infer("mnist-8", {"inputs": [{
                    "name": "Input3", "datatype": "FP32", "shape": [1, 1, 28, 28], "data": [0.0] * 784,
                }]})
                self.assertEqual(result["outputs"][0]["shape"], [1, 10])
                versioned = await infer("mnist-8", {"inputs": [{
                    "name": "Input3", "datatype": "FP32", "shape": [1, 1, 28, 28], "data": [0.0] * 784,
                }]}, MODEL_VERSION)
                self.assertEqual(versioned["model_version"], MODEL_VERSION)
                self.assertIn("/v2/models/{model_name}/versions/{model_version}/infer", {route.path for route in app.routes})
                with self.assertRaises(HTTPException) as error:
                    await infer("mnist-8", {"inputs": [{
                        "name": "Input3", "datatype": "FP32", "shape": [1, 1, 2, 2], "data": [0.0] * 4,
                    }]})
                self.assertEqual(error.exception.status_code, 400)
                with self.assertRaises(HTTPException) as error:
                    await infer("mnist-8", {"inputs": [{
                        "name": "Input3", "datatype": "FP32", "shape": [1, 1, 28, 28], "data": [False] * 784,
                    }]})
                self.assertEqual(error.exception.status_code, 400)

        asyncio.run(run())


if __name__ == "__main__":
    unittest.main()
