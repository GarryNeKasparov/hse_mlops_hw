import json
import statistics
import time
import urllib.request

url = __import__('os').environ.get('INFERENCE_URL', 'http://127.0.0.1:8000')
payload = json.load(open('request.json'))
samples = []
errors = 0
for _ in range(100):
    start = time.perf_counter()
    try:
        req = urllib.request.Request(url + '/v2/models/mnist-8/infer', json.dumps(payload).encode(), {'Content-Type': 'application/json'})
        with urllib.request.urlopen(req, timeout=10) as response:
            response.read()
        samples.append((time.perf_counter() - start) * 1000)
    except Exception:
        errors += 1
if samples:
    print(f'requests=100 successes={len(samples)} errors={errors} mean_ms={statistics.mean(samples):.2f} p95_ms={sorted(samples)[int(len(samples) * 0.95) - 1]:.2f}')
else:
    print(f'requests=100 successes=0 errors={errors}')
    raise SystemExit(1)
