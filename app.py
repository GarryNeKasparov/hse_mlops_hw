import os
from contextlib import asynccontextmanager

import numpy as np
import onnx
from fastapi import FastAPI, HTTPException
from onnx.reference import ReferenceEvaluator

MODEL_NAME = os.getenv("MODEL_NAME", "mnist-8")
MODEL_PATH = os.getenv("MODEL_PATH", "model.onnx")
MODEL_VERSION = os.getenv("MODEL_VERSION", "1")
DATABASE_URL = os.getenv("DATABASE_URL")


@asynccontextmanager
async def lifespan(app: FastAPI):
    model = onnx.load(MODEL_PATH)
    initializers = {item.name for item in model.graph.initializer}
    inputs = [item for item in model.graph.input if item.name not in initializers]
    del model.graph.input[:]
    model.graph.input.extend(inputs)
    app.state.model = ReferenceEvaluator(model)
    app.state.inputs = model.graph.input
    app.state.outputs = model.graph.output
    app.state.model.run(None, {"Input3": np.zeros((1, 1, 28, 28), dtype=np.float32)})
    app.state.db = None
    if DATABASE_URL:
        import psycopg

        app.state.db = await psycopg.AsyncConnection.connect(DATABASE_URL, autocommit=True)
        await app.state.db.execute("CREATE TABLE IF NOT EXISTS image_features (name TEXT PRIMARY KEY, value REAL NOT NULL)")
        await app.state.db.execute("INSERT INTO image_features VALUES ('brightness', 1) ON CONFLICT DO NOTHING")
    yield
    if app.state.db:
        await app.state.db.close()


app = FastAPI(lifespan=lifespan)


@app.get("/v2/health/ready")
def ready():
    if not hasattr(app.state, "model"):
        raise HTTPException(503, "model is loading")
    return {"ready": True}


@app.get("/v2/health/live")
def live():
    return {"live": True}


@app.get("/v2/models/{model_name}/ready")
@app.get("/v2/models/{model_name}/versions/{model_version}/ready")
def model_ready(model_name: str, model_version: str = MODEL_VERSION):
    if model_name != MODEL_NAME or model_version != MODEL_VERSION:
        raise HTTPException(404, "model version not found")
    return {"ready": hasattr(app.state, "model")}


@app.get("/v2")
def server_metadata():
    return {"name": "mnist-inference", "version": MODEL_VERSION, "extensions": []}


@app.get("/v2/models/{model_name}")
@app.get("/v2/models/{model_name}/versions/{model_version}")
def metadata(model_name: str, model_version: str = MODEL_VERSION):
    if model_name != MODEL_NAME or model_version != MODEL_VERSION:
        raise HTTPException(404, "model not found")
    graph_inputs = app.state.inputs
    graph_outputs = app.state.outputs
    return {
        "name": MODEL_NAME,
        "model_version": MODEL_VERSION,
        "versions": [MODEL_VERSION],
        "platform": "onnx",
        "inputs": [{"name": x.name, "datatype": "FP32", "shape": [d.dim_value for d in x.type.tensor_type.shape.dim]} for x in graph_inputs],
        "outputs": [{"name": x.name, "datatype": "FP32", "shape": [d.dim_value for d in x.type.tensor_type.shape.dim]} for x in graph_outputs],
    }


@app.post("/v2/models/{model_name}/infer")
@app.post("/v2/models/{model_name}/versions/{model_version}/infer")
async def infer(model_name: str, request: dict, model_version: str = MODEL_VERSION):
    if model_name != MODEL_NAME or model_version != MODEL_VERSION:
        raise HTTPException(404, "model not found")
    try:
        if not isinstance(request, dict) or not isinstance(request.get("inputs"), list):
            raise ValueError("inputs must be a list")
        feeds = {}
        expected = {item.name: item for item in app.state.inputs}
        if len(request["inputs"]) != len(expected):
            raise ValueError("all model inputs are required exactly once")
        for item in request["inputs"]:
            if not isinstance(item, dict) or not {"name", "datatype", "shape", "data"} <= item.keys():
                raise ValueError("each input needs name, datatype, shape, and data")
            name = item["name"]
            if name not in expected or item["datatype"] != "FP32":
                raise ValueError("input name or datatype does not match model metadata")
            shape = item["shape"]
            if not isinstance(shape, list) or not shape or any(type(d) is not int or d < 1 for d in shape):
                raise ValueError("shape must contain positive integers")
            dims = expected[name].type.tensor_type.shape.dim
            if len(shape) != len(dims) or any(dim.dim_value and dim.dim_value != actual for dim, actual in zip(dims, shape)):
                raise ValueError("input shape does not match model metadata")
            if int(np.prod(shape)) > 784:
                raise ValueError("input exceeds model input size")
            data = item["data"]
            if not isinstance(data, list) or any(type(value) not in (int, float) for value in data):
                raise ValueError("input data must be a flat list of numbers")
            value = np.asarray(data, dtype=np.float32)
            if value.size != int(np.prod(shape)) or not np.isfinite(value).all():
                raise ValueError("input data size or values are invalid")
            value = value.reshape(shape)
            if app.state.db:
                async with app.state.db.cursor() as cursor:
                    await cursor.execute("SELECT value FROM image_features WHERE name = 'brightness'")
                    row = await cursor.fetchone()
                if row is None:
                    raise ValueError("brightness feature is missing")
                value *= row[0]
            feeds[name] = value
        if set(feeds) != set(expected):
            raise ValueError("all model inputs are required")
        values = app.state.model.run(None, feeds)
    except (KeyError, TypeError, ValueError, OverflowError, RuntimeError) as exc:
        raise HTTPException(400, str(exc)) from exc
    response = {"model_name": MODEL_NAME, "model_version": MODEL_VERSION, "outputs": [{"name": meta.name, "datatype": "FP32", "shape": list(value.shape), "data": value.reshape(-1).tolist()} for meta, value in zip(app.state.outputs, values)]}
    if "id" in request:
        response["id"] = request["id"]
    return response
