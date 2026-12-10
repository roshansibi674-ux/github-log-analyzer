"""Unit tests for github-log-analyzer."""

import io
import json
import os
import tempfile
import unittest
import zipfile

from analyzer.cli import main
from analyzer.github_api import compare_with_green_run
from analyzer.parser import (
    analyze_log_text,
    extract_logs_from_zip,
    format_markdown,
)


SAMPLE_LOG = """2026-12-09T10:00:00.0000000Z ##[group]Run tests
2026-12-09T10:00:01.0000000Z test_error_handling ok
2026-12-09T10:00:10.5000000Z \x1b[31mKilled\x1b[0m
2026-12-09T10:00:11.0000000Z ##[error]Process completed with exit code 137.
2026-12-09T10:00:11.0000000Z ##[endgroup]
"""


class AnalyzerTests(unittest.TestCase):
    def test_analyze_log_strips_ansi_calculates_duration_and_matches_oom(self) -> None:
        report = analyze_log_text(SAMPLE_LOG, source_name="ci.log")
        self.assertEqual(report.total_lines, 5)
        self.assertEqual(report.duration_seconds, 11.0)
        rule_ids = [r["rule_id"] for r in report.matched_rules]
        self.assertIn("oom_sigkill", rule_ids)
        self.assertEqual(len(report.snippets), 1)
        self.assertEqual(report.snippets[0].group, "Run tests")
        self.assertNotIn("\x1b[31m", "\n".join(report.snippets[0].lines))

    def test_benign_test_name_not_flagged_alone(self) -> None:
        log = "2026-12-09T10:00:01Z test_error_handling passed\n"
        report = analyze_log_text(log)
        self.assertEqual(report.matched_rules, [])
        self.assertEqual(report.snippets, [])

    def test_extract_logs_from_zip_and_format_markdown(self) -> None:
        buf = io.BytesIO()
        with zipfile.ZipFile(buf, "w") as zf:
            zf.writestr("1_build.txt", "2026-12-09T10:00:00Z npm ERR! code EACCES\n")
        logs = extract_logs_from_zip(buf.getvalue())
        self.assertIn("1_build.txt", logs)
        report = analyze_log_text(logs["1_build.txt"], source_name="1_build.txt")
        md = format_markdown([report])
        self.assertIn("Node / npm Dependency Failure", md)
        self.assertIn("```text", md)

    def test_compare_with_green_run_reports_stopped_step_and_added_step(self) -> None:
        failed_jobs = [
            {
                "name": "test",
                "conclusion": "failure",
                "steps": [{"name": "Checkout"}, {"name": "NewLintStep", "conclusion": "failure"}],
            }
        ]
        green_run = {"run_number": 41, "head_sha": "abc1234def"}
        green_jobs = [{"name": "test", "steps": [{"name": "Checkout"}]}]
        notes = compare_with_green_run({}, failed_jobs, green_run, green_jobs)
        joined = "\n".join(notes)
        self.assertIn("#41", joined)
        self.assertIn("NewLintStep", joined)

    def test_cli_local_file_json_and_github_action_summary(self) -> None:
        with tempfile.TemporaryDirectory() as tmpdir:
            log_path = os.path.join(tmpdir, "run.log")
            summary_path = os.path.join(tmpdir, "summary.md")
            with open(log_path, "w", encoding="utf-8") as f:
                f.write(SAMPLE_LOG)

            stdout_buf = io.StringIO()
            old_stdout = os.sys.stdout
            try:
                os.sys.stdout = stdout_buf
                code = main(["--log-file", log_path, "--format", "json"])
            finally:
                os.sys.stdout = old_stdout
            self.assertEqual(code, 0)
            parsed = json.loads(stdout_buf.getvalue())
            self.assertEqual(parsed[0]["matched_rules"][0]["rule_id"], "oom_sigkill")

            os.environ["GITHUB_STEP_SUMMARY"] = summary_path
            try:
                stdout_buf2 = io.StringIO()
                old_stdout = os.sys.stdout
                try:
                    os.sys.stdout = stdout_buf2
                    code2 = main(["--log-file", log_path, "--github-action"])
                finally:
                    os.sys.stdout = old_stdout
                self.assertEqual(code2, 0)
            finally:
                os.environ.pop("GITHUB_STEP_SUMMARY", None)

            with open(summary_path, "r", encoding="utf-8") as f:
                summary_text = f.read()
            self.assertIn("Out of Memory / Process Killed", summary_text)


if __name__ == "__main__":
    unittest.main()
