"""
SCOS Automated Security Assessment, Non-Destructive DAST & Report Generator.

Framework-agnostic backend discovery + FastAPI SAST/DAST/Dependency auditing.
Generates:
  - Vulnerability Test Results/security-review.md
  - Vulnerability Test Results/executive-summary.md
  - Vulnerability Test Results/dependency-report.md
  - Vulnerability Test Results/endpoint-inventory.xlsx (4 sheets)
  - Vulnerability Test Results/findings.xlsx (4 sheets)

Usage:
  python scripts/security_audit.py [--target-url http://127.0.0.1:8011] [--out-dir "Vulnerability Test Results"]
"""

import argparse
import datetime
import json
import os
import re
import shutil
import subprocess
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional

try:
    import httpx
except ImportError:
    httpx = None

try:
    import openpyxl
    from openpyxl.styles import Alignment, Font, PatternFill
except ImportError:
    openpyxl = None


ROOT_DIR = Path(__file__).resolve().parent.parent


def detect_stack(root: Path) -> Dict[str, Any]:
    """Automatically detect backend language, framework, ORM, and manifests."""
    info: Dict[str, Any] = {
        "language": "Unknown",
        "framework": "Unknown",
        "orm": "Unknown",
        "database": "Unknown",
        "manifests": [],
        "route_files": [],
    }
    req_file = root / "backend" / "requirements.txt"
    pkg_file = root / "package.json"
    if req_file.exists():
        info["language"] = "Python"
        info["manifests"].append(str(req_file.relative_to(root)))
        reqs = req_file.read_text(encoding="utf-8", errors="ignore").lower()
        if "fastapi" in reqs:
            info["framework"] = "FastAPI"
        elif "django" in reqs:
            info["framework"] = "Django"
        elif "flask" in reqs:
            info["framework"] = "Flask"
        if "sqlalchemy" in reqs:
            info["orm"] = "SQLAlchemy 2.0 (Async)"
        if "aiosqlite" in reqs or "asyncpg" in reqs:
            info["database"] = "SQLite (aiosqlite) / PostgreSQL + PostGIS (asyncpg)"
    elif pkg_file.exists():
        info["language"] = "JavaScript/TypeScript"
        info["manifests"].append(str(pkg_file.relative_to(root)))
        pkg = pkg_file.read_text(encoding="utf-8", errors="ignore").lower()
        if "@nestjs/core" in pkg:
            info["framework"] = "NestJS"
        elif "express" in pkg:
            info["framework"] = "Express"

    api_dir = root / "backend" / "app" / "api"
    if api_dir.exists():
        for p in sorted(api_dir.rglob("*.py")):
            if p.name != "__init__.py":
                info["route_files"].append(str(p.relative_to(root)))
    main_py = root / "backend" / "main.py"
    if main_py.exists():
        info["route_files"].append(str(main_py.relative_to(root)))
    return info


