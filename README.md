# GitHub Log Analyzer

Zero-dependency, deterministic failure diagnostics for GitHub Actions. Uses one shared Python core (`analyzer/`) wrapped as both a CLI and a GitHub Action (`action.yml`).

## Features (Python Stdlib Only)
- **Deterministic Root-Cause Engine (`analyzer/rules.py`):** Detects OOM kills (`exit code 137`), out-of-disk (`ENOSPC`), missing commands (`127`), permission errors (`126`/`EACCES`), missing env/masked secrets, Python/npm dependency failures, Docker build failures, network/rate-limit errors, and test failures without sending logs to external AI APIs.
- **Log Normalization & Context Extraction (`analyzer/parser.py`):** Strips ANSI color codes and timestamps, computes run duration, reads zipped GitHub log archives in memory, and formats output as `text`, `markdown`, or `json`.
- **Last Green Run Comparison (`analyzer/github_api.py`):** Compares a failed workflow run against the most recent passing run of the same workflow to surface where execution stopped and which steps were added.
- **One Core, Two Wrappers:**
  - **CLI:** `./gh-fail-analyzer`
  - **GitHub Action:** `action.yml` + `Dockerfile` (writes directly to `$GITHUB_STEP_SUMMARY`)

## Quick Start (Local)

```bash
# Run unit tests
python3 -m unittest discover -s tests -v

# Analyze a local log file (or downloaded GitHub .zip log bundle)
python3 -m analyzer.cli --log-file examples/sample_failed_run.log

# Analyze a remote GitHub Actions run (requires GITHUB_TOKEN or `gh auth login`)
python3 -m analyzer.cli --repo owner/repo --run-id 123456789 --format markdown
```

## Using as a GitHub Action

```yaml
- name: Analyze workflow failure
  if: failure()
  uses: roshansibi674-ux/github-log-analyzer@v1
```
