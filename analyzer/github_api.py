"""Lightweight GitHub REST API client using Python stdlib only."""

import json
import os
import subprocess
from typing import Any, Dict, List, Optional
import urllib.request

API_BASE = "https://api.github.com"


def resolve_token(explicit_token: Optional[str] = None) -> Optional[str]:
    """Resolve a GitHub token from argument, environment, or `gh auth token`."""
    if explicit_token:
        return explicit_token
    for env_key in ("GITHUB_TOKEN", "GH_TOKEN"):
        if os.environ.get(env_key):
            return os.environ[env_key]
    try:
        result = subprocess.run(
            ["gh", "auth", "token"],
            capture_output=True,
            text=True,
            check=True,
            timeout=5,
        )
        token = result.stdout.strip()
        return token or None
    except (FileNotFoundError, subprocess.SubprocessError):
        return None


class GitHubClient:
    """Minimal read-only client for GitHub Actions runs, jobs, and logs."""

    def __init__(self, token: Optional[str] = None) -> None:
        self.token = resolve_token(token)

    def _request_bytes(self, url: str) -> bytes:
        headers = {
            "Accept": "application/vnd.github+json",
            "User-Agent": "github-log-analyzer/0.1.0",
        }
        if self.token:
            headers["Authorization"] = f"Bearer {self.token}"
        req = urllib.request.Request(url, headers=headers)
        with urllib.request.urlopen(req, timeout=30) as resp:
            return resp.read()

    def _get_json(self, path: str) -> Dict[str, Any]:
        raw = self._request_bytes(f"{API_BASE}{path}")
        return json.loads(raw.decode("utf-8"))

    def get_run(self, repo: str, run_id: int) -> Dict[str, Any]:
        """Fetch metadata for a single workflow run."""
        return self._get_json(f"/repos/{repo}/actions/runs/{run_id}")

    def get_jobs(self, repo: str, run_id: int) -> List[Dict[str, Any]]:
        """Fetch jobs for a workflow run."""
        data = self._get_json(f"/repos/{repo}/actions/runs/{run_id}/jobs?per_page=100")
        return data.get("jobs", [])

    def download_run_logs_zip(self, repo: str, run_id: int) -> bytes:
        """Download zipped logs for a workflow run."""
        return self._request_bytes(f"{API_BASE}/repos/{repo}/actions/runs/{run_id}/logs")

    def find_last_green_run(self, repo: str, workflow_id: int, before_run_id: int) -> Optional[Dict[str, Any]]:
        """Return the most recent successful run of the same workflow before `before_run_id`."""
        data = self._get_json(
            f"/repos/{repo}/actions/workflows/{workflow_id}/runs?status=success&per_page=10"
        )
        for run in data.get("workflow_runs", []):
            if run.get("id") != before_run_id:
                return run
        return None


def compare_with_green_run(
    failed_run: Dict[str, Any],
    failed_jobs: List[Dict[str, Any]],
    green_run: Optional[Dict[str, Any]],
    green_jobs: Optional[List[Dict[str, Any]]],
) -> List[str]:
    """Produce human-readable diff notes comparing a failed run to the last passing run."""
    if not green_run:
        return ["No previous successful run found for this workflow to compare against."]

    notes: List[str] = [
        f"Last green run: #{green_run.get('run_number')} (commit `{str(green_run.get('head_sha', ''))[:7]}`)"
    ]

    green_by_name: Dict[str, Dict[str, Any]] = {
        job.get("name", ""): job for job in (green_jobs or [])
    }

    for job in failed_jobs:
        name = job.get("name", "unknown")
        conclusion = job.get("conclusion")
        if conclusion != "failure":
            continue
        failed_step = next(
            (s.get("name") for s in job.get("steps", []) if s.get("conclusion") == "failure"),
            "unknown step",
        )
        notes.append(f"Failed job `{name}` stopped at step `{failed_step}`.")

        prev_job = green_by_name.get(name)
        if prev_job:
            prev_steps = {s.get("name") for s in prev_job.get("steps", [])}
            curr_steps = {s.get("name") for s in job.get("steps", [])}
            added_steps = sorted(s for s in (curr_steps - prev_steps) if s)
            if added_steps:
                notes.append(f"New steps since last green run in `{name}`: {', '.join(added_steps)}")

    return notes
