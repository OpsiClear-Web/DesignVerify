"""Tests for deductive, inductive, abductive, and analogical calculi, CLI commands, and MCP tools."""
from contextlib import redirect_stdout
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import catalog
import calculus
import cli
from decisions import load_decisions, load_looks
import mcp_server
import ontology


class DeductiveCalculusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.catalog = catalog.catalog("default")
        cls.decisions = load_decisions(catalog.GRAPH / "decisions.yaml", cls.catalog[-1])
        cls.looks = {lk["id"]: lk for lk in load_looks(catalog.GRAPH / "looks.yaml", cls.decisions, cls.catalog[3])}
        cls.ont = ontology.load_ontology(cls.catalog, cls.decisions, cls.looks)

    def test_four_valued_truth_lattice_laws(self):
        # Lattice algebra is proved in EpistemicKernel.lean; verify Python <-> Lean truth-table parity.
        self.assertEqual(calculus.truth_and("PASS", "FAIL"), "FAIL")
        self.assertEqual(calculus.truth_and("PASS", "UNKNOWN"), "UNKNOWN")
        self.assertEqual(calculus.truth_and("FAIL", "UNKNOWN"), "FAIL")
        self.assertEqual(calculus.truth_combine("FAIL", "PASS"), "CONFLICT")
        self.assertEqual(calculus.truth_combine("PASS", "UNKNOWN"), "PASS")
        self.assertEqual(calculus.truth_mask("PASS", True), "UNKNOWN")
        self.assertEqual(calculus.aggregate_truth([]), "UNKNOWN")

    def test_axiom_a11_review_and_auto_clean_never_pass(self):
        ded = calculus.deduce_audit(
            self.ont,
            findings=[{"status": "REVIEW", "rule": "color-value-hierarchy"}],
            measured_rules=["color-contrast", "color-value-hierarchy", "color-not-alone"],
        )
        # REVIEW maps strictly to UNKNOWN, never PASS.
        self.assertEqual(ded["auto_status"]["color-value-hierarchy"], "REVIEW")
        self.assertEqual(ded["rule_truths"]["color-value-hierarchy"], "UNKNOWN")
        # Static NO_FAULT_OBSERVED never verifies whole-rule PASS without evidence or exhaustive_rules.
        self.assertEqual(ded["auto_status"]["color-contrast"], "NO_FAULT_OBSERVED")
        self.assertEqual(ded["rule_truths"]["color-contrast"], "UNKNOWN")
        self.assertEqual(ded["verdict"], "unverified")
        self.assertIn("color-contrast", ded["clean_unmasked_auto"])

    def test_caveat_masking_and_conflict_detection(self):
        ded = calculus.deduce_audit(
            self.ont,
            findings=[{"status": "FAIL", "rule": "color-contrast"}],
            caveats=["scripts"],
            evidence_status={"color-contrast": "pass", "state-keyboard": "pass", "color-not-alone": "pass"},
            measured_rules=["color-contrast", "state-keyboard", "color-not-alone"],
        )
        self.assertEqual(ded["verdict"], "conflict")
        self.assertEqual(ded["rule_truths"]["color-contrast"], "CONFLICT")
        self.assertEqual(ded["rule_truths"]["state-keyboard"], "UNKNOWN")
        self.assertEqual(ded["rule_truths"]["color-not-alone"], "PASS")
        self.assertTrue(any(m["rule"] == "state-keyboard" for m in ded["masking"]))
        trace_kinds = {t["kind"] for t in ded["proof_traces"]}
        self.assertIn("evidence_conflict", trace_kinds)
        self.assertIn("caveat_masking", trace_kinds)

    def test_feature_tensions_follow_declared_and_implied_selectors(self):
        context = {
            "platform": "desktop", "product": "dashboard", "task": "find", "density": "regular",
            "input": ["keyboard"], "audience": "general", "theme": "light", "look": [],
            "features": ["ai-generated"],
        }
        # Both product:dashboard and task:find imply features absent from the explicit list.
        tensions = {
            "tensions": [
                {"scope": "data", "rules": ["color-contrast"]},
                {"scope": "forms", "rules": ["state-forms"]},
            ],
            "closure": {"derived": [
                {"fact": ("tensions_with", scope, "state-focus-visible"), "rule": "implied-look-risk-tension"}
                for scope in ("ai-generated", "search", "forms")
            ]},
        }
        closure = calculus.deduce_scope_closure(context, self.decisions, self.looks, tensions)
        self.assertCountEqual(
            [(t["scope"], rule) for t in closure["tensions"] for rule in t["rules"]],
            [("data", "color-contrast"), ("search", "state-focus-visible"),
             ("ai-generated", "state-focus-visible")],
        )

    def test_scope_closure_and_look_claim_contradiction(self):
        ctx = {
            "platform": "desktop", "product": "dashboard", "task": "compare", "density": "high",
            "input": ["mouse", "keyboard"], "audience": "professional",
            "theme": "dark", "style": "utility", "look": ["dark", "dense"], "features": [],
        }
        ded = calculus.deduce_audit(
            self.ont,
            findings=[{"status": "FAIL", "rule": "color-dark-paint"}],
            context=ctx,
            decisions=self.decisions,
            looks=self.looks,
            measured_rules=["color-dark-paint"],
        )
        self.assertEqual(ded["verdict"], "conflict")
        self.assertTrue(any(c["kind"] == "look_claim_contradiction" and c["look"] == "dark" for c in ded["conflicts"]))
        self.assertTrue(any(t["scope"] == "density:high" for t in ded["scope_closure"]["tensions"]))
        self.assertTrue(any("context.theme=dark -> look:dark" in d["chain"] for d in ded["scope_closure"]["derivations"]))
        self.assertTrue(any(t["kind"] == "look_claim_contradiction" for t in ded["proof_traces"]))


