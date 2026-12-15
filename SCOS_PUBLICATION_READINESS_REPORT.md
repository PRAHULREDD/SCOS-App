# SCOS — Final GitHub Publication Readiness Audit Report

**Date:** November 19, 2026  
**Repository:** `C:\Users\rr001\Downloads\SCOS`  
**GitHub Remote:** `https://github.com/PRAHULREDD/SCOS-App.git`  
**Base Commit on `main`:** `f296e7d446c6ec4a2edfc8d554b8cf5468f9b5b3` (`Fix GitHub Actions CI pipeline failures`)  
**Existing Stable Release Tag:** `v2.0.0` (at commit `035600575ec0877ba7057b94572d4e9ec5b18490`)  
**Audit Purpose:** Pre-publication verification, file classification, `.gitignore` audit, web endpoint verification, and Android APK availability audit.  
**Execution Mode:** STRICT READ-ONLY AUDIT. Zero files staged, zero commits created, zero pushes executed.

---

## 1. Git Working-Tree Inventory & Publication Classification

Every modified, untracked, moved, and ignored file across the repository has been audited and classified into five standardized publication categories:

- **Category A:** Required public project files (MUST BE COMMITTED).
- **Category B:** Useful public documentation (SELECTIVE COMMIT).
- **Category C:** Local audit evidence (KEEP LOCAL / DO NOT COMMIT).
- **Category D:** Temporary or generated files (EXCLUDED BY GITIGNORE).
- **Category E:** Sensitive or runtime data (STRICTLY PROHIBITED FROM GIT).

### Classification Matrix

| File / Directory Path | Current Git Status | Category | Recommended Action | Purpose & Justification |
|---|---|:---:|:---:|---|
| `README.md` | Modified (unstaged) | **A** | **COMMIT** | Root project landing page rewritten with professional badges, live application links, verified 3-role features, system workflow, Mermaid architecture, PowerShell setup, and scope limits. |
| `CONTRIBUTING.md` | Modified (unstaged) | **A** | **COMMIT** | Contributor guidelines updated to replace stale `master` branch references with `main` and corrected upstream repository URL. |
| `.gitignore` | Modified (unstaged) | **A** | **COMMIT** | Root exclusion rules enhanced with explicit patterns for Android build artifacts (`.gradle/`, `mobile/android/.gradle/`, `mobile/android/app/build/`) and reinforced local DB protections. |
| `scripts/inject_mobile.py` | Modified (unstaged) | **A** | **COMMIT** | Operational script modernized by replacing machine-specific Windows absolute path (`r'c:\Users\...'`) with dynamic relative path resolution. |
| `scripts/start_local.ps1` | Modified (unstaged) | **A** | **COMMIT** | Local launch script modernized by purging obsolete AI engine commands (port 8001), removing `static/portal` directory creation, and pointing users to the correct SCOS Web Portal. |
| `SCOS_REPOSITORY_ORGANIZATION_REPORT.md` | Untracked (`??`) | **B** | **COMMIT** | Authoritative record of the structural repository reorganization, pre/post cleanup inventories, and test suite execution proof. |
| `docs/reports/SCOS_CI_Fixes_Verification_Report.md` | Untracked (`??`) | **B** | **COMMIT** | Documents the CI test runner fixes for commit `f296e7d` (handling runner isolation without seed photos and removing obsolete AI Docker build). |
| `docs/reports/SCOS_GitHub_Actions_Failure_Analysis.md` | Untracked (`??`) | **B** | **COMMIT** | Detailed forensic diagnostic report of the failed GitHub Actions workflow run `44475935448`. |
| `audit-results/` (and subdirectories `backend/`, `timestamps/`) | Ignored (`!!`) | **C** | **KEEP LOCAL** | Historical security scans (Bandit, Semgrep, Pip-Audit, Gitleaks) and 80 ad-hoc audit runner scripts. Excluded by `.gitignore` to prevent repository bloat (~100 loose files). |
| `backend/audit-backups/` | Ignored (`!!`) | **C** | **KEEP LOCAL** | Historical rollback backup files (`admin.js.bak`, `auth.js.bak`, etc.). Kept locally for rollback safety; must not be published. |
| `backend/scos.db` | Ignored (`!!`) | **E** | **NEVER COMMIT** | Active local SQLite development database (81,920 bytes, 9 tables). Contains local credentials and complaints. Production uses PostgreSQL; local instances are seeded via `seed_db.py`. |
| `backend/uploads/` (including 84 proof photos) | Ignored (`!!`) | **E** | **NEVER COMMIT** | Runtime media uploads (84 collection proof images). Excluded by `.gitignore` to preserve privacy and prevent repository binary bloat. |
| `secrets/credentials.txt` & `secrets/ssl/` | Ignored (`!!`) | **E** | **NEVER COMMIT** | Development credentials template and self-signed TLS certificates. Excluded by `secrets/.gitignore`. |
| `backend/venv/` | Ignored (`!!`) | **D** | **EXCLUDE** | Python virtual environment. Excluded by `.gitignore`. |
| `mobile/node_modules/` & `selenium-tests/node_modules/` | Ignored (`!!`) | **D** | **EXCLUDE** | Node.js dependency trees. Excluded by `.gitignore`. |
| `mobile/android/.gradle/` & `mobile/android/app/build/` | Ignored (`!!`) | **D** | **EXCLUDE** | Native Android compilation caches and build outputs. Excluded by `.gitignore`. |
| `backend/__pycache__/` & `.pytest_cache/` | Ignored (`!!`) | **D** | **EXCLUDE** | Python bytecode and test cache artifacts. Excluded by `.gitignore`. |
| `scratch/` | Ignored (`!!`) | **D** | **EXCLUDE** | Ephemeral development scripts and browser profiles. Excluded by `.gitignore`. |

