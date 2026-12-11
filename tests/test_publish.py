import re
import unittest
from pathlib import Path


class PublishWorkflowTest(unittest.TestCase):
    def test_suite_runs_before_image_push(self):
        workflow = (Path(__file__).resolve().parents[1] / ".github/workflows/publish.yml").read_text()
        publish = workflow.split("    steps:", 1)[1]
        before_push = publish.split("uses: docker/build-push-action@", 1)[0]
        self.assertRegex(before_push, re.compile(r"python -m unittest discover -s tests\b"))