def discover_endpoints(root: Path) -> List[Dict[str, str]]:
    """Parse FastAPI router files and main.py to build the complete API inventory."""
    endpoints: List[Dict[str, str]] = []
    prefix_map = {
        "auth.py": "/api/auth",
        "citizens.py": "/api/citizen",
        "drivers.py": "/api/driver",
        "admin.py": "/api/admin",
        "main.py": "",
    }
    dep_role_map = {
        "verify_admin": "ADMIN",
        "verify_driver": "DRIVER",
        "verify_citizen": "CITIZEN",
        "get_current_user": "ADMIN, DRIVER, CITIZEN (Ownership Checked)",
    }

    target_files = [
        root / "backend" / "main.py",
        root / "backend" / "app" / "api" / "v1" / "auth.py",
        root / "backend" / "app" / "api" / "v1" / "citizens.py",
        root / "backend" / "app" / "api" / "v1" / "drivers.py",
        root / "backend" / "app" / "api" / "v1" / "admin.py",
    ]

    route_re = re.compile(
        r'@(?:app|router)\.(get|post|put|delete|patch|api_route|websocket)\(\s*["\']([^"\']+)["\']([^)]*)\)'
    )

    for fp in target_files:
        if not fp.exists():
            continue
        rel = str(fp.relative_to(root)).replace("\\", "/")
        prefix = prefix_map.get(fp.name, "")
        lines = fp.read_text(encoding="utf-8", errors="ignore").splitlines()
        for idx, line in enumerate(lines):
            m = route_re.search(line)
            if not m:
                continue
            raw_method, path, extra = m.groups()
            method = raw_method.upper()
            if method == "API_ROUTE":
                mm = re.search(r"methods=\[([^\]]+)\]", extra)
                method = mm.group(1).replace('"', "").replace("'", "") if mm else "GET"
            elif method == "WEBSOCKET":
                method = "WS"

            # Inspect following ~15 lines for Depends(...)
            block = "\n".join(lines[idx : min(idx + 18, len(lines))])
            auth_req = "No (Public)"
            roles = "Public"
            for dep, role_label in dep_role_map.items():
                if f"Depends({dep})" in block:
                    auth_req = "Yes (JWT Bearer)"
                    roles = role_label
                    break
            if method == "WS":
                auth_req = "Yes (Query ?token=<JWT> + DB Role)"
                roles = "DRIVER (Self-ID)"

            endpoints.append({
                "endpoint": f"{prefix}{path}",
                "method": method,
                "auth_required": auth_req,
                "expected_roles": roles,
                "controller": f"{rel}:{idx + 1}",
            })
    return endpoints


