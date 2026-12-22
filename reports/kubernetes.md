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

## Historical evidence

Earlier kind checks recorded on 2026-12-10/11 in the local issue tracker reported successful ConfigMap renaming, shared PVC reuse, Pod replacement, port-forward, internal Service inference, v1/v2 rollout and undo, exercise of HPA and feature updates. These notes describe that earlier deployment. The release workflow above verifies the actual published image versions independently.
