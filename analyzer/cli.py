"""CLI and GitHub Action entrypoint for github-log-analyzer."""

import argparse
import os
import sys
from typing import Callable, Dict, List, Optional

from analyzer.github_api import GitHubClient, compare_with_green_run
from analyzer.parser import (
    AnalysisReport,
    analyze_log_text,
    extract_logs_from_zip,
    format_json,
    format_markdown,
    format_text,
)

FORMATTERS: Dict[str, Callable[[List[AnalysisReport]], str]] = {
    "markdown": format_markdown,
    "text": format_text,
    "json": format_json,
}


def analyze_local_file(path: str) -> List[AnalysisReport]:
    """Analyze a local `.log`/`.txt` file or a downloaded GitHub Actions `.zip` log archive."""
    if path.lower().endswith(".zip"):
        with open(path, "rb") as handle:
            log_map = extract_logs_from_zip(handle.read())
        return [analyze_log_text(content, source_name=name) for name, content in log_map.items()]

    with open(path, "r", encoding="utf-8", errors="replace") as handle:
        content = handle.read()
    return [analyze_log_text(content, source_name=os.path.basename(path))]


def analyze_remote_run(repo: str, run_id: int, token: Optional[str] = None) -> List[AnalysisReport]:
    """Fetch a GitHub Actions workflow run, compare with last green run, and analyze logs."""
    client = GitHubClient(token=token)
    failed_run = client.get_run(repo, run_id)
    failed_jobs = client.get_jobs(repo, run_id)

    green_run = None
    green_jobs = None
    workflow_id = failed_run.get("workflow_id")
    if workflow_id:
        green_run = client.find_last_green_run(repo, int(workflow_id), run_id)
        if green_run:
            green_jobs = client.get_jobs(repo, int(green_run["id"]))

    comparison_notes = compare_with_green_run(failed_run, failed_jobs, green_run, green_jobs)
    zip_bytes = client.download_run_logs_zip(repo, run_id)
    log_map = extract_logs_from_zip(zip_bytes)

    reports: List[AnalysisReport] = []
    for idx, (name, content) in enumerate(log_map.items()):
        notes = comparison_notes if idx == 0 else []
        reports.append(analyze_log_text(content, source_name=name, comparison_notes=notes))
    return reports


def write_step_summary(markdown_output: str) -> None:
    """Append rendered markdown to `$GITHUB_STEP_SUMMARY` when running in GitHub Actions."""
    summary_path = os.environ.get("GITHUB_STEP_SUMMARY")
    if not summary_path:
        return
    with open(summary_path, "a", encoding="utf-8") as handle:
        handle.write("\n" + markdown_output)


def build_parser() -> argparse.ArgumentParser:
    """Build CLI argument parser."""
    parser = argparse.ArgumentParser(
        prog="gh-fail-analyzer",
        description="Zero-dependency GitHub Actions failure & log analyzer.",
    )
    parser.add_argument("--log-file", help="Path to a local .log or .zip GitHub Actions log.")
    parser.add_argument("--repo", help="GitHub repository in `owner/repo` format.")
    parser.add_argument("--run-id", type=int, help="GitHub Actions workflow run ID.")
    parser.add_argument("--token", help="GitHub token (defaults to GITHUB_TOKEN or `gh auth token`).")
    parser.add_argument(
        "--github-action",
        action="store_true",
        help="Read repo/run from GitHub Actions env and write to $GITHUB_STEP_SUMMARY.",
    )
    parser.add_argument(
        "--format",
        choices=sorted(FORMATTERS.keys()),
        default="text",
        help="Output format (default: text; defaults to markdown with --github-action).",
    )
    return parser


def main(argv: Optional[List[str]] = None) -> int:
    """CLI entrypoint."""
    parser = build_parser()
    args = parser.parse_args(argv)

    repo = args.repo or os.environ.get("GITHUB_REPOSITORY")
    run_id = args.run_id or (int(os.environ["GITHUB_RUN_ID"]) if os.environ.get("GITHUB_RUN_ID") else None)
    output_format = "markdown" if args.github_action and args.format == "text" else args.format

    if args.log_file:
        reports = analyze_local_file(args.log_file)
    elif repo and run_id:
        reports = analyze_remote_run(repo, run_id, token=args.token)
    else:
        parser.error("Provide either --log-file or both --repo and --run-id (or --github-action).")
        return 2

    rendered = FORMATTERS[output_format](reports)
    sys.stdout.write(rendered)

    if args.github_action:
        write_step_summary(format_markdown(reports))

    return 0


if __name__ == "__main__":
    raise SystemExit(main())
