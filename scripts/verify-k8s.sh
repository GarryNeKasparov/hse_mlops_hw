#!/usr/bin/env bash
set -euo pipefail

root="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
context="${KIND_CONTEXT:?Select a disposable kind context with KIND_CONTEXT}"
[[ "$context" == kind-* ]] || { echo "A disposable kind context is required" >&2; exit 2; }
k=(kubectl --context "$context" -n default)
image=ghcr.io/garrynekasparov/hse_mlops_hw
version="${RELEASE_VERSION:-v2}"
evidence="${1:-/tmp/inference-k8s-evidence}"
mkdir -p "$evidence"

# All mutations below are for the explicitly selected disposable test cluster.
"${k[@]}" run audit-client --image="$image:$version" --restart=Never \
  --overrides='{"spec":{"containers":[{"name":"audit-client","image":"'"$image:$version"'","command":["sleep","1800"],"resources":{"requests":{"cpu":"100m","memory":"64Mi"},"limits":{"cpu":"500m","memory":"256Mi"}}}]}}' \
  --command -- sleep 1800
trap '"${k[@]}" delete pod audit-client --ignore-not-found --wait=false >/dev/null' EXIT
"${k[@]}" wait --for=condition=Ready pod/audit-client --timeout=180s
"${k[@]}" exec -i audit-client -- sh -c 'cat > /tmp/load_test.py' < "$root/load_test.py"
"${k[@]}" exec -i audit-client -- sh -c 'cat > /tmp/request.json' < "$root/request.json"

infer() {
  "${k[@]}" exec audit-client -- python -c '
import json, sys, time, urllib.request
name, version = sys.argv[1:]
url = "http://inference:8000/v2/models/" + name
body = open("/tmp/request.json", "rb").read()
request = urllib.request.Request(url + "/versions/" + version + "/infer", body, {"Content-Type": "application/json"})
deadline = time.monotonic() + 30
while True:
    try:
        with urllib.request.urlopen(url, timeout=5) as response:
            metadata = json.load(response)
        assert metadata["name"] == name and metadata["versions"] == [version], metadata
        with urllib.request.urlopen(request, timeout=5) as response:
            result = json.load(response)
        assert result["model_name"] == name and result["model_version"] == version
        assert result["outputs"][0]["shape"] == [1, 10] and len(result["outputs"][0]["data"]) == 10
    except (OSError, AssertionError, ValueError, KeyError):
        if time.monotonic() >= deadline:
            raise
        time.sleep(1)
    else:
        print(json.dumps(result))
        break
' "$1" "$2"
}

rollout() {
  "${k[@]}" rollout status deployment/inference --timeout=180s
}

active_pods() {
  "${k[@]}" get pods -l app=inference -o json | python -c '
import json, sys
for pod in json.load(sys.stdin)["items"]:
    if not pod["metadata"].get("deletionTimestamp") and any(
        condition["type"] == "Ready" and condition["status"] == "True"
        for condition in pod["status"].get("conditions", [])
    ):
        print(pod["metadata"]["name"])
'
}

wait_replicas() {
  local expected="$1" timeout="$2" started="$SECONDS"
  while (( SECONDS - started < timeout )); do
    date -u +%FT%TZ
    "${k[@]}" get hpa inference
    "${k[@]}" get deployment inference
    if [[ "$("${k[@]}" get deployment inference -o jsonpath='{.spec.replicas}/{.status.readyReplicas}/{.status.availableReplicas}')" == "$expected/$expected/$expected" ]] &&
      [[ "$(active_pods | wc -l)" -eq "$expected" ]]; then
      return
    fi
    sleep 10
  done
  echo "Timed out waiting for $expected Ready replicas" >&2
  return 1
}

check_model_hashes() {
  local pods digest pod
  mapfile -t pods < <(active_pods)
  [[ "${#pods[@]}" -eq 2 ]] || { echo "Expected two Ready inference pods" >&2; return 1; }
  for pod in "${pods[@]}"; do
    digest="$("${k[@]}" exec "$pod" -c inference -- sha256sum /models/model.onnx)" || return 1
    [[ "${digest%% *}" == "$expected_hash" ]] || { echo "Model checksum mismatch in $pod" >&2; return 1; }
    echo "$pod $digest"
  done
}

