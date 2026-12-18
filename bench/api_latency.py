"""Latency of the main REST endpoints against a local Neo4j.

    uvicorn kg.api:app --port 8000      (in another terminal)
    python -m bench.api_latency --n 200

Each endpoint is called n times after 10 warm-up calls; we report median, 95th
percentile and maximum wall-clock time measured by the HTTP client.
"""
from __future__ import annotations

import argparse
import json
import statistics
import time
from pathlib import Path

import httpx

ENDPOINTS = [
    ("GET", "/lines/L1/assets?as_of=2026-12-05", None),
    ("GET", "/machines/P-201?as_of=2026-12-10", None),
    ("GET", "/kpis/L2.OEE/lineage?as_of=2026-12-10", None),
    ("GET", "/kpis/P-201.OEE/values", None),
    ("GET", "/values/P-201.OEE@2026-12-09/provenance", None),
    ("GET", "/data-quality", None),
    ("POST", "/assistant/ask", {"question": "Which machine has the lowest OEE?"}),
]


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--n", type=int, default=200)
    ap.add_argument("--base", default="http://127.0.0.1:8000")
    args = ap.parse_args()
    res = {}
    with httpx.Client(base_url=args.base, timeout=30) as c:
        for method, path, body in ENDPOINTS:
            for _ in range(10):
                c.request(method, path, json=body)
            times = []
            for _ in range(args.n):
                t = time.perf_counter()
                r = c.request(method, path, json=body)
                times.append((time.perf_counter() - t) * 1000)
                r.raise_for_status()
            times.sort()
            res[f"{method} {path.split('?')[0]}"] = {
                "n": args.n, "median_ms": round(statistics.median(times), 2),
                "p95_ms": round(times[int(0.95 * len(times)) - 1], 2), "max_ms": round(times[-1], 2)}
            print(f"{method:4s} {path:45s} median {res[f'{method} ' + path.split('?')[0]]['median_ms']:7.2f} ms  "
                  f"p95 {res[f'{method} ' + path.split('?')[0]]['p95_ms']:7.2f} ms")
    Path("results").mkdir(exist_ok=True)
    Path("results/api_latency.json").write_text(json.dumps(res, indent=1))


if __name__ == "__main__":
    main()
