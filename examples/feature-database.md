# Feature database check

Use a disposable cluster prepared as described in [Kubernetes verification](../reports/kubernetes.md). Open a port-forward to the inference Service:

```sh
kubectl --context kind-mlops port-forward service/inference 8000:8000
```

Run the following in a second terminal. The DB pod receives its credentials through the generated or externally supplied Secret. Its local SQL client changes the feature, and the same request is sent twice.

```sh
kubectl --context kind-mlops exec deployment/inference-db -- psql -U inference -d inference -c "UPDATE image_features SET value = 1 WHERE name = 'brightness'"
curl -fsS -H 'Content-Type: application/json' --data @request.json http://127.0.0.1:8000/v2/models/mnist-8/infer > /tmp/brightness-1.json
kubectl --context kind-mlops exec deployment/inference-db -- psql -U inference -d inference -c "UPDATE image_features SET value = 2 WHERE name = 'brightness'"
curl -fsS -H 'Content-Type: application/json' --data @request.json http://127.0.0.1:8000/v2/models/mnist-8/infer > /tmp/brightness-2.json
kubectl --context kind-mlops exec deployment/inference-db -- psql -U inference -d inference -c "UPDATE image_features SET value = 1 WHERE name = 'brightness'"
```

Compute the maximum absolute difference in the two vectors:

```sh
python -c 'import json; a,b=[json.load(open(f"/tmp/brightness-{i}.json"))["outputs"][0]["data"] for i in (1,2)]; print(max(abs(x-y) for x,y in zip(a,b)))'
```

## Observed outputs

On 2026-12-22, a local HTTP ASGI check executed the actual ONNX model while mocking only the PostgreSQL query result. For the input in `request.json`, the logits were:

| Brightness | Logits (FP32, rounded to six decimals) |
|---|---|
| 1 | [-1.046581, 8.114905, 2.312693, -1.825696, -0.242244, -2.165032, -4.714209, -2.437342, -1.880420, -5.613588] |
| 2 | [-3.321486, 18.370533, 4.365622, -4.645924, 0.549132, -4.076357, -10.708885, -5.382858, -5.242815, -12.013756] |

Maximum absolute difference: 10.255628. The same difference was confirmed using real PostgreSQL and the released v2 image in the [successful kind verification](https://github.com/GarryNeKasparov/hse_mlops_hw/actions/runs/51098257298). The actual Service responses are preserved as [brightness 1](../reports/evidence-v2/brightness-1.json) and [brightness 2](../reports/evidence-v2/brightness-2.json). The [database recovery tests](../reports/evidence-v2/database-tests.txt) also passed. Missing or nonfinite features and unavailable configured databases return an HTTP 503 error.
