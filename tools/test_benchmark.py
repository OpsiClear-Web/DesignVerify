"""Held-out Gate #4 calibration benchmark verification."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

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

    def test_scaffold_repro_cli_and_validation(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repro = root / "repro.html"
            repro.write_text("<!doctype html><html lang='en'><title>Repro</title><p>Lorem ipsum dolor sit.</p></html>", encoding="utf-8")
            corpus_dir = root / "regressions"

            out = StringIO()
            with redirect_stdout(out):
                code = cli.main([
                    "benchmark", "--corpus", str(corpus_dir),
                    "--add-repro", str(repro), "--id", "stub-copy-repro",
                    "--expect", "state-placeholder-content", "--json",
                ])
            self.assertEqual(code, 0, out.getvalue())
            info = json.loads(out.getvalue())
            self.assertEqual(info["schema_version"], "benchmark-repro/1")
            self.assertEqual(info["kind"], "flawed")
            self.assertEqual(info["expected_rules"], ["state-placeholder-content"])
            loaded = benchmark.load_corpus(corpus_dir)
            self.assertEqual(loaded[-1]["id"], "stub-copy-repro")
            self.assertEqual(loaded[-1]["slice"], "regression")

            # Duplicate ID refused.
            with self.assertRaises(ValueError):
                benchmark.scaffold_repro(corpus_dir, "stub-copy-repro", repro, expected_rules=("state-placeholder-content",))
            # Unknown rule ID refused.
            with self.assertRaises(ValueError):
                benchmark.scaffold_repro(corpus_dir, "bad-rule-repro", repro, expected_rules=("no-such-rule",))
            # Invalid slug refused.
            with self.assertRaises(ValueError):
                benchmark.scaffold_repro(corpus_dir, "BAD/SLUG", repro)

    def test_invalid_regression_inputs_do_not_pass_as_clean(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            repro = root / "case.html"
            repro.write_text("<p>Orders</p>", encoding="utf-8")
            with self.assertRaises(ValueError):
                benchmark.scaffold_repro(root, "blank-expectation", repro, expected_rules=(" ",))
            manifest = root / "manifest.yaml"
            entry = {"id": "orders", "file": repro.name, "slice": "regression"}
            for pages in (
                [],
                [entry, entry],
                [entry | {"kind": "flawed", "expected_rules": []}],
                [entry | {"kind": "clean", "expected_rules": ["state-dead-controls"]}],
                [entry | {"expected_rules": "state-dead-controls"}],
                [entry | {"expected_rules": ["no-such-rule"]}],
            ):
                with self.subTest(pages=pages), self.assertRaises(ValueError):
                    manifest.write_text(json.dumps(pages), encoding="utf-8")
                    benchmark.load_corpus(root, adopted_rules=frozenset({"state-dead-controls"}))
            repro.write_text("   ", encoding="utf-8")
            manifest.write_text(json.dumps([entry]), encoding="utf-8")
            with self.assertRaises(ValueError):
                benchmark.load_corpus(root, adopted_rules=frozenset({"state-dead-controls"}))

    def test_cli_regressions_block_passing_calibration(self):
        # Six correct pages per class suffice for Gate 4's exact lower bounds.
        clean = "<main><h1>Orders</h1><p>Orders are shown by date.</p></main>"
        flawed = "<main><h1>Orders</h1><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p></main>"
        calibration = tuple(
            benchmark._page(f"{kind}-{i}", kind, "Orders", body, expected)
            for i in range(6)
            for kind, body, expected in (
                ("clean", clean, ()),
                ("flawed", flawed, ("state-placeholder-content",)),
            )
        )
        with TemporaryDirectory() as tmp, patch.object(benchmark, "CORPUS", calibration):
            root = Path(tmp)
            repro = root / "source.html"
            for pid, body, expected in (
                ("partial-hit", flawed, ("state-placeholder-content", "state-dead-controls")),
                ("unexpected-hit", flawed, ()),
                ("unmeasured", "<main></main>", ()),
                ("clean-control", clean, ()),
            ):
                repro.write_text(benchmark._page(pid, "clean", "Orders", body)["html"], encoding="utf-8")
                benchmark.scaffold_repro(root, pid, repro, expected_rules=expected)
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["benchmark", "--corpus", str(root), "--no-ui", "--json"])
        self.assertEqual(code, 1, out.getvalue())
        report = json.loads(out.getvalue())
        self.assertTrue(report["gate4"]["passes_gate4"])
        self.assertEqual(report["aggregate"], {"tp": 6, "fn": 0, "fp": 0, "tn": 6})
        self.assertNotIn("regression", report["by_slice"])
        self.assertEqual(report["per_rule"], {"state-placeholder-content": {"tp": 6, "fn": 0, "fp": 0}})
        self.assertFalse(report["passed"])
        self.assertEqual(report["regressions"], {
            "passed": False, "count": 4, "failed_ids": ["partial-hit", "unexpected-hit", "unmeasured"],
        })
        pages = {row["id"]: row for row in report["pages"]}
        self.assertEqual(pages["partial-hit"]["missed_rules"], ["state-dead-controls"])
        self.assertIn("state-placeholder-content", pages["unexpected-hit"]["false_positive_rules"])
        self.assertFalse(pages["unmeasured"]["complete"])
        self.assertEqual(pages["unmeasured"]["false_positive_rules"], [])

    def test_cli_benchmark_passes_gate4_with_zero_false_positives(self):
        out = StringIO()
        with redirect_stdout(out):
            code = cli.main(["benchmark", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out.getvalue())
        self.assertEqual(report["schema_version"], "benchmark/1")
        self.assertEqual(report["corpus_size"], len(benchmark.CORPUS))
        self.assertTrue(report["regressions"]["passed"], report["regressions"])
        self.assertEqual(report["regressions"]["failed_ids"], [])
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
        self.assertEqual(report["aggregate"]["tp"], 44)
        self.assertEqual(report["aggregate"]["tn"], 38)
        self.assertTrue(report["gate4"]["passes_gate4"], report["gate4"])
        self.assertTrue(report["passed"])


if __name__ == "__main__":
    unittest.main()
