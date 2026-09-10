#!/usr/bin/env python3
"""dataq-action runner.

Discover data files (from `paths` input or via git diff against the PR base),
run `dataq scan --no-engine` on each one, aggregate patches, and emit:

  - GITHUB_OUTPUT: patch_count, auto_count, report_path
  - $GITHUB_STEP_SUMMARY: human-readable summary
  - report.md: the full markdown body to post as a PR comment
"""

from __future__ import annotations

import json
import os
import subprocess
import sys
from pathlib import Path
from typing import List, Tuple


SUPPORTED_SUFFIXES = {".csv", ".tsv", ".parquet", ".json", ".jsonl"}


def _glob_paths(spec: str) -> List[Path]:
    """Resolve comma-separated globs to existing files."""
    out: List[Path] = []
    for part in (s.strip() for s in spec.split(",") if s.strip()):
        for p in Path(".").glob(part):
            if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES:
                out.append(p)
    return out


def _git_changed_files(base: str) -> List[Path]:
    """Files changed vs the PR base ref."""
    try:
        subprocess.run(
            ["git", "fetch", "--depth=1", "origin", base],
            check=True, capture_output=True, text=True,
        )
        out = subprocess.run(
            ["git", "diff", "--name-only", "--diff-filter=ACM", f"origin/{base}...HEAD"],
            check=True, capture_output=True, text=True,
        )
    except subprocess.CalledProcessError as exc:
        print(f"::error::git command failed: {exc}", file=sys.stderr)
        if hasattr(exc, "stderr") and exc.stderr:
            print(exc.stderr.strip(), file=sys.stderr)
        sys.exit(1)
    except Exception as exc:
        print(f"::error::could not enumerate changed files: {exc}", file=sys.stderr)
        sys.exit(1)
    files: List[Path] = []
    for line in out.stdout.splitlines():
        p = Path(line.strip())
        if p.is_file() and p.suffix.lower() in SUPPORTED_SUFFIXES:
            files.append(p)
    return files


def _scan_one(path: Path) -> Tuple[Path, dict]:
    """Run `dataq scan --no-engine --no-open` and return (path, patches.json contents)."""
    out_dir = Path("/tmp/dataq-action-reports") / path.stem
    out_dir.mkdir(parents=True, exist_ok=True)
    patches_json = out_dir / "patches.json"
    cmd = [
        "dataq", "scan", f"./{path}",
        "--no-engine", "--no-open",
        "--reports-dir", str(out_dir),
        "--patches-json", str(patches_json),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True)
    if res.returncode != 0:
        print(f"::error::dataq scan failed on {path}: {res.stderr.strip()[:300]}", file=sys.stderr)
        sys.exit(1)
    if not patches_json.exists():
        print(f"::error::dataq scan completed but no patches.json generated for {path}", file=sys.stderr)
        sys.exit(1)
    return path, json.loads(patches_json.read_text(encoding="utf-8"))


def _format_report(results: List[Tuple[Path, dict]], min_conf: float) -> str:
    """Build the markdown comment body."""
    lines: List[str] = ["<!-- dataq-action -->", "## 🔍 dataq report", ""]
    total_patches = sum(len(r["patches"]) for _, r in results)
    auto_count = sum(
        1 for _, r in results for p in r["patches"]
        if p["confidence"] >= min_conf and p["auto_applicable"]
    )
    if total_patches == 0:
        lines.append("✅ **All scanned files are clean.** No patch suggestions.")
        return "\n".join(lines)

    lines.append(
        f"Scanned **{len(results)} file(s)**, found **{total_patches} patch suggestion(s)** "
        f"({auto_count} auto-applicable at confidence ≥ {min_conf})."
    )
    lines.append("")

    for path, report in results:
        patches = report["patches"]
        if not patches:
            lines.append(f"### `{path}`  —  ✅ clean")
            continue
        auto_here = sum(1 for p in patches if p["confidence"] >= min_conf and p["auto_applicable"])
        lines.append(
            f"### `{path}`  —  {len(patches)} suggestion(s), "
            f"{auto_here} auto-applicable"
        )
        lines.append("")
        lines.append("| conf | kind | column | rationale |")
        lines.append("|---|---|---|---|")
        for p in patches[:15]:  # cap per-file rows for readability
            col = str(p["column"] or "*").replace("`", "").replace("\n", " ").replace("|", "\\|")
            kind = str(p["kind"]).replace("`", "").replace("\n", " ").replace("|", "\\|")
            rat = str(p["rationale"]).replace("\n", " ").replace("|", "\\|")
            lines.append(f"| {p['confidence']:.2f} | `{kind}` | `{col}` | {rat} |")
        if len(patches) > 15:
            lines.append(f"| … | _and {len(patches) - 15} more_ |  |  |")
        lines.append("")

    if auto_count:
        lines.append("---")
        lines.append(
            f"💡 Run `dataq fix <file>.csv -o <file>.clean.csv` locally to apply the "
            f"{auto_count} auto-applicable patch(es)."
        )
    return "\n".join(lines)


def _write_outputs(report_path: Path, total: int, auto: int) -> None:
    out_path = os.environ.get("GITHUB_OUTPUT")
    if out_path:
        with open(out_path, "a", encoding="utf-8") as f:
            f.write(f"patch_count={total}\n")
            f.write(f"auto_count={auto}\n")
            f.write(f"report_path={report_path}\n")
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if summary_path:
        with open(summary_path, "a", encoding="utf-8") as f:
            f.write(report_path.read_text(encoding="utf-8"))
            f.write("\n")


def main() -> int:
    paths_spec = os.environ.get("DATAQ_PATHS", "")
    base_ref = os.environ.get("GITHUB_BASE_REF") or "main"
    min_conf = float(os.environ.get("DATAQ_MIN_CONFIDENCE", "0.95"))

    if paths_spec:
        targets = _glob_paths(paths_spec)
    else:
        targets = _git_changed_files(base_ref)

    if not targets:
        print("dataq-action: no data files to scan.")
        report_path = Path("/tmp/dataq-action-reports/empty.md")
        report_path.parent.mkdir(parents=True, exist_ok=True)
        report_path.write_text(
            "<!-- dataq-action -->\n## 🔍 dataq report\n\n"
            "_No CSV/Parquet/JSON data files changed in this PR._\n",
            encoding="utf-8",
        )
        _write_outputs(report_path, 0, 0)
        return 0

    print(f"dataq-action: scanning {len(targets)} file(s):")
    for t in targets:
        print(f"  - {t}")

    results = [_scan_one(t) for t in targets]

    body = _format_report(results, min_conf)
    report_path = Path("/tmp/dataq-action-reports/report.md")
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(body, encoding="utf-8")

    total = sum(len(r["patches"]) for _, r in results)
    auto = sum(
        1 for _, r in results for p in r["patches"]
        if p["confidence"] >= min_conf and p["auto_applicable"]
    )
    _write_outputs(report_path, total, auto)
    print(f"dataq-action: {total} patches, {auto} auto-applicable")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
