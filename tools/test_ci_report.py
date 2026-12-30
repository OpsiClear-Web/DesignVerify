"""Unit and integration tests for ci_report.py (SARIF 2.1.0, baseline diffing, HTML reports) and axcheck.py."""
import asyncio
import base64
import contextlib
import io
import json
from pathlib import Path
import struct
import tempfile
import unittest
from unittest import mock
import zlib

import axcheck
import ci_report
import cli
import cli_analysis
import generate_web_examples
import pagecheck


class CIReportTests(unittest.TestCase):
    def _sample_report(self):
        return {
            "scope": "Test scope",
            "counts": {"FAIL": 1, "REVIEW": 1, "UNKNOWN": 0},
            "rules": {
                "color-contrast": {"title": "Contrast", "level": "must", "tier": "tier1", "axiom": "A3", "url": "https://example.invalid/cc"},
                "space-silent-truncation": {"title": "Truncation", "level": "must", "tier": "tier0", "axiom": "A2"},
            },
            "observations": {
                "text_runs": [{"where": "p.bad [childNodes[0]]", "x": 10, "y": 20, "w": 120, "h": 24}],
                "ax_tree": {"available": True, "nodes": 12, "interactive": 2, "unnamed_interactive": 1, "headings": 1, "empty_headings": 0, "landmarks": 1},
            },
            "findings": [
                {"status": "FAIL", "rule": "color-contrast", "where": "p.bad [childNodes[0]]", "observed": "2.1:1", "next": "Darken text."},
                {"status": "REVIEW", "rule": "space-silent-truncation", "audit": "silent-truncation", "where": "div.clip", "observed": "<script>alert(1)</script>", "next": "Wrap text."},
            ],
        }

    def test_sarif_export_structure_and_levels(self):
        sarif = ci_report.to_sarif(self._sample_report(), "index.html", version="1.3.0")
        self.assertEqual(sarif["version"], "2.1.0")
        self.assertIn("sarif-2.1.0.json", sarif["$schema"])
        run = sarif["runs"][0]
        self.assertEqual(run["tool"]["driver"]["name"], "DesignVerify")
        self.assertEqual(run["tool"]["driver"]["version"], "1.3.0")
        levels = {r["ruleId"]: r["level"] for r in run["results"]}
        self.assertEqual(levels, {"color-contrast": "error", "space-silent-truncation": "warning"})
        json.dumps(sarif, allow_nan=False)

    def test_baseline_suppresses_known_findings_and_tracks_new_and_resolved(self):
        base = self._sample_report()
        current = self._sample_report()
        current["findings"] = [
            current["findings"][0],
            {"status": "FAIL", "rule": "state-dead-controls", "audit": "dead-control", "where": "a.dead", "observed": "javascript:"},
        ]
        ci_report.apply_baseline(current, base)
        self.assertEqual(len(current["findings"]), 1)
        self.assertEqual(current["findings"][0]["rule"], "state-dead-controls")
        self.assertEqual(current["counts"], {"FAIL": 1, "REVIEW": 0, "UNKNOWN": 0})
        self.assertEqual(current["baseline"], {"previous_total": 2, "suppressed": 1, "new_count": 1, "resolved_count": 1})

    def test_baseline_consumes_identical_occurrences_once(self):
        row = self._sample_report()["findings"][0]
        for old, now in ((1, 2), (2, 1)):
            current = {"findings": [row] * now}
            ci_report.apply_baseline(current, {"findings": [row] * old})
            self.assertEqual(current["findings"], [row] * (now - 1))
            self.assertEqual(current["counts"]["FAIL"], now - 1)
            self.assertEqual(current["baseline"], dict(previous_total=old, suppressed=1, new_count=now - 1, resolved_count=old - 1))

    def test_compact_baseline_tracks_places_without_pinning_text_node_indices(self):
        row = dict(rule="state-accessible-names", audit="button-name", status="FAIL", where="button.a",
                   places=["button.a", "button.b [childNodes[0]]"], state="cart")
        base = cli_analysis.summarize_check_report({"findings": [row]})
        current = {"names": {"button.c": "Save"}, "findings": [
            dict(row, places=["button.a", "button.c", "button.b [childNodes[1]]"], where_label="Add")
        ]}
        ci_report.apply_baseline(current, base)
        self.assertEqual(current["findings"], [dict(row, where="button.c", places=["button.c"], where_label="Save")])
        self.assertEqual(current["baseline"], dict(previous_total=2, suppressed=2, new_count=1, resolved_count=0))

    def test_baseline_distinguishes_live_states_and_supported_exceptions(self):
        review = dict(status="REVIEW", rule="color-contrast", reason="skipped", where="button", state="edit")
        exempt = dict(review, disposition="exempt", disposition_reason="Disabled.")
        new = [review, dict(exempt, state="submit"), dict(exempt, disposition="intentional")]
        current = {"findings": [*new, exempt]}
        ci_report.apply_baseline(current, {"findings": [exempt]})
        self.assertEqual(current["findings"], new)
        self.assertEqual(current["counts"]["REVIEW"], 3)

    def test_html_report_escapes_untrusted_text_and_draws_svg_annotations(self):
        report = self._sample_report()
        html_out = ci_report.render_html_report(report, "page.html", screenshot_b64="AAAA")
        self.assertNotIn("<script>alert(1)</script>", html_out)
        self.assertIn("&lt;script&gt;alert(1)&lt;/script&gt;", html_out)
        self.assertIn('data:image/png;base64,AAAA', html_out)
        self.assertIn('<rect x="10.0" y="20.0"', html_out)
        self.assertIn("Accessibility tree: 12 nodes", html_out)
        self.assertIn("violation", html_out)
        self.assertIn("unresolved", html_out)

    def test_html_report_renders_detection_and_advisory_corrections_escaped(self):
        report = {
            "scope": "Diagnosis test",
            "counts": {"FAIL": 1, "REVIEW": 1, "UNKNOWN": 0},
            "rules": {
                "color-contrast": {"title": "Contrast", "level": "must", "tier": "tier1", "axiom": "A3"},
                "state-target-size": {"title": "Target", "level": "must", "tier": "tier1", "axiom": "A5"},
            },
            "findings": [
                {
                    "status": "FAIL",
                    "rule": "color-contrast",
                    "where": "p.bad",
                    "where_label": 'span.rank “1.”',
                    "observed": "3.54:1",
                    "expected": "at least 4.5:1",
                    "foreground": "#828282",
                    "background": ["#f6f6ef"],
                    "next": "Darken text.",
                },
                {"status": "REVIEW", "rule": "state-target-size", "where": "a.tiny", "observed": "16 px"},
            ],
            "diagnosis": {
                "abduction": {
                    "hypotheses": [
                        {
                            "mechanisms": ["crowded-pointer-targets", "low-contrast-palette"],
                            "labels": ["Crowded targets", "Low contrast"],
                            "remedies": ["Enlarge targets.", "Darken ink."],
                        }
                    ],
                    "candidate_mechanisms": [
                        {
                            "id": "crowded-pointer-targets",
                            "name": "Crowded targets",
                            "covered": ["state-target-size"],
                            "remedy": "Enlarge targets.",
                            "discriminating_test": "Measure hit boxes.",
                        },
                        {
                            "id": "low-contrast-palette",
                            "name": "Low <script>alert(1)</script> contrast",
                            "covered": ["color-contrast"],
                            "remedy": "Darken ink to >= 4.5:1.",
                            "discriminating_test": "Remeasure luminance ratios.",
                        },
                    ],
                }
            },
        }
        html_out = ci_report.render_html_report(report, "diag.html")
        self.assertIn("Detection &amp; proposed corrections (advisory)", html_out)
        self.assertIn("span.rank “1.”", html_out)
        self.assertIn("3.54:1 (limit: at least 4.5:1) [#828282 on #f6f6ef]", html_out)
        self.assertNotIn("<script>alert(1)</script>", html_out)
        self.assertIn("Low &lt;script&gt;alert(1)&lt;/script&gt; contrast", html_out)
        # Mechanism covering FAIL rule sorts before REVIEW-only mechanism.
        self.assertLess(html_out.index("Darken ink to &gt;= 4.5:1."), html_out.index("Enlarge targets."))

    def test_diagnosis_does_not_propose_corrections_for_protected_findings(self):
        report = {
            "findings": [
                {"status": "REVIEW", "rule": "color-contrast", "observed": "2:1",
                 "disposition": "exempt", "disposition_reason": "The button is disabled."},
                {"status": "FAIL", "rule": "state-forms", "observed": "Missing label"},
            ],
            "diagnosis": {"abduction": {
                "hypotheses": [{"mechanisms": ["palette", "labelling"]}],
                "candidate_mechanisms": [
                    {"id": "palette", "covered": ["color-contrast"], "remedy": "Darken the button."},
                    {"id": "labelling", "covered": ["state-forms"], "remedy": "Add a visible label."},
                ],
            }},
        }
        html = ci_report.render_html_report(report, "form.html")
        self.assertNotIn("Darken the button.", html)
        self.assertIn("Add a visible label.", html)
        self.assertIn("The button is disabled.", html)

    def test_axcheck_summary_and_deduplicated_merge(self):
        raw_nodes = [
            {"ignored": False, "role": {"value": "main"}, "name": {"value": "Main"}, "properties": []},
            {"ignored": False, "role": {"value": "button"}, "name": {"value": ""}, "backendDOMNodeId": 42, "properties": [{"name": "focusable", "value": {"value": True}}]},
            {"ignored": False, "role": {"value": "heading"}, "name": {"value": ""}, "backendDOMNodeId": 43, "properties": []},
            {"ignored": True, "role": {"value": "button"}, "name": {"value": ""}, "properties": [{"name": "focusable", "value": {"value": True}}]},
        ]
        summary = axcheck.summarize_ax_nodes(raw_nodes)
        self.assertEqual(summary["nodes"], 3)
        self.assertEqual(summary["interactive"], 1)
        self.assertEqual(summary["landmarks"], 1)
        self.assertEqual(len(summary["unnamed_interactive"]), 1)
        self.assertEqual(len(summary["empty_headings"]), 1)

        report = {"findings": [], "counts": {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0}, "observations": {}}
        axcheck.merge_ax_findings(report, summary)
        self.assertEqual(report["counts"]["REVIEW"], 2)
        self.assertEqual(report["observations"]["ax_tree"]["unnamed_interactive"], 1)
        # Re-merging should not duplicate ax-* findings.
        axcheck.merge_ax_findings(report, summary)
        self.assertEqual(len(report["findings"]), 2)

    def test_cli_check_sarif_baseline_and_report_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            page = root / "index.html"
            page.write_text("<!doctype html><html lang='en'><title>Test</title><p>Hello</p></html>", encoding="utf-8")
            base_file = root / "baseline.json"
            base_file.write_text(json.dumps({
                "findings": [
                    {"status": "FAIL", "rule": "color-contrast", "where": "p.bad [childNodes[0]]", "observed": "2.1:1"},
                ]
            }), encoding="utf-8")
            out_html = root / "report.html"

            def fake_inspect(*_args, **_kwargs):
                return {
                    "scope": "Synthetic test scope",
                    "counts": {"FAIL": 1, "REVIEW": 1, "UNKNOWN": 0},
                    "looks": [],
                    "names": {},
                    "observations": {
                        "text_runs": [
                            {"where": "p.bad [childNodes[0]]", "x": 10, "y": 20, "w": 120, "h": 24},
                            {"where": "div.clip", "x": 30, "y": 60, "w": 200, "h": 32},
                        ],
                    },
                    "findings": [
                        {"status": "FAIL", "rule": "color-contrast", "where": "p.bad [childNodes[0]]", "observed": "2.1:1"},
                        {"status": "REVIEW", "rule": "space-silent-truncation", "audit": "silent-truncation", "where": "div.clip", "observed": "clipped"},
                    ],
                    "_screenshot": "AAAA",
                }

            with mock.patch.object(pagecheck, "inspect_page", side_effect=fake_inspect):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = cli.main(["check", str(page), "--sarif"])
                self.assertEqual(code, 1)
                sarif = json.loads(buf.getvalue())
                self.assertEqual(sarif["version"], "2.1.0")
                self.assertEqual(len(sarif["runs"][0]["results"]), 2)

                buf2 = io.StringIO()
                with contextlib.redirect_stdout(buf2):
                    code2 = cli.main(["check", str(page), "--json", "--baseline", str(base_file), "--report", str(out_html)])
                self.assertEqual(code2, 0)
                payload = json.loads(buf2.getvalue())
                self.assertNotIn("_screenshot", payload)
                self.assertEqual(payload["baseline"]["suppressed"], 1)
                self.assertEqual(payload["baseline"]["new_count"], 1)
                self.assertTrue(out_html.exists())
                html_text = out_html.read_text(encoding="utf-8")
                self.assertIn("data:image/png;base64,AAAA", html_text)
                self.assertIn("<rect ", html_text)

    def test_audit_shape_sarif_baseline_and_html_report(self):
        audit_doc = {
            "rules": [
                {"id": "color-contrast", "status": "failed", "title": "Contrast", "remedy": "Darken text", "tier": "tier1", "axiom": "A3"},
                {"id": "type-line-height", "status": "unverified", "title": "Line height", "remedy": "Increase leading"},
            ],
            "counts": {"failed": 1, "unverified": 1},
        }
        sarif = ci_report.to_sarif(audit_doc, "page.html", rules_meta=audit_doc["rules"])
        self.assertEqual(sarif["version"], "2.1.0")
        levels = {r["ruleId"]: r["level"] for r in sarif["runs"][0]["results"]}
        self.assertEqual(levels, {"color-contrast": "error", "type-line-height": "note"})

        html_out = ci_report.render_html_report(audit_doc, "page.html", rules_meta=audit_doc["rules"])
        self.assertIn("color-contrast", html_out)
        self.assertIn("type-line-height", html_out)
        self.assertIn("1 failed, 1 unverified", html_out)
        self.assertIn("No measured findings in this report.", html_out)
        self.assertNotIn("violation", html_out)
        self.assertIn("Darken text", html_out)
        self.assertIn("tier1 A3", html_out)

        prior_audit_doc = {
            "rules": [
                {"id": "color-contrast", "status": "failed", "title": "Contrast"},
            ]
        }
        ci_report.apply_baseline(audit_doc, prior_audit_doc)
        self.assertEqual(len(audit_doc["rules"]), 1)
        self.assertEqual(audit_doc["rules"][0]["id"], "type-line-height")
        self.assertEqual(audit_doc["baseline"], {"previous_total": 1, "suppressed": 1, "new_count": 1, "resolved_count": 0})

    def test_baseline_keeps_new_measurements_under_failed_rules_and_preserves_verdict(self):
        old, new = self._sample_report()["findings"][0], dict(status="FAIL", where="p.new")
        rule = dict(id=old["rule"], status="failed", findings=[old])
        outside = dict(id="state-forms", status="failed")
        current = dict(verdict="failed", rules=[dict(rule, findings=[old, new])], outside_failures=[outside])
        ci_report.apply_baseline(current, dict(rules=[rule], outside_failures=[outside]))
        self.assertEqual(current["rules"][0]["findings"], [dict(new, rule=old["rule"])])
        self.assertEqual(current["outside_failures"], [])
        self.assertEqual(current["verdict"], "failed")
        self.assertEqual(current["baseline"], dict(previous_total=2, suppressed=2, new_count=1, resolved_count=0))

    def test_ledger_failure_does_not_reclassify_nested_measurements(self):
        finding = {
            "rule": "color-contrast", "where": "button", "status": "REVIEW", "observed": "2.1:1",
            "disposition": "exempt", "disposition_reason": "Native <button> is disabled.",
        }
        audit = {"rules": [{"id": "color-contrast", "status": "failed", "findings": [dict(finding, x=float("nan"))]}]}
        html = ci_report.render_html_report(audit, "review.html")
        self.assertIn("1 failed", html)
        self.assertIn("REVIEW: 1", html)
        self.assertIn("Native &lt;button&gt; is disabled.", html)
        self.assertNotIn("violation", html)
        result, = ci_report.to_sarif(audit, "review.html")["runs"][0]["results"]
        self.assertEqual(result["level"], "error")
        self.assertNotIn("disposition", result["properties"])
        self.assertEqual(result["properties"]["findings"], [finding])
        json.dumps(result, allow_nan=False)

    def test_xss_svg_unicode_and_nonfinite_coords_hardened(self):
        payload = '</script><img src=x onerror=alert(1)> " onmouseover="x <svg onload=alert(1)> \u202e中文🚀'
        report = {
            "scope": payload,
            "counts": {"FAIL": 1, "REVIEW": 1, "UNKNOWN": 0},
            "rules": {
                "color-contrast": {"title": payload, "level": "must", "tier": "tier1", "axiom": "A3", "url": "https://example.invalid"},
            },
            "observations": {
                "text_runs": [
                    {"where": "p.nan", "x": float("nan"), "y": 10, "w": 50, "h": 20},
                    {"where": "p.inf", "x": float("inf"), "y": 10, "w": 50, "h": 20},
                    {"where": "p.ninf", "x": float("-inf"), "y": 10, "w": 50, "h": 20},
                    {"where": "p.bool", "x": True, "y": False, "w": 50, "h": 20},
                    {"where": "p.neg", "x": -10, "y": -5, "w": 50, "h": 20},
                    {"where": "p.oob", "x": 5000, "y": 9000, "w": 50, "h": 20},
                ],
            },
            "findings": [
                {"status": "FAIL", "rule": "color-contrast", "where": payload, "observed": payload, "next": payload},
                "not-a-dict",
                {"status": "REVIEW", "rule": "color-contrast", "where": "p.nan", "observed": "NaN box"},
            ],
        }
        html_out = ci_report.render_html_report(report, payload, screenshot_b64='AAAA" onerror="alert(1)')
        lowered = html_out.lower()
        self.assertNotIn("<script", lowered)
        self.assertNotIn("<img src=x", lowered)
        self.assertNotIn('onmouseover="', lowered)
        self.assertNotIn("<svg onload", lowered)
        self.assertNotIn('" onerror="', lowered)
        self.assertIn("&lt;img src=x onerror=alert(1)&gt;", html_out)
        self.assertIn('data:image/png;base64,AAAA&quot; onerror=&quot;alert(1)', html_out)
        self.assertNotIn("NaN", html_out.split("<svg ")[1].split("</svg>")[0])
        self.assertNotIn("Infinity", html_out.split("<svg ")[1].split("</svg>")[0])
        self.assertIn("中文🚀", html_out)
        json.dumps(ci_report.to_sarif(report, payload, version="1.3.0"), allow_nan=False)

    def test_cli_bad_baseline_and_existing_report_exit_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            page = root / "index.html"
            page.write_text("<!doctype html><html lang='en'><title>T</title><p>Hi</p></html>", encoding="utf-8")
            fake = {
                "scope": "s", "counts": {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0},
                "looks": [], "names": {}, "observations": {}, "findings": [],
            }
            for idx, body in enumerate(("{bad", "[1, 2]", "null")):
                bad_base = root / f"bad-{idx}.json"
                bad_base.write_text(body, encoding="utf-8")
                with mock.patch.object(pagecheck, "inspect_page", return_value=dict(fake)):
                    buf = io.StringIO()
                    with contextlib.redirect_stdout(buf):
                        code = cli.main(["check", str(page), "--baseline", str(bad_base), "--json"])
                    self.assertEqual(code, 2, f"baseline body {body!r} returned {code}")

            existing = root / "exists.html"
            existing.write_text("old", encoding="utf-8")
            with mock.patch.object(pagecheck, "inspect_page", return_value=dict(fake)):
                buf = io.StringIO()
                with contextlib.redirect_stdout(buf):
                    code = cli.main(["check", str(page), "--report", str(existing), "--json"])
                self.assertEqual(code, 2)
            self.assertEqual(existing.read_text(encoding="utf-8"), "old")

    def test_malformed_ax_tree_degrades_gracefully(self):
        for bad_nodes in (None, "bad", 123, [], [{}], [{"ignored": True, "role": {"value": "button"}}],
                          [{"role": {"value": 42}}], [{"role": {"value": " "}}],
                          [None, "x", {"role": 42, "name": [], "properties": ["bad", {"name": "focusable", "value": "no"}]}]):
            summary = axcheck.summarize_ax_nodes(bad_nodes)
            self.assertFalse(summary["available"])
            self.assertEqual(summary["unnamed_interactive"], [])

        async def _check_all():
            async def send_none(_method, _params=None):
                return None

            async def send_str(_method, _params=None):
                return "not-a-dict"

            async def send_boom(_method, _params=None):
                raise RuntimeError("CDP disconnected")

            async def send_empty(_method, _params=None):
                return {"nodes": []}

            async def send_odd_attrs(method, _params=None):
                if method == "Accessibility.getFullAXTree":
                    return {"nodes": [{"ignored": False, "role": {"value": "button"}, "name": {"value": ""}, "backendDOMNodeId": 7, "properties": [{"name": "focusable", "value": {"value": True}}]}]}
                return {"node": {"localName": "button", "attributes": ["id"]}}

            for fn in (send_none, send_str, send_boom, send_empty):
                res = await axcheck.inspect_ax_tree(fn)
                self.assertFalse(res["available"])

            res_odd = await axcheck.inspect_ax_tree(send_odd_attrs)
            self.assertTrue(res_odd["available"])
            self.assertEqual(len(res_odd["unnamed_interactive"]), 1)
            self.assertIn("button [ax:button:7]", res_odd["unnamed_interactive"][0]["where"])

        asyncio.run(_check_all())

    def test_axcheck_gap_preserves_dom_fault_and_independent_ax_observations(self):
        import measurement

        dom = dict(status="FAIL", rule="state-accessible-names", audit="button-name", where="button")
        report = dict(findings=[dom], counts=dict(FAIL=1, REVIEW=0, UNKNOWN=0, complete=True,
                                                  text_runs=1, text_unmeasured=0, targets=1, targets_unmeasured=0))
        axcheck.merge_ax_findings(report, None)
        self.assertTrue(measurement.summarize(report)["complete"])
        partial = axcheck.summarize_ax_nodes([{}, {"role": {"value": "heading"}, "name": {"value": ""}}])
        axcheck.merge_ax_findings(report, partial)
        axcheck.merge_ax_findings(report, partial)
        summary = measurement.summarize(report)
        self.assertFalse(report["counts"]["complete"])
        self.assertEqual(report["counts"]["UNKNOWN"], 1)
        self.assertEqual(summary["counts"], dict(FAIL=1, REVIEW=1, UNKNOWN=1))
        self.assertEqual(summary["gaps"], [dict(reason="ax-unavailable", count=1, states=[])])
        self.assertIn(dom, report["findings"])
        self.assertIn("ax-empty-heading", {row["audit"] for row in report["findings"]})
        gap, = [row for row in report["findings"] if row["status"] == "UNKNOWN"]
        self.assertEqual(gap["rule"], "state-accessible-names")
        self.assertNotIn("reason", gap)
        self.assertIn("Chrome", gap["next"])

    def test_axcheck_empty_tree_leaves_ui_capture_incomplete(self):
        import ui_extract
        import ui_model

        raw = dict(root_id="root", nodes=[dict(id="root", kind="UISurface")], edges=[])
        snapshot, *_ = ui_extract._snapshot_from_raw(raw, "checkout", ax_summary=axcheck.summarize_ax_nodes([]))
        report = ui_model.audit_ui_model([snapshot], adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertFalse(report["counts"]["complete"])
        self.assertEqual(report["counts"]["UNKNOWN"], 1)
        gap, = [row for row in report["findings"] if row["status"] == "UNKNOWN"]
        self.assertEqual((gap["state"], gap["audit"]), ("checkout", "ax-unavailable"))
        self.assertNotIn("reason", gap)

    @staticmethod
    def _solid_png_b64(w, h, pixel=b"\xff\xff\xff", *, changed=None):
        def _png_chunk(tag: bytes, data: bytes) -> bytes:
            crc = zlib.crc32(tag + data) & 0xFFFFFFFF
            return struct.pack(">I", len(data)) + tag + data + struct.pack(">I", crc)

        ihdr = struct.pack(">IIBBBBB", w, h, 8, 2, 0, 0, 0)
        raw = (b"\x00" + pixel * w) * h
        if changed is not None:
            x, y = changed
            raw = bytearray(raw)
            raw[y * (1 + 3 * w) + 1 + 3 * x] ^= 1
        png = b"\x89PNG\r\n\x1a\n" + _png_chunk(b"IHDR", ihdr) + _png_chunk(b"IDAT", zlib.compress(raw, 1)) + _png_chunk(b"IEND", b"")
        return base64.b64encode(png).decode("ascii")

    def test_html_report_svg_overlay_aligns_and_separates_colocated_badges(self):
        shot_b64 = self._solid_png_b64(1280, 800)

        report = {
            "scope": "Overlay alignment check",
            "counts": {"FAIL": 1, "REVIEW": 1, "UNKNOWN": 0},
            "rules": {
                "color-contrast": {"title": "Contrast", "level": "must", "tier": "tier1", "axiom": "A3"},
                "state-target-size": {"title": "Target size", "level": "must", "tier": "tier1", "axiom": "A5"},
            },
            "observations": {
                "text_runs": [
                    {"where": "header > nav > a.item", "x": 100, "y": 60, "w": 180, "h": 40},
                ],
            },
            "findings": [
                {"status": "FAIL", "rule": "color-contrast", "where": "header > nav > a.item", "observed": "2.1:1"},
                {"status": "REVIEW", "rule": "state-target-size", "where": "header > nav > a.item", "observed": "16 px tall"},
            ],
        }
        # Also verify 3-digit badge width expands beyond 22 px.
        many = {
            "scope": "Badge width",
            "counts": {"FAIL": 105, "REVIEW": 0, "UNKNOWN": 0},
            "observations": {"text_runs": [{"where": "p.last", "x": 40, "y": 40, "w": 100, "h": 20}]},
            "findings": [{"status": "FAIL", "rule": "color-contrast", "where": f"p.r{i}", "observed": "2:1"} for i in range(104)]
            + [{"status": "FAIL", "rule": "color-contrast", "where": "p.last", "observed": "2:1"}],
        }
        many_html = ci_report.render_html_report(many, "many.html", screenshot_b64=shot_b64)
        self.assertIn('width="30.5" height="18"', many_html)
        self.assertIn(">105</text>", many_html)

        html_out = ci_report.render_html_report(report, "align.html", screenshot_b64=shot_b64)
        self.assertIn('preserveAspectRatio="none"', html_out)

        from playwright.sync_api import sync_playwright

        with tempfile.TemporaryDirectory() as tmp:
            page_path = Path(tmp) / "report.html"
            page_path.write_text(html_out, encoding="utf-8")
            with sync_playwright() as p:
                browser = p.chromium.launch(channel="chrome", chromium_sandbox=True)
                try:
                    for vw, vh in ((1920, 1000), (390, 844)):
                        page = browser.new_page(viewport={"width": vw, "height": vh})
                        try:
                            page.goto(page_path.as_uri())
                            metrics = page.evaluate("""() => {
                                const img = document.querySelector('.shot-wrap img').getBoundingClientRect();
                                const svg = document.querySelector('.shot-wrap svg').getBoundingClientRect();
                                const rects = [...document.querySelectorAll('.shot-wrap svg rect')].map(r => {
                                    const b = r.getBoundingClientRect();
                                    return {x: b.x, y: b.y, w: b.width, h: b.height, attrX: Number(r.getAttribute('x'))};
                                });
                                return {
                                    img: {x: img.x, y: img.y, w: img.width, h: img.height},
                                    svg: {x: svg.x, y: svg.y, w: svg.width, h: svg.height},
                                    rects,
                                };
                            }""")
                            for key in ("x", "y", "w", "h"):
                                self.assertAlmostEqual(
                                    metrics["img"][key], metrics["svg"][key], delta=1.5,
                                    msg=f"viewport {vw}x{vh} {key}: img={metrics['img']} svg={metrics['svg']}",
                                )
                            scale_x = metrics["img"]["w"] / 1280.0
                            scale_y = metrics["img"]["h"] / 800.0
                            first = metrics["rects"][0]
                            self.assertAlmostEqual(first["x"] - metrics["img"]["x"], 100.0 * scale_x, delta=2.0)
                            self.assertAlmostEqual(first["y"] - metrics["img"]["y"], 60.0 * scale_y, delta=2.0)
                            self.assertAlmostEqual(first["w"], 180.0 * scale_x, delta=2.0)
                            self.assertAlmostEqual(first["h"], 40.0 * scale_y, delta=2.0)
                            # Co-located badges (rects[1] and rects[3]) must not share the same x.
                            self.assertGreater(metrics["rects"][3]["attrX"], metrics["rects"][1]["attrX"])
                        finally:
                            page.close()
                finally:
                    browser.close()

    def test_full_page_dimensions_element_boxes_and_curtain_rendering(self):
        # Craft minimal PNG header 1280x2400.
        png_ihdr = b"\x89PNG\r\n\x1a\n" + struct.pack(">I", 13) + b"IHDR" + struct.pack(">IIBBBBB", 1280, 2400, 8, 2, 0, 0, 0) + struct.pack(">I", 0)
        b64_png = base64.b64encode(png_ihdr).decode("ascii")
        self.assertEqual(ci_report._image_dimensions(b64_png), (1280, 2400))

        # Craft minimal WebP VP8X header 1280x1600.
        vp8x = b"RIFF" + struct.pack("<I", 22) + b"WEBPVP8X" + struct.pack("<I", 10) + b"\x00\x00\x00\x00" + (1279).to_bytes(3, "little") + (1599).to_bytes(3, "little")
        b64_webp = base64.b64encode(vp8x).decode("ascii")
        self.assertEqual(ci_report._image_dimensions(b64_webp), (1280, 1600))

        before = {
            "counts": {"FAIL": 1, "REVIEW": 1, "UNKNOWN": 0},
            "observations": {
                "element_boxes": {
                    "html > body > input": {"x": 20, "y": 1400, "w": 240, "h": 40},
                },
            },
            "findings": [
                {"status": "FAIL", "rule": "color-contrast", "where": "html > body > input", "observed": "2.1:1", "next": "Darken."},
                {"status": "REVIEW", "rule": "state-forms", "where": "html > body > input", "observed": "No label", "next": "Add label."},
            ],
        }
        after = {
            "counts": {"FAIL": 0, "REVIEW": 1, "UNKNOWN": 0},
            "observations": {"element_boxes": {"html > body > input": {"x": 20, "y": 1400, "w": 240, "h": 40}}},
            "findings": [
                {"status": "REVIEW", "rule": "state-forms", "where": "html > body > input", "observed": "No label", "next": "Add label."},
            ],
        }
        html_out = ci_report.render_html_report(
            before,
            "specimen.html",
            screenshot_b64=b64_webp,
            screenshot_size=(1280, 1600),
            screenshot_mime="image/webp",
            after_report=after,
            after_screenshot_b64=base64.b64encode(vp8x[:-3] + (1619).to_bytes(3, "little")).decode("ascii"),
            autofix_meta={
                "patch_css": "html > body > input { color: #111111 !important; } /* <script>x</script> */",
                "actions": [{"rule": "color-contrast", "action": "css", "selector": "html > body > input", "detail": "Darken <b>ink</b>"}],
            },
        )
        self.assertIn('id="labels-toggle"', html_out)
        self.assertIn('id="curtain-handle"', html_out)
        self.assertIn('class="el-label"', html_out)
        self.assertIn('<div class="curtain-divider" id="curtain-divider">', html_out)
        self.assertNotIn('id="curtain-divider" aria-hidden="true"', html_out)
        self.assertIn('role="slider"', html_out)
        self.assertIn('aria-valuenow="50"', html_out)
        self.assertIn("Hover to compare", html_out)
        self.assertIn("pointermove", html_out)
        self.assertNotIn('id="curtain-range"', html_out)
        self.assertNotIn('class="curtain-bar"', html_out)
        self.assertNotIn("data-split=", html_out)
        self.assertIn('class="curtain-canvas"', html_out)
        self.assertIn("overflow: clip;", html_out)
        self.assertIn("FAIL 1 → 0", html_out)
        self.assertIn("Scope &amp; advisory limits", html_out)
        self.assertIn('data-row-filter="fail"', html_out)
        self.assertIn('y="1400.0"', html_out)
        self.assertIn(">Original only</span>", html_out)
        self.assertNotIn("Resolved", html_out)
        self.assertIn("Still open", html_out)
        self.assertIn("data:image/webp;base64,", html_out)
        self.assertNotIn("<script>x</script>", html_out)
        self.assertIn("&lt;script&gt;x&lt;/script&gt;", html_out)
        self.assertIn("Darken &lt;b&gt;ink&lt;/b&gt;", html_out)
        self.assertIn("white-space: nowrap;", html_out)

    def test_preview_escalation_and_new_findings_without_screenshots(self):
        before = {"findings": [
            {"status": "REVIEW", "rule": "state-focus-order", "audit": "focus-hidden", "where": "a.skip"},
            {"status": "FAIL", "rule": "color-contrast", "where": "p.caption"},
        ]}
        after = {
            "names": {"button.submit": 'Save <form>'},
            "findings": [
                {"status": "FAIL", "rule": "state-focus-order", "audit": "focus-obscured",
                 "where": "button.submit", "observed": "Covered <script>bad()</script>",
                 "expected": "Visible", "next": "Adjust <header>."},
                {"status": "UNKNOWN", "reason": "styles", "observed": "Styles not loaded"},
            ],
        }
        html = ci_report.render_html_report(before, "page.html", after_report=after)
        self.assertIn("FAIL 1</span>", html)
        self.assertNotIn("FAIL 1 → 1", html)
        self.assertIn("REVIEW 1 → 0", html)
        self.assertIn("Findings (4)", html)
        self.assertEqual(html.count(">Original only</span>"), 2)
        self.assertNotIn(">Resolved</span>", html)
        self.assertIn("Rule escalated: REVIEW → FAIL", html)
        self.assertIn("focus-obscured", html)
        self.assertIn("Save &lt;form&gt;", html)
        self.assertIn("Covered &lt;script&gt;bad()&lt;/script&gt; (limit: Visible)", html)
        self.assertIn("Adjust &lt;header&gt;.", html)
        self.assertIn("Styles not loaded", html)
        self.assertNotIn("<script>bad()", html)
        self.assertNotIn('data-jump-idx="', html)

    def test_preview_does_not_pair_same_selector_across_states(self):
        row = dict(rule="state-forms", status="REVIEW", where="input", state="edit")
        html = ci_report.render_html_report({"findings": [row]}, "form.html", after_report={
            "findings": [dict(row, state="submit", status="FAIL")],
        })
        self.assertIn(">New in preview</span>", html)
        self.assertIn("REVIEW → FAIL in a different finding", html)
        self.assertNotIn(">Escalated</span>", html)

    def test_preview_reserves_exact_matches_and_counts_duplicate_occurrences(self):
        review = {"status": "REVIEW", "rule": "state-focus-order", "audit": "focus-obscured", "where": "a"}
        fail = {**review, "status": "FAIL"}
        html = ci_report.render_html_report(
            {"findings": [review, fail]}, "page.html",
            after_report={"findings": [fail, fail, {**fail, "scheme": "dark"}]},
        )
        self.assertEqual(html.count(">Still open</span>"), 1)
        self.assertEqual(html.count(">Escalated</span>"), 1)
        self.assertEqual(html.count(">New in preview</span>"), 1)
        self.assertNotIn(">Resolved</span>", html)

        one_left = ci_report.render_html_report(
            {"findings": [review, fail, fail]}, "page.html", after_report={"findings": [fail]},
        )
        self.assertEqual(one_left.count(">Still open</span>"), 1)
        self.assertEqual(one_left.count(">Original only</span>"), 2)
        self.assertNotIn(">Escalated</span>", one_left)

    def test_preview_keeps_child_nodes_groups_and_measurement_methods_distinct(self):
        row = dict(status="FAIL", rule="color-contrast", where="p [childNodes[0]]", scheme="light")
        group = dict(status="REVIEW", rule="state-target-size", where="a", places=["a", "b"])
        html = ci_report.render_html_report(
            {"findings": [row, group]}, "page.html",
            after_report={"findings": [
                dict(row, where="p [childNodes[1]]"), dict(row, audit="pixel-contrast"),
                dict(row, scheme="dark"), dict(group, places=["a", "c"]),
            ]},
        )
        self.assertEqual(html.count(">Original only</span>"), 2)
        self.assertEqual(html.count(">New in preview</span>"), 4)
        self.assertNotIn(">Still open</span>", html)
        self.assertIn("2 locations", html)
        self.assertIn("After ratio unavailable", html)

    def test_archived_preview_names_examples_scope_and_missing_ratios_without_inferring_a_fix(self):
        row = dict(status="FAIL", rule="color-contrast", scheme="dark", where="a [childNodes[0]]",
                   observed="worst-case pixel 2.38:1", audit="pixel-contrast", foreground="#666355",
                   worst_bg="#262626", min_ratio=2.38, limit=4.5)
        gap = dict(status="UNKNOWN", rule="color-contrast", reason="fonts", where="document")
        sample = dict(text_runs=9, text_unmeasured=1, text_skipped=3, targets=2, targets_unmeasured=1, complete=False)
        report = {"counts": dict(sample, FAIL=1, UNKNOWN=1, REVIEW=0), "findings": [row, gap],
                  "names": {row["where"]: "Release <Notes>"}}
        after = {"counts": dict(sample, FAIL=0, UNKNOWN=1, REVIEW=0, text_runs=10, text_unmeasured=0), "findings": [gap]}
        shot = self._solid_png_b64(10, 10)
        html = ci_report.render_html_report(
            report, "page.html", screenshot_b64=shot, after_report=after, after_screenshot_b64=shot,
            autofix_meta={"archive": True, "author": "llm", "actions": [
                {"source": "llm", "rule": "color-contrast", "detail": "Reviewed group"},
                {"action": "css", "selector": "footer > a", "detail": "Change #6b685b to #97948b"},
            ], "patch_css": '[data-dv-autofix-1="0"] { color: #97948b; }'},
        )
        visible = html.split('<details class="scope-details">')[0]
        for text in ("Archived static capture", "not the live site", "not a deployment", "Incomplete evidence",
                     "Text runs 9/10", "Text runs 10/10", "Text skipped 3", "Controls 2/3", "fonts",
                     "What changed", "1 reviewed group", "1 mechanical operation", "color-contrast</code> · dark",
                     "Release &lt;Notes&gt; 2.38:1", "After ratio not saved in this archive", "nonvisual"):
            self.assertIn(text, visible)
        self.assertIn("#666355 on sampled worst background #262626", html)
        self.assertIn("Change #6b685b to #97948b", html)
        self.assertIn("Per-change verification unavailable", html)
        self.assertNotIn("Regression check: none observed", html)
        self.assertIn("Preview-only selectors", html)
        self.assertNotIn("Highlight differences", html)
        self.assertNotIn("Resolved", html)

    def test_remeasured_contrast_uses_exact_original_theme_path_method_and_limit(self):
        where = "div [childNodes[0]]"
        row = dict(rule="color-contrast", status="FAIL", scheme="light", where=where, observed="2.3:1")
        reading = dict(where=where, scheme="light", ratio=4.4999, limit=4.5, method="pixel")
        html = ci_report.render_html_report(
            {"findings": [row, dict(row, scheme="dark"), dict(row, where="div [childNodes[1]]")]}, "page",
            after_report={"findings": []},
            autofix_meta={"remeasured": [reading, dict(reading, scheme="dark", method="flat", ratio=7.0351)]},
        )
        self.assertEqual(html.count("After: &lt;4.5:1 (pixel, minimum 4.5:1)"), 1)
        self.assertEqual(html.count("After: 7.04:1 (flat, minimum 4.5:1)"), 1)
        self.assertIn("After ratio unavailable for 1 original contrast finding", html)
        self.assertNotIn("After: 4.50:1", html)

    def test_absent_preview_evidence_cannot_be_reported_as_zero_or_an_identical_capture(self):
        html = ci_report.render_html_report(
            self._sample_report(), "page", screenshot_b64=self._solid_png_b64(100, 100),
            after_report={}, autofix_meta={"actions": [{"action": "css", "selector": ".title"}]},
        )
        self.assertIn("FAIL 1 → not recorded", html)
        self.assertIn("After screenshot unavailable", html)
        self.assertIn("Preview finding list unavailable", html)
        self.assertIn(">Not comparable</span>", html)
        self.assertNotIn("No findings listed", html)
        self.assertNotIn("Original only", html)
        self.assertNotIn("FAIL 1 → 0", html)
        self.assertNotIn("identical", html)
        self.assertNotIn("Highlight differences", html)

    def test_partial_preview_list_keeps_matched_rows_without_inventing_deltas(self):
        before = self._sample_report()
        meta = {"actions": [{"action": "css", "selector": "p.bad"}]}
        partial = ci_report.render_html_report(
            before, "page", autofix_meta=meta,
            after_report={"counts": before["counts"], "findings": before["findings"][1:]},
        )
        self.assertIn("Preview finding list incomplete: 1 shown", partial)
        self.assertIn(">Still open</span>", partial)
        self.assertIn(">Not comparable</span>", partial)
        self.assertNotIn("Original only", partial)
        self.assertNotIn("FAIL 1 → 0", partial)
        empty = ci_report.render_html_report(before, "page", autofix_meta=meta, after_report={"findings": []})
        self.assertIn("No findings listed in this preview", empty)
        self.assertIn(">Original only</span>", empty)
        self.assertIn("FAIL 1 → 0", empty)

    def test_preview_displays_all_operations_and_escapes_leading_text_and_declarations(self):
        operation = {"rule": "color-contrast", "selector": "p", "action": "css", "detail": "Adjust ink"}
        last = dict(operation, media="(prefers-color-scheme: dark)", declaration="color: black; /* <script> */",
                    selector="#last > a")
        html = ci_report.render_html_report(
            {"findings": []}, "page", after_report={"findings": []},
            autofix_meta={"actions": [operation] * 120 + [last, {
                "action": "HTML", "source": "llm", "selector": "p",
                "edits": [{"selector": "p", "leading_text": "</code><script>bad()</script>", "set": {"id": "new"}}],
            }]},
        )
        self.assertIn("122 operations", html)
        self.assertEqual(html.count("Adjust ink"), 121)
        self.assertIn("#last &gt; a", html)
        self.assertIn("@media (prefers-color-scheme: dark)", html)
        self.assertIn("color: black; /* &lt;script&gt; */", html)
        self.assertIn('id="new"', html)
        self.assertIn("replace leading text with <code>&lt;/code&gt;&lt;script&gt;bad()", html)
        self.assertNotIn("<script>bad()", html)

    def test_baseline_suppression_cannot_turn_incomplete_measurements_into_no_fault(self):
        report = self._sample_report()
        report["findings"].append(dict(status="UNKNOWN", rule="color-contrast", where="document", reason="media"))
        report["counts"].update(UNKNOWN=1, complete=False, text_runs=2, text_unmeasured=1, text_skipped=0,
                                targets=2, targets_unmeasured=0)
        report["measurement"] = {
            "counts": dict(FAIL=1, REVIEW=1, UNKNOWN=1), "complete": False, "status": "failed",
            "gaps": [{"reason": "media", "count": 1, "states": []}],
            "text_runs": 2, "text_unmeasured": 1, "text_skipped": 0, "targets": 2, "targets_unmeasured": 0,
        }
        ci_report.apply_baseline(report, {"findings": report["findings"]})
        html = ci_report.render_html_report(report, "page")
        self.assertIn("Full sample before filtering:</strong> FAIL 1 · REVIEW 1 · UNKNOWN 1", html)
        self.assertIn("Incomplete evidence", html)
        self.assertIn("Evidence gaps:</strong> media", html)
        self.assertIn("New findings only", html)
        self.assertIn("3 suppressed", html)
        self.assertIn("No new findings after baseline filtering.", html)
        self.assertNotIn("No measured findings in this report.", html)

    def test_identical_screenshots_keep_remaining_evidence_first_and_escape_it(self):
        before = self._sample_report()
        review = {"rule": "color-contrast", "where": "button.save", "status": "REVIEW", "observed": "2.3:1"}
        before["findings"][1] = review
        after = {"findings": [{
            **review, "disposition": "exempt",
            "disposition_reason": "Inactive <button disabled> & its label.",
        }], "rules": {"color-contrast": {"remedy": "Raise contrast."}}}
        shot = self._solid_png_b64(100, 100)
        html = ci_report.render_html_report(
            before, "page.html", screenshot_b64=shot, after_report=after, after_screenshot_b64=shot,
        )
        self.assertIn("Remaining findings: 1", html)
        self.assertIn("exempt: 1", html)
        self.assertIn("REVIEW 1</span>", html)
        self.assertIn("unresolved", html)
        self.assertIn("Inactive &lt;button disabled&gt; &amp; its label.", html)
        self.assertNotIn("<button disabled>", html)
        self.assertNotIn("Raise contrast.", html)
        self.assertLess(html.index("button.save"), html.index("p.bad"))
        self.assertEqual(html.count("2.3:1"), 1)
        self.assertNotIn('role="slider"', html)
        result, = ci_report.to_sarif(after, "page.html")["runs"][0]["results"]
        self.assertEqual(result["level"], "warning")
        self.assertEqual(result["properties"]["disposition"], "exempt")

    def test_preview_no_edits_shows_original_and_explains_rejected_changes(self):
        before = self._sample_report()
        original = self._solid_png_b64(200, 100)
        other = self._solid_png_b64(200, 100, b"\xaa\xaa\xaa")
        for shot in (original, other):
            with self.subTest(identical=shot == original):
                html = ci_report.render_html_report(
                    before, "preview.html", screenshot_b64=original, after_report=self._sample_report(),
                    after_screenshot_b64=shot,
                    autofix_meta={"actions": [], "patch_css": "", "rejected": [{
                        "rule": "color-contrast", "detail": "Darken <b>ink</b>",
                        "reason": "New failure: <script>bad()</script>",
                    }]},
                )
                self.assertIn("No edits were accepted", html)
                self.assertNotIn("Highlight differences", html)
                self.assertIn("LLM proposals not applied", html)
                self.assertIn("Darken &lt;b&gt;ink&lt;/b&gt;", html)
                self.assertIn("New failure: &lt;script&gt;bad()&lt;/script&gt;", html)
                self.assertNotIn("<script>bad()", html)
                self.assertEqual(html.count("<img "), 1)
                self.assertIn(original, html)
                self.assertNotIn(other, html)
                self.assertEqual(html.count('class="ann-group '), 1)
                self.assertEqual(html.count('data-jump-idx="1"'), 1)
                self.assertIn('id="labels-toggle"', html)
                self.assertIn('data-row-filter="review"', html)
                self.assertIn("2.1:1", html)
                self.assertIn("FAIL 1</span>", html)
                for text in ('role="slider"', 'id="curtain-stage"', "Hover to compare", ">Before<", ">After<",
                             "→", "Still open", "<th>Preview</th>"):
                    self.assertNotIn(text, html)

    def test_llm_preview_distinguishes_measured_patch_from_autofix(self):
        report = self._sample_report()
        shot = self._solid_png_b64(200, 100)
        meta = {
            "author": "llm",
            "actions": [{
                "rule": "state-forms", "source": "llm", "action": "HTML", "detail": "LLM: link to <b>help</b>",
                "edits": [{
                    "selector": "nav > button", "tag": "a", "set": {"href": "#help", "title": "<b>Help</b>"},
                    "remove": ["onclick"], "text": "</code><script>bad()</script>",
                }],
            }],
            "patch_css": "p { color: black; }",
        }
        html = ci_report.render_html_report(
            report, "preview.html", screenshot_b64=shot, after_report={"findings": []},
            after_screenshot_b64=self._solid_png_b64(200, 100, b"\xaa\xaa\xaa"), autofix_meta=meta,
        )
        self.assertIn("LLM-authored changes, with mechanical fixes where needed", html)
        self.assertIn("Opening this report does not run a model", html)
        self.assertIn("LLM-proposed patch (1 operation)", html)
        self.assertIn('alt="After LLM-proposed patch full-page screenshot"', html)
        self.assertIn('aria-label="Before and after LLM-proposed patch"', html)
        self.assertIn("LLM: link to &lt;b&gt;help&lt;/b&gt;", html)
        self.assertIn("nav &gt; button", html)
        self.assertIn("change tag to <code>a</code>", html)
        self.assertIn('href="#help"', html)
        self.assertIn('title="&lt;b&gt;Help&lt;/b&gt;"', html)
        self.assertIn("remove <code>onclick</code>", html)
        self.assertIn("&lt;/code&gt;&lt;script&gt;bad()&lt;/script&gt;", html)
        self.assertNotIn("<script>bad()", html)
        self.assertNotIn("autofix", html.lower())
        self.assertIn("not a verified fix", html)
        self.assertIn("FAIL 1 → 0", html)
        same = ci_report.render_html_report(
            report, "preview.html", screenshot_b64=shot, after_report=report, after_screenshot_b64=shot,
            autofix_meta=meta,
        )
        self.assertIn("The edits are not visible in this screenshot", same)
        self.assertNotIn("No safe improvement", same)
        self.assertNotIn('role="slider"', same)
        self.assertIn("p { color: black; }", same)

    def test_preview_static_image_and_real_curtain_render_without_script(self):
        from playwright.sync_api import sync_playwright

        before, after = self._sample_report(), self._sample_report()
        after["observations"]["text_runs"][0]["x"] = 100
        after["findings"][0].update(status="REVIEW", observed="4:1")
        after["counts"].update(FAIL=0, REVIEW=2)
        shot = self._solid_png_b64(200, 100)

        def render(other, size=None):
            return ci_report.render_html_report(
                before, "preview.html", screenshot_b64=shot, after_report=after,
                after_screenshot_b64=other, after_screenshot_size=size,
            )

        other = self._solid_png_b64(200, 100, b"\xaa\xaa\xaa")
        shared, separate = render(shot), render(other)
        self.assertEqual(shared.count(shot), 1)
        self.assertNotIn('role="slider"', render(shot + "\n"))
        self.assertEqual(separate.count(shot), 1)
        self.assertEqual(separate.count(other), 1)
        self.assertNotIn('role="slider"', render(shot, (200, 120)))
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", chromium_sandbox=True)
            try:
                page = browser.new_page(java_script_enabled=False)
                page.set_content(separate)
                stage = page.locator("#curtain-stage")
                self.assertTrue(stage.is_visible())
                labels = ["Before original full-page screenshot", "After autofix preview full-page screenshot"]
                for label in labels:
                    self.assertTrue(page.get_by_role("img", name=label).is_visible())
                self.assertEqual(stage.evaluate("""stage => {
                    const r = stage.getBoundingClientRect();
                    return [0.25, 0.75].map(f => document.elementFromPoint(
                        r.left + f * r.width, r.top + r.height / 2).alt);
                }"""), labels)
                page.set_content(shared)
                self.assertEqual(stage.count(), 0)
                self.assertTrue(page.get_by_text("The findings changed, but the screenshots are identical.").is_visible())
                self.assertEqual(page.locator("img").evaluate("img => img.naturalWidth"), 200)
                self.assertEqual(page.locator(".ann-group").count(), 2)
                self.assertTrue(page.locator('.ann-fail[data-side="before"]').is_visible())
                self.assertTrue(page.locator('.ann-review[data-side="after"]').is_visible())
                text = page.locator('[data-finding-row="1"]').inner_text()
                for value in ("Before:", "After:", "2.1:1", "4:1", "Status changed"):
                    self.assertIn(value, text)
            finally:
                browser.close()

    def test_pixel_highlight_is_keyboard_operable_and_ignores_annotations_and_unmatched_edges(self):
        from playwright.sync_api import sync_playwright

        before = self._sample_report()
        shot = self._solid_png_b64(300, 270)
        changed = self._solid_png_b64(301, 270, changed=(278, 266))
        html = ci_report.render_html_report(
            before, "page", screenshot_b64=shot, after_report={"findings": []}, after_screenshot_b64=changed,
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", chromium_sandbox=True)
            try:
                page = browser.new_page(viewport={"width": 320, "height": 800})
                page.set_content(html)
                button = page.get_by_role("button", name="Highlight differences")
                mask = page.locator(".difference-map")
                self.assertEqual(mask.count(), 0)
                self.assertTrue(page.get_by_text("Sizes differ", exact=False).is_visible())
                self.assertTrue(page.locator(".ann-group").is_visible())
                self.assertTrue(page.evaluate("document.documentElement.scrollWidth <= innerWidth"))
                button.press("Enter")
                mask.wait_for(state="visible")
                self.assertEqual(button.get_attribute("aria-pressed"), "true")
                self.assertIn("1 of 81,000 shared pixels differ", page.locator("#diff-status").inner_text())
                self.assertIn("Compression", page.locator("#diff-status").inner_text())
                self.assertEqual(mask.evaluate("""canvas => {
                    const ctx = canvas.getContext('2d');
                    const alpha = (x,y) => ctx.getImageData(x,y,1,1).data[3];
                    return [alpha(278,266) > 0, alpha(277,266), alpha(10,20)];
                }"""), [True, 0, 0])
                button.press("Space")
                self.assertEqual(button.get_attribute("aria-pressed"), "false")
                self.assertFalse(mask.is_visible())
                page.set_content(ci_report.render_html_report(
                    before, "page", screenshot_b64=shot, after_report={"findings": []}, after_screenshot_b64="AAAA",
                ))
                button.press("Enter")
                page.get_by_text("Pixel comparison unavailable", exact=False).wait_for()
                self.assertEqual(button.get_attribute("aria-pressed"), "false")
                self.assertEqual(mask.count(), 0)
            finally:
                browser.close()

    def test_preview_jumps_and_filters_follow_matching_annotations_on_both_sides(self):
        from playwright.sync_api import sync_playwright

        shot = self._solid_png_b64(100, 100)
        boxes = {key: {"x": x, "y": 40, "w": 12, "h": 16} for key, x in (("a", 10), ("b", 50), ("c", 85))}
        observations = {"element_boxes": boxes}
        review = {"rule": "state-focus-order", "audit": "focus-obscured", "where": "b", "status": "REVIEW"}
        remaining = {"rule": "color-contrast", "where": "a", "status": "FAIL", "observed": "2:1"}
        before = {"observations": observations, "findings": [
            {"rule": "state-forms", "where": "c", "status": "FAIL"}, review, remaining,
        ]}
        after = {"observations": observations, "findings": [
            {**remaining, "observed": "3:1"},
            {"status": "UNKNOWN", "reason": "covered", "where": "c"},
            {**review, "status": "FAIL", "observed": "Hidden stop"},
        ]}
        html = ci_report.render_html_report(
            before, "preview.html", screenshot_b64=shot, after_report=after,
            after_screenshot_b64=self._solid_png_b64(100, 100, b"\xaa\xaa\xaa"),
        )
        with sync_playwright() as p:
            browser = p.chromium.launch(channel="chrome", chromium_sandbox=True)
            try:
                page = browser.new_page(reduced_motion="reduce")
                page.set_content(html)
                row = page.locator('[data-finding-row="2"]')
                self.assertIn("Escalated", row.inner_text())
                self.assertIn("Hidden stop", row.inner_text())
                self.assertIn("3:1", page.locator('[data-finding-row="3"]').inner_text())
                page.get_by_role("button", name="Labels").click()
                page.get_by_role("button", name="Highlight finding 4 after").click()
                active = page.locator(".ann-group.is-active")
                slider = page.get_by_role("slider")
                self.assertEqual(slider.get_attribute("aria-valuenow"), "0")
                self.assertEqual(active.get_attribute("data-side"), "after")
                self.assertEqual(active.locator("rect").first.get_attribute("x"), "85.0")
                self.assertEqual(active.locator("text").text_content(), "4")
                page.get_by_role("button", name="REVIEW", exact=True).click()
                self.assertFalse(active.is_visible())
                self.assertTrue(row.is_visible())
                self.assertFalse(page.locator('[data-finding-row="4"]').is_visible())
                self.assertTrue(page.get_by_role("button", name="Highlight finding 2 after").is_disabled())
                page.get_by_role("button", name="Highlight finding 2 before").click()
                self.assertEqual(slider.get_attribute("aria-valuenow"), "100")
                self.assertEqual(active.get_attribute("data-side"), "before")
                self.assertEqual(active.get_attribute("data-status"), "review")
                page.get_by_role("button", name="FAIL", exact=True).click()
                page.get_by_role("button", name="Highlight finding 2 after").click()
                self.assertEqual(active.get_attribute("data-side"), "after")
                self.assertEqual(active.get_attribute("data-status"), "fail")
                self.assertEqual(active.locator("rect").first.get_attribute("x"), "50.0")

                page.set_content(ci_report.render_html_report(
                    before, "preview.html", screenshot_b64=shot, after_report=after, after_screenshot_b64=shot,
                ))
                self.assertEqual(slider.count(), 0)
                self.assertEqual(page.locator('.ann-group[data-idx="3"]').count(), 1)
                page.get_by_role("button", name="Labels").click()
                self.assertFalse(page.locator(".ov").is_visible())
                page.get_by_role("button", name="Highlight finding 4").click()
                self.assertTrue(active.is_visible())
                self.assertEqual(active.get_attribute("data-status"), "unknown")
                page.get_by_role("button", name="REVIEW", exact=True).click()
                self.assertFalse(active.is_visible())
                self.assertTrue(page.get_by_role("button", name="Highlight finding 2 after").is_disabled())
                page.get_by_role("button", name="Highlight finding 2 before").click()
                self.assertEqual(active.get_attribute("data-status"), "review")
                page.get_by_role("button", name="FAIL", exact=True).click()
                page.get_by_role("button", name="Highlight finding 2 after").click()
                self.assertEqual(active.get_attribute("data-status"), "fail")
                page.get_by_role("button", name="Highlight finding 3").click()
                self.assertEqual(active.get_attribute("data-idx"), "3")
            finally:
                browser.close()

    @staticmethod
    def _reviewed_step():
        image = {"size": [20, 10], "sha256": "a" * 64}
        light = dict(before=image, after=image, different_pixels=0, compared_pixels=200)
        dark = dict(light, after={"size": [20, 12], "sha256": "b" * 64}, different_pixels=3)
        return dict(before=dict(FAIL=2, REVIEW=1, UNKNOWN=1), after=dict(FAIL=1, REVIEW=1, UNKNOWN=1),
                    visuals=dict(light=light, dark=dark), regressions=[])

    def test_reviewed_step_evidence_is_not_the_overall_preview_or_a_usability_claim(self):
        step = self._reviewed_step()
        action = dict(source="llm", rule="color-contrast", detail="Adjust dark ink", verification=step)
        second = dict(step, before=step["after"], after=dict(FAIL=1, REVIEW=0, UNKNOWN=1),
                      visuals={"light": step["visuals"]["light"]})
        html = ci_report.render_html_report(
            self._sample_report(), "page", after_report={"findings": []},
            autofix_meta={"actions": [action, dict(action, detail="Name the control", verification=second)]},
        )
        first, last = html.split("Adjust dark ink", 1)[1].split("Name the control", 1)
        self.assertIn("FAIL 2 → 1 · REVIEW 1 → 1 · UNKNOWN 1 → 1", first)
        self.assertIn("Regression check: none observed in the sample", first)
        self.assertIn("3 of 200 shared pixels differ; different sizes, top-left overlap only", first)
        self.assertIn("FAIL 1 → 1 · REVIEW 1 → 0 · UNKNOWN 1 → 1", last)
        self.assertIn("0 of 200 shared pixels differ", last)
        self.assertIn("Dark preference not sampled", last)
        self.assertNotIn('href="#visual-comparison"', html)
        self.assertNotIn('href="#dark-comparison"', html)
        self.assertIn("Pixel differences do not establish better usability", html)

    def test_unobserved_step_checks_are_not_zero_differences_or_no_regressions(self):
        step = self._reviewed_step()
        light, dark = step["visuals"].values()
        step["visuals"] = dict(light=dict(light, different_pixels=None, compared_pixels=None), dark=dict(dark, after=None))
        del step["regressions"], step["after"]["UNKNOWN"]
        html = ci_report.render_html_report(
            self._sample_report(), "page", after_report={"findings": []},
            autofix_meta={"actions": [dict(source="llm", rule="color-contrast", verification=step)]},
        )
        self.assertIn("Finding counts unavailable", html)
        self.assertIn("Regression check: unavailable", html)
        self.assertIn("pixel comparison unavailable", html)
        self.assertIn("after screenshot unavailable", html)
        self.assertNotIn("shared pixels differ", html)

    def test_new_web_examples_require_complete_step_and_final_comparisons(self):
        step = self._reviewed_step()
        report = self._sample_report()
        report["samples"] = {"initial": {"text": {"light": {}, "dark": {}}}}
        light, dark = step["visuals"].values()

        def publish(verification, visuals=step["visuals"]):
            result = dict(after_report=report, actions=[dict(source="llm", rule="color-contrast", verification=verification)],
                          capture={"visuals": visuals}, delta={}, before_size=None, after_size=None, screenshot_mime="image/webp")
            return generate_web_examples._compact_report(report, {}, result, "page", site_name="Specimen")

        for incomplete in (
            None, dict(step, before={}), dict(step, after=dict(step["after"], UNKNOWN=False)),
            dict(step, regressions=None), dict(step, regressions=["new review"]),
            dict(step, visuals={}), dict(step, visuals={"light": light}),
            dict(step, visuals=dict(light=light, dark=dict(dark, before=None))),
            dict(step, visuals=dict(light=dict(light, compared_pixels=0), dark=dark)),
            dict(step, visuals=dict(light=dict(light, after={"size": [20, 10]}), dark=dark)),
        ):
            with self.subTest(verification=incomplete), self.assertRaisesRegex(ValueError, "verification"):
                publish(incomplete)
        with self.assertRaisesRegex(ValueError, "original-to-preview"):
            publish(step, None)
        with self.assertRaisesRegex(ValueError, "original-to-preview"):
            publish(step, {"light": light})
        with self.assertRaisesRegex(ValueError, "original-to-preview"):
            publish(step, dict(light=light, dark=dict(dark, different_pixels=None, compared_pixels=None)))

    def test_web_example_json_keeps_after_evidence_without_capture_data(self):
        finding = {"status": "FAIL", "rule": "state-focus-order", "observed": "Hidden stop", "next": "Move it."}
        where = "p [childNodes[1]]"
        contrast = {"status": "FAIL", "rule": "color-contrast", "where": where, "scheme": "dark"}
        settings = {"live": False, "touch": False, "pixels": True, "ax": False}
        before = {"counts": {"FAIL": 2}, "findings": [finding, contrast], "settings": settings,
                  "observations": {"text_runs": []}, "_screenshot": "AAAA"}
        after = before | {"counts": {"FAIL": 1}, "findings": [finding]}
        measured = {"where": where, "scheme": "dark", "method": "pixel", "ratio": 4.506, "limit": 4.5}
        reviewed = {"rule": "color-contrast", "source": "llm", "action": "CSS", "css": "p { color: #eee }",
                    "verification": self._reviewed_step()}
        mechanical = {"rule": "color-contrast", "action": "css", "selector": "p", "detail": "Adjust dark ink.",
                      "declaration": "color: white !important;", "media": "(prefers-color-scheme: dark)"}
        result = {
            "after_report": after, "delta": {"fail_after": 1}, "actions": [reviewed, mechanical],
            "remeasured": [measured], "patch_css": reviewed["css"], "capture": {"visuals": reviewed["verification"]["visuals"]},
            "before_screenshot": "AAAA", "after_screenshot": "AAAA",
            "before_size": (20, 10), "after_size": (20, 10), "screenshot_mime": "image/webp",
        }
        compact = generate_web_examples._compact_report(before, {}, result, "specimen.html", site_name="Specimen")
        compact["rules"] = {}
        saved = json.loads(json.dumps(generate_web_examples._compact_snapshot(compact)))
        preview = saved["autofix"]
        self.assertEqual(preview["after_report"]["findings"], [finding])
        self.assertEqual(preview["after_report"]["counts"]["FAIL"], 1)
        self.assertEqual(preview["remeasured"], [measured])
        self.assertEqual(preview["authored_changes"], [reviewed])
        self.assertEqual(preview["mechanical_changes"], [mechanical])
        for side, failures in ((saved, 2), (preview["after_report"], 1)):
            self.assertEqual(side["measurement"]["counts"]["FAIL"], failures)
            self.assertEqual(side["measurement"]["settings"], settings)
            self.assertNotIn("observations", side)
            self.assertNotIn("_screenshot", side)
        self.assertEqual(preview["capture"]["visuals"], reviewed["verification"]["visuals"])
        self.assertFalse(preview["screenshots_differ"])  # Identical light images, not a verdict on dark.
        self.assertNotIn("visual_change", preview)
        self.assertNotIn("patch_css_rules", preview)
        # A legacy archive can still be compacted without manufacturing per-step observations.
        del preview["authored_changes"][0]["verification"]
        legacy = generate_web_examples._compact_snapshot(saved)
        self.assertNotIn("verification", legacy["autofix"]["authored_changes"][0])

    def test_unavailable_archive_comparison_keeps_rejection_and_null_measurements(self):
        before = self._sample_report()
        light = self._reviewed_step()["visuals"]["light"]
        missing = dict(light, after=None, compared_pixels=None, different_pixels=None)
        rejected = dict(rule="color-contrast", detail="Darken text", reason="After screenshot unavailable")
        result = dict(after_report=before, actions=[], rejected=[rejected], delta={}, capture={"visuals": {"light": missing}},
                      before_screenshot="AAAA", before_size=(20, 10), after_size=None, screenshot_mime="image/webp")
        preview = generate_web_examples._compact_report(before, {}, result, "page", site_name="Specimen")["autofix"]
        self.assertEqual(preview["rejected_changes"], [rejected])
        self.assertEqual(preview["authored_changes"], [])
        self.assertNotIn("screenshots_differ", preview)
        self.assertEqual(preview["capture"]["visuals"]["light"], missing)
        for image, differs in (("AA AA", False), ("AAAB", True)):
            compact = generate_web_examples._compact_report(
                before, {}, result | {"after_screenshot": image, "after_size": (20, 10), "capture": None},
                "specimen.html", site_name="Specimen",
            )
            self.assertIs(compact["autofix"]["screenshots_differ"], differs)

    def test_archive_distinguishes_identical_no_edit_replay_from_missing_dark_and_keyboard_evidence(self):
        report = self._sample_report()
        shot = self._solid_png_b64(20, 10)
        image = {"size": [20, 10]}
        script = '<script>bad()</script>'
        capture = {
            "collected": "2026-02-01T00:00:00Z", "source_sha256": "a" * 64, "browser": script,
            "visuals": {
                "light": dict(before=image, after=image, different_pixels=0, compared_pixels=200),
                "dark": dict(before=image, after=None),
            },
            "behavior": {
                "before": {"tab": {"steps": [dict(tag="input", path=script, in_view=True)], "stop": "sample limit"}},
                "after": {"tab": None, "sqlite_search": None},
            },
            "contrast_samples": [dict(scheme="light", where="p.bad",
                                      before=dict(ratio=4.499, limit=4.5, method="flat"), after=None)],
        }
        html = ci_report.render_html_report(
            report, "page", screenshot_b64=shot, after_report=report, after_screenshot_b64=shot,
            autofix_meta={"actions": [], "archive": True, "capture": capture,
                          "dark_screenshots": {"before": 'broken" onerror="bad()', "after": None}},
        )
        self.assertNotIn(script, html)
        self.assertNotIn('" onerror="', html)
        self.assertIn("No edits were accepted. The light screenshots are identical", html)
        self.assertEqual(html.count(shot), 1)
        self.assertIn("0 of 200 shared pixels differ", html)
        self.assertIn("after screenshot unavailable", html)
        self.assertIn("Search observation unavailable", html)
        self.assertIn("Tab focus path", html)
        self.assertIn("Preview: unavailable", html)
        self.assertIn("Before: &lt;4.5:1", html)
        self.assertNotIn("Before: 4.50:1", html)
        self.assertIn("2026-02-01T00:00:00Z", html)
        self.assertIn("a" * 64, html)

    def test_web_example_generation_preserves_unrelated_files_on_startup_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            notes = root / "mdn" / "notes.txt"
            notes.parent.mkdir()
            notes.write_text("Keep me", encoding="utf-8")
            with (
                mock.patch.object(generate_web_examples, "WEB_EXAMPLE", root),
                mock.patch.object(generate_web_examples, "async_playwright", side_effect=OSError("browser unavailable")),
                self.assertRaisesRegex(OSError, "browser unavailable"),
            ):
                asyncio.run(generate_web_examples.main())
            self.assertEqual(notes.read_text(encoding="utf-8"), "Keep me")

    def test_render_compare_report_marks_unknown_and_incomplete_variants_ineligible(self):
        variants = [
            {"label": "missing", "complete": False, "counts": {"FAIL": 0, "UNKNOWN": 1}},
            {"label": "text", "complete": False, "counts": {"FAIL": 0}, "text_unmeasured": 1},
            {"label": "targets", "complete": False, "counts": {"FAIL": 0}, "targets_unmeasured": 1},
        ]
        report = {
            "variants": variants,
            "pareto_frontier": [],
            "rule_matrix": [{
                "rule": "color-contrast", "statuses": {"missing": "UNKNOWN", "text": "UNKNOWN", "targets": "no_fault_observed"},
                "counts": {"missing": 1, "text": 1, "targets": 0}, "differs": True,
            }],
        }
        html = ci_report.render_compare_report(report)
        self.assertEqual(html.count(">Ineligible</span>"), 3)
        self.assertEqual(html.count(">UNKNOWN (1)</span>"), 2)
        self.assertNotIn("No fault observed", html)
        self.assertIn(">UNKNOWN</span>", html)
        self.assertNotIn("UNKNOWN (0)", html)
        self.assertIn("not recorded", html)
        self.assertIn("<strong>none</strong>", html)
        self.assertNotIn("Non-dominated", html)

    def test_compare_does_not_turn_an_unsampled_rule_into_no_fault(self):
        report = {
            "variants": [
                {"label": "sampled", "complete": True, "sampled_rules": ["state-focus-order"]},
                {"label": "not sampled", "complete": True, "sampled_rules": []},
            ],
            "rule_matrix": [{
                "rule": "state-focus-order",
                "statuses": {"sampled": "no_fault_observed", "not sampled": "no_fault_observed"},
                "counts": {"sampled": 0, "not sampled": 0},
            }],
        }
        html = ci_report.render_compare_report(report)
        self.assertEqual(html.count("No fault observed"), 1)
        self.assertEqual(html.count(">UNKNOWN</span>"), 1)
        self.assertNotIn("UNKNOWN (0)", html)

    def test_render_compare_report_escapes_and_highlights_diffs(self):
        rep = {
            "brief": "brief.yaml",
            "pareto_frontier": ["a.html"],
            "epistemic_boundary": "Advisory only.",
            "variants": [
                {
                    "label": "a.html",
                    "target": "a.html",
                    "complete": True,
                    "counts": {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0},
                    "ai_slop_findings": 0,
                    "text_runs": 4,
                    "text_unmeasured": 0,
                    "targets": 2,
                    "targets_unmeasured": 0,
                },
                {
                    "label": "<script>b</script>",
                    "target": "b.html",
                    "complete": True,
                    "counts": {"FAIL": 1, "REVIEW": 1, "UNKNOWN": 0},
                    "ai_slop_findings": 1,
                    "text_runs": 4,
                    "text_unmeasured": 0,
                    "targets": 2,
                    "targets_unmeasured": 0,
                },
            ],
            "rule_matrix": [
                {
                    "rule": "state-placeholder-content",
                    "statuses": {"a.html": "no_fault_observed", "<script>b</script>": "FAIL"},
                    "counts": {"a.html": 0, "<script>b</script>": 1},
                    "differs": True,
                }
            ],
        }
        html_out = ci_report.render_compare_report(rep, screenshots={"a.html": "AAAA"})
        self.assertNotIn("<script>b</script>", html_out)
        self.assertIn("&lt;script&gt;b&lt;/script&gt;", html_out)
        self.assertIn("Non-dominated", html_out)
        self.assertIn('class="diff-row"', html_out)
        self.assertIn("data:image/png;base64,AAAA", html_out)
        self.assertIn("white-space: nowrap;", html_out)


if __name__ == "__main__":
    unittest.main()
