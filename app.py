import asyncio
import json
import os
from concurrent.futures import ThreadPoolExecutor
from math import isfinite
from math import prod
from contextlib import asynccontextmanager

import numpy as np
import onnx
from fastapi import FastAPI, HTTPException, Request
from onnx.reference import ReferenceEvaluator
from starlette.exceptions import HTTPException as StarletteHTTPException
from starlette.responses import JSONResponse

MODEL_NAME = os.getenv("MODEL_NAME", "mnist-8")
MODEL_PATH = os.getenv("MODEL_PATH", "model.onnx")
MODEL_VERSION = os.getenv("MODEL_VERSION", "1")
DATABASE_URL = os.getenv("DATABASE_URL")
REDIS_HOST = os.getenv("REDIS_HOST")
DB_TIMEOUT = 5
DB_QUEUE_TIMEOUT = 1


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
    app.state.redis = None
    if REDIS_HOST:
        from redis.asyncio import Redis

        app.state.redis = Redis(host=REDIS_HOST, password=os.getenv("REDIS_PASSWORD"), socket_timeout=DB_TIMEOUT, socket_connect_timeout=DB_TIMEOUT)
    app.state.db_lock = asyncio.Lock()
    app.state.model_executor = ThreadPoolExecutor(max_workers=1)
    if DATABASE_URL:
        try:
            await connect_database()
        except Exception:
            pass
    try:
        yield
    finally:
        app.state.model_executor.shutdown(wait=True, cancel_futures=True)
        if app.state.db:
            await app.state.db.close()
        if app.state.redis:
            await app.state.redis.aclose()


app = FastAPI(lifespan=lifespan)


@app.exception_handler(StarletteHTTPException)
async def protocol_error(request: Request, exc: StarletteHTTPException):
    return JSONResponse({"error": str(exc.detail)}, status_code=exc.status_code, headers=exc.headers)


class LimitRequestBody:
    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope["type"] != "http" or scope["method"] != "POST":
            await self.app(scope, receive, send)
            return

        limit = 64 * 1024
        length = dict(scope["headers"]).get(b"content-length", b"")
        if length.isdigit() and int(length) > limit:
            await JSONResponse({"error": "request body too large"}, status_code=413)(scope, receive, send)
            return

        size = 0

        async def receive_limited():
            nonlocal size
            message = await receive()
            size += len(message.get("body", b""))
            if size > limit:
                raise HTTPException(413, "request body too large")
            return message

        await self.app(scope, receive_limited, send)


app.add_middleware(LimitRequestBody)


async def connect_database():
    import psycopg

    connection = await asyncio.wait_for(psycopg.AsyncConnection.connect(DATABASE_URL, autocommit=True), timeout=DB_TIMEOUT)
    try:
        await asyncio.wait_for(connection.execute("CREATE TABLE IF NOT EXISTS image_features (name TEXT PRIMARY KEY, value REAL NOT NULL)"), timeout=DB_TIMEOUT)
        await asyncio.wait_for(connection.execute("INSERT INTO image_features VALUES ('brightness', 1) ON CONFLICT DO NOTHING"), timeout=DB_TIMEOUT)
    except BaseException:
        try:
            await connection.close()
        except Exception:
            pass
        raise
    app.state.db = connection


async def database_query(statement):
    try:
        async with asyncio.timeout(DB_TIMEOUT):
            try:
                await asyncio.wait_for(app.state.db_lock.acquire(), timeout=DB_QUEUE_TIMEOUT)
            except asyncio.TimeoutError as exc:
                raise HTTPException(503, "database is busy") from exc
            try:
                if app.state.db is None:
                    try:
                        await connect_database()
                    except Exception as exc:
                        raise HTTPException(503, "database is unavailable") from exc
                try:
                    return await _database_query(statement)
                except Exception as first_error:
                    if not DATABASE_URL:
                        raise HTTPException(503, "database is unavailable") from first_error
                    previous = app.state.db
                    app.state.db = None
                    try:
                        if previous:
                            await previous.close()
                    except Exception:
                        pass
                    try:
                        await connect_database()
                        return await _database_query(statement)
                    except Exception as exc:
                        failed = app.state.db
                        app.state.db = None
                        try:
                            if failed:
                                await failed.close()
                        except Exception:
                            pass
                        raise HTTPException(503, "database is unavailable") from exc
            finally:
                if app.state.db_lock.locked():
                    app.state.db_lock.release()
    except TimeoutError as exc:
        raise HTTPException(503, "database is unavailable") from exc


async def _database_query(statement):
    async def query():
        async with app.state.db.cursor() as cursor:
            await cursor.execute(statement)
            return await cursor.fetchone()

    return await asyncio.wait_for(query(), timeout=DB_TIMEOUT)


@app.get("/v2/health/ready")
async def ready():
    if not hasattr(app.state, "model"):
        raise HTTPException(503, "model is loading")
    await check_database_ready()
    return {"ready": True}


async def check_database_ready():
    if REDIS_HOST or DATABASE_URL or app.state.db:
        await brightness()


async def brightness():
    if REDIS_HOST:
        try:
            async with asyncio.timeout(DB_TIMEOUT):
                client = app.state.redis
                value = await client.get("brightness")
                if value is None:
                    await client.set("brightness", "1", nx=True)
                    value = await client.get("brightness")
                feature = float(value)
                if not isfinite(feature):
                    raise ValueError("non-finite brightness")
                return feature
        except Exception as exc:
            raise HTTPException(503, "brightness feature is unavailable") from exc
    row = await database_query("SELECT value FROM image_features WHERE name = 'brightness'")
    if row is None or not np.isfinite(row[0]):
        raise HTTPException(503, "brightness feature is unavailable")
    return row[0]


