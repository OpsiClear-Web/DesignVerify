"""Closed-loop self-verification tests (bounded specimen waiver, repair convergence, CLI gate)."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import catalog
import ci_report
import cli
import measurement
import self_verify


class SelfVerifyTests(unittest.TestCase):
    def test_specimen_waiver_is_strictly_bounded(self):
        sample_fail = {
            "status": "FAIL",
            "rule": "color-contrast",
            "observed": "2.85:1",
            "foreground": "#999999",
            "where": "html > body > section > figure > p",
            "next": "Adjust contrast.",
        }
        other_rule = {
            "status": "FAIL",
            "rule": "shape-signifiers",
            "observed": "fake control",
            "where": "div.fake",
            "next": "Use a button.",
        }
        # Exactly one matching index.html specimen is waived; a second matching failure is NOT waived.
        unwaived, waived = self_verify.partition_waived_fails(
            "index.html", [sample_fail, dict(sample_fail), other_rule]
        )
        self.assertEqual(len(waived), 1)
        self.assertEqual(len(unwaived), 2)
        self.assertEqual({f["rule"] for f in unwaived}, {"color-contrast", "shape-signifiers"})

        # The exact same finding on any other page is never waived.
        unwaived_other, waived_other = self_verify.partition_waived_fails(
            "audit.html", [sample_fail]
        )
        self.assertEqual(len(waived_other), 0)
        self.assertEqual(len(unwaived_other), 1)

    def test_declared_error_step_blocks_the_surface_gate(self):
        spec = self_verify.ui_model.load_json_or_yaml(self_verify.ROOT / "graph" / "self_intents.yaml")
        journey = next(j for j in spec["journeys"] if j["id"] == "journey:run-web-audit")
        journey["entry_state"] = "state:audit"
        journey["steps"][-2]["next"][0]["kind"] = "error"
        ui = self_verify.ui_model.audit_ui_model([], intents=spec)
        checks = {state: [] for state, _ in self_verify.SELF_PAGES}
        result = self_verify._surface_report(checks, ui["findings"], False)
        self.assertFalse(result["passed"])
        self.assertEqual(result["unwaived_fails"], 1)
        self.assertEqual([f["audit"] for f in result["journey_details"]], ["error-step-no-recovery"])
        self.assertTrue(all(p["passed"] for p in result["pages"]))

    def test_repair_convergence_loop_closes_to_zero_fails(self):
        bundle = catalog.load_bundle("default")
        profile = bundle["catalog"][0]
        adopted_ids = frozenset(bundle["by_rule"])
        res = self_verify.run_repair_convergence_loop(profile, adopted_ids)
        self.assertTrue(res["converged"], res)
        self.assertEqual(res["missing_seeded_rules"], [])
        self.assertTrue(res["all_initial_have_next"])
        self.assertGreaterEqual(res["initial_fail_count"], 9)
        for slop_rule in (
            "state-aria-reference-integrity",
            "state-placeholder-content",
            "state-dead-controls",
            "state-keyboard",
        ):
            self.assertIn(slop_rule, res["initial_failed_rules"])
        self.assertEqual(res["repaired_fail_count"], 0)
        self.assertIn("color-contrast", res["same_site_repairs"])
        self.assertIn("state-accessible-names", res["same_site_repairs"])
        self.assertEqual(res["rewritten_specimen"], "incomplete")

    def test_cli_self_verify_json_passes_all_loops(self):
        # Test the 7 fast public surfaces + audit.html live/explore here; the full unpatched
        # 8-surface + 3-page live/explore + 48-page Gate #4 run lives in `designverify self-verify --with-benchmark`.
        fast_pages = tuple(pair for pair in self_verify.SELF_PAGES if pair[1] != "views/examples.html")
        out = StringIO()
        with (
            patch.object(self_verify, "SELF_PAGES", fast_pages),
            patch.object(self_verify, "LIVE_EXPLORE_PAGES", ("audit.html",)),
            redirect_stdout(out),
        ):
            code = cli.main(["self-verify", "--json"])
        self.assertEqual(code, 0, out.getvalue())
        payload = json.loads(out.getvalue())
        self.assertEqual(payload["schema_version"], "self-verify/1")
        self.assertTrue(payload["passed"], payload)
        loops = payload["loops"]
        self.assertTrue(loops["formal_ontology"]["passed"], loops["formal_ontology"])
        self.assertEqual(loops["surface_audit"]["pages_checked"], 7)
        self.assertEqual(loops["surface_audit"]["unwaived_fails"], 0, loops["surface_audit"])
        self.assertEqual(loops["surface_audit"]["ai_slop_findings"], 0, loops["surface_audit"])
        self.assertEqual(loops["surface_audit"]["unresolved_touchpoints"], 0, loops["surface_audit"])
        self.assertTrue(loops["live_explore"]["passed"], loops["live_explore"])
        self.assertEqual(loops["live_explore"]["unwaived_fails"], 0, loops["live_explore"])
        self.assertEqual(loops["live_explore"]["ai_slop_findings"], 0, loops["live_explore"])
        self.assertTrue(loops["repair_convergence"]["converged"], loops["repair_convergence"])
        self.assertIn("A1.1/A7.3", payload["epistemic_boundary"])

    def test_moving_a_failure_does_not_preserve_the_fix(self):
        before = [{"status": "FAIL", "rule": "color-contrast", "audit": "contrast", "where": "#a"}]
        after = [dict(before[0], where="#b")]
        moved = self_verify.compare_fix_findings(before, after)
        self.assertEqual(moved["verdict"], "regressed")
        self.assertFalse(moved["no_regressions"])

    def test_verify_fix_matches_each_occurrence_in_context(self):
        f = dict(status="FAIL", rule="state-forms", audit="label", where="#a", state="edit", scheme="dark", entity_id="a")
        grouped = dict(f, places=["#a", "#b", "#b"])
        diff = self_verify.compare_fix_findings([grouped], [dict(f, where="#b"), f])
        self.assertEqual((diff["before_fail_count"], diff["after_fail_count"]), (3, 2))
        self.assertEqual(diff["verdict"], "progressed")
        self.assertEqual([r["where"] for r in diff["fixed_fails"]], ["#b"])
        self.assertNotIn("state-forms", diff["fixed_rules"])
        for field, value in (("state", "view"), ("scheme", "light"), ("entity_id", "b")):
            moved = self_verify.compare_fix_findings([f], [dict(f, **{field: value})])
            self.assertEqual(moved["verdict"], "regressed")
            self.assertEqual([r[field] for r in moved["regressions"]], [value])

    def test_unmeasured_or_downgraded_fault_is_not_fixed(self):
        fail = dict(rule="color-contrast", status="FAIL", where="#amount")
        gap = dict(fail, status="UNKNOWN", reason="gradient")
        for after in (None, [gap], [dict(fail, status="REVIEW", reason="skipped")]):
            result = self_verify.compare_fix_findings([fail], after)
            self.assertEqual(result["verdict"], "incomplete")
            self.assertFalse(result["converged"])
            self.assertEqual(result["fixed_fails"], [])
            self.assertEqual([f["where"] for f in result["unverified_fails"]], ["#amount"])
        self.assertEqual(self_verify.compare_fix_findings([], [gap])["verdict"], "incomplete")
        worse = self_verify.compare_fix_findings([fail], [gap, dict(fail, where="#fee")])
        self.assertEqual(worse["verdict"], "regressed")
        self.assertEqual([f["where"] for f in worse["regressions"]], ["#fee"])
        self.assertFalse(worse["fixed_rules"])

    def test_replay_requires_the_failed_site_in_the_original_scheme_and_state(self):
        old = {
            "initial": {"sampled_text": {("light", "a"), ("dark", "a")}, "targets": {"save"}},
            "edited": {"sampled_text": {("light", "fee")}, "targets": {"cancel"}},
        }
        new = {
            "initial": {"sampled_text": {("light", "a"), ("dark", "b")}, "targets": {"other"}},
            "edited": {"sampled_text": {("light", "fee")}, "targets": {"cancel"}},
        }
        for sites in (old, new):
            sites["initial"]["anchors"] = {"a": "a" * 64, "save": "b" * 64}
            sites["edited"]["anchors"] = {"fee": "a" * 64}
        fails = [
            dict(rule="color-contrast", status="FAIL", where="a", scheme="dark"),
            dict(rule="state-accessible-names", status="FAIL", where="save"),
            dict(rule="color-contrast", status="FAIL", where="fee", scheme="light", state="edited"),
        ]
        replay = self_verify._site_replay(old, new, None, {})
        result = self_verify.compare_fix_findings(fails, [], replay=replay)
        self.assertEqual(result["verdict"], "incomplete")
        self.assertEqual([r["where"] for r in result["fixed_fails"]], ["fee"])
        self.assertCountEqual([r["where"] for r in result["unverified_fails"]], ["a", "save"])
        self.assertFalse(result["fixed_rules"])
        regressed = self_verify.compare_fix_findings(fails, [dict(fails[0], where="b")], replay=replay)
        self.assertEqual(regressed["verdict"], "regressed")
        self.assertEqual([r["where"] for r in regressed["regressions"]], ["b"])

    def test_saved_target_needs_a_control_measurement_not_just_its_id_on_text(self):
        sample = {"text": {"light": 1}, "targets": 1, "anchors": {"save": "a" * 64}, "target_sites": ["save"]}
        report = {"measurement": {"samples": {"edit": sample}}}
        old = self_verify._saved_sites(report, {})
        new = {"edit": {"sampled_text": {("light", "title")}, "targets": {"other"}, "anchors": {"title": "a" * 64}}}
        fail = dict(rule="state-accessible-names", status="FAIL", where="save", state="edit")
        result = self_verify.compare_fix_findings([fail], [], replay=self_verify._site_replay(old, new, None, {}))
        self.assertEqual(result["verdict"], "incomplete")
        self.assertFalse(result["fixed_fails"])

        # An invalid anchor must not silently downgrade to a positional match.
        sample["anchors"]["save"] = None
        old = self_verify._saved_sites(report, {})
        result = self_verify.compare_fix_findings([fail], [], replay=self_verify._site_replay(old, old, None, {}))
        self.assertEqual(result["verdict"], "incomplete")
        self.assertTrue(any("--before-page" in r for r in result["incomplete_reasons"]))

    def test_grouped_sites_require_individual_unique_matches(self):
        controls = ["#moved", "#legacy", "#duplicate", "#second", "#ambiguous"]
        fail = dict(rule="state-forms", audit="label", status="FAIL", where=controls[0], places=controls)
        sample = {"text": {}, "targets": len(controls), "anchors": {
            "#moved": "a" * 64, "#duplicate": "b" * 64, "#second": "b" * 64, "#ambiguous": "c" * 64,
        }, "target_sites": controls}
        old = self_verify._saved_sites({"measurement": {"samples": {"initial": sample}}}, {})
        after = {"initial": {"targets": {*controls, "#new"}, "anchors": {
            "#new": "e" * 64, "#legacy": "d" * 64, "#duplicate": "b" * 64,
            "#ambiguous": "c" * 64, "#other": "c" * 64,
        }, "unnamed": {"#new": "a" * 64}}}
        diff = self_verify.compare_fix_findings([fail], [], replay=self_verify._site_replay(old, after, None, {}))
        self.assertEqual([f["where"] for f in diff["fixed_fails"]], ["#moved"])
        self.assertCountEqual([f["where"] for f in diff["unverified_fails"]], controls[1:])
        self.assertFalse(diff["fixed_rules"])

    def test_legacy_persistence_is_not_a_regression_but_a_new_failure_is(self):
        path = "html > :nth-child(2) > :nth-child(1)"
        fail = dict(rule="color-contrast", status="FAIL", where=path + " [childNodes[0]]", scheme="light")
        current = {"initial": {"anchors": {path: "a" * 64}, "sampled_text": {("light", fail["where"])}}}
        replay = self_verify._site_replay({}, current, None, {})
        stuck = self_verify.compare_fix_findings([fail], [fail], attempt=2, replay=replay)
        self.assertEqual(stuck["verdict"], "unchanged")
        self.assertTrue(stuck["premise_check"]["triggered"])
        self.assertEqual(stuck["regressions"], [])
        new = dict(fail, where="#other")
        diff = self_verify.compare_fix_findings([fail], [new], replay=replay)
        self.assertEqual(diff["verdict"], "regressed")
        self.assertEqual([f["where"] for f in diff["unverified_fails"]], [fail["where"]])
        self.assertEqual([f["where"] for f in diff["regressions"]], ["#other"])

        # A different, positively identified element failed at the reused location.
        previous = {"initial": {"anchors": {path: "b" * 64}}}
        replay = self_verify._site_replay(previous, current, None, {})
        diff = self_verify.compare_fix_findings([fail], [fail], replay=replay)
        self.assertEqual(diff["verdict"], "regressed")
        self.assertFalse(diff["remaining_fails"])
        self.assertFalse(diff["fixed_rules"])

    def test_ui_evidence_is_per_row_and_state_but_journey_and_page_facts_are_not_nodes(self):
        entity = "state:edit::node:1"
        node = dict(status="FAIL", rule="state-forms", where=entity, entity_id=entity, state="state:edit")
        rows = [
            dict(node, anchor="a" * 64),
            dict(node, rule="state-accessible-names"),
            dict(node, rule="shape-signifiers", anchor="a" * 63),
            dict(node, rule="state-keyboard", entity_id="state:edit::node:2", anchor="b" * 64),
        ]
        actions = [
            dict(status="FAIL", rule="state-orientation", where="document", audit="document-title"),
            dict(status="FAIL", rule="type-language", where="html", audit="html-has-lang"),
            dict(status="FAIL", rule="state-semantic-structure", entity_id="state:edit", where="state:edit"),
            dict(status="FAIL", rule="state-error-message", entity_id="journey:pay::step:2", state="state:edit"),
            dict(status="FAIL", rule="state-announcements", entity_id="transition:pay", state="state:edit"),
        ]
        ui = {"_anchors": {"state:edit::node:3": "a" * 64, "state:review::node:2": "b" * 64}}
        replay = self_verify._site_replay({}, {}, {"findings": rows}, ui)
        diff = self_verify.compare_fix_findings([*rows, *actions], [], replay=replay)
        self.assertCountEqual([f["rule"] for f in diff["fixed_fails"]], [rows[0]["rule"], *(a["rule"] for a in actions)])
        self.assertCountEqual([f["rule"] for f in diff["unverified_fails"]], [r["rule"] for r in rows[1:]])
        self.assertEqual(diff["verdict"], "incomplete")

    def test_omitted_fails_cannot_leave_a_clean_report(self):
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "invoice.html"
            page.write_text(self_verify._REPAIRED_CONVERGENCE_HTML, encoding="utf-8")
            for before in (
                {"counts": {"FAIL": 1}, "findings": []},
                {"counts": {"FAIL": 0}, "measurement": {"counts": {"FAIL": 1}}, "findings": []},
            ):
                result = self_verify.run_verify_fix(str(page), before_report=before)
                self.assertEqual(result["verdict"], "incomplete", result)
                self.assertTrue(any("omits" in r for r in result["incomplete_reasons"]))
            with self.assertRaisesRegex(ValueError, "--before-page"):
                self_verify.run_verify_fix(str(page), before_report={"deduction": {"failed_rules": ["color-contrast"]}})

        # Merged detector totals cannot be covered by extra occurrences from the other detector.
        page_row = dict(status="FAIL", rule="state-forms", places=["#a", "#b"])
        ui_row = dict(status="FAIL", rule="state-keyboard", entity_id="state:initial::node:2")
        report = {"deduction": {"findings": [page_row, ui_row]}, "counts": {"FAIL": 3},
                  "page_counts": {"FAIL": 2}, "ui_audit": {"counts": {"FAIL": 1}}}
        rows, page, ui = self_verify._before_evidence(report)
        self.assertFalse(self_verify._omitted_failures(report, rows, page, ui))
        ui["counts"]["FAIL"] = 2
        self.assertTrue(self_verify._omitted_failures(report, rows, page, ui))
        wrapper = {"findings": [], "counts": {"FAIL": 1}, "diagnosis": {
            "deduction": {"findings": [ui_row]}, "ui_audit": {"counts": {"FAIL": 1}},
        }}
        rows, page, ui = self_verify._before_evidence(wrapper)
        self.assertTrue(self_verify._omitted_failures(wrapper, rows, page, ui))

    def test_per_state_and_partial_coverage_cannot_be_replaced_by_other_samples(self):
        counts = dict(complete=True, text_runs=4, targets=3, text_unmeasured=0, targets_unmeasured=0)
        samples = {
            "initial": {"text": {"light": 2, "dark": 2}, "targets": 1, "controls": "a" * 64},
            "opened": {"text": {"light": 2}, "targets": 2, "controls": "b" * 64,
                       "images": 1, "ax_tree": {"available": True, "interactive": 2}, "outcome": "d" * 64},
        }
        page = {
            "counts": counts, "findings": [], "samples": samples, "states": ["initial", "opened"],
            "settings": measurement.settings(live=True, steps=[{"name": "opened", "click": "#menu"}]),
        }
        previous = measurement.summarize(page)

        def gaps(after):
            return list(self_verify._coverage_gaps(
                page, None, after, {}, previous=previous, current=measurement.summarize(after), steps_hash=None,
            ))

        # State names alone must not equate a different interaction trace.
        same = measurement.settings(live=True, steps=[{"click": "#menu", "name": "opened"}])
        other = measurement.settings(live=True, steps=[{"click": "#cancel", "name": "opened"}])
        self.assertEqual(gaps(dict(page, settings=same)), [])
        self.assertTrue(any("steps" in reason for reason in gaps(dict(page, settings=other))))
        for field, value in (("outcome", None), ("controls", "c" * 64),
                             ("images", 0), ("ax_tree", {"available": True, "interactive": 1})):
            changed = samples | {"opened": samples["opened"] | {field: value}}
            self.assertTrue(gaps(dict(page, samples=changed)), field)

        # The same total, but one text from the opened state has gone missing.
        redistributed = {
            "initial": samples["initial"] | {"text": {"light": 3, "dark": 2}},
            "opened": samples["opened"] | {"text": {"light": 1}},
        }
        self.assertTrue(gaps(dict(page, samples=redistributed)))
        for key in ("text_runs", "targets"):
            self.assertTrue(gaps(dict(page, counts={**counts, key: counts[key] - 1})))
        ui = {
            "counts": dict(complete=True, text_runs=3, targets=2), "findings": [],
            "stats": dict(nodes=8, snapshots=1, controls={"state:initial": "a" * 64}),
            "reachability": {"reachable_states": ["state:initial"]},
        }
        for section, key in (("stats", "nodes"), ("counts", "targets"), ("counts", "text_runs")):
            reduced = {**ui, section: {**ui[section], key: ui[section][key] - 1}}
            reasons = self_verify._coverage_gaps(
                None, ui, {}, reduced, previous=measurement.summarize(None, ui),
                current=measurement.summarize(None, reduced), steps_hash=None,
            )
            self.assertTrue(any("UI" in reason for reason in reasons), key)

    def test_dark_only_loss_and_id_replacement_are_not_repairs_but_measured_reordering_is(self):
        body = '<p id="private-amount">Amount due</p><p>Due tomorrow</p>'
        old = f"""<!doctype html><html lang="en"><head>
        <meta name="viewport" content="width=device-width, initial-scale=1"><title>Invoice</title>
        <style>body {{background:white;color:#222}}
        @media (prefers-color-scheme: dark) {{ #private-amount {{color:#999}} }}</style></head>
        <body><main><h1>Invoice</h1>{body}</main></body></html>"""
        fixed = old.replace("color:#999", "color:#222")
        with TemporaryDirectory() as tmp:
            prior = Path(tmp) / "old.html"
            prior.write_text(old, encoding="utf-8")
            page = Path(tmp) / "after.html"

            def verify(html):
                page.write_text(html, encoding="utf-8")
                return self_verify.run_verify_fix(str(page), before_target=str(prior), include_ui=False)

            for repaired in (
                old.replace("color:#999", "display:none"), fixed.replace("private-amount", "other"),
                fixed.replace("Amount due", "Amount paid"),
                fixed.replace(body, "<p>Due tomorrow</p><p>Payment date</p>"),
                fixed.replace(body, body.replace('id="private-amount"', 'id="private-amount" hidden') + "<p>Payment date</p>"),
                fixed.replace(body, f'<section id="other-order">{body}</section>'),
            ):
                result = verify(repaired)
                self.assertEqual(result["before_measurement"]["text_runs"], result["after_measurement"]["text_runs"])
                self.assertEqual(result["verdict"], "incomplete", result)
                self.assertEqual([r["scheme"] for r in result["unverified_fails"]], ["dark"])
                self.assertFalse(result["fixed_fails"])
                self.assertNotIn("private-amount", json.dumps(result))
            moved = '<p>Due tomorrow</p><p id="private-amount">Amount due</p>'
            persistent = verify(old.replace(body, moved))
            self.assertEqual(persistent["verdict"], "unchanged", persistent)
            self.assertEqual([f["rule"] for f in persistent["remaining_fails"]], ["color-contrast"])
            self.assertFalse(persistent["regressions"])
            new_fault = verify(old.replace("Amount due", "Amount paid"))
            self.assertEqual(new_fault["verdict"], "regressed", new_fault)
            self.assertFalse(new_fault["remaining_fails"])
            self.assertFalse(new_fault["fixed_rules"])
            reordered = verify(fixed.replace(body, moved))
            self.assertEqual(reordered["verdict"], "converged", reordered)
            self.assertEqual(reordered["fixed_rules"], ["color-contrast"])

    def _json_cli(self, expected, *args):
        out = StringIO()
        with redirect_stdout(out):
            code = cli.main([*args, "--json"])
        self.assertEqual(code, expected, out.getvalue())
        return json.loads(out.getvalue())

    def test_saved_check_follows_failed_text_and_controls_not_their_replacements(self):
        header = """<!doctype html><html lang="en"><head><title>Invoice</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>body,button{background:white;color:#222}button{width:80px;height:44px}</style>
        </head><body><main><h1>Invoice</h1>"""
        amount = '<p id="private-amount">Amount due</p><p>Due tomorrow</p>'
        save = '<button type="button" id="private-save"></button>'
        footer = '<a href="receipt.html?private=1" id="private-receipt">Read receipt</a></main></body></html>'
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "invoice.html"
            before = Path(tmp) / "before.json"
            for flags in ([], ["--summary"]):
                with self.subTest(flags=flags):
                    old = header + amount.replace("<p", '<p style="color:#999"') + save + footer
                    page.write_text(old, encoding="utf-8")
                    report = self._json_cli(1, "check", str(page), *flags)
                    self.assertNotIn("private-", json.dumps(report["measurement"]))
                    before.write_text(json.dumps(report), encoding="utf-8")
                    verify = ("verify-fix", str(page), "--before", str(before))
                    labelled = save.replace("<button ", '<button aria-label="Save" ')
                    replacement = (header + amount + labelled + footer).replace("private-", "different-")
                    replacement = replacement.replace("Due tomorrow", "Paid yesterday")
                    page.write_text(replacement, encoding="utf-8")
                    missing = self._json_cli(1, *verify)
                    self.assertEqual(missing["verdict"], "incomplete", missing)
                    self.assertFalse(missing["fixed_fails"])
                    self.assertCountEqual([f["rule"] for f in missing["unverified_fails"]],
                                          ["color-contrast", "color-contrast", "state-accessible-names"])
                    self.assertNotIn("private-", json.dumps(missing))

                    genuine = header + labelled + amount + footer
                    for apparent in (
                        genuine.replace("Amount due", "Order paid"),
                        genuine.replace("private=1", "private=2"),
                        genuine.replace(labelled, labelled.replace("<button ", "<button disabled ") +
                                        '<button type="button" aria-label="Print"></button>'),
                    ):
                        page.write_text(apparent, encoding="utf-8")
                        rejected = self._json_cli(1, *verify)
                        self.assertEqual(rejected["verdict"], "incomplete", rejected)
                        self.assertFalse(rejected["converged"])
                        self.assertFalse(rejected["no_regressions"])
                        self.assertIn("color-contrast", {f["rule"] for f in rejected["unverified_fails"]})
                        self.assertNotIn("private", json.dumps(rejected))
                    empty = '<span id="empty"></span>' + save.replace("<button ", '<button aria-labelledby="empty" ')
                    page.write_text(genuine.replace(labelled, empty), encoding="utf-8")
                    unresolved = self._json_cli(1, *verify)
                    self.assertNotIn("state-accessible-names", unresolved["fixed_rules"])
                    page.write_text(genuine, encoding="utf-8")
                    repaired = self._json_cli(0, *verify)
                    self.assertEqual(repaired["verdict"], "converged", repaired)
                    self.assertEqual(repaired["fixed_rules"], ["color-contrast", "state-accessible-names"])

    def test_an_exempt_button_and_an_extra_action_do_not_repair_active_contrast(self):
        html = """<!doctype html><html lang="en"><head><title>Orders</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>body,button{background:white;color:#222}button{padding:12px}</style></head>
        <body><main><h1>Orders</h1>
        <button id="submit" type="button" style="color:#999">Place order</button></main></body></html>"""
        with TemporaryDirectory() as tmp:
            prior, page = Path(tmp) / "order.html", Path(tmp) / "edited.html"
            prior.write_text(html, encoding="utf-8")
            disabled = html.replace('style="color:#999"', "disabled")
            page.write_text(disabled.replace("</main>", '<button type="button">Print receipt</button></main>'), encoding="utf-8")
            result = self_verify.run_verify_fix(str(page), before_target=str(prior))
            for key in ("text_runs", "targets"):
                self.assertEqual(result["before_measurement"][key], result["after_measurement"][key])
            self.assertEqual(result["verdict"], "incomplete", result)
            self.assertEqual(result["after_fail_count"], 0)
            self.assertIn("color-contrast", {row["rule"] for row in result["unverified_fails"]})
            self.assertFalse(result["fixed_rules"])

    def test_same_position_cannot_prove_repair_of_ambiguous_text_or_unnamed_controls(self):
        old = """<!doctype html><html lang="en"><head><title>Invoice</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>body,button{color:#222;background:white}button{width:80px;height:44px}</style></head>
        <body><main><h1>Invoice</h1><p style="color:#999">Amount due</p><p>Amount due</p>
        <button type="button"></button></main></body></html>"""
        with TemporaryDirectory() as tmp:
            prior = Path(tmp) / "prior.html"
            prior.write_text(old, encoding="utf-8")
            page = Path(tmp) / "after.html"
            page.write_text(old.replace("#999", "#222").replace("<button ", '<button aria-label="Cancel" '), encoding="utf-8")
            result = self_verify.run_verify_fix(str(page), before_target=str(prior))
        self.assertEqual(result["verdict"], "incomplete", result)
        self.assertFalse(result["fixed_fails"])
        self.assertCountEqual([r["rule"] for r in result["unverified_fails"]],
                              ["color-contrast", "state-accessible-names", "state-accessible-names"])

    def test_saved_live_failure_requires_the_same_id_in_the_failing_state(self):
        old = """<!doctype html><html lang="en"><head><title>Invoice</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>body,button{background:white;color:#222}button{padding:12px}</style></head>
        <body><main><h1>Invoice</h1><p id="private-amount">Amount due</p>
        <button type="button" onclick="document.querySelector('p').style.color='#999'">Show details</button>
        </main></body></html>"""
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "invoice.html"
            before = Path(tmp) / "before.json"
            steps = Path(tmp) / "steps.yaml"
            steps.write_text("- name: details\n  click: button\n", encoding="utf-8")
            live = ("--live", "--steps", str(steps))
            page.write_text(old, encoding="utf-8")
            report = self._json_cli(1, "check", str(page), *live, "--summary")
            before.write_text(json.dumps(report), encoding="utf-8")
            # The original ID still exists in the opening state, not the failing one.
            page.write_text(old.replace("style.color='#999'", "id='other'"), encoding="utf-8")
            result = self._json_cli(1, "verify-fix", str(page), "--before", str(before), *live)
            self.assertEqual(result["verdict"], "incomplete", result)
            self.assertIn("details", [f.get("state") for f in result["unverified_fails"]])
            self.assertTrue(any("previously failing site" in reason for reason in result["incomplete_reasons"]))
            self.assertNotIn("private-amount", json.dumps(result))

    def test_saved_live_step_must_still_change_the_visible_result(self):
        html = """<!doctype html><html lang="en"><head><title>Invoice</title>
        <meta name="viewport" content="width=device-width, initial-scale=1">
        <style>body,button{background:white;color:#222}button{padding:12px}.notice{color:#999}</style></head>
        <body><main><h1>Invoice</h1><p class="notice">Amount due</p>
        <button type="button">Show details</button><p id="result">Summary</p></main>
        <script>document.querySelector('button').addEventListener('click', () => {
          document.getElementById('result').textContent = 'Order details';
        });</script></body></html>"""
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "invoice.html"
            steps = Path(tmp) / "steps.yaml"
            steps.write_text("- name: details\n  click: button\n", encoding="utf-8")
            page.write_text(html, encoding="utf-8")
            report = self._json_cli(1, "check", str(page), "--live", "--steps", str(steps), "--summary")
            fixed = html.replace("#999", "#222")
            page.write_text(fixed.replace("Order details", "Summary"), encoding="utf-8")
            rejected = self_verify.run_verify_fix(str(page), before_report=report, live=True, steps_path=str(steps))
            self.assertFalse(rejected["converged"], rejected)
            self.assertTrue(any("outcome" in r for r in rejected["incomplete_reasons"]), rejected)
            self.assertFalse(rejected["fixed_fails"])
            page.write_text(fixed, encoding="utf-8")
            repaired = self_verify.run_verify_fix(str(page), before_report=report, live=True, steps_path=str(steps))
            self.assertEqual(repaired["verdict"], "converged", repaired)

    def test_saved_ui_rejects_reuse_of_a_failed_node_number(self):
        old = """<!doctype html><html lang="en"><head><title>Invoice</title></head>
        <body><main><h1>Invoice</h1><button id="private-save" style="width:80px;height:44px"></button>
        <button type="button" name="private-share" style="width:80px;height:44px"></button></main></body></html>"""
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "invoice.html"
            before = Path(tmp) / "before.json"
            page.write_text(old, encoding="utf-8")
            report = self._json_cli(1, "ui", str(page))
            self.assertNotIn("private-", json.dumps(report["findings"]))
            before.write_text(json.dumps(report), encoding="utf-8")
            replacement = old.replace('id="private-save"', 'id="cancel" aria-label="Cancel"')
            replacement = replacement.replace('name="private-share"', 'name="print" aria-label="Print"')
            page.write_text(replacement, encoding="utf-8")
            result = self._json_cli(1, "verify-fix", str(page), "--before", str(before))
            self.assertEqual(result["verdict"], "incomplete", result)
            self.assertEqual([f["audit"] for f in result["unverified_fails"]], ["missing-accessible-name"] * 2)
            self.assertFalse(result["fixed_fails"])
            self.assertNotIn("private-", json.dumps(result))
            moved = old.replace("<button ", '<p>Due tomorrow</p><button aria-label="Save" ', 1)
            moved = moved.replace('name="private-share"', 'name="private-share" aria-label="Share"')
            for unavailable in ('disabled', 'aria-disabled="true"', 'inert', 'role="presentation"'):
                page.write_text(moved.replace('id="private-save"', f'id="private-save" {unavailable}'), encoding="utf-8")
                result = self._json_cli(1, "verify-fix", str(page), "--before", str(before))
                self.assertEqual(result["verdict"], "incomplete", result)
                self.assertFalse(result["fixed_rules"])
            page.write_text(moved, encoding="utf-8")
            fixed = self._json_cli(0, "verify-fix", str(page), "--before", str(before))
            self.assertEqual(fixed["fixed_rules"], ["state-accessible-names"])

    def test_compact_check_replays_touch_and_ax_but_not_implicit_pixel_or_live_checks(self):
        html = self_verify._REPAIRED_CONVERGENCE_HTML
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "invoice.html"
            page.write_text(html.replace("<p>", '<p style="color:#999;background:white">', 1), encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["check", str(page), "--touch", "--ax", "--pixels", "--json", "--summary"])
            self.assertEqual(code, 1, out.getvalue())
            before = json.loads(out.getvalue())
            page.write_text(html, encoding="utf-8")
            result = self_verify.run_verify_fix(str(page), before_report=before)
            self.assertEqual(result["verdict"], "incomplete", result)
            mode = result["after_measurement"]["settings"]
            self.assertTrue(mode["touch"] and mode["ax"])
            self.assertTrue(any("pixel" in reason for reason in result["incomplete_reasons"]))
            self.assertFalse(result["fixed_fails"])

            # A presentation with every earlier fault suppressed is not a clean baseline.
            ci_report.apply_baseline(before, before)
            filtered = self_verify.run_verify_fix(str(page), before_report=before, pixels=True)
            self.assertEqual(filtered["verdict"], "incomplete", filtered)
            self.assertTrue(any("baseline" in reason for reason in filtered["incomplete_reasons"]))
            self.assertGreater(filtered["before_measurement"]["counts"]["FAIL"], 0)

            settings = measurement.settings(live=True, steps=[{"name": "filled", "fill": "#name", "value": "private"}])
            saved = {"settings": settings, "findings": []}
            static = self_verify.run_verify_fix(str(page), before_report=saved)
            self.assertFalse(static["after_measurement"]["settings"]["live"])
            self.assertTrue(any("steps" in reason for reason in static["incomplete_reasons"]))
            self.assertNotIn("private", json.dumps(static))

    def test_https_repair_losing_measurable_contrast(self):
        old = self_verify._REPAIRED_CONVERGENCE_HTML.replace("<p>", '<p style="color:#999;background:white">', 1)
        new = old.replace("background:white", "background:linear-gradient(white,white)").encode()
        with TemporaryDirectory() as tmp:
            before = Path(tmp) / "before.html"
            before.write_text(old, encoding="utf-8")
            with patch("pagecheck._remote", return_value=lambda url, mime, limit: new):
                result = self_verify.run_verify_fix(
                    "https://example.invalid/after?mode=1", before_target=str(before), include_ui=False,
                )
        self.assertEqual(result["verdict"], "incomplete")
        self.assertEqual([f["rule"] for f in result["unverified_fails"]], ["color-contrast"])
        self.assertFalse(result["fixed_rules"])

    def test_saved_report_only_replays_the_original_detectors(self):
        from test_browser import inspect_in_shared_chrome

        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "before.html"
            page.write_text(self_verify._FLAWED_CONVERGENCE_HTML, encoding="utf-8")
            check = inspect_in_shared_chrome(page, catalog.load_bundle("default")["catalog"][0])
            same = self_verify.run_verify_fix(str(page), before_report=check)
            self.assertEqual(same["verdict"], "unchanged")
            self.assertFalse(same["regressions"])

            ui_fault = dict(status="FAIL", rule="state-forms", audit="unlabelled-input", entity_id="state:initial::a")
            ui = {"schema_version": "ui-audit/1", "findings": [ui_fault]}
            merged = {"deduction": {"findings": [*check["findings"], ui_fault]}, "ui_audit": ui}
            for report in (ui, merged):
                result = self_verify.run_verify_fix(str(page), before_report=report, include_ui=False)
                self.assertEqual(result["verdict"], "incomplete")
                self.assertEqual([f["entity_id"] for f in result["unverified_fails"]], ["state:initial::a"])

            # Conversely a UI-only report cannot acquire new page contrast failures.
            page.write_text(self_verify._REPAIRED_CONVERGENCE_HTML.replace("<p>", '<p style="color:#999">', 1), encoding="utf-8")
            ui_only = self_verify.run_verify_fix(str(page), before_report=ui)
            self.assertEqual(ui_only["verdict"], "incomplete")
            self.assertEqual(ui_only["after_fail_count"], 0)
            self.assertEqual([f["entity_id"] for f in ui_only["unverified_fails"]], ["state:initial::a"])
            self.assertTrue(any("--before-page" in r for r in ui_only["incomplete_reasons"]))

    def test_verify_fix_premise_check_and_attempt_validation(self):
        f_a = {"status": "FAIL", "rule": "color-contrast", "audit": "contrast", "where": "#a", "observed": "2.1:1", "next": "Fix"}
        f_c = {"status": "FAIL", "rule": "state-forms", "audit": "unlabelled-input", "where": "#c", "observed": "no label", "next": "Fix"}

        first = self_verify.compare_fix_findings([f_a], [f_a], attempt=1)
        self.assertFalse(first["premise_check"]["triggered"])
        self.assertEqual(first["attempt"], 1)

        stuck = self_verify.compare_fix_findings([f_a], [f_a], attempt=2)
        self.assertTrue(stuck["premise_check"]["triggered"])
        self.assertEqual(stuck["premise_check"]["stuck_rules"], ["color-contrast"])
        self.assertIn("diagnose", stuck["premise_check"]["action"])

        reg = self_verify.compare_fix_findings([f_a], [f_c], attempt=2)
        self.assertTrue(reg["premise_check"]["triggered"])
        self.assertIn("regressions", reg["premise_check"]["reason"])

        conv = self_verify.compare_fix_findings([f_a], [], attempt=2)
        self.assertFalse(conv["premise_check"]["triggered"])

        with self.assertRaises(ValueError):
            self_verify.compare_fix_findings([f_a], [], attempt=0)

    def test_verify_fix_diff_cli_and_mcp(self):
        import mcp_server

        f_a = {"status": "FAIL", "rule": "color-contrast", "audit": "contrast", "where": "#a", "observed": "2.1:1", "next": "Fix"}
        f_b = {"status": "FAIL", "rule": "shape-signifiers", "audit": "fake-control", "where": "#b", "observed": "div", "next": "Fix"}
        f_c = {"status": "FAIL", "rule": "state-forms", "audit": "unlabelled-input", "where": "#c", "observed": "no label", "next": "Fix"}

        self.assertEqual(self_verify.compare_fix_findings([f_a], [])["verdict"], "converged")
        self.assertEqual(self_verify.compare_fix_findings([f_a, f_b], [f_b])["verdict"], "progressed")
        reg = self_verify.compare_fix_findings([f_a], [f_c])
        self.assertEqual(reg["verdict"], "regressed")
        self.assertFalse(reg["no_regressions"])
        self.assertEqual(reg["regressed_rules"], ["state-forms"])

        with TemporaryDirectory() as tmp:
            tdir = Path(tmp)
            old_p = tdir / "old.html"
            new_p = tdir / "new.html"
            old_p.write_text(self_verify._REPLAY_CONVERGENCE_HTML, encoding="utf-8")
            new_p.write_text(self_verify._REPAIRED_CONVERGENCE_HTML, encoding="utf-8")

            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["verify-fix", str(new_p), "--before-page", str(old_p), "--json"])
            self.assertEqual(code, 0, out.getvalue())
            data = json.loads(out.getvalue())
            self.assertEqual(data["schema_version"], "verify-fix/1")
            self.assertEqual(data["verdict"], "converged")
            self.assertTrue(data["converged"])
            self.assertEqual(data["after_fail_count"], 0)
            self.assertEqual(data["before_measurement"]["status"], "failed")
            self.assertTrue(data["after_measurement"]["complete"])
            self.assertTrue(data["after_measurement"]["ui"])
            self.assertFalse(data["premise_check"]["triggered"])
            self.assertIn("A1.1/A7.3", data["epistemic_boundary"])

            invalid = tdir / "invalid.json"
            invalid.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "intent"):
                self_verify.run_verify_fix(
                    str(new_p), before_report={"findings": [f_a], "ui": {"findings": []}}, intents_path=str(invalid),
                )

            out2 = StringIO()
            with redirect_stdout(out2):
                code2 = cli.main(["verify-fix", str(old_p), "--before-page", str(old_p), "--attempt", "2", "--json"])
            self.assertEqual(code2, 1)
            data2 = json.loads(out2.getvalue())
            self.assertEqual(data2["verdict"], "unchanged")
            self.assertTrue(data2["premise_check"]["triggered"])

            state = mcp_server.ServerState()
            resp = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                "params": {"name": "verify_fix", "arguments": {
                    "target": str(old_p),
                    "before_report": {"findings": []},
                    "attempt": 2,
                }},
            }, state)
            self.assertFalse(resp["result"]["isError"], resp["result"]["content"][0]["text"])
            mdata = json.loads(resp["result"]["content"][0]["text"])
            self.assertEqual(mdata["verdict"], "regressed")
            self.assertTrue(mdata["premise_check"]["triggered"])
            self.assertEqual(mdata["exit_code"], 1)


if __name__ == "__main__":
    unittest.main()
