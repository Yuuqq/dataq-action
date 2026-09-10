# dataq-action Code Review (2026-09-09 Snapshot)

This document contains a code review of the `dataq-action` repository based on the second-pass review. Findings are organized by severity (HIGH, MEDIUM, LOW).

## HIGH

### Scan Failure Reported as Clean (Gate Integrity)
* **Location:** `scripts/run_scan.py` (line 69-71)
* **Description:** If `dataq scan` fails (non-zero return code), the script logs a warning but returns an empty patch list `{"version": 1, "count": 0, "patches": []}`. `main()` then considers the scan successful. `_format_report` emits "✅ All scanned files are clean." If `fail-on-patches: true` is set, the gate passes despite the tool failing to run.
* **Impact:** A linter that cannot distinguish “clean” from “did not run” is not merge-quality as a CI action.
* **Fix Suggestion:** Bubble up the error and exit non-zero if any scan fails.

### Discovery Failure Leads to Empty Scan and Gate Bypass
* **Location:** `scripts/run_scan.py` (lines 38-44)
* **Description:** `_git_changed_files` uses `check=False` for git fetch. Any exception (like missing merge base due to `--depth=1`) causes it to return `[]`. Empty targets write "No CSV/Parquet/JSON data files changed", count 0 patches, and exit 0.
* **Impact:** Silent CI gate bypass if git fetch or diff fails.
* **Fix Suggestion:** If git fetch or git diff fails, exit non-zero to fail the action step instead of returning an empty list.

### Documented Install Sources Do Not Exist
* **Location:** `README.md` and `action.yml`
* **Description:** The default `pip install dataq-cli` leads to a 404 on PyPI. The documented bootstrap `git+https://github.com/Yuuqq/data-quality-analysis-system@master` points to a repository that is not found.
* **Impact:** The action cannot install its core dependency and will fail for all users.
* **Fix Suggestion:** Update documentation and default inputs when the package is successfully published.

## MEDIUM

### Markdown Breakout in PR Comment
* **Location:** `scripts/run_scan.py` (line 110)
* **Description:** In `_format_report`, the code attempts to sanitize the rationale for inclusion in a Markdown table:
  ```python
  rat = p["rationale"].replace("|", "\\|")
  ```
  However, it does not sanitize newline characters (`\n`) or backticks. If `kind`, `column`, or `rationale` contain these, they will break the Markdown table rendering, allowing for markdown breakout (spoofed status or fake headings).
* **Impact:** The PR comment can be visually broken, or an attacker could inject misleading text into the sticky comment.
* **Fix Suggestion:** Strip or replace newlines and backticks in the fields:
  ```python
  rat = p["rationale"].replace("|", "\\|").replace("\n", " ")
  ```

### Missing Pagination for GitHub API
* **Location:** `action.yml` (line 96)
* **Description:** The GitHub script uses `github.rest.issues.listComments` to find an existing sticky comment. By default, this API returns only the first 30 items. If a PR has more than 30 comments, the script might fail to find the existing `<!-- dataq-action -->` comment and will create a new one on every push, spamming the PR.
* **Impact:** Duplicate PR comments on active/long PRs.
* **Fix Suggestion:** Use `github.paginate` to fetch all comments:
  ```javascript
  const comments = await github.paginate(github.rest.issues.listComments, { ... });
  ```

### Runner Environment Pollution (Architecture)
* **Location:** `action.yml` (lines 50-52)
* **Description:** The composite action uses `actions/setup-python@v5` with a hardcoded `python-version: '3.12'`. Because it is a composite action, this step modifies the default Python environment for the entire GitHub Actions runner.
* **Impact:** High risk of breaking downstream steps in user workflows if they share the same job.
* **Fix Suggestion:** Run the action in a dedicated job, or consider installing `dataq-cli` in an isolated virtual environment (`pipx run`).

### GITHUB_BASE_REF="" Does Not Fall Back to main
* **Location:** `scripts/run_scan.py` (line 130)
* **Description:** `os.environ.get("GITHUB_BASE_REF", "main")` does not treat an empty string as missing. On non-`pull_request` events, `github.base_ref` is `""`, leading the script to fetch `origin` + `""` and diff `origin/...HEAD`.
* **Impact:** Git diff logic fails on push events.
* **Fix Suggestion:** Use `os.environ.get("GITHUB_BASE_REF") or "main"`.

### json in SUPPORTED_SUFFIXES vs Documentation
* **Location:** `scripts/run_scan.py` and `action.yml`
* **Description:** The code scans `.json` and `.jsonl` files by default, which will catch `package.json`, lockfiles, etc. However, the action documentation and README say the default is "all *.csv files changed".
* **Impact:** Unexpected behavior and scanning of non-data JSON files.

### patches.json is Trusted Blindly
* **Location:** `scripts/run_scan.py` (line 75)
* **Description:** The output from `dataq` is parsed and fields like `p["confidence"]` and `p["rationale"]` are accessed blindly without a schema check.
* **Impact:** Malformed CLI output causes uncaught `KeyError` or `TypeError`.

### Missing Test Coverage
* **Location:** Repository level
* **Description:** There are no automated tests for `scripts/run_scan.py` or the overall action logic. High-risk paths are untested, and the repository lacks its own CI workflow.
* **Impact:** Maintainability risk and high chance of regressions.

### Unpinned Actions tags
* **Location:** `action.yml`
* **Description:** `actions/setup-python@v5` and `actions/github-script@v7` are moving tags.
* **Impact:** Supply chain risk. Pin SHAs for a published action.

### No timeout / size cap on dataq scan
* **Location:** `scripts/run_scan.py`
* **Description:** `subprocess.run` has no `timeout`. A huge file or a hang in `dataq` burns the job until the runner limit.

## LOW

### Option/Operand Ambiguity (False-Clean)
* **Location:** `scripts/run_scan.py` (lines 62-63)
* **Description:** The `cmd` list directly passes `str(path)` to the `dataq scan` command. A dash-prefixed filename (e.g. `--help.csv`) can confuse argparse into treating it as an option. The realistic result is that `dataq` errors, `_scan_one` swallows it, and the file is falsely reported as having zero patches.
* **Impact:** False-clean for oddly named files. Not an RCE (command injection) since it uses `subprocess.run` as a list.
* **Fix Suggestion:** Prefix the path: `f"./{path}"`.

### Temporary Report Directory Clobbering
* **Location:** `scripts/run_scan.py` (line 59)
* **Description:** The script uses `path.stem` to create a directory for reports. If there are multiple files with the same name (e.g., `data/users.csv` and `archive/users.csv`), they share the same stem. Currently, this is safe because the file is read sequentially immediately after write, but it is a smell if scans are later parallelized.
* **Impact:** Minimal right now, but risky for future refactoring.

### min-confidence Description is Wrong
* **Location:** `action.yml`
* **Description:** The description says "Minimum patch confidence to surface in the comment." However, the code shows up to 15 patches regardless of confidence; the threshold only counts `auto_applicable`.

### ${{ steps.scan.outputs.auto_count }} Interpolated into bash
* **Location:** `action.yml`
* **Description:** Interpolating `AUTO=${{ steps.scan.outputs.auto_count }}` directly. If the step fails, `AUTO` is empty and causes a bash error `[ "" -gt 0 ]`. Use `env:` and fail closed.

### Renames Ignored
* **Location:** `scripts/run_scan.py`
* **Description:** `--diff-filter=ACM` drops `R` (renamed files). Renamed data files are not scanned.
