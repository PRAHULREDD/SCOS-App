# SCOS Baseline Load Test Report

- **Target URL:** `http://127.0.0.1:8014`
- **Virtual Users:** 100
- **Duration:** 61.03s
- **Total Requests:** 10,896
- **Successful (2xx):** 10,896
- **Errors / Non-2xx:** 0
- **Throughput (RPS):** **178.53 req/sec**

## Response Time Summary

| Metric | Value |
|---|---|
| Average | 556.48 ms |
| Min | 5.32 ms |
| Max | 8099.41 ms |
| P50 (Median) | 358.68 ms |
| P95 | 2048.63 ms |
| P99 | 3833.60 ms |

## Per-Endpoint Breakdown

| Endpoint | Requests | Avg (ms) | Min (ms) | Max (ms) |
|---|---:|---:|---:|---:|
| `/api/admin/complaints` | 862 | 562.16 | 32.19 | 5886.04 |
| `/api/admin/drivers` | 891 | 604.55 | 28.05 | 5907.12 |
| `/api/admin/overview` | 900 | 615.57 | 61.31 | 5293.23 |
| `/api/admin/waste_heatmap` | 848 | 584.75 | 34.44 | 5208.24 |
| `/api/citizen/dashboard` | 914 | 584.61 | 33.21 | 5956.59 |
| `/api/citizen/leaderboard` | 945 | 584.29 | 34.92 | 5503.25 |
| `/api/citizen/my_reports` | 890 | 623.80 | 29.94 | 8099.41 |
| `/api/citizen/rewards` | 884 | 599.57 | 31.57 | 5262.52 |
| `/api/driver/assigned_tasks` | 972 | 562.96 | 29.49 | 5912.63 |
| `/api/driver/dashboard` | 905 | 635.95 | 33.09 | 6306.49 |
| `/app/app/Login%20Screen/index.html` | 956 | 400.65 | 24.57 | 5231.87 |
| `/health` | 929 | 336.79 | 5.32 | 5422.60 |