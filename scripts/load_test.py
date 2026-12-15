"""
SCOS Baseline / Load Testing Script (Async HTTPX)

Simulates N concurrent virtual users (default: 100) continuously sending
realistic mixed API requests for D seconds (default: 60s).

Reports:
  - Total requests, errors, error rate
  - Requests per second (RPS)
  - Response Time: Average, Min, Max, P50, P95, P99 (in ms)
  - Per-endpoint breakdown

Usage:
  python scripts/load_test.py --base-url http://127.0.0.1:8000 --users 100 --duration 60
"""

import argparse
import asyncio
import json
import random
import statistics
import time
from collections import defaultdict
from pathlib import Path
from typing import Dict, List, Optional, Tuple

import httpx


async def login_token(client: httpx.AsyncClient, email: str, password: str) -> Optional[str]:
    resp = await client.post(
        "/api/auth/login",
        data={"username": email, "password": password},
    )
    if resp.status_code == 200:
        return resp.json().get("access_token")
    return None


def percentile(sorted_vals: List[float], p: float) -> float:
    if not sorted_vals:
        return 0.0
    idx = int(round((p / 100.0) * (len(sorted_vals) - 1)))
    return sorted_vals[max(0, min(idx, len(sorted_vals) - 1))]


async def virtual_user(
    user_idx: int,
    client: httpx.AsyncClient,
    routes: List[Tuple[str, Dict[str, str]]],
    stop_at: float,
    latencies: List[float],
    per_endpoint: Dict[str, List[float]],
    status_counts: Dict[int, int],
    errors: List[str],
):
    rng = random.Random(user_idx + 1000)
    while time.perf_counter() < stop_at:
        path, headers = rng.choice(routes)
        t0 = time.perf_counter()
        try:
            resp = await client.get(path, headers=headers)
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(elapsed_ms)
            per_endpoint[path].append(elapsed_ms)
            status_counts[resp.status_code] = status_counts.get(resp.status_code, 0) + 1
        except Exception as exc:
            elapsed_ms = (time.perf_counter() - t0) * 1000.0
            latencies.append(elapsed_ms)
            per_endpoint[path].append(elapsed_ms)
            errors.append(type(exc).__name__)