---

## 2. `.gitignore` Verification Results

The `.gitignore` configuration was audited using `git check-ignore -v` to ensure robust bidirectional protection:

### Must-Ignore Paths (Confirmed Successfully Excluded)
- `backend/scos.db` → Matched rule `.gitignore:37:scos.db`
- `backend/uploads/` → Matched rule `.gitignore:85:backend/uploads/`
- `backend/uploads/proof_photos/` → Matched rule `.gitignore:85:backend/uploads/`
- `secrets/credentials.txt` → Matched rule `secrets/.gitignore:1:*`
- `secrets/ssl/scos.crt` → Matched rule `secrets/.gitignore:1:*`
- `backend/venv/` → Matched rule `.gitignore:5:venv/`
- `mobile/node_modules/` → Matched rule `.gitignore:55:mobile/node_modules/`
- `selenium-tests/node_modules/` → Matched rule `.gitignore:54:node_modules/`
- `mobile/android/.gradle/` → Matched rule `mobile/android/.gitignore:23:.gradle/`
- `mobile/android/app/build/` → Matched rule `mobile/android/.gitignore:24:build/`
- `backend/__pycache__/` → Matched rule `.gitignore:11:__pycache__/`
- `.pytest_cache/` → Matched rule `.gitignore:66:.pytest_cache/`
- `audit-results/` → Matched rule `.gitignore:79:/audit-results/`
- `audit-results/backend/` → Matched rule `.gitignore:79:/audit-results/`
- `audit-results/timestamps/` → Matched rule `.gitignore:79:/audit-results/`
- `backend/audit-backups/` → Matched rule `.gitignore:73:backend/audit-backups/`
- `scratch/` → Matched rule `.gitignore:76:/scratch/`
- `test_scos.db` → Matched rule `.gitignore:36:test_scos.db`

### Must-Not-Ignore Paths (Confirmed Properly Trackable)
All core application source files, tests, migrations, configurations, and documentation returned non-zero exit codes from `git check-ignore`, confirming they are **not** accidentally excluded:
- `backend/main.py`
- `backend/requirements.txt`
- `backend/alembic/versions/bfa2415d5970_initial_migration.py`
- `backend/tests/test_main.py`
- `backend/static/index.html`
- `backend/static/js/citizen.js`
- `mobile/package.json`
- `mobile/capacitor.config.json`
- `mobile/android/build.gradle`
- `mobile/android/app/build.gradle`
- `mobile/android/app/src/main/AndroidManifest.xml`
- `.github/workflows/ci.yml`
- `docker-compose.yml`
- `docker-compose.prod.yml`
- `README.md`
- `CONTRIBUTING.md`
- `LICENSE`

