"""Black-box feature database checks for a disposable kind cluster.

Run with RUN_KIND_DB_TESTS=1 KIND_CONTEXT=kind-mlops python -m unittest discover -s tests -p test_database_kind.py.
For Redis use RUN_KIND_REDIS_TESTS=1 KIND_CONTEXT=kind-mlops-hw2 KIND_NAMESPACE=hw2.
These tests change data and restart pods in the selected cluster.
"""

import json
import os
from pathlib import Path
import subprocess
import time
import unittest
import urllib.request
from unittest.mock import AsyncMock, patch


CONTEXT = os.getenv("KIND_CONTEXT")
NAMESPACE = os.getenv("KIND_NAMESPACE", "default")
RUN_KIND_DB_TESTS = os.getenv("RUN_KIND_DB_TESTS") == "1"


class DatabaseReconnectHttpTest(unittest.TestCase):
    def test_inference_reconnects_after_database_disconnect(self):
        try:
            from fastapi.testclient import TestClient
            import app as inference_app
        except ImportError as exc:
            self.skipTest(f"HTTP test dependencies unavailable: {exc}")

        class DeadCursor:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def execute(self, query):
                raise RuntimeError("simulated database disconnect")

        class DeadConnection:
            def cursor(self):
                return DeadCursor()

            async def close(self):
                pass

        class LiveCursor:
            async def __aenter__(self):
                return self

            async def __aexit__(self, *args):
                pass

            async def execute(self, query):
                pass

            async def fetchone(self):
                return (1.0,)

        class LiveConnection:
            def cursor(self):
                return LiveCursor()

            async def execute(self, query):
                pass

            async def close(self):
                pass

        with TestClient(inference_app.app) as client:
            inference_app.app.state.db = DeadConnection()
            async def reconnect():
                inference_app.app.state.db = LiveConnection()

            with patch.object(inference_app, "DATABASE_URL", "postgresql://test"), patch.object(
                inference_app, "connect_database", new=AsyncMock(side_effect=reconnect)
            ) as connect:
                with open("request.json", encoding="utf-8") as request_file:
                    response = client.post("/v2/models/mnist-8/infer", json=json.load(request_file))
            self.assertEqual(response.status_code, 200, response.text)
            self.assertEqual(response.json()["outputs"][0]["shape"], [1, 10])
            connect.assert_awaited_once_with()


