import os
import re
import unittest
from pathlib import Path


ROOT = Path(__file__).resolve().parents[1]
RELEASE_VERSION = os.getenv("RELEASE_VERSION", os.getenv("GITHUB_REF_NAME", ""))


@unittest.skipUnless(re.fullmatch(r"v[0-9][A-Za-z0-9._-]*", RELEASE_VERSION), "runs on versioned release refs")
class ReleaseConsistencyTest(unittest.TestCase):
    def test_release_build_uses_the_release_tag_for_app_version_and_image_tag(self):
        workflow = (ROOT / ".github/workflows/publish.yml").read_text()
        self.assertIn("build-args: APP_VERSION=${{ github.ref_name }}", workflow)
        self.assertIn("${{ steps.image.outputs.name }}:${{ github.ref_name }}", workflow)
        dockerfile = (ROOT / "Dockerfile").read_text()
        self.assertRegex(dockerfile, r"(?m)^ARG APP_VERSION=")
        self.assertRegex(dockerfile, r"(?m)^ENV MODEL_VERSION=\$APP_VERSION$")

    def test_production_model_job_and_service_use_the_same_release_image(self):
        manifest = (ROOT / "k8s/inference.yaml").read_text()
        image_refs = re.findall(r"(?m)^\s*image:\s*(ghcr\.io/[^\s]+)", manifest)
        app_images = [image for image in image_refs if image.startswith("ghcr.io/garrynekasparov/hse_mlops_hw:")]
        self.assertEqual(len(app_images), 2)
        self.assertEqual(app_images[0], app_images[1])
        config = (ROOT / "check.yaml").read_text()
        update = re.search(r"(?m)^updateImage:\s*(\S+)$", config).group(1)
        self.assertNotEqual(update, app_images[0])
        self.assertIn(f"ghcr.io/garrynekasparov/hse_mlops_hw:{RELEASE_VERSION}", [app_images[0], update])


if __name__ == "__main__":
    unittest.main()