async def run_load_test(base_url: str, users: int, duration: int, report_path: Optional[Path]):
    limits = httpx.Limits(max_connections=max(200, users * 2), max_keepalive_connections=users)
    timeout = httpx.Timeout(10.0, connect=5.0)

    async with httpx.AsyncClient(base_url=base_url.rstrip("/"), limits=limits, timeout=timeout) as client:
        # Verify server health
        health = await client.get("/health")
        if health.status_code != 200:
            raise RuntimeError(f"Health check failed: HTTP {health.status_code}")

        # Authenticate virtual-user role tokens once before steady-state measurement
        cit_tok = await login_token(client, "citizen@city.com", "password")
        drv_tok = await login_token(client, "driver@city.com", "password")
        adm_tok = await login_token(client, "admin@city.com", "password")

        routes: List[Tuple[str, Dict[str, str]]] = [
            ("/health", {}),
            ("/app/app/Login%20Screen/index.html", {}),
        ]
        if cit_tok:
            h = {"Authorization": f"Bearer {cit_tok}"}
            routes.extend([
                ("/api/citizen/dashboard", h),
                ("/api/citizen/my_reports", h),
                ("/api/citizen/rewards", h),
                ("/api/citizen/leaderboard", h),
            ])
        if drv_tok:
            h = {"Authorization": f"Bearer {drv_tok}"}
            routes.extend([
                ("/api/driver/dashboard", h),
                ("/api/driver/assigned_tasks", h),
            ])
        if adm_tok:
            h = {"Authorization": f"Bearer {adm_tok}"}
            routes.extend([
                ("/api/admin/overview", h),
                ("/api/admin/waste_heatmap", h),
                ("/api/admin/complaints", h),
                ("/api/admin/drivers", h),
            ])

        latencies: List[float] = []
        per_endpoint: Dict[str, List[float]] = defaultdict(list)
        status_counts: Dict[int, int] = {}
        errors: List[str] = []

        print(f"Starting baseline load test: {users} virtual users for {duration}s against {base_url} ...")
        start = time.perf_counter()
        stop_at = start + duration

        tasks = [
            asyncio.create_task(
                virtual_user(i, client, routes, stop_at, latencies, per_endpoint, status_counts, errors)
            )
            for i in range(users)
        ]
        await asyncio.gather(*tasks)
        elapsed_total = time.perf_counter() - start

    total_reqs = len(latencies)
    rps = total_reqs / elapsed_total if elapsed_total > 0 else 0.0
    sorted_lat = sorted(latencies)
    avg_ms = statistics.mean(sorted_lat) if sorted_lat else 0.0
    min_ms = sorted_lat[0] if sorted_lat else 0.0
    max_ms = sorted_lat[-1] if sorted_lat else 0.0
    p50_ms = percentile(sorted_lat, 50)
    p95_ms = percentile(sorted_lat, 95)
    p99_ms = percentile(sorted_lat, 99)
    ok_2xx = sum(cnt for code, cnt in status_counts.items() if 200 <= code < 300)
    non_2xx = total_reqs - ok_2xx

    print("\n================ BASELINE LOAD TEST RESULTS ================")
    print(f"Target URL          : {base_url}")
    print(f"Virtual Users       : {users}")
    print(f"Duration            : {elapsed_total:.2f}s")
    print(f"Total Requests      : {total_reqs}")
    print(f"2xx Responses       : {ok_2xx}")
    print(f"Non-2xx / Errors    : {non_2xx} (Exceptions: {len(errors)})")
    print(f"Requests/sec (RPS)  : {rps:.2f} req/sec")
    print("------------------------------------------------------------")
    print(f"Response Time Avg   : {avg_ms:.2f} ms")
    print(f"Response Time Min   : {min_ms:.2f} ms")
    print(f"Response Time Max   : {max_ms:.2f} ms")
    print(f"Response Time P50   : {p50_ms:.2f} ms")
    print(f"Response Time P95   : {p95_ms:.2f} ms")
    print(f"Response Time P99   : {p99_ms:.2f} ms")
    print("============================================================")

    if report_path:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        lines = [
            "# SCOS Baseline Load Test Report",
            "",
            f"- **Target URL:** `{base_url}`",
            f"- **Virtual Users:** {users}",
            f"- **Duration:** {elapsed_total:.2f}s",
            f"- **Total Requests:** {total_reqs:,}",
            f"- **Successful (2xx):** {ok_2xx:,}",
            f"- **Errors / Non-2xx:** {non_2xx}",
            f"- **Throughput (RPS):** **{rps:.2f} req/sec**",
            "",
            "## Response Time Summary",
            "",
            "| Metric | Value |",
            "|---|---|",
            f"| Average | {avg_ms:.2f} ms |",
            f"| Min | {min_ms:.2f} ms |",
            f"| Max | {max_ms:.2f} ms |",
            f"| P50 (Median) | {p50_ms:.2f} ms |",
            f"| P95 | {p95_ms:.2f} ms |",
            f"| P99 | {p99_ms:.2f} ms |",
            "",
            "## Per-Endpoint Breakdown",
            "",
            "| Endpoint | Requests | Avg (ms) | Min (ms) | Max (ms) |",
            "|---|---:|---:|---:|---:|",
        ]
        for ep, vals in sorted(per_endpoint.items()):
            s_vals = sorted(vals)
            lines.append(
                f"| `{ep}` | {len(vals):,} | {statistics.mean(s_vals):.2f} | {s_vals[0]:.2f} | {s_vals[-1]:.2f} |"
            )
        report_path.write_text("\n".join(lines), encoding="utf-8")
        print(f"Markdown report saved to: {report_path}")


def main():
    parser = argparse.ArgumentParser(description="SCOS Baseline / Load Test Runner")
    parser.add_argument("--base-url", default="http://127.0.0.1:8000")
    parser.add_argument("--users", type=int, default=100)
    parser.add_argument("--duration", type=int, default=60)
    parser.add_argument("--report", default="test-reports/load_test_baseline.md")
    args = parser.parse_args()

    asyncio.run(run_load_test(args.base_url, args.users, args.duration, Path(args.report)))


if __name__ == "__main__":
    main()
