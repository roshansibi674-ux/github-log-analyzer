"""Log normalization, zip extraction, failure extraction, and report formatting."""

from dataclasses import asdict, dataclass
from datetime import datetime
import io
import json
import re
from typing import Dict, List, Optional, Tuple
import zipfile

from analyzer.rules import FailureRule, match_rules

ANSI_RE = re.compile(r"\x1b\[[0-9;]*[mGKHF]")
TIMESTAMP_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d+)?Z)\s+(.*)$")
GHA_ERROR_RE = re.compile(r"##\[error\](.*)")
GROUP_START_RE = re.compile(r"##\[group\](.*)")
GROUP_END_RE = re.compile(r"##\[endgroup\]")
ERROR_SIGNAL_RE = re.compile(
    r"(^|\s)(error:|fatal:|exception:|traceback|npm err!|failed:|process completed with exit code [1-9]\d*|killed\b|assertionerror|modulenotfounderror|filenotfounderror|permission denied|no such file)",
    re.IGNORECASE,
)
BENIGN_TEST_NAME_RE = re.compile(r"test_[a-z0-9_]*error[a-z0-9_]*.*\b(passed|ok)\b", re.IGNORECASE)


@dataclass
class ErrorSnippet:
    """Extracted failure snippet with surrounding lines for context."""

    line_number: int
    group: str
    lines: List[str]


@dataclass
class AnalysisReport:
    """Structured analysis output for a workflow log or run."""

    source_name: str
    total_lines: int
    duration_seconds: Optional[float]
    matched_rules: List[Dict[str, str]]
    snippets: List[ErrorSnippet]
    comparison_notes: List[str]

    def to_dict(self) -> Dict[str, object]:
        """Convert report to a JSON-serializable dictionary."""
        return {
            "source_name": self.source_name,
            "total_lines": self.total_lines,
            "duration_seconds": self.duration_seconds,
            "matched_rules": self.matched_rules,
            "snippets": [asdict(s) for s in self.snippets],
            "comparison_notes": self.comparison_notes,
        }


def strip_ansi(text: str) -> str:
    """Remove ANSI terminal color/control sequences."""
    return ANSI_RE.sub("", text)


def parse_timestamp(raw: str) -> Optional[datetime]:
    """Parse an ISO-8601 UTC timestamp from a GitHub Actions log line."""
    trimmed = raw.rstrip("Z")
    if "." in trimmed:
        base, frac = trimmed.split(".", 1)
        trimmed = f"{base}.{frac[:6]}"
    for fmt in ("%Y-%m-%dT%H:%M:%S.%f", "%Y-%m-%dT%H:%M:%S"):
        try:
            return datetime.strptime(trimmed, fmt)
        except ValueError:
            continue
    return None


def normalize_lines(raw_text: str) -> Tuple[List[str], Optional[float]]:
    """Strip ANSI codes/timestamps and compute total duration if timestamps exist."""
    clean_lines: List[str] = []
    first_ts: Optional[datetime] = None
    last_ts: Optional[datetime] = None

    for raw_line in raw_text.splitlines():
        no_ansi = strip_ansi(raw_line)
        match = TIMESTAMP_RE.match(no_ansi)
        if match:
            ts = parse_timestamp(match.group(1))
            if ts is not None:
                if first_ts is None:
                    first_ts = ts
                last_ts = ts
            clean_lines.append(match.group(2))
        else:
            clean_lines.append(no_ansi)

    duration: Optional[float] = None
    if first_ts and last_ts and last_ts >= first_ts:
        duration = round((last_ts - first_ts).total_seconds(), 2)
    return clean_lines, duration


def extract_error_snippets(clean_lines: List[str], context: int = 2, max_snippets: int = 5) -> List[ErrorSnippet]:
    """Extract high-signal failure lines with surrounding context without duplicates."""
    snippets: List[ErrorSnippet] = []
    covered_until = -1
    current_group = "Workflow Root"

    for idx, line in enumerate(clean_lines):
        group_match = GROUP_START_RE.search(line)
        if group_match:
            current_group = group_match.group(1).strip() or current_group
            continue
        if GROUP_END_RE.search(line):
            current_group = "Workflow Root"
            continue

        if idx <= covered_until:
            continue

        is_gha_error = bool(GHA_ERROR_RE.search(line))
        is_signal = bool(ERROR_SIGNAL_RE.search(line)) and not BENIGN_TEST_NAME_RE.search(line)
        if not (is_gha_error or is_signal):
            continue

        start = max(0, idx - context)
        end = min(len(clean_lines), idx + context + 1)
        snippets.append(
            ErrorSnippet(
                line_number=idx + 1,
                group=current_group,
                lines=clean_lines[start:end],
            )
        )
        covered_until = end - 1
        if len(snippets) >= max_snippets:
            break

    return snippets


