# Inference load test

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

The versioned [release workflow](../.github/workflows/publish.yml) also runs these workloads on the public image limited to 1 CPU / 2 GiB and uploads per-request measurements as the `release-verification` artifact.

## Published v2, GitHub Actions

The [successful release verification](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098257298) used the anonymous GHCR image `v2` (OCI index digest `sha256:33f9a04e7616bdc46ab779b7365e7076d10e8e8e6da80eed2bd7bd8163f064b1`). The standalone container was limited to 1 CPU and 2 GiB. The kind node was limited to 2 CPU and 4 GiB, and the in-cluster load client to 500m CPU and 256 MiB.

| Environment | Clients | Requests | Successful | Errors | Mean, ms | P95, ms | Successful requests/s |
|---|---:|---:|---:|---:|---:|---:|---:|
| CI standalone | 1 | 100 | 100 | 0 | 4.65 | 4.78 | 213.48 |
| CI standalone | 8 | 400 | 400 | 0 | 38.35 | 44.62 | 206.88 |
| CI kind / HPA, 90 s | 16 | 21,672 | 21,672 | 0 | 66.46 | 127.95 | 240.67 |

Preserved raw data: [standalone sequential](evidence-v2/standalone-sequential.json), [standalone concurrent](evidence-v2/standalone-concurrent.json), [HPA load summary](evidence-v2/hpa-load-summary.json), [HPA per-request samples](evidence-v2/hpa-load.json.gz) (gzip-compressed JSON). The request counts, mean and P95 were independently recomputed from these samples. HPA transition observations are in the [Kubernetes report](kubernetes.md).

Complete workflow evidence: [release-verification artifact](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098257298/artifacts/17562949175).

## Historical container and HPA checks (2026-12-10/11)

The earlier local image `inference:local` returned 100/100 successful sequential requests (mean 2.60 ms, p95 3.00 ms). There is no retained raw measurement file for that run.

In a single-node kind v1.37.0 cluster limited to 2 CPU / 4 GiB, eight clients in a pod limited to 250m CPU and 256 MiB submitted 33,614 requests in 90 seconds, with zero reported errors. HPA went from 2 to 3 Ready inference replicas at 275% CPU relative to a 70% target and decreased to 2 after its stabilization period. The original observation is recorded in the local issue tracker. Raw transition logs were not retained.

The [Kubernetes check](kubernetes.md) repeated scale-up and scale-down successfully on the published v2 image and saved raw measurements and HPA snapshots. Local and kind measurements describe the tested environments only.
