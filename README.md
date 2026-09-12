# dataq-action

GitHub Action that runs [`dataq`](https://github.com/Yuuqq/data-quality-analysis-system) on the CSV/Parquet/JSON files changed in a Pull Request and posts a sticky comment summarising the data-quality findings.

## Quick start

```yaml
# .github/workflows/dataq.yml
name: dataq

on:
  pull_request:
    paths:
      - '**/*.csv'
      - '**/*.parquet'

jobs:
  dataq:
    runs-on: ubuntu-latest
    permissions:
      contents: read
      pull-requests: write
    steps:
      - uses: actions/checkout@v4
        with:
          fetch-depth: 0
      - uses: Yuuqq/dataq-action@v1
```

That's it. On every PR that touches a data file, you'll get a sticky comment like:

> ## 🔍 dataq report
>
> Scanned **2 file(s)**, found **17 patch suggestion(s)** (16 auto-applicable at confidence ≥ 0.95).
>
> ### `data/books.csv`  —  17 suggestion(s), 16 auto-applicable
>
> | conf | kind | column | rationale |
> |---|---|---|---|
> | 0.99 | `drop_empty_col` | `error` | Column is 99.4% null — carries no signal. |
> | 0.95 | `coerce_date` | `birth_date` | 97% of non-null values parse as dates |
> | … | | | |

## Inputs

| input | default | description |
|---|---|---|
| `paths` | _(empty — auto-detect from PR diff)_ | Comma-separated globs of files to scan. |
| `min-confidence` | `0.95` | Minimum patch confidence to count as "auto-applicable". |
| `fail-on-patches` | `false` | Exit non-zero if any auto-applicable patches found (turns this into a CI gate). |
| `comment` | `true` | Post the report as a PR comment. Set `false` for fail-only mode. |
| `dataq-version` | _(empty — latest)_ | pip version spec, e.g. `==0.5.0`. |
| `source` | _(empty — install from PyPI)_ | Override install source. Use `"git"` to bootstrap from the main repo before PyPI publish, or pass any pip spec (URL, local path, fork). |

## Before PyPI publish

`dataq-cli` is not on PyPI yet. To use this action today, set `source: git` to install
straight from the main repo:

```yaml
- uses: Yuuqq/dataq-action@v1
  with:
    source: git
```

Once `pip install dataq-cli` works on PyPI, drop the `source` input.

## Outputs

| output | description |
|---|---|
| `patch-count` | Total patches found across all scanned files. |
| `auto-applicable-count` | Patches at or above `min-confidence`. |

## Modes

**Comment mode** (default) — friendly, non-blocking. Best for teams that want visibility without enforcement.

**Gate mode** — set `fail-on-patches: true`. The PR check fails until all auto-applicable patches are applied. Best for projects that ship CSV fixtures as part of the codebase.

## Development / Tests

To run the test suite locally, install the test dependencies and run `pytest`:

```bash
pip install -r requirements-dev.txt
python -m pytest tests/ -q
```

## License

MIT