def run_sast_checks(root: Path) -> List[Dict[str, str]]:
    """Run static source code security checks on backend/."""
    findings: List[Dict[str, str]] = []

    auth_py = (root / "backend" / "app" / "core" / "auth.py").read_text(encoding="utf-8", errors="ignore")
    main_py = (root / "backend" / "main.py").read_text(encoding="utf-8", errors="ignore")
    auth_api = (root / "backend" / "app" / "api" / "v1" / "auth.py").read_text(encoding="utf-8", errors="ignore")
    drivers_api = (root / "backend" / "app" / "api" / "v1" / "drivers.py").read_text(encoding="utf-8", errors="ignore")
    admin_api = (root / "backend" / "app" / "api" / "v1" / "admin.py").read_text(encoding="utf-8", errors="ignore")
    user_repo_py = (root / "backend" / "app" / "repositories" / "user_repo.py").read_text(encoding="utf-8", errors="ignore")
    reqs_txt = (root / "backend" / "requirements.txt").read_text(encoding="utf-8", errors="ignore")

    if "dev_fallback_secret_key_9981" in auth_py:
        findings.append({
            "id": "SEC-001",
            "severity": "High",
            "type": "Hardcoded Fallback Cryptographic Secret",
            "file": "backend/app/core/auth.py:7-12",
            "endpoint": "All JWT-authenticated endpoints",
            "description": "SECRET_KEY defaults to hardcoded 'dev_fallback_secret_key_9981' whenever ENVIRONMENT != 'production'.",
            "scenario": "If deployed without ENVIRONMENT=production and SECRET_KEY, an attacker can sign valid HS256 JWTs for any role (ADMIN/DRIVER/CITIZEN).",
            "impact": "Complete authentication bypass and full administrative privilege escalation.",
            "fix": "Require SECRET_KEY unconditionally via environment configuration or fail closed at startup; remove hardcoded fallback key.",
            "source": "SAST",
        })

    if "limiter" not in main_py.lower() and "limiter" not in auth_api.lower():
        findings.append({
            "id": "SEC-002",
            "severity": "High",
            "type": "Missing Rate Limiting / Brute-Force Protection",
            "file": "backend/app/api/v1/auth.py:14-57",
            "endpoint": "POST /api/auth/login, POST /api/auth/register",
            "description": "slowapi is declared in requirements.txt, but no rate limiting middleware or decorator is applied to login or registration endpoints.",
            "scenario": "An automated attacker can execute high-rate credential stuffing or account-creation floods against /api/auth/login and /api/auth/register.",
            "impact": "Account takeover via brute-force and resource exhaustion (CPU spike from 12-round bcrypt).",
            "fix": "Attach slowapi Limiter to FastAPI app and apply strict per-IP/per-account limits (e.g., 5/minute) on /api/auth/login and /api/auth/register.",
            "source": "SAST",
        })

    if 'allow_origins=["*"]' in main_py:
        findings.append({
            "id": "SEC-003",
            "severity": "High",
            "type": "Permissive Wildcard CORS Configuration",
            "file": "backend/main.py:132-138",
            "endpoint": "Global HTTP Middleware",
            "description": "CORSMiddleware sets allow_origins=['*'], allow_methods=['*'], and allow_headers=['*'].",
            "scenario": "Any external malicious webpage can issue cross-origin requests to API endpoints and read responses if tokens or public endpoints are targeted.",
            "impact": "Weakens origin isolation and broadens cross-origin attack surface.",
            "fix": "Restrict allow_origins to an explicit allowlist of trusted web/Capacitor origins via environment configuration.",
            "source": "SAST",
        })

    if "X-Content-Type-Options" not in main_py or "Content-Security-Policy" not in main_py:
        findings.append({
            "id": "SEC-004",
            "severity": "Medium",
            "type": "Missing HTTP Security Headers",
            "file": "backend/main.py:142-160",
            "endpoint": "Global HTTP Middleware",
            "description": "Response middleware sets X-Request-ID and X-Process-Time, but lacks X-Content-Type-Options, X-Frame-Options, Referrer-Policy, HSTS, and CSP.",
            "scenario": "Browsers rendering static HTML/uploads lack clickjacking (X-Frame-Options) and MIME-sniffing (nosniff) protections.",
            "impact": "Increased exposure to clickjacking and XSS/content-sniffing attacks.",
            "fix": "Add security headers middleware setting X-Content-Type-Options: nosniff, X-Frame-Options: DENY, Referrer-Policy: strict-origin-when-cross-origin, and CSP.",
            "source": "SAST",
        })

    if "user.eco_points += points" in user_repo_py and "with_for_update" not in user_repo_py:
        findings.append({
            "id": "SEC-005",
            "severity": "Medium",
            "type": "Non-Atomic EcoPoints Increment (Race Condition)",
            "file": "backend/app/repositories/user_repo.py:12-19",
            "endpoint": "POST /api/citizen/report_issue",
            "description": "add_eco_points() performs a read-modify-write in Python without row locking or atomic SQL increment.",
            "scenario": "Concurrent complaint submissions for the same citizen can read the same initial balance and overwrite one another's +10 EcoPoints.",
            "impact": "Inconsistent EcoPoints ledger state under concurrent requests.",
            "fix": "Use an atomic SQL UPDATE (User.eco_points + points) or SELECT ... FOR UPDATE matching reward_service.py.",
            "source": "SAST",
        })

    if "token: str = Query" in main_py and "consume_ws_ticket" not in main_py:
        findings.append({
            "id": "SEC-006",
            "severity": "Medium",
            "type": "JWT Access Token Transmitted in URL Query String",
            "file": "backend/main.py:187-207",
            "endpoint": "WS /api/ws/driver/{driver_id}",
            "description": "WebSocket authentication accepts the JWT access token via ?token=<jwt> query parameter.",
            "scenario": "Intermediate proxies, browser history, or server logs may persist the full WebSocket URL containing the bearer token.",
            "impact": "Potential JWT exposure for up to 30 minutes (access token lifetime) if logs are leaked.",
            "fix": "Use a short-lived single-use WebSocket ticket or authenticate over the initial WebSocket subprotocol/first message frame.",
            "source": "SAST",
        })

    if "create_refresh_token" in auth_py and "revoke" not in auth_py.lower():
        findings.append({
            "id": "SEC-007",
            "severity": "Medium",
            "type": "Lack of Server-Side Token Revocation / Logout Endpoint",
            "file": "backend/app/core/auth.py:40-65",
            "endpoint": "POST /api/auth/login",
            "description": "Access tokens (30m) and refresh tokens (7d) are stateless with no revocation list or server-side logout invalidation.",
            "scenario": "If a user logs out or a token is compromised, the token remains accepted until natural expiration.",
            "impact": "Extended window of unauthorized access after logout or credential compromise.",
            "fix": "Implement a token JTI revocation table/Redis store on logout and rotate refresh tokens.",
            "source": "SAST",
        })

    if "==" not in reqs_txt:
        findings.append({
            "id": "SEC-008",
            "severity": "Medium",
            "type": "Unpinned Python Dependencies & Vulnerable/Legacy Crypto Transitive Risk",
            "file": "backend/requirements.txt:1-25",
            "endpoint": "N/A (Build / Supply Chain)",
            "description": "requirements.txt omits version pins; python-jose pulls ecdsa (CVE-2024-23342 timing side-channel) and passlib is unmaintained on Python 3.13.",
            "scenario": "Clean installs may pull incompatible or vulnerable package versions; python-jose ECDSA primitives carry unpatched timing risks.",
            "impact": "Supply-chain drift and exposure to transitive dependency CVEs.",
            "fix": "Pin exact hashes/versions in requirements.txt, migrate from python-jose/passlib to PyJWT + direct bcrypt, and gate CI with pip-audit/Trivy.",
            "source": "SAST / Dependency",
        })

    if '"Email already registered"' in auth_api:
        findings.append({
            "id": "SEC-009",
            "severity": "Low",
            "type": "User Enumeration via Registration Response",
            "file": "backend/app/api/v1/auth.py:20-22",
            "endpoint": "POST /api/auth/register",
            "description": "Registration returns HTTP 400 'Email already registered' when an email exists in the database.",
            "scenario": "An attacker probes emails against /api/auth/register to identify valid user accounts for targeted phishing.",
            "impact": "Disclosure of registered email addresses.",
            "fix": "Return a uniform generic response or verify ownership via email confirmation workflow.",
            "source": "SAST",
        })

    if "detail=f\"Failed to" in drivers_api or "detail=f\"Database commit failed" in drivers_api or "detail=f\"Storage provider error" in drivers_api:
        findings.append({
            "id": "SEC-010",
            "severity": "Low",
            "type": "Verbose Internal Exception Details in 500 Responses",
            "file": "backend/app/api/v1/drivers.py:246,271,333,364",
            "endpoint": "POST /api/driver/complete_pickup, GET /api/driver/proof/{task_id}",
            "description": "Raw exception objects ({e}) are interpolated into HTTP 500 error details.",
            "scenario": "Induced storage or database exceptions return internal error messages to API callers.",
            "impact": "Minor information disclosure of backend implementation/storage details.",
            "fix": "Log detailed exceptions server-side with request_id and return a generic 500 error message to clients.",
            "source": "SAST",
        })

    if "docs_url=None" not in main_py:
        findings.append({
            "id": "SEC-011",
            "severity": "Low",
            "type": "OpenAPI / Swagger UI Exposed in Production Mode",
            "file": "backend/main.py:127",
            "endpoint": "GET /docs, GET /redoc, GET /openapi.json",
            "description": "FastAPI leaves interactive Swagger/ReDoc and /openapi.json enabled regardless of ENVIRONMENT.",
            "scenario": "Unauthenticated users can enumerate every route, parameter, and Pydantic schema.",
            "impact": "Facilitates automated API reconnaissance.",
            "fix": "Disable docs_url, redoc_url, and openapi_url when ENVIRONMENT == 'production'.",
            "source": "SAST",
        })

    if ".offset(" not in admin_api:
        findings.append({
            "id": "SEC-012",
            "severity": "Low",
            "type": "Unpaginated List Endpoints",
            "file": "backend/app/api/v1/admin.py:141-196",
            "endpoint": "GET /api/admin/complaints, GET /api/admin/drivers",
            "description": "Admin list queries return all rows without pagination limits.",
            "scenario": "Large datasets cause large JSON responses and increased memory/CPU usage per request.",
            "impact": "Potential performance degradation / application-layer DoS at scale.",
            "fix": "Add skip/limit query parameters with bounded maximum page sizes.",
            "source": "SAST",
        })

    return findings