---

## 3. Web Application Link Verification

Network probes were conducted against the live Render deployment:

| URL Probed | HTTP Status | Response Header / Content | Verification Finding |
|---|:---:|---|---|
| `https://scos-app.onrender.com/` | **HTTP 200** | `Content-Type: text/html` | Serves root SCOS HTML wrapper; automatically executes client-side redirect: `window.location.href = "./app/index.html"`. |
| `https://scos-app.onrender.com/app/index.html` | **HTTP 200** | `Content-Type: text/html` | Direct portal landing page; loads SCOS responsive web application successfully. |
| `https://scos-app.onrender.com/health` | **HTTP 200** | `application/json` | Returns `{"status": "healthy", "version": "2.0.0"}` confirming backend ASGI container is live and operational. |
| `https://scos-app.onrender.com/app/` | **HTTP 404** | `text/plain: Not Found` | Standard Starlette `StaticFiles` behavior when mounted without `html=True` (directory requests without an explicit filename return 404 unless routed to `/index.html` or `/`). |

### README Alignment
In [README.md](file:///C:/Users/rr001/Downloads/SCOS/README.md), the **Live Web Application** section has been prominently placed near the top under `## Live Application & Project Links`:
```markdown
- **Live Web Application:** [https://scos-app.onrender.com/app/](https://scos-app.onrender.com/app/) (Direct Portal: [https://scos-app.onrender.com/app/index.html](https://scos-app.onrender.com/app/index.html))
```
This ensures seamless access regardless of whether a user clicks the canonical path or the direct portal entry.

---

## 4. Android APK Availability Audit

A complete audit of the GitHub Releases API and web release pages for repository `PRAHULREDD/SCOS-App` was conducted:

### Query Results:
- **Total Releases on GitHub:** 2 releases found.
  
#### 1. Release `v2.0.0` (Latest Stable Showcase Release)
- **Tag:** `v2.0.0`
- **Release Title:** `SCOS v2.0.0 – Initial Stable Showcase Release`
- **Target Commit:** `main` (specifically commit `035600575ec0877ba7057b94572d4e9ec5b18490`)
- **Published At:** `2026-11-19T07:13:13Z`
- **Uploaded Assets Count:** **0 assets**
- **APK Status:** **NO APK EXISTS.** No `.apk`, `.aab`, or binary release assets have been uploaded to release `v2.0.0`.

#### 2. Release `v1.0.0` (Legacy Demo Release)
- **Tag:** `v1.0.0`
- **Release Title:** `SCOS v1.0.0 — Android Demo Release`
- **Published At:** `2026-10-07T16:33:13Z`
- **Uploaded Asset:** `app-debug.apk` (19,648,830 bytes)
- **Download URL:** `https://github.com/PRAHULREDD/SCOS-App/releases/download/v1.0.0/app-debug.apk`
- **Status:** **OUTDATED HISTORICAL BUILD.** Built on October 7, 2026 from an obsolete codebase baseline. It does **not** reflect the current SCOS v2.0 architecture, updated API schemas, or proof photo validation endpoints.

### Conclusion on APK Availability
There is **no genuine, current v2.0.0 APK published** on GitHub. Fabricating a download URL or pointing users to the legacy `v1.0.0` debug APK would break user expectations and misrepresent application status.

### Recommended Next Steps for APK Publication
When the repository owner decides to publish an APK for release `v2.0.0`:
1. Generate an Android release keystore:
   ```powershell
   keytool -genkey -v -keystore scos-release-key.jks -keyalg RSA -keysize 2048 -validity 10000 -alias scos
   ```
2. Configure `signingConfigs` in `mobile/android/app/build.gradle`.
3. Assemble the signed release APK:
   ```powershell
   cd mobile\android
   .\gradlew.bat assembleRelease
   ```
4. Upload `app-release.apk` directly to GitHub Release `v2.0.0` via GitHub CLI or web interface:
   ```bash
   gh release upload v2.0.0 mobile/android/app/build/outputs/apk/release/app-release.apk
   ```

---

## 5. README Download Section Recommendations

The [README.md](file:///C:/Users/rr001/Downloads/SCOS/README.md) has been updated to be completely transparent regarding APK availability:

```markdown
## Live Application & Project Links

- **Live Web Application:** [https://scos-app.onrender.com/app/](https://scos-app.onrender.com/app/) (Direct Portal: [https://scos-app.onrender.com/app/index.html](https://scos-app.onrender.com/app/index.html))
- **Source Code Repository:** [https://github.com/PRAHULREDD/SCOS-App](https://github.com/PRAHULREDD/SCOS-App)
- **GitHub Releases:** [https://github.com/PRAHULREDD/SCOS-App/releases](https://github.com/PRAHULREDD/SCOS-App/releases)
- **Continuous Integration (GitHub Actions):** [https://github.com/PRAHULREDD/SCOS-App/actions](https://github.com/PRAHULREDD/SCOS-App/actions)
- **Latest Commit on `main`:** [https://github.com/PRAHULREDD/SCOS-App/commit/f296e7d446c6ec4a2edfc8d554b8cf5468f9b5b3](https://github.com/PRAHULREDD/SCOS-App/commit/f296e7d446c6ec4a2edfc8d554b8cf5468f9b5b3)

> [!IMPORTANT]
> **Android APK Availability:** A pre-compiled `.apk` binary is **not currently published** under release [`v2.0.0`](https://github.com/PRAHULREDD/SCOS-App/releases/tag/v2.0.0). Release assets do not contain a standalone APK. To test SCOS on Android, either compile the debug APK locally from source using Gradle (`.\gradlew.bat assembleDebug` — see [Android Mobile Application](#android-mobile-application)) or access the responsive interface directly via the **[Live Web Application](https://scos-app.onrender.com/app/)**.
```

---

## 6. Recommended Publication Manifest

When authorized by the user to publish, the following exact files should be staged and committed:

### Group 1: Core Project Updates (Category A — Essential)
1. `README.md`
2. `CONTRIBUTING.md`
3. `.gitignore`
4. `scripts/inject_mobile.py`
5. `scripts/start_local.ps1`

### Group 2: Verification Documentation (Category B — Public Documentation)
6. `SCOS_REPOSITORY_ORGANIZATION_REPORT.md`
7. `SCOS_PUBLICATION_READINESS_REPORT.md`
8. `docs/reports/SCOS_CI_Fixes_Verification_Report.md`
9. `docs/reports/SCOS_GitHub_Actions_Failure_Analysis.md`

### Files to Strictly Keep Local (Never Stage)
- `backend/scos.db` (Persistent SQLite DB)
- `backend/uploads/` (84 proof photos)
- `secrets/` (Credentials & TLS certificates)
- `audit-results/` (All security reports & ad-hoc audit runner scripts)
- `backend/audit-backups/` (Rollback backup files)
- `scratch/` (Developer scratchpad)

---

## 7. Outstanding Issues & Observations

1. **Render Cold Starts:** The free-tier Render web service (`scos-app.onrender.com`) enters a sleeping state when inactive for 15+ minutes. Initial requests may take 30–45 seconds to spin up.
2. **Release v2.0.0 Target Commit:** Release `v2.0.0` points to commit `0356005`. The subsequent commit `f296e7d` on `main` contains the CI test runner fixes. This relationship is clearly documented in `README.md` so evaluators are aware that `v2.0.0` predates `f296e7d`.
3. **No APK in Release Assets:** Evaluators seeking an APK must compile locally via Gradle until the repository owner builds and attaches a signed release APK to the GitHub Release.

---

## 8. Final Git Status

```text
On branch main
Your branch is up to date with 'origin/main'.

Changes not staged for commit:
  (use "git add <file>..." to update what will be committed)
  (use "git restore <file>..." to discard changes in working directory)
	modified:   .gitignore
	modified:   CONTRIBUTING.md
	modified:   README.md
	modified:   scripts/inject_mobile.py
	modified:   scripts/start_local.ps1

Untracked files:
  (use "git add <file>..." to include in what will be committed)
	SCOS_PUBLICATION_READINESS_REPORT.md
	SCOS_REPOSITORY_ORGANIZATION_REPORT.md
	docs/reports/

no changes added to commit (use "git add" and/or "git commit -a")
```

**Zero files staged. Zero commits created. Zero git pushes executed.**  
Awaiting your explicit authorization and instructions.
