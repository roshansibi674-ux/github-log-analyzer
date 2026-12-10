"""Deterministic rule engine for GitHub Actions failures."""

from dataclasses import dataclass
import re
from typing import List, Pattern


@dataclass(frozen=True)
class FailureRule:
    """Single pattern rule mapping log signatures to root-cause guidance."""

    rule_id: str
    category: str
    title: str
    pattern: Pattern[str]
    suggestion: str
    severity: str = "high"


FAILURE_RULES: List[FailureRule] = [
    FailureRule(
        rule_id="oom_sigkill",
        category="Resource Limit",
        title="Out of Memory / Process Killed (Exit Code 137)",
        pattern=re.compile(r"(exit code 137|Killed\b|Out of memory|ENOMEM|JavaScript heap out of memory)", re.IGNORECASE),
        suggestion="Process ran out of RAM. Reduce test/build concurrency (e.g. -j2), increase Node heap (--max-old-space-size), or switch to a larger runner.",
    ),
    FailureRule(
        rule_id="disk_full",
        category="Resource Limit",
        title="Runner Out of Disk Space",
        pattern=re.compile(r"(No space left on device|ENOSPC)", re.IGNORECASE),
        suggestion="Clean up unused Docker images/SDKs before building (e.g. jlumbroso/free-disk-space) or prune build caches.",
    ),
    FailureRule(
        rule_id="cmd_not_found",
        category="Environment",
        title="Command Not Found (Exit Code 127)",
        pattern=re.compile(r"(command not found|exit code 127|not recognized as an internal or external command)", re.IGNORECASE),
        suggestion="Tool is missing from PATH or not installed on the runner. Add an explicit setup/install step or verify PATH.",
    ),
    FailureRule(
        rule_id="permission_denied",
        category="Permissions",
        title="Permission Denied (Exit Code 126 / EACCES)",
        pattern=re.compile(r"(Permission denied|EACCES|exit code 126|Resource not accessible by integration)", re.IGNORECASE),
        suggestion="For script files, run `chmod +x` and commit. For GitHub API/PR actions, check `permissions:` block in your workflow YAML.",
    ),
    FailureRule(
        rule_id="missing_env_or_secret",
        category="Configuration",
        title="Missing Environment Variable or Masked Secret",
        pattern=re.compile(r"(unbound variable|KeyError:\s*['\"][A-Z0-9_]+['\"]|missing required environment variable|\*\*\*.*(empty|missing|invalid))", re.IGNORECASE),
        suggestion="Verify repository/environment secrets and `.env` defaults. Add an early fail-fast check for required env vars.",
    ),
    FailureRule(
        rule_id="missing_file",
        category="Path / Build",
        title="Missing File or Directory",
        pattern=re.compile(r"(No such file or directory|FileNotFoundError|ENOENT: no such file)", re.IGNORECASE),
        suggestion="Check `working-directory`, relative paths, or whether `actions/checkout` ran before this step.",
    ),
    FailureRule(
        rule_id="python_dep_error",
        category="Dependencies",
        title="Python Dependency / Import Failure",
        pattern=re.compile(r"(ModuleNotFoundError:|ImportError:|ResolutionImpossible|Could not find a version that satisfies)", re.IGNORECASE),
        suggestion="Pin conflicting package versions in requirements.txt/pyproject.toml and verify the Python version in `actions/setup-python`.",
    ),
    FailureRule(
        rule_id="node_dep_error",
        category="Dependencies",
        title="Node / npm Dependency Failure",
        pattern=re.compile(r"(npm ERR!|ERR_PNPM_|Cannot find module ['\"])", re.IGNORECASE),
        suggestion="Ensure package-lock.json/pnpm-lock.yaml is up to date and retry with a clean `actions/cache` key.",
    ),
    FailureRule(
        rule_id="docker_build_error",
        category="Container / Docker",
        title="Docker Build or Registry Failure",
        pattern=re.compile(r"(failed to solve:|manifest .* not found|pull access denied|executor failed running)", re.IGNORECASE),
        suggestion="Verify Dockerfile base image tags, build context paths, and registry login credentials.",
    ),
    FailureRule(
        rule_id="network_or_rate_limit",
        category="Network / API",
        title="Network Timeout or Rate Limit",
        pattern=re.compile(r"(ETIMEDOUT|ECONNREFUSED|Connection reset by peer|API rate limit exceeded|HTTP 429)", re.IGNORECASE),
        suggestion="Upstream service timed out or rate-limited the runner. Add retries/caching or authenticate requests with GITHUB_TOKEN.",
    ),
    FailureRule(
        rule_id="test_failure",
        category="Tests",
        title="Test Suite Assertion Failure",
        pattern=re.compile(r"(AssertionError|FAIL\s+\S+|=== FAIL:|FAILED\s+\S+::)", re.IGNORECASE),
        suggestion="Review the failing test output below and compare against the last green run to check for code regressions or flaky tests.",
        severity="medium",
    ),
]


def match_rules(lines: List[str]) -> List[FailureRule]:
    """Return unique matching FailureRules in priority order for the given log lines."""
    matched: List[FailureRule] = []
    seen_ids = set()
    joined = "\n".join(lines)
    for rule in FAILURE_RULES:
        if rule.rule_id not in seen_ids and rule.pattern.search(joined):
            matched.append(rule)
            seen_ids.add(rule.rule_id)
    return matched