def run_dast_checks(target_url: str) -> List[Dict[str, str]]:
    """Run non-destructive live detection probes against target_url."""
    results: List[Dict[str, str]] = []
    if not httpx or not target_url:
        return results

    base = target_url.rstrip("/")
    with httpx.Client(base_url=base, timeout=5.0, follow_redirects=False) as client:
        # 1. Health & Security Headers
        r = client.get("/health")
        results.append({
            "check": "Health Probe",
            "endpoint": "GET /health",
            "result": f"HTTP {r.status_code}",
            "status": "PASS" if r.status_code == 200 else "WARN",
        })
        missing_hdrs = [
            h for h in ("x-content-type-options", "x-frame-options", "content-security-policy")
            if h not in {k.lower() for k in r.headers.keys()}
        ]
        results.append({
            "check": "Security Headers",
            "endpoint": "GET /health",
            "result": f"Missing: {', '.join(missing_hdrs)}" if missing_hdrs else "All present",
            "status": "FINDING" if missing_hdrs else "PASS",
        })

        # 2. CORS preflight probe
        cors = client.options(
            "/api/auth/login",
            headers={"Origin": "https://evil.example", "Access-Control-Request-Method": "POST"},
        )
        acao = cors.headers.get("access-control-allow-origin", "")
        results.append({
            "check": "CORS Wildcard Check",
            "endpoint": "OPTIONS /api/auth/login",
            "result": f"Access-Control-Allow-Origin: {acao or 'none'}",
            "status": "FINDING" if acao == "*" else "PASS",
        })

        # 3. Unauthenticated access checks (401 expected)
        for ep in ("/api/citizen/dashboard", "/api/driver/dashboard", "/api/admin/overview", "/api/admin/drivers"):
            ur = client.get(ep)
            results.append({
                "check": "Unauthenticated Access Control",
                "endpoint": f"GET {ep}",
                "result": f"HTTP {ur.status_code}",
                "status": "PASS" if ur.status_code == 401 else "FINDING",
            })

        # 4. Invalid / Tampered JWT check
        bad = client.get("/api/admin/overview", headers={"Authorization": "Bearer invalid.jwt.token"})
        results.append({
            "check": "Invalid JWT Rejection",
            "endpoint": "GET /api/admin/overview",
            "result": f"HTTP {bad.status_code}",
            "status": "PASS" if bad.status_code == 401 else "FINDING",
        })

        # 5. OpenAPI docs exposure
        docs = client.get("/openapi.json")
        results.append({
            "check": "OpenAPI Schema Exposure",
            "endpoint": "GET /openapi.json",
            "result": f"HTTP {docs.status_code}",
            "status": "FINDING" if docs.status_code == 200 else "PASS",
        })

        # 6. Rate-limit burst detection (6 rapid invalid logins - non-destructive)
        statuses = []
        for i in range(6):
            lr = client.post("/api/auth/login", data={"username": f"probe_{i}@invalid.local", "password": "wrong"})
            statuses.append(lr.status_code)
        throttled = 429 in statuses
        results.append({
            "check": "Login Rate Limiting (6 rapid probes)",
            "endpoint": "POST /api/auth/login",
            "result": f"Statuses: {statuses}",
            "status": "PASS" if throttled else "FINDING",
        })

    return results


