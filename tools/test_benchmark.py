"""Held-out Gate #4 calibration and separate field benchmark verification."""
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
import field_benchmark
import field_capture
import mcp_server
import pagecheck
import policy
from test_browser import shared_chrome


_CLEAN = "<main><h1>Orders</h1><p>Orders are shown by date.</p></main>"
_FLAWED = "<main><h1>Orders</h1><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p></main>"


def _calibration():
    # Six correct pages per class suffice for Gate 4's exact lower bounds.
    return tuple(
        benchmark._page(f"{kind}-{i}", kind, "Orders", body, expected)
        for i in range(6)
        for kind, body, expected in (
            ("clean", _CLEAN, ()),
            ("flawed", _FLAWED, ("state-placeholder-content",)),
        )
    )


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

    def test_mcp_perfect_discrimination_then_ping(self):
        calls = [
            {"jsonrpc": "2.0", "id": i, "method": "tools/call", "params": {
                "name": "query_ontology",
                "arguments": {"held_out_discrimination": {"tp": 6, "fn": 0, "fp": fp, "tn": 6}},
            }}
            for i, fp in enumerate((False, 0), 1)
        ]
        calls.append({"jsonrpc": "2.0", "id": 3, "method": "ping"})
        out = StringIO()
        mcp_server.main(StringIO("\n".join(map(json.dumps, calls))), out)
        invalid, perfect, ping = map(json.loads, out.getvalue().splitlines())
        self.assertTrue(invalid["result"]["isError"])
        self.assertFalse(perfect["result"]["isError"])
        gate = json.loads(perfect["result"]["content"][0]["text"])
        self.assertTrue(gate["passes_gate4"])
        self.assertIsNone(gate["lr_positive"])
        self.assertEqual(gate["lr_negative"], 0)
        self.assertEqual(ping, {"jsonrpc": "2.0", "id": 3, "result": {}})

    def test_incomplete_calibration_blocks_even_with_perfect_measured_pages(self):
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            pages = []
            for pid, body, expected in (
                ("unmeasured", "<main></main>", []),
                ("partial-hit", _FLAWED + "<input aria-label='Name'>", ["state-placeholder-content"]),
            ):
                html = benchmark._page(pid, "clean", "Orders", body)["html"]
                (root / f"{pid}.html").write_text(html, encoding="utf-8")
                pages.append({"id": pid, "file": f"{pid}.html", "expected_rules": expected})
            (root / "manifest.yaml").write_text(json.dumps(pages), encoding="utf-8")
            for corpus in (_calibration(), ()):
                with self.subTest(measured=len(corpus)), patch.object(benchmark, "CORPUS", corpus):
                    out = StringIO()
                    with redirect_stdout(out):
                        code = cli.main(["benchmark", "--corpus", str(root), "--no-ui", "--json"])
                    self.assertEqual(code, 1, out.getvalue())
                    report = json.loads(out.getvalue())
                    self.assertFalse(report["passed"])
                    self.assertFalse(report["gate4"]["passes_gate4"])
                    self.assertEqual(report["gate4"]["incomplete_ids"], ["unmeasured", "partial-hit"])
                    count = len(corpus) // 2
                    self.assertEqual(report["aggregate"], {"tp": count, "fn": 0, "fp": 0, "tn": count})
                    self.assertEqual(report["by_slice"]["external"], {"tp": 0, "fn": 0, "fp": 0, "tn": 0, "count": 2})
                    self.assertEqual(report["pages"][-1]["missed_rules"], [])
                    self.assertEqual(report["per_rule"].get("state-placeholder-content", {}).get("tp", 0), count)

    def test_cli_regressions_block_passing_calibration(self):
        extra_gap = benchmark._page(
            "extra-gap", "clean", "Orders", _CLEAN + "<input aria-label='Name'><p style='opacity:.8'>Note</p>",
            paint_gap="field",
        )
        with TemporaryDirectory() as tmp, patch.object(benchmark, "CORPUS", (*_calibration(), extra_gap)):
            root = Path(tmp)
            repro = root / "source.html"
            for pid, body, expected in (
                ("partial-hit", _FLAWED, ("state-placeholder-content", "state-dead-controls")),
                ("unexpected-hit", _FLAWED, ()),
                ("unmeasured", "<main></main>", ()),
                ("clean-control", _CLEAN, ()),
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
            "passed": False, "count": 5, "failed_ids": ["extra-gap", "partial-hit", "unexpected-hit", "unmeasured"],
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
        calibration = [p for p in report["pages"] if p["slice"] != "regression"]
        self.assertEqual(len(calibration) + report["regressions"]["count"], report["corpus_size"])
        self.assertEqual(report["aggregate"]["tp"], sum(p["kind"] == "flawed" for p in calibration))
        self.assertEqual(report["aggregate"]["tn"], sum(p["kind"] == "clean" for p in calibration))
        self.assertFalse([p["id"] for p in calibration if not p["complete"]])
        self.assertFalse([p["id"] for p in report["pages"] if p["missed_rules"] or p["false_positive_rules"]])
        self.assertTrue(report["gate4"]["passes_gate4"], report["gate4"])
        self.assertTrue(report["passed"])


class FieldBenchmarkTests(unittest.TestCase):
    def test_abstentions_are_missed_faults_but_never_true_negatives(self):
        labels = {
            "one/t01": "fault", "one/t02": "fault", "one/t03": "fault", "one/lang": "fault",
            "two/t01": "clear", "two/t02": "clear", "two/title": "clear", "two/zoom_locked": "clear",
            "three/t01": "exempt", "three/t02": "exempt", "three/t03": "review", "three/t04": "unknown",
        }
        outcomes = {
            "one/t01": "FAIL", "one/t02": "CLEAR", "one/t03": "UNKNOWN", "one/lang": "REVIEW",
            "two/t01": "FAIL", "two/t02": "CLEAR", "two/title": "UNKNOWN", "two/zoom_locked": "REVIEW",
            "three/t01": "EXEMPT", "three/t02": "FAIL", "three/t03": "CLEAR", "three/t04": "FAIL",
        }
        report = field_benchmark._score(labels, outcomes)
        metrics = report["aggregate"]
        self.assertEqual(tuple(metrics[k] for k in ("tp", "fp", "fn", "tn")), (1, 2, 3, 1))
        self.assertEqual(metrics["missed"], {"CLEAR": 1, "REVIEW": 1, "UNKNOWN": 1, "EXEMPT": 0})
        self.assertEqual(metrics["rates"]["recall"]["value"], 1 / 4)
        self.assertEqual(metrics["rates"]["direct_coverage"], {"numerator": 4, "denominator": 8, "value": .5})
        self.assertEqual(report["per_rule"]["type-language"]["fn"], 1)
        contrast = report["per_rule"]["color-contrast"]
        self.assertEqual((contrast["sites"], contrast["count"]), (3, 9))
        self.assertEqual((contrast["direct"], contrast["abstentions"], contrast["unscored"]), (4, 1, 2))
        self.assertEqual(contrast["rates"]["abstention_rate"], {"numerator": 1, "denominator": 5, "value": .2})
        self.assertEqual(contrast["exemptions"], {"labelled": 2, "confirmed": 1, "missed": 1, "wrong": 0})
        title = report["per_rule"]["state-orientation"]
        self.assertEqual(title["rates"]["direct_coverage"]["value"], 0)
        for key in ("recall", "miss_rate", "precision", "false_positive_rate", "exemptions"):
            self.assertEqual(title["rates"][key], {"numerator": 0, "denominator": 0, "value": None})
        self.assertIsNone(report["per_site"]["three"]["rates"]["direct_coverage"]["value"])
        self.assertEqual(report["ids"]["fp"], ["two/t01", "three/t02"])
        self.assertEqual(report["ids"]["missed_exemption"], ["three/t02"])

    def test_wrong_exemption_is_a_miss_not_a_review_or_direct_measurement(self):
        result = field_benchmark._score({"site/t01": "fault"}, {"site/t01": "EXEMPT"})
        metrics = result["per_rule"]["color-contrast"]
        self.assertEqual((metrics["fn"], metrics["direct"], metrics["abstentions"]), (1, 0, 0))
        self.assertEqual(metrics["missed"], {"CLEAR": 0, "REVIEW": 0, "UNKNOWN": 0, "EXEMPT": 1})
        self.assertEqual(metrics["exemptions"]["wrong"], 1)
        self.assertIsNone(metrics["rates"]["exemptions"]["value"])

    def test_case_swaps_and_lost_coverage_cannot_buy_each_other_off(self):
        labels = {"a/t01": "fault", "b/t01": "fault", "a/t02": "clear", "b/t02": "clear",
                  "a/t03": "exempt", "b/t03": "clear"}
        before = {"a/t01": "FAIL", "b/t01": "UNKNOWN", "a/t02": "FAIL", "b/t02": "CLEAR",
                  "a/t03": "EXEMPT", "b/t03": "CLEAR"}
        after = {"a/t01": "UNKNOWN", "b/t01": "FAIL", "a/t02": "CLEAR", "b/t02": "FAIL",
                 "a/t03": "REVIEW", "b/t03": "UNKNOWN"}
        self.assertEqual(set(field_benchmark._regressions(labels, before, after)),
                         {"a/t01", "b/t02", "a/t03", "b/t03"})

    @staticmethod
    def _observation():
        obs = {
            "id": "store", "collected": "2026-01-01T00:00:00Z", "source_sha256": "a" * 64, "css_sha256": "b" * 64,
            "browser": "130.0.0.0", "css_count": 1, "eligible_styles": 1, "gaps": [],
            "counts": {"text_runs": 1, "text_unmeasured": 0, "text_skipped": 0, "targets": 0, "targets_unmeasured": 0,
                       "FAIL": 1, "REVIEW": 0, "UNKNOWN": 0, "complete": True},
            "document": {"title": True, "lang": "en", "scripts": False, "zoom_locked": False,
                         "user_scalable": None, "maximum_scale": None},
            "document_dv": {"title": "CLEAR", "lang": "CLEAR", "zoom_locked": "CLEAR"},
            "samples": [{"id": "t01", "tag": "p", "context": "text", "fg": "#888888", "bg": "#ffffff",
                         "px": 16, "weight": 400, "where": "html > :nth-child(2) > :nth-child(1) [childNodes[0]]",
                         "dv": "FAIL", "disposition": "violation"}],
        }
        reading = dict(method="css", match="exact", foreground="#888888", background=["#ffffff"], text_px=16,
                       weight=400, ratio=policy.contrast("#888888", "#ffffff"), limit=4.5, reason="below-limit")
        obs["samples"][0].update(reading=reading, assisted=dict(reading, dv="FAIL", disposition="violation"))
        obs["assisted"] = {k: obs[k] for k in ("counts", "gaps", "document_dv")}
        return obs

    def test_blind_review_binds_the_exact_sample_and_rejects_conflicting_labels(self):
        obs = self._observation()
        site = {"id": "store"}
        blind = field_benchmark._blind_site(site, obs)
        self.assertNotIn("FAIL", json.dumps(blind))
        self.assertNotIn("violation", json.dumps(blind))
        self.assertNotIn("ratio", json.dumps(blind))
        self.assertNotIn("assisted", json.dumps(blind))
        labels = {"title": "clear", "lang": "clear", "zoom_locked": "clear", "t01": "fault"}
        review = {"id": "store", "labels": labels, "evidence_sha256": blind["evidence_sha256"]}
        for invalid in (labels | {"t01": "exempt"}, labels | {"t01": "pass"}, labels | {"t02": "clear"}, {}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                field_benchmark._labels({"store": blind}, {"store": review | {"labels": invalid}})
        with self.assertRaisesRegex(ValueError, "duplicate"):
            field_capture._index([review, review], "review.json")
        with TemporaryDirectory() as tmp:
            root = Path(tmp)
            baseline = field_benchmark._baseline({"store": blind}, {"store": review}, {
                "store/title": "CLEAR", "store/lang": "CLEAR", "store/zoom_locked": "CLEAR", "store/t01": "FAIL",
            })
            (root / "baseline.json").write_text(json.dumps(baseline), encoding="utf-8")
            changed = review | {"labels": labels | {"t01": "clear"}}
            (root / "review.json").write_text(json.dumps([changed]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "Stale or changed"):
                field_benchmark._gate(root, {"store": obs}, {"store": blind}, False)
        obs["samples"][0]["where"] = "html > :nth-child(2) > :nth-child(1) [childNodes[1]]"
        with self.assertRaisesRegex(ValueError, "stale review"):
            field_benchmark._labels({"store": field_benchmark._blind_site(site, obs)}, {"store": review})
        obs["samples"][0]["fg"] = "#111111"
        with self.assertRaisesRegex(ValueError, "stale flat-pair"):
            field_benchmark._blind_site(site, obs)

    def test_blind_panel_hides_site_identity_and_rejects_repeated_sites(self):
        obs = self._observation()
        with TemporaryDirectory() as tmp, patch.object(field_benchmark, "_FIELD", Path(tmp)):
            root = Path(tmp)
            sites = [dict(id=f"store-{i}", name=f"Private {i}", category="shop", url=f"https://store-{i}.example/")
                     for i in range(100)]
            records = [dict(obs, id=site["id"], source_sha256=f"{i:064x}") for i, site in enumerate(sites)]
            (root / "sites.json").write_text(json.dumps(sites), encoding="utf-8")
            (root / "observations.json").write_text(json.dumps(records), encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(field_benchmark.main(["--blind"]), 0)
            text = out.getvalue()
            for private in ("store-", "Private", "https:", "FAIL", "violation", "ratio", "assisted"):
                self.assertNotIn(private, text)
            rows = json.loads(text)
            fingerprints = {field_benchmark._digest([s, r]) for s, r in zip(sites, records)}
            self.assertEqual([row["evidence_sha256"] for row in rows], sorted(fingerprints))
            self.assertEqual([row["id"] for row in rows], ["case-" + digest[:16] for digest in sorted(fingerprints)])
            records[-1]["source_sha256"] = records[0]["source_sha256"]
            (root / "observations.json").write_text(json.dumps(records), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate source"):
                field_benchmark._inputs(root)
            sites[-1]["url"] = "https://www.store-0.example./another"
            (root / "sites.json").write_text(json.dumps(sites), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "duplicate host"):
                field_benchmark._inputs(root)
            (root / "sites.json").write_text(json.dumps(sites[:-1]), encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "100 sites"):
                field_capture._roster(root)

    def test_field_readings_do_not_cross_nodes_schemes_or_labelled_surfaces(self):
        first = "html > :nth-child(2) > :nth-child(1) [childNodes[0]]"
        second = first.replace("[0]", "[1]")
        sample = dict(id="t01", where=first, fg="#ffffff", bg="#ffffff", px=16, weight=400, context="text")
        pixel = dict(id=first, where=first.split(" [childNodes")[0], scheme="light", foreground="#ffffff", worst_bg="#111111",
                     mode="bg_sample", text_px=16, weight=400, limit=4.5, min_ratio=policy.contrast("#ffffff", "#111111"),
                     unstyled=False, review=None, needs_fg_diff=False)
        gap = dict(rule="color-contrast", scheme="light", where="document", places=["document", second],
                   status="UNKNOWN", disposition="unresolved", reason="overlap")
        wrong_theme = dict(rule="color-contrast", scheme="dark", where=first, status="FAIL", disposition="violation",
                           ratio=1, limit=4.5)
        report = {"observations": {"text_runs": [], "pixel_runs": [pixel]}, "findings": [wrong_theme, gap]}
        readings = field_capture._readings(report, {first, second})
        self.assertEqual((readings[first]["dv"], readings[first]["ratio"]), ("CLEAR", pixel["min_ratio"]))
        self.assertEqual((readings[second]["dv"], readings[second]["reason"]), ("UNKNOWN", "overlap"))
        # The observed ratio can be high despite missing styles; it is not a
        # measured negative, nor does a document-level gap explain every node.
        unstyled = {"observations": {"text_runs": [dict(where=first, scheme="light", foreground="#000000",
                       background=["#ffffff"], text_px=16, weight=400, ratio=21, minimum_ratio=None)]},
                    "findings": [dict(gap, places=["document"], reason="styles")]}
        missing = field_capture._readings(unstyled, {first, second})
        self.assertEqual((missing[first]["dv"], missing[first]["reason"], missing[first]["ratio"]), ("UNKNOWN", "styles", 21))
        self.assertEqual(missing[second]["reason"], "no-measurement")
        sample["assisted"] = readings[first]
        obs = {"id": "test", "assisted": {"document_dv": {}}, "samples": [sample]}
        self.assertEqual(field_benchmark._outcomes(obs, assisted=True), {"test/t01": "UNKNOWN"})
        for change in ({"foreground": "#222222"}, {"background": ["#111111"]}, {"text_px": 24}, {"weight": 700}):
            sample["assisted"] = dict(method="css", foreground="#ffffff", background=["#ffffff"], text_px=16,
                                      weight=400, dv="FAIL", disposition="violation") | change
            self.assertEqual(field_benchmark._outcomes(obs, assisted=True), {"test/t01": "UNKNOWN"})

    def test_assisted_misses_separate_rendered_alarms_from_incomplete_evidence(self):
        sample = self._observation()["samples"][0]
        flat = sample["assisted"]
        pixel = dict(flat, method="pixel", match="pixel", mode="bg_sample")
        skipped = dict(method="none", match="unmeasured", dv="REVIEW", disposition="unresolved", reason="skipped")
        hidden = dict(where=sample["where"], scheme="light", positive_rects=0)
        symbol = dict(flat, dv="REVIEW", disposition="unresolved", reason="symbol", limit=3)
        glyph = dict(glyphs=1, custom=True, token_length=9, aria_hidden=False)
        clear = dict(dv="CLEAR", disposition=None, reason="meets-limit")
        unknown = dict(method="none", match="unmeasured", dv="UNKNOWN", disposition="unresolved")
        readings = {
            "image": dict(pixel, background=["#eeeeee"], ratio=policy.contrast("#888888", "#eeeeee")),
            "dark": dict(pixel, background=["#000000"], ratio=policy.contrast("#888888", "#000000"), **clear),
            "bold": dict(flat, match="style", weight=700),
            "large": dict(flat, match="style", text_px=24, limit=3, **clear),
            "styles": dict(flat, dv="REVIEW", disposition="unresolved", reason="styles"),
            "provisional": dict(flat, match="style", foreground="#000000", ratio=21, limit=None,
                                dv="UNKNOWN", disposition=None, reason="styles"),
            "media": dict(unknown, reason="media"),
            "overlap": dict(unknown, reason="overlap"),
            "estimate": dict(pixel, mode="fg_diff", dv="REVIEW", disposition="unresolved", reason="effect"),
            "collapsed": dict(skipped, nonrendered_text=dict(hidden, reason="zero-font-size", text_px=0)),
            "hidden": dict(skipped, nonrendered_text=dict(hidden, reason="display-none", display="none", rects=0)),
            "skipped": skipped,
            "glyph": dict(symbol, icon_ligature=glyph),
            "faint": dict(symbol, match="style", icon_ligature=dict(glyph, aria_hidden=True),
                          foreground="#aaaaaa", ratio=policy.contrast("#aaaaaa", "#ffffff")),
            "fallback": symbol,
            "hit": dict(pixel, match="exact", partial=True, samples_n=8, css_background=["#ffffff"]),
            "unlabelled": pixel,
            "smaller": dict(pixel, samples_n=14, ink_witness=dict(
                x=75, y=19, width=800, height=600, dpr=1, scroll_x=0, scroll_y=200, ink="#888888",
                background="#281f28", black="#000000", white="#ffffff", ratio=policy.contrast("#888888", "#281f28"),
                solid_pixels=10, below_pixels=9)),
        }
        observations, cases, labels, results = {}, {}, {}, {}
        for sid, reading in readings.items():
            obs = self._observation()
            obs["id"] = sid
            obs["samples"][0]["assisted"] = reading
            if sid == "smaller":
                # Originally large, clear text; assisted typography needs a higher floor.
                obs["samples"][0].update(px=24, dv="CLEAR", disposition=None)
                obs["samples"][0]["reading"].update(text_px=24, limit=3, reason="meets-limit")
                obs["counts"] = dict(obs["counts"], FAIL=0)
            if reading["dv"] == "REVIEW":
                obs["assisted"]["counts"] = dict(obs["counts"], REVIEW=1, FAIL=0,
                                                  text_runs=int(reading["method"] != "none"),
                                                  text_skipped=int(reading["reason"] == "skipped"))
            field_benchmark._blind_site({"id": sid}, obs)
            key = f"{sid}/t01"
            observations[sid] = obs
            labels[key] = {"unlabelled": "unknown", "smaller": "clear"}.get(sid, "fault")
            results[key] = field_benchmark._outcomes(obs, assisted=True)[key]
            cases[key] = {"assisted": results[key], "label": labels[key]}
        labels["image/lang"] = "fault"
        results["image/lang"] = "CLEAR"
        cases["image/lang"] = {"assisted": "CLEAR"}
        score = field_benchmark._score(labels, results)
        failures = field_benchmark._add_readings(observations, cases)
        self.assertEqual(failures["exact"], {"count": 1, "ids": ["hit/t01"]})
        self.assertEqual(failures["not_comparable"], {
            "count": 4, "ids": ["image/t01", "bold/t01", "unlabelled/t01", "smaller/t01"]})
        self.assertEqual(failures["count"], 5)
        self.assertEqual(set(failures["references"]), {"hit/t01", "image/t01", "bold/t01", "unlabelled/t01", "smaller/t01"})
        self.assertEqual(failures["references"]["smaller/t01"], {
            "where": sample["where"], "tag": "p", "context": "text", "fg": "#888888", "bg": "#ffffff",
            "weight": 400, "px": 24})
        self.assertEqual(cases["smaller/t01"]["assisted"], "UNKNOWN")
        self.assertEqual((score["aggregate"]["tp"], score["aggregate"]["fp"]), (1, 0))
        out = StringIO()
        with redirect_stdout(out):
            field_benchmark._rendered_summary(failures, cases)
        line = next(line for line in out.getvalue().splitlines() if "smaller/t01" in line)
        for fact in (f'min {pixel["ratio"]:.2f}:1 (limit 4.5:1)', "#888888 on #ffffff 16px/400",
                     "reference #ffffff 24px/400", "solid ink <4.5:1 on #281f28", "(75, 19)", "scroll (0, 200)"):
            self.assertIn(fact, line)
        self.assertEqual(score["aggregate"]["rates"]["recall"]["value"], 1 / 17)
        self.assertEqual((results["hidden/t01"], results["glyph/t01"], results["faint/t01"]),
                         ("REVIEW", "REVIEW", "UNKNOWN"))
        self.assertEqual(field_benchmark._assisted_misses(score["ids"]["fn"], cases), {
            "different_rendering": {"count": 4, "ids": {
                "pixel_low": ["image/t01"], "pixel_clear": ["dark/t01"],
                "changed_css_low": ["bold/t01"], "changed_css_clear": ["large/t01"]}},
            "nonrendered": {"count": 2, "ids": {"display_none": ["hidden/t01"], "zero_font_size": ["collapsed/t01"]}},
            "custom_glyph": {"count": 2, "ids": {"below_ui": ["faint/t01"], "at_or_above_ui": ["glyph/t01"]}},
            "incomplete": {"count": 7, "ids": {
                "missing_styles": ["styles/t01", "provisional/t01"], "missing_media": ["media/t01"],
                "overlap": ["overlap/t01"], "other": ["estimate/t01", "skipped/t01", "fallback/t01"]}},
            "other_decisions": {"count": 1, "ids": {"clear": ["image/lang"], "exempt": []}},
        })

    def test_skipped_evidence_requires_the_same_hidden_node_not_an_exemption(self):
        obs = self._observation()
        sample = obs["samples"][0]
        path = sample["where"]
        other = path.replace("[0]", "[1]")
        row = dict(where=path, scheme="light", reason="display-none", display="none", rects=0, positive_rects=0)
        skipped = dict(rule="color-contrast", scheme="light", where=other, places=[other, path],
                       reason="skipped", status="REVIEW", disposition="unresolved")
        report = {"observations": {"text_runs": [], "nonrendered_text": [row, dict(row, where=other, scheme="dark")]},
                  "findings": [skipped]}
        readings = field_capture._readings(report, {path, other})
        self.assertNotIn("nonrendered_text", readings[other])
        reading = dict(readings[path], match="unmeasured")
        self.assertEqual(reading["nonrendered_text"], row)
        report["findings"] = [dict(skipped, disposition="exempt")]
        self.assertNotIn("nonrendered_text", field_capture._readings(report, {path})[path])
        report["findings"] = [skipped, dict(skipped, status="UNKNOWN", reason="styles", places=["document"])]
        self.assertNotIn("nonrendered_text", field_capture._readings(report, {path})[path])
        obs["assisted"]["counts"] = dict(obs["counts"], text_runs=0, text_skipped=1, FAIL=0, REVIEW=1)
        for change in ({"where": other}, {"scheme": "dark"}, {"positive_rects": False}, {"positive_rects": 1},
                       {"display": "inline"}, {"rects": 1}, {"reason": "zero-font-size", "text_px": 0}):
            sample["assisted"] = dict(reading, nonrendered_text=row | change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        for change in ({"reason": "media"}, {"disposition": "exempt"}, {"dv": "UNKNOWN"}):
            sample["assisted"] = reading | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        sample["assisted"] = reading
        obs["assisted"]["gaps"] = ["styles"]
        with self.assertRaises(ValueError):
            field_benchmark._blind_site({"id": "store"}, obs)
        obs["assisted"]["gaps"] = []
        obs["assisted"]["counts"]["text_skipped"] = 0
        with self.assertRaises(ValueError):
            field_benchmark._blind_site({"id": "store"}, obs)

    def test_custom_glyph_requires_browser_proof_and_an_unresolved_ui_comparison(self):
        obs = self._observation()
        sample = obs["samples"][0]
        path = sample["where"]
        glyph = dict(glyphs=1, custom=True, token_length=9, aria_hidden=False)
        paint = dict(foreground="#888888", background=["#ffffff"], ratio=policy.contrast("#888888", "#ffffff"))
        run = dict(paint, where=path, scheme="light", text_px=16, weight=400, minimum_ratio=None, icon_ligature=glyph)
        finding = dict(paint, rule="color-contrast", scheme="light", where=path, status="REVIEW",
                       disposition="unresolved", review="symbol", limit=3)
        report = {"observations": {"text_runs": [run]}, "findings": [finding]}
        reading = dict(field_capture._readings(report, {path})[path], match="exact")
        sample["assisted"] = reading
        obs["assisted"]["counts"] = dict(obs["counts"], REVIEW=1, FAIL=0)
        blind = field_benchmark._blind_site({"id": "store"}, obs)
        self.assertNotIn("icon_ligature", json.dumps(blind))
        self.assertEqual(reading["icon_ligature"], glyph)
        for change in ({"glyphs": 2}, {"glyphs": True}, {"custom": False}, {"token_length": 1},
                       {"aria_hidden": 0}, {"token": "private"}):
            sample["assisted"] = dict(reading, icon_ligature=glyph | change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        for change in ({"ratio": 2}, {"limit": 4.5}, {"reason": "unclassified"}, {"dv": "UNKNOWN"},
                       {"dv": "CLEAR", "disposition": None, "reason": "meets-limit"},
                       {"method": "pixel", "mode": "bg_sample", "match": "pixel"}):
            sample["assisted"] = reading | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        sample["assisted"] = reading
        obs["assisted"]["gaps"] = ["styles"]
        with self.assertRaises(ValueError):
            field_benchmark._blind_site({"id": "store"}, obs)
        report["findings"] = []
        self.assertNotIn("icon_ligature", field_capture._readings(report, {path})[path])

    @staticmethod
    def _ink_witness():
        return dict(x=0, y=15, width=20, height=16, dpr=1.25, scroll_x=-.5, scroll_y=120,
                    ink="#888888", background="#ffffff", black="#000000", white="#ffffff",
                    ratio=policy.contrast("#888888", "#ffffff"), solid_pixels=3, below_pixels=3)

    def test_ink_witness_requires_the_same_light_pixel_failure_and_never_supplies_flat_proof(self):
        obs = self._observation()
        sample = obs["samples"][0]
        path, ink = sample["where"], self._ink_witness()
        paint = dict(scheme="light", foreground=sample["fg"], worst_bg=sample["bg"], limit=4.5,
                     min_ratio=ink["ratio"], mode="bg_sample", samples_n=5)
        run = dict(paint, id=path, text_px=16, weight=400, review=None, needs_fg_diff=False, unstyled=False)
        finding = dict(paint, rule="color-contrast", audit="pixel-contrast", where=path,
                       status="FAIL", disposition="violation")

        def extract(pixel, fail):
            report = {"observations": {"text_runs": [], "pixel_runs": [pixel]}, "findings": [fail]}
            reading = field_capture._readings(report, {path})[path]
            reading["match"] = field_capture._match(sample, reading)
            return reading

        plain = extract(run, finding)
        self.assertEqual((plain["dv"], plain["match"]), ("FAIL", "pixel"))
        self.assertNotIn("ink_witness", plain)
        self.assertNotIn("samples_n", plain)
        run["ink_witness"] = finding["ink_witness"] = ink
        for scope in ({}, {"partial": True}, {"partial": True, "css_background": [sample["bg"]]}):
            reading = extract(run | scope, finding | scope)
            sample["assisted"] = reading
            blind = field_benchmark._blind_site({"id": "store"}, obs)
            self.assertNotIn("ink_witness", json.dumps(blind))
            self.assertEqual((reading["ink_witness"], reading["samples_n"]), (ink, 5))
            self.assertEqual(field_benchmark._outcomes(obs, assisted=True)["store/t01"],
                             "FAIL" if "css_background" in scope else "UNKNOWN")
        for change in ({"where": path.replace("[0]", "[1]")}, {"scheme": "dark"}, {"status": "REVIEW"},
                       {"review": "symbol"}, {"disposition": "unresolved"}, {"samples_n": 4}, {"mode": "fg_diff"},
                       {"worst_bg": "#eeeeee"}, {"ink_witness": dict(ink, x=1)}, {"ink_witness": dict(ink, x=False)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                extract(run, finding | change)
        for change in ({"min_ratio": 1}, {"limit": 5}, {"ink_witness": dict(ink, text="private")},
                       {"partial": True, "css_background": [sample["bg"]], "ink_witness": dict(ink, below_pixels=1)}):
            with self.subTest(change=change), self.assertRaises(ValueError):
                extract(run | change, finding | change)
        del finding["ink_witness"]
        with self.assertRaises(ValueError):
            extract(run, finding)

    def test_ink_witness_rechecks_the_stroke_not_just_the_worst_background(self):
        obs = self._observation()
        sample = obs["samples"][0]
        ink = self._ink_witness()
        # A responsive fringe can have a lower minimum than any solid pixel.
        pixel = dict(sample["assisted"], method="pixel", match="pixel", mode="bg_sample",
                     background=["#eeeeee"], ratio=policy.contrast("#888888", "#eeeeee"), samples_n=5)
        reading = dict(pixel, ink_witness=ink)
        sample["assisted"] = reading
        field_benchmark._blind_site({"id": "store"}, obs)
        self.assertEqual(field_benchmark._outcomes(obs, assisted=True)["store/t01"], "UNKNOWN")
        for change in ({"x": False}, {"x": -1}, {"x": 20}, {"y": 16}, {"width": 0}, {"height": 16.0},
                       {"dpr": True}, {"dpr": 0}, {"scroll_x": float("inf")}, {"scroll_y": None},
                       {"ink": "#999999"}, {"background": "#FFFFFF"}, {"background": "#ffffffff"},
                       {"black": "#000001"}, {"white": "#fffffe"}, {"ratio": True}, {"ratio": pixel["ratio"]},
                       {"solid_pixels": 6}, {"below_pixels": True}, {"below_pixels": 0}, {"below_pixels": 4},
                       {"width": 1, "height": 4, "y": 0}, {"text": "private"},
                       {"background": "#dddddd", "ratio": policy.contrast("#888888", "#dddddd")},
                       {"background": "#000000", "ratio": policy.contrast("#888888", "#000000")}):
            sample["assisted"] = dict(pixel, ink_witness=ink | change)
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        for change in ({"ink_witness": None}, {"samples_n": True}, {"samples_n": 3}, {"partial": True},
                       {"css_background": ["#eeeeee"]}, {"match": "exact"}, {"foreground": "#88888880"},
                       {"mode": "fg_diff"}, {"dv": "REVIEW", "disposition": "unresolved"}):
            sample["assisted"] = reading | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        for invalid in (pixel, dict(sample["reading"], dv="FAIL", disposition="violation", ink_witness=ink),
                        dict(method="none", match="unmeasured", dv="UNKNOWN", disposition=None,
                             reason="no-measurement", ink_witness=ink)):
            sample["assisted"] = invalid
            with self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        sample["assisted"] = reading
        obs["assisted"]["counts"] = dict(obs["counts"], FAIL=0)
        with self.assertRaises(ValueError):
            field_benchmark._blind_site({"id": "store"}, obs)

    def test_partial_ink_only_credits_a_failure_on_the_independently_matched_pair(self):
        obs = self._observation()
        sample = obs["samples"][0]
        path = sample["where"]
        paint = dict(scheme="light", foreground=sample["fg"], worst_bg=sample["bg"], limit=4.5,
                     min_ratio=sample["assisted"]["ratio"], mode="bg_sample", partial=True, samples_n=5)
        run = dict(paint, id=path, text_px=16, weight=400, review=None, needs_fg_diff=False, unstyled=False)
        finding = dict(paint, rule="color-contrast", audit="pixel-contrast", where=path,
                       status="FAIL", disposition="violation")
        report = {"observations": {"text_runs": [], "pixel_runs": [run]}, "findings": [finding]}
        for backed in (False, True):
            if backed:
                run["css_background"] = finding["css_background"] = [sample["bg"]]
            reading = field_capture._readings(report, {path})[path]
            reading["match"] = field_capture._match(sample, reading)
            self.assertEqual(reading["method"], "pixel")
            sample["assisted"] = reading
            field_benchmark._blind_site({"id": "store"}, obs)
            self.assertEqual(field_benchmark._outcomes(obs, assisted=True)["store/t01"], "FAIL" if backed else "UNKNOWN")
        report["observations"]["page"] = dict(title=True, language=True, zoom_locked=False)
        with self.assertRaisesRegex(ValueError, "offline specimen"):
            field_benchmark._outcomes(obs, report)
        for change in ({"weight": 500}, {"text_px": 17}, {"foreground": "#999999",
                       "ratio": policy.contrast("#999999", "#ffffff")}):
            sample["assisted"] = dict(reading, match="pixel") | change
            field_benchmark._blind_site({"id": "store"}, obs)
            self.assertEqual(field_benchmark._outcomes(obs, assisted=True)["store/t01"], "UNKNOWN")
        for change in ({"partial": False}, {"mode": "fg_diff"}, {"samples_n": True}, {"samples_n": 0},
                       {"css_background": ["#ffffff80"]}, {"css_background": ["#000000"]}, {"method": "css"},
                       {"dv": "CLEAR", "reason": "meets-limit", "disposition": None, "match": "pixel",
                        "foreground": "#000000", "ratio": 21}):
            sample["assisted"] = reading | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        for change in ({"samples_n": 6}, {"css_background": ["#000000"]}, {"where": "document"}):
            report["findings"] = [finding | change]
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_capture._readings(report, {path})

    def test_successful_fonts_and_redirects_consume_distinct_grants(self):
        obs = self._observation()
        counts = dict(granted=3, stylesheets=1, images=0, failed=0, sized=0, unused=0, fonts=1, redirects=1)
        obs["assisted"].update(asset_digest="c" * 64, asset_counts=counts)
        original = field_benchmark._blind_site({"id": "store"}, obs)
        obs["assisted"]["asset_counts"] = dict(granted=3, stylesheets=1, images=0, failed=1, sized=0, unused=1)
        changed = field_benchmark._blind_site({"id": "store"}, obs)
        self.assertEqual(original["samples"], changed["samples"])
        self.assertNotEqual(original["evidence_sha256"], changed["evidence_sha256"])
        for change in ({"granted": 2}, {"fonts": True}, {"redirects": 2, "stylesheets": 0},
                       {"fonts": 0, "unused": 1}, {"url": "private"}):
            obs["assisted"]["asset_counts"] = counts | change
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "asset provenance"):
                field_benchmark._blind_site({"id": "store"}, obs)

    def test_direct_readings_require_consistent_rendered_evidence(self):
        obs = self._observation()
        sample = obs["samples"][0]
        pixel = dict(sample["assisted"], method="pixel", match="pixel", mode="bg_sample")
        for change in ({"mode": None}, {"mode": "fg_diff"}, {"reason": "effect"}, {"ratio": 2},
                       {"limit": 5}, {"text_px": 24}, {"background": ["#000000"]},
                       {"background": ["#000000", "#ffffff"]}, {"background": ["#ffffff80"]},
                       {"match": "style", "method": "css", "weight": 700},
                       {"dv": "CLEAR", "disposition": None, "reason": "meets-limit", "ratio": 21}):
            sample["assisted"] = pixel | change
            with self.subTest(change=change), self.assertRaises(ValueError):
                field_benchmark._blind_site({"id": "store"}, obs)
        sample["assisted"] = pixel
        obs["assisted"]["gaps"] = ["styles"]
        with self.assertRaisesRegex(ValueError, "conflicting direct"):
            field_benchmark._blind_site({"id": "store"}, obs)

    def test_field_grants_only_change_the_assisted_visit_not_sample_selection(self):
        url, sheet, extra = "https://source.example/", "https://source.example/site.css", "https://cdn.example/extra.css"
        body = (f'<!doctype html><html lang="en"><title>Orders</title><link rel="stylesheet" href="{sheet}">'
                f'<link rel="stylesheet" href="{extra}"><body><p id="private-id">Private wording</p></body></html>')
        inputs = field_capture._Inputs(url, body, None)
        inputs.css[sheet] = b"body{color:#888;background:#fff}"
        requests = []

        def read_asset(url, mime, limit):
            requests.append((url, mime))
            return b"body{color:#111}"

        wait, browser = shared_chrome()
        obs = wait(field_capture._observe(browser, "store", inputs, pagecheck.limits(None),
                                          assets=[extra], read_asset=read_asset))
        self.assertEqual(requests, [(extra, "text/css")])
        sample, = obs["samples"]
        self.assertEqual((sample["fg"], sample["reading"]["reason"], sample["dv"]), ("#888888", "styles", "REVIEW"))
        self.assertEqual((sample["assisted"]["foreground"], sample["assisted"]["dv"]), ("#111111", "CLEAR"))
        self.assertEqual(field_benchmark._outcomes(obs, assisted=True)["store/t01"], "UNKNOWN")
        blind = field_benchmark._blind_site({"id": "store"}, obs)
        self.assertEqual(blind["samples"][0]["fg"], "#888888")
        for private in ("private-id", "Private wording", url, extra):
            self.assertNotIn(private, json.dumps(obs))

    def test_field_challenge_needs_more_than_a_verification_title(self):
        head = ('<!doctype html><title>Vérification en cours</title>'
                '<body style="background:white;color:black"><p>')
        wait, browser = shared_chrome()
        url = "https://store.example/"
        challenge = field_capture._Inputs(url, head + "Nous vérifions que cette connexion ne provient pas d’un robot.", None)
        with self.assertRaisesRegex(ValueError, "Access challenge"):
            wait(field_capture._frame(browser, challenge))
        order = field_capture._Inputs(url, head + "Vérifier ma commande", None)
        _, styles, _ = wait(field_capture._frame(browser, order))
        self.assertEqual(styles[0]["tag"], "p")

    def test_field_caption_exemption_stops_at_nested_actions(self):
        body = ('<!doctype html><style>body{background:white}button{appearance:none;background:white;color:#888}'
                'a{color:#888}</style><body><button disabled><span>Unavailable</span>'
                '<a href="/help"><span>Open help</span></a></button>'
                '<div aria-hidden="true"><a href="/more">More help</a></div></body>')
        inputs = field_capture._Inputs("https://store.example/", body, None)
        wait, browser = shared_chrome()
        _, styles, _ = wait(field_capture._frame(browser, inputs))
        self.assertEqual({(s["context"], s.get("control")) for s in styles},
                         {("disabled", "button:disabled"), ("link", None)})
        self.assertTrue(any(s["tag"] == "span" and s["context"] == "link" for s in styles))

    def test_offline_specimens_measure_real_semantics_and_document_probes(self):
        obs = {
            "id": "store",
            "document": {"title": False, "lang": "en", "scripts": False, "zoom_locked": True,
                         "user_scalable": "no", "maximum_scale": None},
            "samples": [
                {"id": f"t{i:02}", "fg": "#888888", "bg": "#ffffff", "px": px, "weight": 400, "context": context}
                for i, (px, context) in enumerate(((16, "text"), (26, "link"), (16, "disabled"), (16, "aria-disabled")), 1)
            ],
        }
        obs["samples"][2].update(tag="span", control="button:disabled")
        ambiguous = obs | {"id": "ambiguous", "document": obs["document"] | {
            "scripts": True, "lang": None, "user_scalable": "1", "zoom_locked": None,
        }, "samples": [obs["samples"][0]]}
        wait, browser = shared_chrome()
        results = wait(field_benchmark._replay([obs, ambiguous], browser))
        self.assertEqual(results, {
            "store/title": "FAIL", "store/lang": "CLEAR", "store/zoom_locked": "FAIL",
            "store/t01": "FAIL", "store/t02": "CLEAR", "store/t03": "EXEMPT", "store/t04": "REVIEW",
            "ambiguous/title": "FAIL", "ambiguous/lang": "FAIL", "ambiguous/zoom_locked": "UNKNOWN", "ambiguous/t01": "FAIL",
        })


if __name__ == "__main__":
    unittest.main()