def analyze_log_text(
    raw_text: str,
    source_name: str = "workflow.log",
    comparison_notes: Optional[List[str]] = None,
) -> AnalysisReport:
    """Analyze normalized GitHub Actions log text into a structured report."""
    clean_lines, duration = normalize_lines(raw_text)
    rules: List[FailureRule] = match_rules(clean_lines)
    snippets = extract_error_snippets(clean_lines)

    return AnalysisReport(
        source_name=source_name,
        total_lines=len(clean_lines),
        duration_seconds=duration,
        matched_rules=[
            {
                "rule_id": r.rule_id,
                "category": r.category,
                "title": r.title,
                "suggestion": r.suggestion,
                "severity": r.severity,
            }
            for r in rules
        ],
        snippets=snippets,
        comparison_notes=comparison_notes or [],
    )


def extract_logs_from_zip(zip_bytes: bytes) -> Dict[str, str]:
    """Read individual log files from a GitHub Actions zip archive."""
    logs: Dict[str, str] = {}
    with zipfile.ZipFile(io.BytesIO(zip_bytes)) as archive:
        for name in sorted(archive.namelist()):
            if name.endswith("/"):
                continue
            with archive.open(name) as handle:
                logs[name] = handle.read().decode("utf-8", errors="replace")
    return logs


def format_markdown(reports: List[AnalysisReport]) -> str:
    """Render one or more AnalysisReports as GitHub-flavored Markdown."""
    sections: List[str] = ["## GitHub Actions Failure Analysis\n"]
    for report in reports:
        duration_str = f"{report.duration_seconds}s" if report.duration_seconds is not None else "N/A"
        sections.append(f"### `{report.source_name}` ({report.total_lines} lines, duration: {duration_str})\n")

        if report.comparison_notes:
            sections.append("**Run Comparison vs. Last Green Run:**")
            for note in report.comparison_notes:
                sections.append(f"- {note}")
            sections.append("")

        if report.matched_rules:
            sections.append("**Detected Root Causes:**")
            for rule in report.matched_rules:
                sections.append(f"- **[{rule['category']}] {rule['title']}**")
                sections.append(f"  - *Fix:* {rule['suggestion']}")
            sections.append("")
        else:
            sections.append("_No known failure rule matched; check extracted error lines below._\n")

        if report.snippets:
            sections.append("**Relevant Log Context:**")
            for snippet in report.snippets:
                sections.append(f"Step/Group: `{snippet.group}` (line {snippet.line_number})")
                sections.append("```text")
                sections.extend(snippet.lines)
                sections.append("```")
        else:
            sections.append("_No explicit error lines found in this log._\n")

    return "\n".join(sections).strip() + "\n"


def format_text(reports: List[AnalysisReport]) -> str:
    """Render one or more AnalysisReports for plain terminal output."""
    out: List[str] = []
    for report in reports:
        duration_str = f"{report.duration_seconds}s" if report.duration_seconds is not None else "N/A"
        out.append(f"=== {report.source_name} ({report.total_lines} lines, {duration_str}) ===")
        for note in report.comparison_notes:
            out.append(f"  [diff] {note}")
        if report.matched_rules:
            out.append("Detected Causes:")
            for rule in report.matched_rules:
                out.append(f"  - [{rule['category']}] {rule['title']}")
                out.append(f"    Fix: {rule['suggestion']}")
        if report.snippets:
            out.append("Log Snippets:")
            for snippet in report.snippets:
                out.append(f"  @ {snippet.group} (line {snippet.line_number}):")
                for line in snippet.lines:
                    out.append(f"    | {line}")
        out.append("")
    return "\n".join(out).strip() + "\n"


def format_json(reports: List[AnalysisReport]) -> str:
    """Render reports as formatted JSON."""
    return json.dumps([r.to_dict() for r in reports], indent=2) + "\n"