class InductiveCalculusTests(unittest.TestCase):
    def test_wilson_clopper_pearson_zero_defect_and_fwer(self):
        self.assertEqual(calculus.wilson_interval(0, 0), (0.0, 1.0))
        self.assertEqual(calculus.clopper_pearson_interval(0, 0), (0.0, 1.0))
        self.assertEqual(calculus.zero_defect_upper_bound(0), 1.0)
        w_lo, w_hi = calculus.wilson_interval(20, 20)
        cp_lo, cp_hi = calculus.clopper_pearson_interval(20, 20)
        self.assertLessEqual(cp_lo, w_lo)
        self.assertEqual(w_hi, 1.0)
        self.assertEqual(cp_hi, 1.0)
        self.assertAlmostEqual(calculus.zero_defect_upper_bound(20, 0.05), 1.0 - 0.05 ** (1.0 / 20.0), places=10)
        self.assertLess(calculus.zero_defect_upper_bound(40), calculus.zero_defect_upper_bound(20))

        fw = calculus.family_wise_alpha(0.05, 5)
        self.assertAlmostEqual(fw["sidak_fwer"], 1.0 - 0.95 ** 5, places=10)
        self.assertLessEqual(fw["sidak_fwer"], fw["bonferroni_upper"])
        self.assertLess(fw["sidak_adjusted_per_test"], 0.05)

    def test_beta_posterior_and_sample_size(self):
        post = calculus.beta_posterior(18, 20, alpha0=1.0, beta0=1.0, threshold=0.8)
        self.assertEqual(post["alpha"], 19.0)
        self.assertEqual(post["beta"], 3.0)
        self.assertAlmostEqual(post["mean"], 19.0 / 22.0, places=10)
        self.assertGreater(post["risk_below_threshold"], 0.0)
        self.assertLess(post["risk_below_threshold"], 1.0)

        size = calculus.min_sample_size(0.8, max_interval_width=0.3)
        self.assertLessEqual(size["wilson_n"], size["clopper_pearson_n"])
        self.assertGreaterEqual(size["wilson_interval"][0], 0.8)
        self.assertLessEqual(size["wilson_interval"][1] - size["wilson_interval"][0], 0.3)

    def test_flat_and_gradient_contrast_with_and_without_pixels(self):
        flat = dict(where="p.flat", scheme="light", ratio=16, minimum_ratio=4.5, background=["#fff"])
        gradient = dict(where="p.grad", id="p.grad [childNodes[0]]", scheme="light", limit=4.5, worst_bg="#ddd")
        for ratio, status, passed, observed in ((None, "UNKNOWN", 1, 1), (1.5, "FAIL", 1, 2), (8, None, 2, 2)):
            pixels = [] if ratio is None else [dict(gradient, min_ratio=ratio)]
            report = dict(
                observations=dict(text_runs=[flat], pixel_runs=pixels),
                counts=dict(text_runs=1 + len(pixels), text_unmeasured=1 - len(pixels)),
                findings=[dict(rule="color-contrast", where=gradient["id"], scheme="light", status=status)] if status else [],
            )
            bound = calculus.induce_audit_uncertainty(report)["element_bounds"]["text_runs"]
            self.assertEqual((bound["passed"], bound["observed"], bound["total"]), (passed, observed, 2))
            self.assertEqual(bound["cluster_passed"], passed)

    def test_grouped_failures_stay_in_their_scheme_and_state(self):
        run = dict(where="p", scheme="light", ratio=7, minimum_ratio=4.5)
        dark = dict(run, scheme="dark", ratio=2)
        fault = dict(rule="color-contrast", where="p", scheme="dark", status="FAIL")
        report = dict(
            observations=dict(text_runs=[run, dark, dict(dark, where="q"), dict(run, where="i", minimum_ratio=None)]),
            counts=dict(text_runs=5),
            findings=[dict(fault, places=["p", "q"]), dict(fault, status="REVIEW"),
                      dict(fault, state="opened", scheme="light")],
        )
        bound = calculus.induce_audit_uncertainty(report)["element_bounds"]["text_runs"]
        self.assertEqual((bound["passed"], bound["observed"], bound["total"]), (1, 3, 5))

    def test_unresolved_targets_never_form_a_clean_cluster(self):
        target = dict(w=18, h=32, minimum_px=24, hit=True)
        report = dict(
            observations=dict(targets=[dict(target, where="ok", sampled_square=24), dict(target, where="small"),
                                       dict(target, where="covered", w=32, hit=False), dict(target, where="link", minimum_px=None)]),
            counts=dict(targets=4, targets_unmeasured=1),
            findings=[dict(rule="state-target-size", where="small", status="REVIEW"),
                      dict(rule="state-target-size", where="covered", status="UNKNOWN")],
        )
        bound = calculus.induce_audit_uncertainty(report)["element_bounds"]["targets"]
        self.assertEqual((bound["passed"], bound["observed"], bound["total"]), (1, 1, 5))
        self.assertEqual(bound["cluster_passed"], 0)
        self.assertIsNone(bound["cluster_zero_defect_upper"])

    def test_cluster_aware_inductive_bounds_and_gate4(self):
        check_result = {
            "observations": {
                "text_runs": [
                    dict(where=f"p.row-{i}", scheme="light", foreground="#222", background=["#fff"],
                         text_px=14, weight=400, ratio=16, minimum_ratio=4.5)
                    for i in range(10)
                ],
                "targets": [
                    dict(where=f"button.b-{i}", w=32, h=32, minimum_px=24, hit=True)
                    for i in range(6)
                ],
            },
            "findings": [],
        }
        ind = calculus.induce_audit_uncertainty(check_result=check_result)
        self.assertEqual(ind["element_bounds"]["text_runs"]["total"], 10)
        self.assertEqual(ind["element_bounds"]["text_runs"]["distinct_clusters"], 1)
        self.assertGreater(
            ind["element_bounds"]["text_runs"]["cluster_zero_defect_upper"],
            ind["element_bounds"]["text_runs"]["zero_defect_upper"],
        )
        self.assertEqual(ind["element_bounds"]["targets"]["distinct_clusters"], 1)

        good = calculus.held_out_discrimination(45, 5, 5, 45)
        self.assertTrue(good["passes_gate4"])
        self.assertFalse(calculus.held_out_discrimination(5, 5, 5, 5)["passes_gate4"])
        for bad_call in (
            lambda: calculus.wilson_interval(5, 4),
            lambda: calculus.wilson_interval(-1, 4),
            lambda: calculus.clopper_pearson_interval(1, 4, alpha=0.0),
            lambda: calculus.clopper_pearson_interval(1, 4, alpha=float("nan")),
            lambda: calculus.zero_defect_upper_bound(-1),
            lambda: calculus.zero_defect_upper_bound(5, alpha=1.0),
            lambda: calculus.effective_sample_size_weights([]),
            lambda: calculus.effective_sample_size_weights([-1.0, 2.0]),
            lambda: calculus.effective_sample_size_weights([0.0, 0.0]),
            lambda: calculus.effective_sample_size_clustered([], 0.2),
            lambda: calculus.effective_sample_size_clustered([0, 5], 0.2),
            lambda: calculus.effective_sample_size_clustered([5, 5], 1.5),
        ):
            with self.assertRaises(ValueError):
                bad_call()
        self.assertAlmostEqual(calculus.effective_sample_size_weights([1.0, 1.0, 2.0]), 16.0 / 6.0, places=9)
        self.assertAlmostEqual(calculus.effective_sample_size_clustered([5, 5, 5], 0.2), 15.0 / 1.8, places=9)
        self.assertAlmostEqual(calculus.effective_sample_size_clustered([4, 6], 0.0), 10.0, places=9)


class AbductiveCalculusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ont = ontology.load_ontology()

    def test_kraft_valid_mdl_minimal_cover_and_shared_savings(self):
        res = calculus.abduce_causes(
            self.ont,
            findings=[
                {"status": "FAIL", "rule": "color-contrast", "where": "button.pay [childNodes[0]]"},
                {"status": "REVIEW", "rule": "color-value-hierarchy", "where": "button.pay"},
            ],
            clean_unmasked_rules=[],
        )
        self.assertEqual(res["unexplained_rules"], [])
        top = res["hypotheses"][0]
        self.assertEqual(top["mechanisms"], ["low-contrast-palette"])
        self.assertEqual(top["shared_elements"], ["button.pay"])
        self.assertGreater(top["shared_element_savings_bits"], 0.0)
        self.assertGreater(top["model_bits"], 0.0)
        self.assertEqual(top["refuted_count"], 0)

    def test_preserved_reviews_supply_neither_faults_nor_shared_selectors(self):
        exempt = dict(rule="color-contrast", status="REVIEW", where="button", disposition="exempt",
                      disposition_reason="Native disabled control.")
        intended = dict(exempt, rule="space-no-overlap", disposition="intentional", disposition_reason="Search inset.")
        self.assertEqual(calculus.abduce_causes(self.ont, [exempt])["hypotheses"], [])
        mixed = calculus.abduce_causes(self.ont, [
            exempt, intended, dict(exempt, status="FAIL", where="p"),
            dict(rule="color-value-hierarchy", status="REVIEW", where="button"),
        ])
        self.assertEqual(mixed["fault_rules"], ["color-contrast", "color-value-hierarchy"])
        self.assertEqual(mixed["hypotheses"][0]["shared_elements"], [])

    def test_lexicographic_conjunctive_and_disjunctive_refutation(self):
        # Masked color-contrast must NOT refute low-contrast-palette.
        res_masked = calculus.abduce_causes(
            self.ont,
            findings=[{"status": "REVIEW", "rule": "color-value-hierarchy", "where": "div.card"}],
            caveats=["styles"],
            clean_unmasked_rules=["color-contrast"],
        )
        lcp_masked = next(c for c in res_masked["candidate_mechanisms"] if c["id"] == "low-contrast-palette")
        self.assertFalse(lcp_masked["is_refuted"])
        self.assertEqual(res_masked["discriminating_tests"][0]["priority"], "unmask")

        # Unmasked clean color-contrast refutes low-contrast-palette (conjunctive).
        res_ref = calculus.abduce_causes(
            self.ont,
            findings=[{"status": "REVIEW", "rule": "color-value-hierarchy", "where": "div.card"}],
            clean_unmasked_rules=["color-contrast"],
        )
        lcp_ref = next(c for c in res_ref["candidate_mechanisms"] if c["id"] == "low-contrast-palette")
        self.assertTrue(lcp_ref["is_refuted"])
        self.assertIn("color-contrast", lcp_ref["refuted_by"])

        # All primary rules cleanly measured unmasked refutes a mechanism disjunctively.
        res_disj = calculus.abduce_causes(
            self.ont,
            findings=[{"status": "REVIEW", "rule": "depth-dark-edges", "where": "div.menu"}],
            clean_unmasked_rules=["color-forced-colors", "shape-soft-edges"],
        )
        fc_mech = next(c for c in res_disj["candidate_mechanisms"] if c["id"] == "forced-colors-erasure")
        self.assertTrue(fc_mech["all_primary_clean_refuted"])
        self.assertTrue(fc_mech["is_refuted"])

        empty = calculus.abduce_causes(self.ont, findings=[], clean_unmasked_rules=[])
        self.assertEqual(empty["hypotheses"], [])
        self.assertEqual(empty["unexplained_rules"], [])
        unknown = calculus.abduce_causes(
            self.ont,
            findings=[{"status": "FAIL", "rule": "fake-nonexistent-rule", "where": "div.x"}],
            clean_unmasked_rules=[],
        )
        self.assertEqual(unknown["hypotheses"], [])
        self.assertEqual(unknown["unexplained_rules"], [])


class AnalogicalCalculusTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ont = ontology.load_ontology()

    def test_analogize_rule_returns_alignment_and_breaks_where(self):
        res = calculus.analogize_rule(self.ont, "type-user-scaling")
        self.assertEqual(res["axiom"], "A4")
        self.assertTrue(res["analogies"])
        top = res["analogies"][0]
        self.assertTrue(top["shared_theorems"] or top["shared_mechanisms"] or (top["shared_principles"] and top["same_axiom"]))
        self.assertIn("breaks_where", top)
        self.assertTrue(isinstance(top["breaks_where"], list))

    def test_null_axiom_rules_never_share_same_axiom(self):
        res = calculus.analogize_rule(self.ont, "color-tokens", limit=50)
        self.assertIsNone(res["axiom"])
        self.assertTrue(all(not item["same_axiom"] for item in res["analogies"]))
        overlap = calculus.analogize_overlap_audit(self.ont)
        self.assertTrue(all(pair["axiom"] is not None for pair in overlap["pairs"]))

    def test_analogize_transfer_never_verifies_and_overlap_audit_non_blocking(self):
        res = calculus.analogize_transfer(
            self.ont,
            failed_rules=["type-user-scaling"],
            observed_rules=["type-user-scaling"],
        )
        self.assertTrue(res["analogical_probes"])
        self.assertTrue(all(p["epistemic_status"] == "UNKNOWN" for p in res["analogical_probes"]))

        audit = calculus.analogize_overlap_audit(self.ont)
        self.assertFalse(audit["blocking"])
        self.assertIn("pairs", audit)