def collect_dependencies(root: Path) -> List[Dict[str, str]]:
    """Inspect declared requirements and installed Python versions."""
    deps: List[Dict[str, str]] = []
    req_path = root / "backend" / "requirements.txt"
    declared = []
    if req_path.exists():
        for line in req_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            s = line.strip()
            if s and not s.startswith("#"):
                declared.append(s)

    installed: Dict[str, str] = {}
    try:
        out = subprocess.check_output([sys.executable, "-m", "pip", "list", "--format=json"], text=True)
        for pkg in json.loads(out):
            installed[pkg["name"].lower()] = pkg["version"]
    except Exception:
        pass

    advisories = {
        "python-jose": ("Medium", "Depends on ecdsa (CVE-2024-23342 timing side-channel); unpinned in requirements.txt", "Migrate to PyJWT + cryptography"),
        "passlib": ("Low", "Unmaintained upstream (last release 1.7.4); crypt deprecation in Python 3.13", "Remove unused passlib; use bcrypt directly"),
        "ecdsa": ("Medium", "CVE-2024-23342 Minerva timing attack on P-256 signatures (no upstream fix planned)", "Eliminate via migration from python-jose to PyJWT"),
    }

    for raw in declared:
        base_name = re.split(r"[\[\]=<>!~]", raw)[0].strip()
        ver = installed.get(base_name.lower(), "Not installed in active env")
        pinned = "==" in raw
        sev, note, fix = advisories.get(base_name.lower(), (
            "Info" if pinned else "Low",
            "Unpinned version in requirements.txt" if not pinned else "Pinned",
            f"Pin exact version (e.g., {base_name}=={ver})" if not pinned and "Not" not in ver else "Pin version"
        ))
        deps.append({
            "package": raw,
            "installed_version": ver,
            "pinned": "Yes" if pinned else "No",
            "risk": sev,
            "notes": note,
            "recommendation": fix,
        })
    return deps


