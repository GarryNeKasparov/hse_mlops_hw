# Inference load test — homework 1

## Published hw1 image, GitHub Actions

The [successful CI run](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51154096556) on commit `e48b2e6` pulled the public `ghcr.io/garrynekasparov/hse_mlops_hw:hw1` image and ran it with 1 CPU and 2 GiB RAM. Both workloads validated model metadata, version and inference responses.

| Clients | Requests | Successful | Errors | Mean, ms | P95, ms | Successful requests/s |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 100 | 100 | 0 | 7.17 | 7.49 | 139.15 |
| 8 | 400 | 400 | 0 | 60.34 | 66.07 | 131.51 |

Raw measurements: [sequential](hw1-standalone-sequential.json), [concurrent](hw1-standalone-concurrent.json).

Reproduce by starting the published image, then running the load script:

```sh
docker run --rm --cpus=1 --memory=2g -p 8000:8000 ghcr.io/garrynekasparov/hse_mlops_hw:hw1
# In another terminal:
python load_test.py --requests 100 --expect-version hw1
python load_test.py --clients 8 --requests 400 --expect-version hw1
```

# Archived measurements before splitting the homework branches


## Release v2 candidate, local HTTP

Date: 2026-12-22. Standalone Uvicorn, one worker, Python 3.14.4, model version `v2`, PostgreSQL disabled, localhost. No container or Kubernetes resource limits were applied in this run.

Input: `request.json`, SHA256 `e7379a6552c47800dcf6f3b0542cdcef2c5ca757bdee43517d3894131d7f3950`.
Model: `model.onnx`, SHA256 `2f06e72de813a8635c9bc0397ac447a601bdbfa7df4bebc278723b958831c9bf`.
Source: `app.py` SHA256 `a09638d7e54f434b7c5a95590464b2a4278f20d941dbae51b6645d71916155ee`.

| Clients | Requests | Successful | Errors | Mean, ms | P95, ms | Successful requests/s |
|---:|---:|---:|---:|---:|---:|---:|
| 1 | 100 | 100 | 0 | 2.63 | 2.95 | 378.97 |
| 8 | 400 | 400 | 0 | 23.77 | 26.04 | 333.22 |

Raw per-request timings and errors: [sequential](load-v2-sequential.json), [concurrent](load-v2-concurrent.json). P95 uses nearest rank and only successful requests. All HTTP or response-contract errors count as failed requests and make the scenario exit nonzero.

Reproduction from the repository root, using the installed dependencies:

```sh
MODEL_VERSION=v2 uvicorn app:app --host 127.0.0.1 --port 8000 --workers 1
# In another terminal:
python load_test.py --requests 100 --expect-version v2 --output /tmp/sequential.json
python load_test.py --clients 8 --requests 400 --expect-version v2 --output /tmp/concurrent.json
```

The versioned [release workflow](../.github/workflows/publish.yml) also runs these workloads on the public image limited to 1 CPU / 2 GiB and uploads per-request measurements as the `hw1-verification` artifact.

## Published v2, GitHub Actions

The [successful release verification](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098257298) used the anonymous GHCR image `v2` (OCI index digest `sha256:33f9a04e7616bdc46ab779b7365e7076d10e8e8e6da80eed2bd7bd8163f064b1`). The standalone container was limited to 1 CPU and 2 GiB. This is historical standalone evidence from the shared service before the homework branches were split.

| Environment | Clients | Requests | Successful | Errors | Mean, ms | P95, ms | Successful requests/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| CI standalone | 1 | 100 | 100 | 0 | 4.65 | 4.78 | 213.48 |
| CI standalone | 8 | 400 | 400 | 0 | 38.35 | 44.62 | 206.88 |




Historical raw data: [standalone sequential](evidence-v2/standalone-sequential.json), [standalone concurrent](evidence-v2/standalone-concurrent.json).