class KindInferenceTest(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        if not CONTEXT or not CONTEXT.startswith("kind-"):
            raise RuntimeError("KIND_CONTEXT must name a disposable kind context")
        cls.kubectl_cmd = ["kubectl", "--context", CONTEXT, "-n", NAMESPACE]
        cls.port_forward = subprocess.Popen(
            cls.kubectl_cmd + ["port-forward", "service/inference", "18000:8000"],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        for _ in range(50):
            if cls.port_forward.poll() is not None:
                raise RuntimeError("kubectl port-forward exited before becoming ready")
            try:
                urllib.request.urlopen("http://127.0.0.1:18000/v2/health/ready", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        else:
            cls.port_forward.terminate()
            raise RuntimeError("inference service did not become reachable")

    @classmethod
    def tearDownClass(cls):
        cls.port_forward.terminate()
        cls.port_forward.wait(timeout=10)

    def kubectl(self, *args):
        return subprocess.check_output(self.kubectl_cmd + list(args), text=True).strip()

    def infer(self, body=None):
        if body is None:
            body = Path("request.json").read_bytes()
        request = urllib.request.Request(
            "http://127.0.0.1:18000/v2/models/mnist-8/infer",
            data=body,
            headers={"Content-Type": "application/json"},
        )
        with urllib.request.urlopen(request, timeout=15) as response:
            return json.load(response)


@unittest.skipUnless(os.getenv("RUN_KIND_REDIS_TESTS") == "1", "requires a disposable Redis deployment")
class RedisFeatureTest(KindInferenceTest):
    def test_feature_matches_hw2_before_and_after(self):
        import numpy as np
        import yaml

        config = yaml.safe_load(Path("check.yaml").read_text())
        db = config["db"]
        body = Path(db.get("request", config["request"])).read_bytes()
        deployment = "deployment/" + db["deployment"]
        for target, name in (("deployment/inference", "inference"), (deployment, db["container"])):
            spec = json.loads(self.kubectl("get", target, "-o", "json"))["spec"]["template"]["spec"]
            container = next(c for c in spec["containers"] if c["name"] == name)
            for key in db["keys"]:
                env = next(item for item in container["env"] if item["name"] == key)
                ref = env["valueFrom"]["secretKeyRef"]
                self.assertEqual((ref["name"], ref["key"]), ("inference-db", key))

        command = ["exec", deployment, "-c", db["container"], "--"]

        def verify(stage):
            result = self.infer(body)
            output = next(item for item in result["outputs"] if item["name"] == db["output"])
            self.assertEqual(output["shape"], [1, len(db[stage])])
            np.testing.assert_allclose(output["data"], db[stage], rtol=1e-5, atol=1e-6, err_msg=stage)
            print(f"Redis {stage}: {output['name']} {output['data']}", flush=True)

        self.assertNotEqual(db["before"], db["after"])
        verify("before")
        self.addCleanup(self.kubectl, *command, "sh", "-c", 'REDISCLI_AUTH="$REDIS_PASSWORD" redis-cli SET brightness 1')
        self.assertEqual(self.kubectl(*command, *db["mutate"]), "OK")
        verify("after")


@unittest.skipUnless(RUN_KIND_DB_TESTS and CONTEXT, "set RUN_KIND_DB_TESTS=1 and KIND_CONTEXT to run disposable-kind checks")
class PostgresRecoveryTest(KindInferenceTest):
    def sql(self, statement):
        return self.kubectl(
            "exec", "deployment/inference-db", "--", "psql", "-U", "inference",
            "-d", "inference", "-At", "-c", statement,
        )

    def wait_for_inference(self, expected):
        deadline = time.monotonic() + 60
        last_error = None
        while time.monotonic() < deadline:
            try:
                if self.infer() == expected:
                    return
            except Exception as exc:
                last_error = exc
            time.sleep(1)
        self.fail(f"inference did not recover within 60s; last error: {last_error}")

    def set_brightness(self, value):
        self.sql(f"UPDATE image_features SET value = {value} WHERE name = 'brightness'")

    def test_inference_recovers_after_database_rollout_restart(self):
        self.set_brightness(1)
        self.addCleanup(self.set_brightness, 1)
        before = self.infer()
        self.kubectl("rollout", "restart", "deployment/inference-db")
        self.kubectl("rollout", "status", "deployment/inference-db", "--timeout=180s")
        self.wait_for_inference(before)

    def test_feature_survives_postgres_pod_recreation_on_pvc(self):
        old_pod = self.kubectl("get", "pods", "-l", "app=inference-db", "-o", "jsonpath={.items[0].metadata.name}")
        pod_json = json.loads(self.kubectl("get", "pod", old_pod, "-o", "json"))
        mounts = pod_json["spec"]["containers"][0].get("volumeMounts", [])
        claim_volumes = [v for v in pod_json["spec"].get("volumes", []) if "persistentVolumeClaim" in v]
        self.assertTrue(claim_volumes, "inference-db pod must mount a PVC for durable PostgreSQL data")
        self.assertTrue(
            any(m["name"] == v["name"] and m["mountPath"] == "/var/lib/postgresql/data"
                for m in mounts for v in claim_volumes),
            "PostgreSQL data directory must be backed by the PVC",
        )
        self.set_brightness(2)
        self.addCleanup(self.set_brightness, 1)
        before = self.infer()
        self.kubectl("delete", "pod", old_pod, "--wait=true")
        self.kubectl("rollout", "status", "deployment/inference-db", "--timeout=180s")
        new_pod = self.kubectl("get", "pods", "-l", "app=inference-db", "-o", "jsonpath={.items[0].metadata.name}")
        self.assertNotEqual(new_pod, old_pod)
        self.assertEqual(float(self.sql("SELECT value FROM image_features WHERE name='brightness'")), 2.0)
        self.wait_for_inference(before)


if __name__ == "__main__":
    unittest.main()