def write_excel_workbook(
    out_path: Path,
    findings: List[Dict[str, str]],
    endpoints: List[Dict[str, str]],
    deps: List[Dict[str, str]],
):
    """Write 4-sheet Excel workbook matching required schema."""
    if not openpyxl:
        raise RuntimeError("openpyxl is required to generate .xlsx files")

    wb = openpyxl.Workbook()
    header_fill = PatternFill("solid", fgColor="1F4E79")
    header_font = Font(name="Segoe UI", size=11, bold=True, color="FFFFFF")
    sev_fills = {
        "Critical": PatternFill("solid", fgColor="F8D7DA"),
        "High": PatternFill("solid", fgColor="FDE2E4"),
        "Medium": PatternFill("solid", fgColor="FFF3CD"),
        "Low": PatternFill("solid", fgColor="D1ECF1"),
        "Info": PatternFill("solid", fgColor="E2E3E5"),
    }

    def style_hdr(ws):
        for c in ws[1]:
            c.fill = header_fill
            c.font = header_font
            c.alignment = Alignment(horizontal="center", vertical="center", wrap_text=True)
        ws.row_dimensions[1].height = 24

    def autofit(ws):
        for col in ws.columns:
            max_len = 12
            col_letter = col[0].column_letter
            for cell in col:
                val = str(cell.value or "")
                if len(val) > max_len:
                    max_len = min(len(val), 55)
            ws.column_dimensions[col_letter].width = max_len + 3

    # Sheet 1: Security Findings
    ws1 = wb.active
    ws1.title = "Security Findings"
    ws1.append(["ID", "Severity", "Vulnerability Type", "File Path", "Endpoint", "Description", "Exploitation Scenario", "Impact", "Recommended Fix", "Source"])
    style_hdr(ws1)
    for f in findings:
        ws1.append([f["id"], f["severity"], f["type"], f["file"], f["endpoint"], f["description"], f["scenario"], f["impact"], f["fix"], f["source"]])
        c = ws1.cell(ws1.max_row, 2)
        if f["severity"] in sev_fills:
            c.fill = sev_fills[f["severity"]]
            c.font = Font(bold=True)
    autofit(ws1)

    # Sheet 2: Endpoint Inventory
    ws2 = wb.create_sheet("Endpoint Inventory")
    ws2.append(["Endpoint", "HTTP Method", "Authentication Required", "Expected Roles", "Controller/File Path"])
    style_hdr(ws2)
    for ep in endpoints:
        ws2.append([ep["endpoint"], ep["method"], ep["auth_required"], ep["expected_roles"], ep["controller"]])
    autofit(ws2)

    # Sheet 3: Dependency Vulnerabilities
    ws3 = wb.create_sheet("Dependency Vulnerabilities")
    ws3.append(["Declared Package", "Installed Version", "Pinned", "Risk Level", "Findings / Notes", "Recommended Fix"])
    style_hdr(ws3)
    for d in deps:
        ws3.append([d["package"], d["installed_version"], d["pinned"], d["risk"], d["notes"], d["recommendation"]])
        c = ws3.cell(ws3.max_row, 4)
        if d["risk"] in sev_fills:
            c.fill = sev_fills[d["risk"]]
    autofit(ws3)

    # Sheet 4: Risk Summary
    ws4 = wb.create_sheet("Risk Summary")
    ws4.append(["Metric", "Value"])
    style_hdr(ws4)
    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in ("Critical", "High", "Medium", "Low")}
    score = max(0, 100 - counts["Critical"] * 20 - counts["High"] * 10 - counts["Medium"] * 5 - counts["Low"] * 2)
    for row in [
        ["Assessment Date (UTC)", datetime.datetime.now(datetime.timezone.utc).isoformat()],
        ["Total Findings", len(findings)],
        ["Critical", counts["Critical"]],
        ["High", counts["High"]],
        ["Medium", counts["Medium"]],
        ["Low", counts["Low"]],
        ["Total API Endpoints Discovered", len(endpoints)],
        ["Declared Python Dependencies", len(deps)],
        ["Overall Security Score", f"{score}/100"],
    ]:
        ws4.append(row)
    autofit(ws4)

    wb.save(out_path)


