import json
import subprocess
import sys
from pathlib import Path
from unittest.mock import MagicMock

import pytest

# Adding scripts directory to sys.path to import run_scan
sys.path.insert(0, str(Path(__file__).parent.parent / "scripts"))
import run_scan


def test_glob_paths(tmp_path, monkeypatch):
    monkeypatch.chdir(tmp_path)

    # Create some files
    (tmp_path / "a.csv").touch()
    (tmp_path / "b.parquet").touch()
    (tmp_path / "c.json").touch()
    (tmp_path / "d.txt").touch()  # Unsupported
    (tmp_path / "nested").mkdir()
    (tmp_path / "nested" / "e.tsv").touch()

    # Empty
    assert run_scan._glob_paths("") == []

    # Matching
    res = run_scan._glob_paths("*.csv, *.parquet")
    assert len(res) == 2
    assert Path("a.csv") in res
    assert Path("b.parquet") in res

    # Non-matching
    assert run_scan._glob_paths("*.xyz") == []

    # Filtering unsupported
    res = run_scan._glob_paths("*.txt")
    assert len(res) == 0

    # Recursive
    res = run_scan._glob_paths("**/*.tsv")
    assert len(res) == 1
    assert Path("nested/e.tsv") in res


def test_git_changed_files(tmp_path, monkeypatch, mocker):
    monkeypatch.chdir(tmp_path)
    # Create the files so p.is_file() returns True
    (tmp_path / "a.csv").touch()
    (tmp_path / "b.txt").touch()
    (tmp_path / "c.parquet").touch()

    mock_run = mocker.patch("subprocess.run")

    # Simulate git diff output
    mock_fetch = MagicMock()
    mock_fetch.returncode = 0
    mock_out = MagicMock()
    mock_out.stdout = "a.csv\nb.txt\nc.parquet\n"
    mock_out.returncode = 0
    mock_run.side_effect = [mock_fetch, mock_out] # fetch, then diff

    res = run_scan._git_changed_files("main")

    # b.txt should be filtered out
    assert len(res) == 2
    assert Path("a.csv") in res
    assert Path("c.parquet") in res

    mock_run.assert_any_call(
        ["git", "diff", "--name-only", "--diff-filter=ACM", "origin/main...HEAD"],
        check=True, capture_output=True, text=True
    )


def test_git_changed_files_error(mocker, capsys):
    mock_run = mocker.patch("subprocess.run")
    mock_run.side_effect = Exception("git error")

    res = run_scan._git_changed_files("main")

    assert res == []
    captured = capsys.readouterr()
    assert "could not enumerate changed files: git error" in captured.err


def test_scan_one_success(tmp_path, mocker):
    mock_run = mocker.patch("subprocess.run")
    mock_res = MagicMock()
    mock_res.returncode = 0
    mock_run.return_value = mock_res

    # Mock Patches JSON
    out_dir = Path("/tmp/dataq-action-reports") / "test_file"
    out_dir.mkdir(parents=True, exist_ok=True)
    patches_json = out_dir / "patches.json"
    patches_data = {"version": 1, "count": 1, "patches": [{"kind": "drop_empty_col"}]}
    patches_json.write_text(json.dumps(patches_data))

    res_path, res_dict = run_scan._scan_one(Path("test_file.csv"))

    assert res_path == Path("test_file.csv")
    assert res_dict == patches_data


def test_scan_one_fail(tmp_path, mocker):
    mock_run = mocker.patch("subprocess.run")
    mock_res = MagicMock()
    mock_res.returncode = 1
    mock_res.stderr = "error message"
    mock_run.return_value = mock_res

    res_path, res_dict = run_scan._scan_one(Path("test_file.csv"))

    assert res_path == Path("test_file.csv")
    assert res_dict == {"version": 1, "count": 0, "patches": []}


def test_format_report_clean():
    results = [(Path("clean.csv"), {"patches": []})]
    report = run_scan._format_report(results, min_conf=0.95)

    assert "<!-- dataq-action -->" in report
    assert "All scanned files are clean" in report


def test_format_report_with_patches():
    results = [
        (Path("dirty.csv"), {
            "patches": [
                {
                    "confidence": 0.99,
                    "auto_applicable": True,
                    "kind": "drop_empty_col",
                    "column": "error",
                    "rationale": "Column is 99.4% null | carries no signal."
                },
                {
                    "confidence": 0.50,
                    "auto_applicable": False,
                    "kind": "coerce_date",
                    "column": "birth_date",
                    "rationale": "Maybe a date"
                }
            ]
        })
    ]
    report = run_scan._format_report(results, min_conf=0.95)

    assert "Scanned **1 file(s)**, found **2 patch suggestion(s)** (1 auto-applicable at confidence ≥ 0.95)" in report
    assert "dirty.csv" in report
    assert "`drop_empty_col`" in report
    assert "`error`" in report
    assert "Column is 99.4% null \\| carries no signal." in report # Check escaping
    assert "💡 Run `dataq fix <file>.csv -o <file>.clean.csv` locally to apply the 1 auto-applicable patch(es)." in report


def test_main(mocker, monkeypatch, tmp_path):
    monkeypatch.setenv("DATAQ_PATHS", "test.csv")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github_output"))
    monkeypatch.setenv("GITHUB_STEP_SUMMARY", str(tmp_path / "github_step_summary"))

    mocker.patch("run_scan._glob_paths", return_value=[Path("test.csv")])
    mocker.patch("run_scan._scan_one", return_value=(Path("test.csv"), {"patches": []}))

    res = run_scan.main()

    assert res == 0
    assert (tmp_path / "github_output").exists()
    assert (tmp_path / "github_step_summary").exists()


def test_main_no_files(mocker, monkeypatch, tmp_path):
    monkeypatch.setenv("DATAQ_PATHS", "test.csv")
    monkeypatch.setenv("GITHUB_OUTPUT", str(tmp_path / "github_output"))

    mocker.patch("run_scan._glob_paths", return_value=[])

    res = run_scan.main()

    assert res == 0
    assert "patch_count=0" in (tmp_path / "github_output").read_text()