class CLIMCPIntegrationTests(unittest.TestCase):
    def _run_cli(self, *args, expected=0):
        out = StringIO()
        with redirect_stdout(out):
            code = cli.main(args)
        self.assertEqual(code, expected)
        return out.getvalue()

    def test_ontology_and_rules_cli_commands(self):
        data = json.loads(self._run_cli("ontology", "--check", "--json"))
        self.assertTrue(data["ok"])
        self.assertEqual(data["errors"], [])

        ana = json.loads(self._run_cli("ontology", "--analogies", "type-user-scaling", "--json"))
        self.assertEqual(ana["axiom"], "A4")
        self.assertTrue(ana["analogies"])

        overlap = json.loads(self._run_cli("ontology", "--overlap-audit", "--json"))
        self.assertFalse(overlap["blocking"])

        closure = json.loads(self._run_cli("ontology", "--closure", "--json"))
        self.assertFalse(closure["truncated"])
        self.assertGreater(closure["derived_count"], 0)
        self.assertTrue(closure["derived"])

        rules_ind = json.loads(self._run_cli("rules", "--calculus", "inductive_empirical", "--json"))
        self.assertTrue(rules_ind["rules"])
        self.assertTrue(all(r["verification_calculus"] == "inductive_empirical" for r in rules_ind["rules"]))

    def test_mcp_query_ontology_new_actions(self):
        state = mcp_server.ServerState()
        for call_id, arguments, key in (
            (1, {"validate": True}, "ok"),
            (2, {"analogies": "type-user-scaling"}, "analogies"),
            (3, {"overlap_audit": True}, "pairs"),
            (4, {"closure": True}, "derived"),
            (5, {"family_wise_alpha": {"per_test_alpha": 0.05, "num_tests": 5}}, "sidak_fwer"),
        ):
            resp = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
                "params": {"name": "query_ontology", "arguments": arguments},
            }, state)
            self.assertFalse(resp["result"]["isError"], resp["result"]["content"][0]["text"])
            self.assertIn(key, json.loads(resp["result"]["content"][0]["text"]))

    def test_diagnose_and_audit_for_diagnose(self):
        from test_browser import inspect_in_shared_chrome as _inspect

        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            page = tmp_path / "p.html"
            page.write_text(
                '<!doctype html><html lang="en"><head><title>T</title></head>'
                '<body style="background:#fff"><p style="color:#aaa;font-size:14px">Faint</p>'
                '<button style="width:48px;height:48px"></button></body></html>',
                encoding="utf-8",
            )
            brief = tmp_path / "brief.yaml"
            brief.write_text(
                "context:\n"
                "  platform: desktop\n"
                "  product: reader\n"
                "  density: regular\n"
                "  input: [mouse, keyboard]\n"
                "  audience: general\n"
                "  theme: light\n"
                "  features: []\n",
                encoding="utf-8",
            )
            with patch("pagecheck.inspect_page", _inspect):
                diag = json.loads(self._run_cli("diagnose", str(page), "--json", expected=1))
                resp = mcp_server.handle_request({
                    "jsonrpc": "2.0", "id": 1, "method": "tools/call",
                    "params": {"name": "diagnose_page", "arguments": {
                        "target": str(page), "brief_path": str(brief),
                    }},
                }, mcp_server.ServerState())["result"]
                self.assertFalse(resp["isError"], resp)
                via_brief = json.loads(resp["content"][0]["text"])
                self.assertEqual(via_brief["exit_code"], 1)
                for result in (diag, via_brief):
                    ded = result["deduction"]
                    self.assertEqual(ded["verdict"], "failed")
                    self.assertIn("color-contrast", ded["failed_rules"])
                    self.assertTrue(any(f["rule"] == "color-contrast" and f["status"] == "FAIL"
                                        and f["where"] and f["observed"] for f in ded["findings"]))
                    unnamed = next(f for f in result["ui_audit"]["findings"] if f["audit"] == "missing-accessible-name")
                    self.assertEqual(ded["findings"].count(unnamed), 1)
                    self.assertIn("analogy", result)
                    self.assertTrue(result["abduction"]["hypotheses"])

                audited = json.loads(self._run_cli("audit", str(page), "--for", str(brief), "--diagnose", "--json", expected=1))
                self.assertIn("diagnosis", audited)
                self.assertEqual(audited["diagnosis"]["deduction"]["verdict"], "failed")
                self.assertIn("analogy", audited["diagnosis"])

    def test_diagnose_routes_evidence_through_ledger_and_rejects_missing_brief(self):
        from test_browser import inspect_in_shared_chrome as _inspect

        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            page = tmp_path / "p.html"
            page.write_text(
                '<!doctype html><html lang="en"><head><title>T</title></head>'
                '<body style="background:#fff"><p style="color:#222;font-size:16px">Ok</p></body></html>',
                encoding="utf-8",
            )
            brief = tmp_path / "brief.yaml"
            brief.write_text(
                "context:\n"
                "  platform: desktop\n"
                "  product: reader\n"
                "  density: regular\n"
                "  input: [mouse, keyboard]\n"
                "  audience: general\n"
                "  theme: light\n"
                "  features: []\n",
                encoding="utf-8",
            )
            ev = tmp_path / "evidence.yaml"
            ev.write_text(
                "made_by: alice\n"
                "checked_by: alice\n"
                "records:\n"
                "  - rule: color-not-alone\n"
                "    result: pass\n"
                "    where: p\n"
                "    observed: Verified text labels next to status icons on the page.\n",
                encoding="utf-8",
            )
            with self.assertRaises(SystemExit) as ctx:
                cli.main(["diagnose", str(page), "--evidence", str(ev)])
            self.assertEqual(ctx.exception.code, 2)

            with patch("pagecheck.inspect_page", _inspect):
                diag = json.loads(self._run_cli(
                    "diagnose", str(page), "--for", str(brief), "--evidence", str(ev), "--json", expected=2,
                ))
                # Self-signed (made_by == checked_by) evidence must NOT pass via ledger.
                self.assertNotEqual(diag["deduction"]["rule_truths"].get("color-not-alone"), "PASS")

    def test_adversarial_jsonrpc_stream_recovers_cleanly(self):
        lines = [
            "{bad json",
            "123",
            '"hi"',
            "[]",
            "null",
            json.dumps({"jsonrpc": "1.0", "id": 1, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 2, "method": "nonexistent/method"}),
            json.dumps({"jsonrpc": "2.0", "method": "notifications/initialized"}),
            json.dumps({"jsonrpc": "2.0", "id": 3, "method": "tools/call", "params": [1, 2]}),
            json.dumps({"jsonrpc": "2.0", "id": 4, "method": "tools/call", "params": "bad"}),
            json.dumps({"jsonrpc": "2.0", "id": 5, "method": "tools/call", "params": {}}),
            json.dumps({"jsonrpc": "2.0", "id": 6, "method": "tools/call", "params": {"name": "no_such_tool"}}),
            json.dumps({"jsonrpc": "2.0", "id": 7, "method": "tools/call", "params": {"name": "rules_for_brief", "arguments": [1]}}),
            json.dumps({"jsonrpc": "2.0", "id": 8, "method": "tools/call", "params": {"name": "explain_rules", "arguments": {"rules": 123}}}),
            json.dumps({"jsonrpc": "2.0", "id": 9, "method": "tools/call", "params": {"name": "query_ontology", "arguments": {"sample_size": "bad"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 10, "method": "tools/call", "params": {"name": "query_ontology", "arguments": {"family_wise_alpha": {"per_test_alpha": "nan", "num_tests": -5}}}}),
            json.dumps({"jsonrpc": "2.0", "id": 11, "method": "tools/call", "params": {"name": "check_page", "arguments": {"target": "x.html", "steps": "s.yaml", "live": False}}}),
            json.dumps({"jsonrpc": "2.0", "id": 12, "method": "tools/call", "params": {"name": "audit_status", "arguments": {"target": "x.html", "validate_only": True}}}),
            json.dumps({"jsonrpc": "2.0", "id": 13, "method": "tools/call", "params": {"name": "rules_for_brief", "arguments": {"brief_path": "definitely-missing-brief.yaml"}}}),
            json.dumps({"jsonrpc": "2.0", "id": 99, "method": "ping"}),
            json.dumps({"jsonrpc": "2.0", "id": 100, "method": "tools/call", "params": {"name": "query_ontology", "arguments": {"validate": True}}}),
        ]
        out = StringIO()
        code = mcp_server.main(StringIO("\n".join(lines) + "\n"), out)
        self.assertEqual(code, 0)
        responses = [json.loads(line) for line in out.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(responses), 20)
        by_id = {r["id"]: r for r in responses if r.get("id") is not None}
        for bad_id in (1, 2, 3, 4, 5):
            self.assertIn("error", by_id[bad_id], f"id {bad_id}: {by_id[bad_id]}")
        for bad_tool_id in (6, 7, 8, 9, 10, 11, 12, 13):
            self.assertTrue(by_id[bad_tool_id]["result"]["isError"], f"id {bad_tool_id}: {by_id[bad_tool_id]}")
        self.assertEqual(by_id[99]["result"], {})
        self.assertTrue(json.loads(by_id[100]["result"]["content"][0]["text"])["ok"])


if __name__ == "__main__":
    unittest.main()
