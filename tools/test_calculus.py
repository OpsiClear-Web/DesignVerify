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
        for a in calculus.TRUTHS:
            for b in calculus.TRUTHS:
                self.assertEqual(calculus.truth_and(a, b), calculus.truth_and(b, a))
                self.assertEqual(calculus.truth_combine(a, b), calculus.truth_combine(b, a))
                for c in calculus.TRUTHS:
                    self.assertEqual(
                        calculus.truth_and(calculus.truth_and(a, b), c),
                        calculus.truth_and(a, calculus.truth_and(b, c)),
                    )
            self.assertIn(calculus.truth_and(a, "FAIL"), ("FAIL", "CONFLICT"))
            self.assertNotEqual(calculus.truth_and(a, "UNKNOWN"), "PASS")
            self.assertNotEqual(calculus.truth_mask(a, True), "PASS")
        self.assertEqual(calculus.aggregate_truth([]), "UNKNOWN")
        self.assertEqual(calculus.truth_combine("FAIL", "PASS"), "CONFLICT")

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

    def test_cluster_aware_inductive_bounds_and_gate4(self):
        check_result = {
            "observations": {
                "text_runs": [
                    {"where": f"p.row-{i}", "scheme": "light", "foreground": "#222", "background": "#fff", "text_px": 14, "weight": 400}
                    for i in range(10)
                ],
                "targets": [
                    {"where": f"button.b-{i}", "w": 32, "h": 32}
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
        from test_cli import _inspect

        with TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            page = tmp_path / "p.html"
            page.write_text(
                '<!doctype html><html lang="en"><head><title>T</title></head>'
                '<body style="background:#fff"><p style="color:#aaa;font-size:14px">Faint</p></body></html>',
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
                self.assertEqual(diag["deduction"]["verdict"], "failed")
                self.assertIn("color-contrast", diag["deduction"]["failed_rules"])
                self.assertIn("analogy", diag)
                self.assertTrue(diag["abduction"]["hypotheses"])

                audited = json.loads(self._run_cli("audit", str(page), "--for", str(brief), "--diagnose", "--json", expected=1))
                self.assertIn("diagnosis", audited)
                self.assertEqual(audited["diagnosis"]["deduction"]["verdict"], "failed")
                self.assertIn("analogy", audited["diagnosis"])

    def test_diagnose_routes_evidence_through_ledger_and_rejects_missing_brief(self):
        from test_cli import _inspect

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


if __name__ == "__main__":
    unittest.main()