sql() {
  "${k[@]}" exec deployment/inference-db -- psql -U inference -d inference -At -c "$1"
}

wait_replicas 2 120
"${k[@]}" get pods,svc,pvc,jobs,hpa | tee "$evidence/resources-before.txt"
infer mnist-8 "$version" | tee "$evidence/initial.json"

# ConfigMap changes require a pod restart.
"${k[@]}" patch configmap inference-config --type merge -p '{"data":{"MODEL_NAME":"mnist-audit"}}'
"${k[@]}" rollout restart deployment/inference
rollout
infer mnist-audit "$version" | tee "$evidence/configmap.json"
"${k[@]}" patch configmap inference-config --type merge -p '{"data":{"MODEL_NAME":"mnist-8"}}'
"${k[@]}" rollout restart deployment/inference
rollout
wait_replicas 2 120

# Two replicas share the same model, and a replacement pod reuses it.
job_uid="$("${k[@]}" get job model-download -o jsonpath='{.metadata.uid}')"
expected_hash="$(cut -d ' ' -f1 "$root/model.sha256")"
check_model_hashes | tee "$evidence/model-before.txt"
pod="$(active_pods | head -n 1)"
"${k[@]}" delete pod "$pod" --wait=true
wait_replicas 2 180
[[ "$("${k[@]}" get job model-download -o jsonpath='{.metadata.uid}')" == "$job_uid" ]]
check_model_hashes | tee "$evidence/model-after.txt"
infer mnist-8 "$version" >/dev/null

# PostgreSQL features affect the same request; the recovery tests exercise port-forward and persistence.
sql "UPDATE image_features SET value = 1 WHERE name = 'brightness'"
infer mnist-8 "$version" > "$evidence/brightness-1.json"
sql "UPDATE image_features SET value = 2 WHERE name = 'brightness'"
infer mnist-8 "$version" > "$evidence/brightness-2.json"
sql "UPDATE image_features SET value = 1 WHERE name = 'brightness'"
python - "$evidence" <<'PY'
import json, pathlib, sys
root = pathlib.Path(sys.argv[1])
a, b = [json.loads((root / f"brightness-{i}.json").read_text())["outputs"][0]["data"] for i in (1, 2)]
difference = max(abs(x - y) for x, y in zip(a, b))
assert difference > 0
print("brightness max absolute logit difference:", difference)
PY
(cd "$root"; RUN_KIND_DB_TESTS=1 KIND_NAMESPACE=default python -m unittest discover -s tests -p test_database_kind.py -v) 2>&1 | tee "$evidence/database-tests.txt"

# Versioned rollout and rollback against publicly published images.
"${k[@]}" set image deployment/inference inference="$image:v1"
rollout
infer mnist-8 v1 | tee "$evidence/version-v1.json"
"${k[@]}" set image deployment/inference inference="$image:$version"
rollout
infer mnist-8 "$version" | tee "$evidence/version-upgrade.json"
"${k[@]}" rollout undo deployment/inference
rollout
infer mnist-8 v1 | tee "$evidence/version-rollback.json"
"${k[@]}" set image deployment/inference inference="$image:$version"
rollout

# Run real service traffic from another Pod and observe both HPA transitions.
"${k[@]}" exec audit-client -- python /tmp/load_test.py --url http://inference:8000 \
  --clients 16 --duration 90 --expect-version "$version" --output /tmp/hpa-load.json > "$evidence/hpa-load-summary.json" &
load_pid=$!
wait_replicas 3 100 | tee "$evidence/hpa-up.txt"
wait "$load_pid"
"${k[@]}" exec audit-client -- cat /tmp/hpa-load.json > "$evidence/hpa-load.json"
wait_replicas 2 420 | tee "$evidence/hpa-down.txt"
"${k[@]}" get pods,svc,pvc,jobs,hpa | tee "$evidence/resources-after.txt"