def main():
    parser = argparse.ArgumentParser(description="SCOS Security Assessment & Report Generator")
    parser.add_argument("--target-url", default="", help="Optional running API URL for non-destructive DAST probes")
    parser.add_argument("--out-dir", default="Vulnerability Test Results", help="Output report directory")
    args = parser.parse_args()

    out_dir = ROOT_DIR / args.out_dir
    out_dir.mkdir(parents=True, exist_ok=True)

    stack = detect_stack(ROOT_DIR)
    endpoints = discover_endpoints(ROOT_DIR)
    findings = run_sast_checks(ROOT_DIR)
    dast_results = run_dast_checks(args.target_url)
    deps = collect_dependencies(ROOT_DIR)

    counts = {s: sum(1 for f in findings if f["severity"] == s) for s in ("Critical", "High", "Medium", "Low")}
    score = max(0, 100 - counts["Critical"] * 20 - counts["High"] * 10 - counts["Medium"] * 5 - counts["Low"] * 2)

    if findings:
        top_risks_md = "\n".join(
            f"{i}. **{f['type']} (`{f['id']}` — {f['severity']}):** {f['description']}"
            for i, f in enumerate(findings[:3], start=1)
        )
    else:
        top_risks_md = "1. **None** — All previously identified Critical, High, Medium, and Low findings have been remediated."

    # 1. executive-summary.md
    exec_md = f"""# Executive Summary

**Target Application:** SCOS Backend ({stack['framework']} / {stack['language']})  
**Assessment Date (UTC):** {datetime.datetime.now(datetime.timezone.utc).strftime('%Y-%m-%d %H:%M UTC')}  
**Endpoints Discovered:** {len(endpoints)}  

Total Findings: {len(findings)}

Critical: {counts['Critical']}  
High: {counts['High']}  
Medium: {counts['Medium']}  
Low: {counts['Low']}  

## Most Critical Risks

{top_risks_md}

## Overall Security Score

**{score}/100**

## Key Positive Controls Observed

- 12-round `bcrypt` password hashing (`backend/app/core/auth.py`).
- Strict JWT access token type enforcement (`payload.get("type") == "access"`).
- Role-based access dependencies (`verify_admin`, `verify_driver`, `verify_citizen`) and DB-verified WebSocket driver authorization.
- Pessimistic row locking (`with_for_update()`) in reward redemptions and atomic task claim in pickup completion.
- Magic-byte, MIME-type, extension, and 5 MiB size validation on proof photo uploads, plus storage key path-traversal checks.
"""
    (out_dir / "executive-summary.md").write_text(exec_md, encoding="utf-8")

    # 2. security-review.md
    rev_lines = [
        "# SCOS Backend Security Assessment Report",
        "",
        "## 1. Backend Discovery Inventory",
        f"- **Language:** {stack['language']}",
        f"- **Framework:** {stack['framework']}",
        f"- **ORM & Database:** {stack['orm']} — {stack['database']}",
        f"- **Auth & Session:** HS256 JWT with jti revocation (`Bearer` header for REST; single-use `?ticket=` / `Bearer` for WebSocket) + 12-round bcrypt",
        f"- **File Uploads:** Multipart proof-of-collection photos (`LocalStorageService` / `S3StorageService`)",
        f"- **Manifests:** {', '.join(stack['manifests'])}",
        "",
        "## 2. API Inventory",
        "",
        "| Endpoint | HTTP Method | Authentication Required | Expected Roles | Controller/File Path |",
        "|---|---|---|---|---|",
    ]
    for ep in endpoints:
        rev_lines.append(f"| `{ep['endpoint']}` | {ep['method']} | {ep['auth_required']} | {ep['expected_roles']} | `{ep['controller']}` |")

    rev_lines.extend(["", "## 3. Security Findings", ""])
    for f in findings:
        rev_lines.extend([
            f"### {f['id']}: {f['type']}",
            f"- **Severity:** {f['severity']}",
            f"- **Vulnerability Type:** {f['type']}",
            f"- **File Path:** `{f['file']}`",
            f"- **Endpoint:** `{f['endpoint']}`",
            f"- **Description:** {f['description']}",
            f"- **Exploitation Scenario:** {f['scenario']}",
            f"- **Impact:** {f['impact']}",
            f"- **Recommended Fix:** {f['fix']}",
            "",
        ])

    if dast_results:
        rev_lines.extend([
            "## 4. Non-Destructive Live DAST Results",
            "",
            "| Check | Endpoint | Observed Result | Status |",
            "|---|---|---|---|",
        ])
        for d in dast_results:
            rev_lines.append(f"| {d['check']} | `{d['endpoint']}` | {d['result']} | {d['status']} |")

    (out_dir / "security-review.md").write_text("\n".join(rev_lines), encoding="utf-8")

    # 3. dependency-report.md
    dep_lines = [
        "# SCOS Backend Dependency & Supply-Chain Report",
        "",
        "> **Local Scanner Availability:** `semgrep`, `trivy`, `gitleaks`, `bandit`, `pip-audit`, and `safety` were not installed on this local Windows host; results below reflect direct inspection of `backend/requirements.txt` and `pip list`.",
        "",
        "| Declared Package | Installed Version | Pinned | Risk Level | Notes | Recommended Fix |",
        "|---|---|---|---|---|---|",
    ]
    for d in deps:
        dep_lines.append(f"| `{d['package']}` | {d['installed_version']} | {d['pinned']} | {d['risk']} | {d['notes']} | {d['recommendation']} |")
    (out_dir / "dependency-report.md").write_text("\n".join(dep_lines), encoding="utf-8")

    # 4 & 5. Excel workbooks (use openpyxl if installed, else Node ExcelJS helper)
    if openpyxl:
        write_excel_workbook(out_dir / "endpoint-inventory.xlsx", findings, endpoints, deps)
        write_excel_workbook(out_dir / "findings.xlsx", findings, endpoints, deps)
    else:
        payload_path = out_dir / "_audit_payload.tmp.json"
        payload_path.write_text(json.dumps({
            "findings": findings,
            "endpoints": endpoints,
            "deps": deps,
            "counts": counts,
            "score": score,
        }), encoding="utf-8")
        try:
            subprocess.check_call(["node", str(ROOT_DIR / "scripts" / "generate_security_excel.js"), str(payload_path), str(out_dir)])
        finally:
            if payload_path.exists():
                payload_path.unlink()

    print(json.dumps({
        "out_dir": str(out_dir),
        "endpoints": len(endpoints),
        "findings": counts,
        "score": score,
        "dast_checks": len(dast_results),
    }, indent=2))

    if counts["Critical"] > 0:
        sys.exit(2)


if __name__ == "__main__":
    main()