@app.get("/v2/health/live")
def live():
    return {"live": True}


@app.get("/v2/models/{model_name}/ready")
@app.get("/v2/models/{model_name}/versions/{model_version}/ready")
async def model_ready(model_name: str, model_version: str = MODEL_VERSION):
    if model_name != MODEL_NAME or model_version != MODEL_VERSION:
        raise HTTPException(404, "model version not found")
    return await ready()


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
async def infer_http(model_name: str, request: Request, model_version: str = MODEL_VERSION):
    try:
        payload = json.loads(await request.body(), parse_constant=reject_json_constant)
    except (ValueError, RecursionError) as exc:
        raise HTTPException(400, "invalid JSON request") from exc
    return await infer(model_name, payload, model_version)


def reject_json_constant(value):
    raise ValueError(f"{value} is not valid JSON")


def validate_parameters(item):
    if "parameters" in item:
        parameters = item["parameters"]
        if not isinstance(parameters, dict) or any(
            type(value) not in (str, bool, int, float)
            or (type(value) is float and not isfinite(value))
            for value in parameters.values()
        ):
            raise ValueError("parameters must be an object with string, boolean or finite numeric values")


def evaluate(feeds):
    with np.errstate(over="raise", invalid="raise"):
        return app.state.model.run(None, feeds)


async def infer(model_name: str, request: dict, model_version: str = MODEL_VERSION):
    if model_name != MODEL_NAME or model_version != MODEL_VERSION:
        raise HTTPException(404, "model not found")
    try:
        if not isinstance(request, dict) or not isinstance(request.get("inputs"), list):
            raise ValueError("inputs must be a list")
        if "id" in request:
            if not isinstance(request["id"], str):
                raise ValueError("id must be a string")
            request["id"].encode("utf-8")
        validate_parameters(request)
        outputs = {item.name: item for item in app.state.outputs}
        requested = request.get("outputs", [{"name": name} for name in outputs])
        if not isinstance(requested, list):
            raise ValueError("outputs must be a list")
        names = []
        for item in requested:
            if not isinstance(item, dict) or not isinstance(item.get("name"), str) or item["name"] not in outputs:
                raise ValueError("unknown or invalid requested output")
            validate_parameters(item)
            names.append(item["name"])
        if len(set(names)) != len(names):
            raise ValueError("requested outputs must be unique")
        feeds = {}
        expected = {item.name: item for item in app.state.inputs}
        if len(request["inputs"]) != len(expected):
            raise ValueError("all model inputs are required exactly once")
        for item in request["inputs"]:
            if not isinstance(item, dict) or not {"name", "datatype", "shape", "data"} <= item.keys():
                raise ValueError("each input needs name, datatype, shape, and data")
            validate_parameters(item)
            name = item["name"]
            if name not in expected or item["datatype"] != "FP32":
                raise ValueError("input name or datatype does not match model metadata")
            shape = item["shape"]
            if not isinstance(shape, list) or not shape or any(type(d) is not int or d < 1 for d in shape):
                raise ValueError("shape must contain positive integers")
            dims = expected[name].type.tensor_type.shape.dim
            if len(shape) != len(dims) or any(dim.dim_value and dim.dim_value != actual for dim, actual in zip(dims, shape)):
                raise ValueError("input shape does not match model metadata")
            size = prod(shape)
            if size > 784:
                raise ValueError("input exceeds model input size")
            data = item["data"]
            if not isinstance(data, list) or len(data) not in (size, shape[0]):
                raise ValueError("input data size is invalid")
            if data and isinstance(data[0], list):
                items = np.asarray(data, dtype=object)
                if list(items.shape) != shape:
                    raise ValueError("nested input does not match shape")
                data = items.reshape(-1).tolist()
            if len(data) != size:
                raise ValueError("input data size is invalid")
            if any(type(value) not in (int, float) for value in data):
                raise ValueError("input data must contain numbers")
            with np.errstate(over="ignore", invalid="ignore"):
                value = np.asarray(data, dtype=np.float32)
            if not np.isfinite(value).all():
                raise ValueError("input data size or values are invalid")
            value = value.reshape(shape)
            if REDIS_HOST or app.state.db or DATABASE_URL:
                with np.errstate(over="ignore", invalid="ignore"):
                    value *= await brightness()
                if not np.isfinite(value).all():
                    raise ValueError("brightness feature produced non-finite input")
            feeds[name] = value
        if set(feeds) != set(expected):
            raise ValueError("all model inputs are required")
    except (KeyError, TypeError, ValueError, OverflowError) as exc:
        raise HTTPException(400, str(exc)) from exc
    try:
        values = await asyncio.get_running_loop().run_in_executor(app.state.model_executor, evaluate, feeds)
    except FloatingPointError as exc:
        raise HTTPException(400, "input exceeds the model's numerical range") from exc
    except Exception as exc:
        raise HTTPException(500, "model evaluation failed") from exc
    if any(not np.isfinite(value).all() for value in values):
        raise HTTPException(500, "model produced non-finite output")
    results = dict(zip(outputs, values))
    response = {"model_name": MODEL_NAME, "model_version": MODEL_VERSION, "outputs": [{"name": name, "datatype": "FP32", "shape": list(results[name].shape), "data": results[name].reshape(-1).tolist()} for name in names]}
    if "id" in request:
        response["id"] = request["id"]
    return response
