import os
import re
import shutil
import subprocess
import tempfile
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
MANIFEST = ROOT / "deploy/local/base/inference.yaml"
SCRIPT = ROOT / "scripts/local-k8s.sh"


class DeploymentSafetyTest(unittest.TestCase):
    def test_postgres_password_is_not_committed_as_a_default(self):
        source = "\n".join(
            path.read_text()
            for directory in (ROOT / "k8s", ROOT / "deploy/local")
            for path in directory.rglob("*.yaml")
        )
        # Fail on any literal password value in the checked-in Kubernetes config.
        self.assertIsNone(re.search(r"(?m)^\s*POSTGRES_PASSWORD:\s*\S+", source))
        self.assertIsNone(re.search(r"postgres(?:ql)?://[^\s:@]+:[^\s@]+@", source))

    def test_database_uses_a_persistent_volume_and_secret_reference(self):
        source = MANIFEST.read_text()
        self.assertIn("name: inference-db-data", source)
        self.assertIn("claimName: inference-db-data", source)
        self.assertIn("mountPath: /var/lib/postgresql/data", source)
        self.assertIn("value: /var/lib/postgresql/data/pgdata", source)
        self.assertIn("type: Recreate", source)
        self.assertIn("pg_isready", source)
        self.assertIn("secretRef: {name: inference-db}", source)
        self.assertIn("secretKeyRef: {name: inference-db, key: DATABASE_URL}", source)

    def test_local_pvcs_are_explicitly_bound_to_separate_static_volumes(self):
        pv = (ROOT / "deploy/local/inference-data-pv.yaml").read_text()
        overlay = (ROOT / "deploy/local/kustomization.yaml").read_text()
        for name in ("inference-data", "inference-db-data"):
            self.assertIn(f"name: {name}-local", pv)
            self.assertIn(f"name: {name}", pv)
            self.assertIn(f"value: {name}-local", overlay)

    def test_model_copy_publishes_only_a_complete_file(self):
        source = MANIFEST.read_text()
        self.assertRegex(source, r"cp\s+/app/model\.onnx\s+/models/[^\s;]+\.tmp")
        self.assertRegex(source, r"mv(?:\s+-f)?\s+/models/[^\s;]+\.tmp\s+/models/model\.onnx")

    def test_local_up_restarts_inference_after_model_job_finishes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "scripts").mkdir()
            (root / "deploy/local").mkdir(parents=True)
            (root / ".local/bin").mkdir(parents=True)
            shutil.copy(SCRIPT, root / "scripts/local-k8s.sh")
            (root / "deploy/local/kind.yaml").touch()
            (root / "deploy/local").joinpath("kustomization.yaml").touch()
            (root / ".local/bin/kind").write_text(
                "#!/bin/sh\n"
                "case \"$1\" in get) echo mlops;; esac\n"
                "exit 0\n"
            )
            (root / ".local/bin/kind").chmod(0o755)
            bindir = root / "bin"
            bindir.mkdir()
            log = root / "commands.log"
            for name, body in {
                "docker": 'echo "docker $*" >> "$COMMAND_LOG"\nexit 0\n',
                "kubectl": (
                    'echo "kubectl $*" >> "$COMMAND_LOG"\n'
                    'case "$*" in *"get secret inference-db"*) exit 1;; esac\n'
                    'exit 0\n'
                ),
                "openssl": 'echo "openssl $*" >> "$COMMAND_LOG"\necho "0123456789abcdef0123456789abcdef0123456789abcdef"\n',
            }.items():
                command = bindir / name
                command.write_text(f"#!/bin/sh\n{body}")
                command.chmod(0o755)

            env = os.environ | {"PATH": f"{bindir}:{os.environ['PATH']}", "COMMAND_LOG": str(log)}
            subprocess.run(
                ["bash", str(root / "scripts/local-k8s.sh"), "up"],
                env=env,
                check=True,
                capture_output=True,
                text=True,
            )
            commands = log.read_text().splitlines()
            self.assertIn("openssl rand -hex 24", commands)
            secret_create = next(i for i, line in enumerate(commands) if "create secret generic inference-db" in line)
            job_wait = next(i for i, line in enumerate(commands) if "wait --for=condition=complete job/model-download" in line)
            restart = next(i for i, line in enumerate(commands) if "rollout restart deployment/inference" in line)
            ready = next(i for i, line in enumerate(commands) if re.search(r"rollout status deployment/inference(?:\s|$)", line))
            self.assertLess(secret_create, job_wait)
            self.assertLess(job_wait, restart)
            self.assertLess(restart, ready)


if __name__ == "__main__":
    unittest.main()
