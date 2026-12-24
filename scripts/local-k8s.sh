#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
kind_bin="$root/.local/bin/kind"
cluster=mlops
context="kind-$cluster"
action="${1:-up}"
release_image="${INFERENCE_IMAGE:-}"

if [[ ! -x "$kind_bin" ]]; then
  mkdir -p "$(dirname "$kind_bin")"
  curl -fL --retry 2 -o "$kind_bin" https://kind.sigs.k8s.io/dl/v0.33.0/kind-linux-amd64
  chmod +x "$kind_bin"
fi

if [[ "$action" == *-hw2 ]]; then
  cluster=mlops-hw2
  context="kind-$cluster"
fi

case "$action" in
  down|down-hw2)
    "$kind_bin" delete cluster --name "$cluster"
    exit
    ;;
  status)
    kubectl --context "$context" get pods,services,hpa,pvc,jobs,pv
    exit
    ;;
  up) ;;
  up-hw2)
    : "${INFERENCE_IMAGE:?Select the published HW2 image}"
    [[ "$release_image" =~ ^ghcr\.io/[a-z0-9._/-]+(:[[:alnum:]_.-]+|@sha256:[a-f0-9]{64})$ ]] || {
      echo "Expected a tagged GHCR image or digest" >&2
      exit 2
    }
    ;;
  *)
    echo "usage: $0 [up|status|down|up-hw2|down-hw2]" >&2
    exit 2
    ;;
esac

if ! "$kind_bin" get clusters | grep -qx "$cluster"; then
  nice -n 15 "$kind_bin" create cluster --name "$cluster" --config "$root/deploy/local/kind.yaml"
fi

docker update --cpus=2 --memory=4g --memory-swap=4g "$cluster-control-plane" >/dev/null
if [[ "$action" == up-hw2 ]]; then
  k=(kubectl --context "$context" -n hw2)
  "${k[@]}" create namespace hw2
  sed -E "s|image: ghcr.io/[^ ]+$|image: $release_image|" "$root/k8s/inference.yaml" |
    "${k[@]}" apply -f -
  "${k[@]}" rollout status deployment/inference-db --timeout=180s
  "${k[@]}" wait --for=condition=complete job/model-download --timeout=180s
  "${k[@]}" rollout status deployment/inference --timeout=180s
  exit
fi
if [[ -z "$release_image" ]]; then
  nice -n 15 docker buildx build \
    --resource cpu-quota=50000 --resource memory=2g --sbom=true --load \
    --build-arg APP_VERSION=local --tag inference:local "$root"
  "$kind_bin" load docker-image inference:local --name "$cluster"
fi
if ! kubectl --context "$context" get secret inference-db >/dev/null 2>&1; then
  password="$(openssl rand -hex 24)"
  kubectl --context "$context" create secret generic inference-db \
    --from-literal=POSTGRES_USER=inference \
    --from-literal=POSTGRES_PASSWORD="$password" \
    --from-literal=POSTGRES_DB=inference \
    --from-literal=DATABASE_URL="postgresql://inference:$password@inference-db:5432/inference" \
    --dry-run=client -o yaml | kubectl --context "$context" apply -f -
fi
kubectl --context "$context" delete job model-download --ignore-not-found
if [[ -n "$release_image" ]]; then
  kubectl --context "$context" kustomize "$root/deploy/local" |
    sed "s|image: inference:local$|image: $release_image|" |
    kubectl --context "$context" apply -f -
else
  kubectl --context "$context" apply -k "$root/deploy/local"
fi
kubectl --context "$context" -n kube-system rollout status deployment/metrics-server --timeout=180s
kubectl --context "$context" rollout status deployment/inference-db --timeout=180s
kubectl --context "$context" wait --for=condition=complete job/model-download --timeout=180s
kubectl --context "$context" rollout restart deployment/inference
kubectl --context "$context" rollout status deployment/inference --timeout=180s
