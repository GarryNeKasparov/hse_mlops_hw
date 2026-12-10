# Local inference load check

- Image: `inference:local`, current source and `request.json`.
- Runtime: one Uvicorn worker, process niceness 15; requests sent sequentially.
- Workload: 100 HTTP POST requests to `/v2/models/mnist-8/infer`.
- Result: 100 successful responses, 0 errors; mean latency 2.60 ms, p95 3.00 ms.
- Scope: local sequential check only; it does not establish Kubernetes capacity or concurrent throughput.

## Kubernetes HPA check

- Cluster: local single-node kind v1.37.0, node limited to 2 CPU and 4 GiB RAM.
- Workload: 8 concurrent clients in a pod limited to 250m CPU and 256 MiB, sending inference requests for 90 seconds.
- Result: 33,614 successful requests, 0 errors; HPA raised inference from 2 to 3 Ready replicas at 275% CPU utilization against its 70% target.
- Scale-down: after load removal and the default stabilization window, HPA returned the Deployment to 2 Ready replicas.
- Scope: local kind only; this does not establish behavior on a production cluster.
