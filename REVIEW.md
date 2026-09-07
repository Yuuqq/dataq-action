# dataq-action Code Review

This document contains a code review of the `dataq-action` repository. Findings are organized by severity (CRITICAL, HIGH, MEDIUM, LOW).

## CRITICAL

### Command / Argument Injection
* **Location:** `scripts/run_scan.py` (lines 62-63)
* **Description:** The `cmd` list directly passes `str(path)` to the `dataq scan` command:
  ```python
  cmd = [
      "dataq", "scan", str(path),
      # ...
  ```
  If a file in the repository is named such that it starts with `-` (e.g., `--help` or another valid flag for `dataq`), it will be interpreted as an option rather than a positional argument, altering the execution of the command and potentially causing errors or unintended behavior.
* **Impact:** Potential argument injection, which could crash the action or execute unintended logic.
* **Fix Suggestion:** Pass `--` before the positional argument if `dataq` supports it, or prefix the path to ensure it starts with a directory indicator:
  ```python
  cmd = [
      "dataq", "scan", "--", str(path),
      # ...
  ]
  ```
  Or:
  ```python
  cmd = [
      "dataq", "scan", f"./{path}",
      # ...
  ]
  ```

## HIGH

### Markdown Table Injection in PR Comment
* **Location:** `scripts/run_scan.py` (line 110)
* **Description:** In `_format_report`, the code attempts to sanitize the rationale for inclusion in a Markdown table:
  ```python
  rat = p["rationale"].replace("|", "\\|")
  ```
  However, it does not sanitize newline characters (`\n`). If a rationale contains a newline, it will break the Markdown table rendering, allowing for arbitrary Markdown or HTML injection in the PR comment.
* **Impact:** The resulting PR comment can be visually broken, or an attacker could inject malicious content into the GitHub UI.
* **Fix Suggestion:** Strip or replace newlines in the rationale text:
  ```python
  rat = p["rationale"].replace("|", "\\|").replace("\n", " ")
  ```

### Temporary Report Directory Clobbering
* **Location:** `scripts/run_scan.py` (line 59)
* **Description:** The script uses `path.stem` to create a directory for reports:
  ```python
  out_dir = Path("/tmp/dataq-action-reports") / path.stem
  ```
  If there are multiple files with the same name in different directories (e.g., `data/users.csv` and `archive/users.csv`), they will share the same stem (`users`) and write their reports into the same `/tmp/dataq-action-reports/users` directory, overwriting (`clobbering`) each other's `patches.json`.
* **Impact:** Data loss and incorrect PR comments (one file's findings will be reported for another, or missing entirely).
* **Fix Suggestion:** Use a hash of the full path, or maintain the directory structure. E.g.:
  ```python
  import hashlib
  path_hash = hashlib.md5(str(path).encode()).hexdigest()[:8]
  out_dir = Path("/tmp/dataq-action-reports") / f"{path.stem}_{path_hash}"
  ```

### Incorrect Git Fetch Logic
* **Location:** `scripts/run_scan.py` (lines 38-39)
* **Description:** The git fetch command fetches the remote base branch, but does not explicitly map it to the local `origin/{base}` ref:
  ```python
  subprocess.run(["git", "fetch", "--depth=1", "origin", base], ...)
  ```
  The subsequent command compares against `origin/{base}...HEAD`. If `origin/{base}` does not exist locally or is stale, the diff will fail or return incorrect results.
* **Impact:** The action may silently fail to discover changed files on some PRs.
* **Fix Suggestion:** Explicitly fetch into the tracking branch ref or diff against `FETCH_HEAD`:
  ```python
  subprocess.run(["git", "fetch", "--depth=1", "origin", f"{base}:refs/remotes/origin/{base}"], ...)
  ```

## MEDIUM

### Missing Pagination for GitHub API
* **Location:** `action.yml` (line 96)
* **Description:** The GitHub script uses `github.rest.issues.listComments` to find an existing sticky comment:
  ```javascript
  const { data: comments } = await github.rest.issues.listComments({ ... });
  ```
  By default, this API returns only the first 30 items. If a PR has more than 30 comments, the script might fail to find the existing `<!-- dataq-action -->` comment and will create a new one on every push, spamming the PR.
* **Impact:** Duplicate PR comments on active/long PRs.
* **Fix Suggestion:** Use `github.paginate` to fetch all comments:
  ```javascript
  const comments = await github.paginate(github.rest.issues.listComments, { ... });
  ```

### Runner Environment Pollution (Architecture)
* **Location:** `action.yml` (lines 50-52)
* **Description:** The composite action uses `actions/setup-python@v5` with a hardcoded `python-version: '3.12'`. Because it is a composite action, this step modifies the default Python environment for the entire GitHub Actions runner. If the user's workflow subsequently relies on a different Python version, it may break.
* **Impact:** High risk of breaking downstream steps in user workflows.
* **Fix Suggestion:** Instead of `setup-python`, consider installing `dataq-cli` in an isolated virtual environment (`python -m venv`) or using `pipx run`, and execute the Python script using the specific environment.

### Missing Test Coverage
* **Location:** Repository level
* **Description:** There are no automated tests for `scripts/run_scan.py` or the overall action logic. High-risk paths (like git diffing and shell execution) are completely untested.
* **Impact:** Maintainability risk and high chance of regressions during future updates.
* **Fix Suggestion:** Add a test suite (e.g., using `pytest`) targeting `scripts/run_scan.py`.
