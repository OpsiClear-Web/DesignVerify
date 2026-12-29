"""Closed-loop self-verification tests (bounded specimen waiver, repair convergence, CLI gate)."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import json
import unittest
from unittest.mock import patch

import catalog
import cli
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
        from pathlib import Path
        from tempfile import TemporaryDirectory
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
            old_p.write_text(self_verify._FLAWED_CONVERGENCE_HTML, encoding="utf-8")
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
            self.assertFalse(data["premise_check"]["triggered"])
            self.assertIn("A1.1/A7.3", data["epistemic_boundary"])

            invalid = tdir / "invalid.json"
            invalid.write_text("{}", encoding="utf-8")
            with self.assertRaisesRegex(ValueError, "intent"):
                self_verify.run_verify_fix(
                    str(new_p), before_report={"findings": [f_a]}, intents_path=str(invalid),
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
