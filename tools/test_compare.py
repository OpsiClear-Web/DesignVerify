"""Tests for multi-variant comparison (`compare.py` and `designverify compare`)."""
from __future__ import annotations

import asyncio
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import catalog
import chrome
import cli
import compare
import mcp_server
import pagecheck
import self_verify
import ui_extract


_CLEAN_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Variant A Clean</title>
<style>
  body { margin: 0; font-family: Arial, sans-serif; font-size: 16px; line-height: 1.5; color: #1a1f24; background: #ffffff; }
  main { max-width: 720px; margin: 0 auto; padding: 24px; }
  h1 { font-size: 28px; line-height: 1.25; margin: 0 0 12px; }
  button { font: inherit; min-height: 44px; min-width: 44px; padding: 8px 16px; border: 1px solid #1a1f24; background: #f2f5f7; color: #1a1f24; }
</style></head>
<body><main><h1>Order Summary</h1><p>Subtotal: $42.00</p><button type="button">Confirm order</button></main></body></html>"""

_CONTRAST_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Variant B Contrast</title>
<style>
  body { margin: 0; font-family: Arial, sans-serif; font-size: 16px; line-height: 1.5; color: #1a1f24; background: #ffffff; }
  main { max-width: 720px; margin: 0 auto; padding: 24px; }
  h1 { font-size: 28px; line-height: 1.25; margin: 0 0 12px; }
  .muted { color: #9a9a9a; background: #ffffff; }
  button { font: inherit; min-height: 44px; min-width: 44px; padding: 8px 16px; border: 1px solid #1a1f24; background: #f2f5f7; color: #1a1f24; }
</style></head>
<body><main><h1>Order Summary</h1><p class="muted">Subtotal: $42.00</p><button type="button">Confirm order</button></main></body></html>"""

_SLOP_HTML = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Variant C AI Slop</title>
<style>
  body { margin: 0; font-family: Arial, sans-serif; font-size: 16px; line-height: 1.5; color: #1a1f24; background: #ffffff; }
  main { max-width: 720px; margin: 0 auto; padding: 24px; }
  h1 { font-size: 28px; line-height: 1.25; margin: 0 0 12px; }
  label { display: block; margin-bottom: 4px; }
  input { font: inherit; min-height: 44px; padding: 8px; border: 1px solid #1a1f24; display: block; margin-bottom: 12px; }
  button { font: inherit; min-height: 44px; min-width: 44px; padding: 8px 16px; border: 1px solid #1a1f24; background: #f2f5f7; color: #1a1f24; }
</style></head>
<body><main><h1>Order Summary</h1><p>Lorem ipsum dolor sit amet for {{order.total}}.</p>
<form><label for="note">Delivery note</label><input id="note" type="text" aria-describedby="missing-hint"><button type="submit">Confirm</button></form>
</main></body></html>"""

_BRIEF_YAML = """context:
  platform: desktop
  product: form
  density: regular
  input: [mouse, keyboard]
  audience: general
  theme: light
"""


class CompareTests(unittest.TestCase):
    def test_compare_bounds_validation(self):
        with self.assertRaises(ValueError):
            compare.run_compare(["only-one.html"])
        with self.assertRaises(ValueError):
            compare.run_compare([f"v{i}.html" for i in range(7)])
        with self.assertRaises(ValueError):
            compare.run_compare(["a.html", "b.html"], steps_path="steps.yaml", live=False)
        with self.assertRaisesRegex(ValueError, "requires UI checks"):
            compare.run_compare(["a.html", "b.html"], intents_path="intents.json", include_ui=False)

    def test_compare_rejects_invalid_intents_in_cli_and_mcp(self):
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "page.html"
            page.write_text(_CLEAN_HTML, encoding="utf-8")
            intents = Path(tmp) / "intents.json"
            intents.write_text("{}", encoding="utf-8")
            targets = [str(page), str(page)]
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["compare", *targets, "--intents", str(intents), "--json"])
            self.assertEqual(code, 2)
            self.assertIn("intents.schema_version", json.loads(out.getvalue())["error"])

            result = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "compare_variants", "arguments": {
                    "targets": targets, "intents_path": str(intents),
                }},
            })["result"]
            self.assertTrue(result["isError"])
            self.assertIn("intents.schema_version", json.loads(result["content"][0]["text"])["error"])

    def test_compare_keeps_distinct_review_decisions_and_evidence_at_one_location(self):
        finding = {
            "rule": "color-contrast", "audit": "contrast", "where": "Order",
            "status": "REVIEW", "reason": "inactive", "disposition": "exempt",
            "disposition_reason": "The button is natively disabled.",
        }
        fieldset = {**finding, "disposition_reason": "The containing fieldset is disabled."}
        pending = {
            **finding, "disposition": "unresolved",
            "disposition_reason": "Only aria-disabled is declared; verify activation.",
        }
        page = {
            "counts": {"text_runs": 3, "targets": 3, "text_unmeasured": 0, "targets_unmeasured": 0, "complete": True},
            "sampled_rules": {"color-contrast"},
            "findings": [finding, fieldset, pending, finding],
        }
        row = compare._variant_row("a.html", "a", page, None, None)
        self.assertEqual(row["counts"]["REVIEW"], 3)
        self.assertEqual(row["measurement"]["reviews"], {"exempt": 2, "unresolved": 1, "intentional": 0})
        self.assertCountEqual(
            [(f["disposition"], f["disposition_reason"]) for f in row["findings"]],
            [(f["disposition"], f["disposition_reason"]) for f in (finding, fieldset, pending)],
        )

    def test_frontier_preserves_supported_reviews_and_matrix_distinguishes_unresolved_ones(self):
        caption = {
            "rule": "color-contrast", "status": "REVIEW", "where": "Submit",
            "disposition": "exempt", "disposition_reason": "The button is natively disabled.",
        }
        icon = {
            "rule": "shape-false-affordance", "audit": "decorative-control-mimic",
            "status": "REVIEW", "where": "Search icon", "disposition": "intentional",
            "disposition_reason": "The icon occupies reserved space inside the search control.",
        }

        def variant(label, findings):
            page = {
                "counts": dict(text_runs=2, text_unmeasured=0, targets=2, targets_unmeasured=0, complete=True),
                "sampled_rules": {caption["rule"], icon["rule"]},
                "findings": findings,
            }
            return compare._variant_row(label, label, page, None, None)

        supported = variant("supported", [caption, icon])
        pending = variant("pending", [dict(f, disposition_reason="") for f in (caption, icon)])
        for row in (supported, pending):
            self.assertTrue(row["complete"])
            self.assertEqual(row["counts"]["REVIEW"], 2)
            self.assertEqual(row["ai_slop_findings"], 1)
        self.assertEqual(supported["adverse_ai_slop_findings"], 0)
        self.assertEqual(pending["adverse_ai_slop_findings"], 1)
        caption_pending = variant("caption pending", [dict(caption, disposition_reason=""), icon])
        frontier = compare._compute_pareto_frontier([supported, caption_pending, pending, variant("clear", [])])
        self.assertEqual(frontier, ["supported", "clear"])

        matrix, differing = compare._build_rule_matrix([supported, pending])
        self.assertCountEqual(differing, [caption["rule"], icon["rule"]])
        for row, finding in zip(matrix, (caption, icon)):
            self.assertEqual(row["statuses"], {"supported": "REVIEW", "pending": "REVIEW"})
            self.assertEqual(row["reviews"], {"supported": {finding["disposition"]: 1}, "pending": {"unresolved": 1}})

    def test_matrix_silence_needs_a_complete_variant_and_a_sample_of_that_rule(self):
        counts = dict(text_runs=3, text_skipped=1, text_unmeasured=0, targets=1, targets_unmeasured=0, complete=True)
        page = {"counts": counts, "findings": [], "sampled_rules": {"color-contrast", "state-target-size"}}
        fault = {"rule": "state-target-size", "status": "FAIL", "where": "button"}
        review = {"rule": "color-contrast", "status": "REVIEW", "where": "label"}
        ui = {"findings": [], "counts": {"complete": False}}
        variants = [
            compare._variant_row("a", "a", dict(page, counts=dict(counts, complete=False)), None, None),
            compare._variant_row("b", "b", dict(page, findings=[review]), ui, None),
            compare._variant_row("c", "c", dict(page, counts=dict(counts, targets=0), sampled_rules={"color-contrast"}), None, None),
            compare._variant_row("d", "d", dict(page, findings=[fault]), None, None),
            compare._variant_row("e", "e", page, None, None),
        ]
        self.assertEqual(compare._compute_pareto_frontier(variants), ["c", "e"])
        matrix = {r["rule"]: r for r in compare._build_rule_matrix(variants)[0]}
        self.assertEqual(matrix["state-target-size"]["statuses"], {
            "a": "UNKNOWN", "b": "UNKNOWN", "c": "UNKNOWN", "d": "FAIL", "e": "no_fault_observed",
        })
        self.assertEqual(matrix["state-target-size"]["counts"]["c"], 0)
        self.assertEqual(matrix["color-contrast"]["statuses"]["b"], "REVIEW")
        self.assertEqual(variants[0]["measurement"]["status"], "incomplete")
        self.assertEqual(variants[1]["measurement"]["text_skipped"], 1)

    def test_incomplete_variant_cannot_dominate_measured_faults(self):
        with TemporaryDirectory() as tmp:
            unknown = Path(tmp) / "unknown.html"
            measured = Path(tmp) / "measured.html"
            # Both gaps are reported at "document" for color-contrast.
            unknown.write_text(_CLEAN_HTML.replace(
                "</head>", '<link rel="stylesheet" href="missing.css"><script>document.title="Order"</script></head>',
            ), encoding="utf-8")
            measured.write_text(_CONTRAST_HTML, encoding="utf-8")
            report = compare.summarize_compare(compare.run_compare([str(unknown), str(measured)]))
            first, second = report["variants"]
            self.assertFalse(first["complete"])
            self.assertEqual(first["counts"]["FAIL"], 0)
            self.assertGreater(first["targets_unmeasured"], 0)
            self.assertIn("scripts", first["unknown_reasons"])
            self.assertIn("styles", first["unknown_reasons"])
            self.assertIn("color-contrast", first["unknown_rules"])
            self.assertTrue(second["complete"])
            self.assertIn("color-contrast", second["failed_rules"])
            self.assertEqual(report["pareto_frontier"], [measured.name])
            matrix = {row["rule"]: row for row in report["rule_matrix"]}
            contrast = matrix["color-contrast"]
            self.assertEqual(contrast["statuses"], {unknown.name: "UNKNOWN", measured.name: "FAIL"})
            self.assertGreaterEqual(contrast["counts"][unknown.name], 2)
            self.assertIn("state-target-size", report["differing_rules"])
            self.assertEqual(matrix["state-target-size"]["statuses"][unknown.name], "UNKNOWN")

    def test_compare_touch_only_live_menu(self):
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "menu.html"
            page.write_text(_CLEAN_HTML.replace(
                '<button type="button">Confirm order</button>',
                """<button type="button" id="menu" hidden>Menu</button>
                <script>
                  const menu = document.querySelector("#menu");
                  if (navigator.maxTouchPoints > 0) menu.hidden = false;
                  menu.onclick = () => menu.after(document.createElement("button"));
                </script>""",
            ), encoding="utf-8")
            steps = Path(tmp) / "steps.yaml"
            steps.write_text("- name: opened\n  click: '#menu'\n", encoding="utf-8")
            result = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "compare_variants", "arguments": {
                    "targets": [str(page), str(page)], "live": True, "touch": True,
                    "steps": str(steps), "summary": False,
                }},
            })["result"]
            self.assertFalse(result["isError"], result["content"])
            for variant in json.loads(result["content"][0]["text"])["variants"]:
                settings = variant["measurement"]["settings"]
                self.assertTrue(all(settings[k] for k in ("live", "touch", "pixels", "ax")))
                self.assertNotIn("#menu", settings["steps"])
                self.assertTrue(any(
                    f["audit"] == "missing-accessible-name" and f.get("state") == "state:opened"
                    for f in variant["findings"]
                ), variant["findings"])

    def test_server_exploration_requires_explicit_steps(self):
        with self.assertRaisesRegex(ValueError, "explicit steps"):
            ui_extract.extract_ui("http://127.0.0.1:1/", live=True, explore=True, allow_destructive=True)

    def test_compare_variants_brief_pareto_and_report_self_audit(self):
        with TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            a = tdir / "variant-a.html"
            b = tdir / "variant-b.html"
            c = tdir / "variant-c.html"
            brief = tdir / "brief.yaml"
            report_html = tdir / "compare.html"
            a.write_text(_CLEAN_HTML, encoding="utf-8")
            b.write_text(_CONTRAST_HTML, encoding="utf-8")
            c.write_text(_SLOP_HTML, encoding="utf-8")
            brief.write_text(_BRIEF_YAML, encoding="utf-8")

            rep = compare.run_compare([str(a), str(b), str(c)], brief_path=str(brief))
            self.assertEqual(rep["schema_version"], "compare/1")
            self.assertEqual(rep["variant_count"], 3)
            self.assertEqual(rep["pareto_frontier"], ["variant-a.html"])
            by_label = {v["label"]: v for v in rep["variants"]}
            self.assertEqual(by_label["variant-a.html"]["counts"]["FAIL"], 0)
            self.assertEqual(by_label["variant-a.html"]["ai_slop_findings"], 0)
            self.assertIn("color-contrast", by_label["variant-b.html"]["failed_rules"])
            self.assertIn("color-contrast", by_label["variant-b.html"]["brief_active_must_failed"])
            self.assertGreaterEqual(by_label["variant-c.html"]["ai_slop_findings"], 2)
            self.assertIn("color-contrast", rep["differing_rules"])
            self.assertIn("state-placeholder-content", rep["differing_rules"])
            self.assertIn("state-aria-reference-integrity", rep["differing_rules"])
            self.assertTrue(any(r["differs"] for r in rep["rule_matrix"]))
            self.assertIn("A1.1/A7.3", rep["epistemic_boundary"])

            # CLI --json --summary --report
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main([
                    "compare", str(a), str(b), "--for", str(brief),
                    "--json", "--summary", "--report", str(report_html),
                ])
            self.assertEqual(code, 0, out.getvalue())
            summary = json.loads(out.getvalue())
            self.assertEqual(summary["variant_count"], 2)
            for v in summary["variants"]:
                self.assertNotIn("findings", v)
                self.assertEqual(v["measurement"]["complete"], v["complete"])
                self.assertIn("color-contrast", v["sampled_rules"])
                self.assertNotIn("observations", v)
            self.assertNotIn("_screenshots", summary)
            self.assertTrue(report_html.is_file())
            html_text = report_html.read_text(encoding="utf-8")
            self.assertIn("DesignVerify Variant Comparison", html_text)
            self.assertIn("data:image/png;base64,", html_text)

            # Self-audit the generated HTML comparison report.
            bundle = catalog.load_bundle("default")
            bounds = pagecheck.limits(bundle["catalog"][0]["targets"])

            async def _audit_report():
                async with self_verify._browser() as browser:
                    return await pagecheck._inspect(
                        browser, pagecheck._source(str(report_html), str(tdir)), bounds, pixels=True,
                    )

            with chrome.wait_for_turn():
                pc = asyncio.run(_audit_report())
            fails = [f for f in pc["findings"] if f.get("status") == "FAIL"]
            slop = [f for f in pc["findings"] if self_verify._is_ai_slop_finding(f)]
            self.assertEqual(fails, [], f"Compare report self-audit FAILs: {fails}")
            self.assertEqual(slop, [], f"Compare report AI-slop hits: {slop}")


if __name__ == "__main__":
    unittest.main()
