"""Held-out Gate #4 calibration benchmark verification."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import benchmark
import cli


class BenchmarkTests(unittest.TestCase):
    def test_load_corpus_and_skipped_notice_filtering(self):
        self.assertEqual(
            benchmark._detected_rules([
                {"rule": "color-contrast", "status": "REVIEW", "reason": "skipped"},
                {"rule": "state-focus-visible", "status": "REVIEW", "observed": "keyboard interaction not exercised"},
                {"rule": "shape-signifiers", "status": "FAIL"},
            ]),
            {"shape-signifiers"},
        )
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            with self.assertRaises(ValueError):
                benchmark.load_corpus(root)
            (root / "manifest.yaml").write_text("- id: bad\n  file: ../escape.html\n", encoding="utf-8")
            with self.assertRaises(ValueError):
                benchmark.load_corpus(root)

    def test_cli_benchmark_passes_gate4_with_zero_false_positives(self):
        out = StringIO()
        with redirect_stdout(out):
            code = cli.main(["benchmark", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["schema_version"], "benchmark/1")
        self.assertEqual(report["corpus_size"], 64)
        self.assertIn("synthetic", report["by_slice"])
        self.assertIn("realistic", report["by_slice"])
        self.assertIn("realworld", report["by_slice"])
        self.assertEqual(
            report["aggregate"]["fp"], 0,
            f"False positives on clean corpus: {[p for p in report['pages'] if p['false_positive_rules']]}",
        )
        self.assertEqual(
            report["aggregate"]["fn"], 0,
            f"Missed flaws on flawed corpus: {[p for p in report['pages'] if p['missed_rules']]}",
        )
        self.assertEqual(report["aggregate"]["tp"], 32)
        self.assertEqual(report["aggregate"]["tn"], 32)
        self.assertTrue(report["gate4"]["passes_gate4"], report["gate4"])
        self.assertTrue(report["passed"])


if __name__ == "__main__":
    unittest.main()
