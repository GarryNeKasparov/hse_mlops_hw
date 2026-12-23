import re
import unittest
from pathlib import Path


class PublishWorkflowTest(unittest.TestCase):
    def test_suite_runs_before_image_push(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/publish.yml").read_text()
        publish = workflow.split("    steps:", 1)[1]
        before_push = publish.split("uses: docker/build-push-action@", 1)[0]
        self.assertRegex(before_push, re.compile(r"python -m unittest discover -s tests\b"))

    def test_multi_platform_build_and_inference(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/publish.yml").read_text()
        publish = workflow.split("  verify-release:", 1)[0]
        before_build, after_build = publish.split("uses: docker/build-push-action@", 1)
        self.assertIn("uses: docker/setup-qemu-action@", before_build)
        self.assertIn("uses: docker/setup-buildx-action@", before_build)
        self.assertIn("platforms: linux/amd64,linux/arm64", after_build)
        self.assertIn("platform: linux/amd64", after_build)
        self.assertIn("platform: linux/arm64", after_build)
        self.assertIn("runner: ubuntu-24.04-arm", after_build)
        self.assertIn('--platform "$PLATFORM"', after_build)
        self.assertIn("python3 load_test.py --requests 1", after_build)
