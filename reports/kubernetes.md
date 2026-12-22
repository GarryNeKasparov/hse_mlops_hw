# Kubernetes, rollout and HPA verification

A disposable single-node kind cluster is used with 2 CPU and 4 GiB RAM. Its overlay binds two separate hostPath PVs and installs metrics-server. The base manifests target an environment with a provisioner supporting a shared ReadWriteMany model volume, a ReadWriteOnce PostgreSQL volume and CPU metrics.

The released image is used by both the model-loading Job and inference Deployment. The Job verifies the copied ONNX hash before atomic publication. Inference replicas mount the model read-only and use a Secret representing independently generated PostgreSQL credentials.

## Reproduce the release check

Run on a disposable machine or cluster with Docker, kubectl, openssl, Python and the test requirements. The commands mutate and restart pods in the explicitly selected kind cluster.

```sh
export RELEASE_VERSION=v2
export INFERENCE_IMAGE=ghcr.io/garrynekasparov/hse_mlops_hw:v2
export KIND_CONTEXT=kind-mlops
scripts/local-k8s.sh up
scripts/verify-k8s.sh /tmp/inference-k8s-evidence
```

The [verification script](../scripts/verify-k8s.sh) fails on any unsuccessful check:

- Model loading Job completes, both replicas are Ready and reachable from a separate Pod.
- ConfigMap renaming is visible in metadata and versioned inference after restarting the Deployment.
- Both replicas have the expected ONNX checksum. Deleting a replica restores two Ready replicas and preserves the existing Job UID and checksum.
- The same image request is evaluated with two PostgreSQL feature values. The recorded logits must differ.
- Port-forward and real PostgreSQL recovery and PVC persistence tests run.
- Rollout v1 → v2, rollback to v1 and restoration to v2 are verified using service responses.
- Sixteen concurrent clients send requests for 90 seconds from another Pod. HPA must reach 3 Ready replicas and then return to 2 during its normal stabilization period.

The release workflow uploads stdout, full feature and version responses, load samples, HPA observations, Kubernetes resource snapshots and events. See the run's `release-verification` artifact.

The same published version can be checked again without rebuilding its image:

```sh
gh workflow run publish.yml --ref main -f verify_version=v2
```

## Release v2: observed results (2026-12-22)

The [release verification workflow](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098257298) completed successfully, using deployment and test scripts from commit `4eb257395cbedeac69f1067857f3181ced8c72e0` and the public v2 container.

| Criterion | Observed result | Evidence |
|---|---|---|
| 2 replicas, Service and shared volume | Two Ready replicas, Job Complete, both PVCs Bound | [resources before](evidence-v2/resources-before.txt) |
| Service from another Pod | Successful versioned inference on v2 | [initial response](evidence-v2/initial.json) |
| ConfigMap | Name changed to mnist-audit, inference correct | [response](evidence-v2/configmap.json) |
| PVC reuse and recovery | Replacement Pod used the same SHA256; original Job UID unchanged | [before](evidence-v2/model-before.txt), [after](evidence-v2/model-after.txt) |
| Feature DB | Maximum absolute logit difference 10.255628 | [brightness 1](evidence-v2/brightness-1.json), [brightness 2](evidence-v2/brightness-2.json) |
| DB recovery, port-forward, storage persistence | 3 database tests passed, including 2 real kind integration tests | [test output](evidence-v2/database-tests.txt) |
| Versions and rollback | v1 → v2 → v1 confirmed; v2 restored before load | [v1](evidence-v2/version-v1.json), [upgrade](evidence-v2/version-upgrade.json), [rollback](evidence-v2/version-rollback.json) |
| HPA scale-up | 2/2 → 3/3 Ready, at 210% CPU utilization against 70% target | [observations](evidence-v2/hpa-up.txt) |
| HPA scale-down | 3/3 → 2/2 Ready after load removal | [observations](evidence-v2/hpa-down.txt), [final resources](evidence-v2/resources-after.txt) |

HPA observations in UTC: load started at 15:42:14; three replicas were Ready and Available at 15:42:44; the 90-second load finished at approximately 15:43:44 with 21,672 successful requests and zero errors. Two replicas were Ready and Available again at 15:49:08.

The HPA object can show the previous replica count until its next reconciliation. The script checks the Deployment's desired, Ready, Available and active Ready Pod counts directly. The observed workload, errors and latency are recorded in [load-test.md](load-test.md). Additional diagnostics and the complete original evidence are in the [workflow artifact](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098257298/artifacts/17562949175).

## Historical evidence

Earlier kind checks recorded on 2026-12-10/11 in the local issue tracker reported successful ConfigMap renaming, shared PVC reuse, Pod replacement, port-forward, internal Service inference, v1/v2 rollout and undo, exercise of HPA and feature updates. These notes describe that earlier deployment. The release workflow above verifies the actual published image versions independently.
