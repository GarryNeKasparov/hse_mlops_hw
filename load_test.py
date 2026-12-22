import argparse
import concurrent.futures
import json
import math
import os
import statistics
import time
import urllib.request
from pathlib import Path


def main():
    parser = argparse.ArgumentParser(description="Exercise the MNIST inference HTTP contract under load")
    parser.add_argument("--url", default=os.environ.get("INFERENCE_URL", "http://127.0.0.1:8000"))
    parser.add_argument("--model", default="mnist-8")
    parser.add_argument("--clients", type=int, default=1)
    workload = parser.add_mutually_exclusive_group()
    workload.add_argument("--requests", type=int)
    workload.add_argument("--duration", type=float)
    parser.add_argument("--expect-version")
    parser.add_argument("--output", type=Path)
    args = parser.parse_args()
    if args.clients < 1 or (args.requests is not None and args.requests < 1) or (
        args.duration is not None and (not math.isfinite(args.duration) or args.duration <= 0)
    ):
        parser.error("clients, requests and duration must be positive")
    count = args.requests if args.requests is not None else (100 if args.duration is None else None)
    url = f"{args.url.rstrip('/')}/v2/models/{args.model}"
    payload = (Path(__file__).with_name("request.json")).read_bytes()
    with urllib.request.urlopen(url, timeout=10) as response:
        metadata = json.load(response)
    version = args.expect_version or metadata["versions"][0]
    if version not in metadata["versions"] or metadata["name"] != args.model:
        raise SystemExit("unexpected model metadata")

    started = time.perf_counter()
    deadline = started + args.duration if args.duration else None

    def worker(index):
        samples = []
        number = index
        while (number < count if count is not None else time.perf_counter() < deadline):
            start = time.perf_counter()
            error = None
            try:
                request = urllib.request.Request(url + "/infer", payload, {"Content-Type": "application/json"})
                with urllib.request.urlopen(request, timeout=10) as response:
                    result = json.load(response)
                    output = result["outputs"][0]
                    if (result["model_name"], result["model_version"]) != (args.model, version):
                        raise ValueError("unexpected inference model or version")
                    if (len(result["outputs"]) != 1 or output["name"] != "Plus214_Output_0"
                            or output["datatype"] != "FP32" or output["shape"] != [1, 10]
                            or len(output["data"]) != 10
                            or any(type(value) not in (int, float) or not math.isfinite(value)
                                   for value in output["data"])):
                        raise ValueError("unexpected inference output")
            except Exception as exc:
                error = f"{type(exc).__name__}: {exc}"
            samples.append({"elapsed_ms": (time.perf_counter() - start) * 1000, "error": error})
            number += args.clients
        return samples

    with concurrent.futures.ThreadPoolExecutor(max_workers=args.clients) as executor:
        samples = [sample for worker_samples in executor.map(worker, range(args.clients))
                   for sample in worker_samples]
    elapsed = time.perf_counter() - started
    successes = sorted(sample["elapsed_ms"] for sample in samples if sample["error"] is None)
    summary = {
        "model": args.model, "model_version": version, "clients": args.clients,
        "requests": len(samples), "successes": len(successes), "errors": len(samples) - len(successes),
        "elapsed_seconds": elapsed, "rps": len(successes) / elapsed,
        "mean_ms": statistics.mean(successes) if successes else None,
        "p95_ms": successes[math.ceil(0.95 * len(successes)) - 1] if successes else None,
    }
    print(json.dumps(summary, indent=2))
    if args.output:
        args.output.write_text(json.dumps({"summary": summary, "samples": samples}) + "\n")
    return int(not successes or summary["errors"] > 0)


if __name__ == "__main__":
    raise SystemExit(main())
