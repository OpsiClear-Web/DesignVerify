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
        self.assertGreaterEqual(res["initial_fail_count"], 5)
        self.assertEqual(res["repaired_fail_count"], 0)

    def test_cli_self_verify_json_passes_all_loops(self):
        # Test the 7 fast public surfaces + audit.html live/explore here; the full unpatched
        # 8-surface + 3-page live/explore + 20-page Gate #4 run lives in `designverify self-verify --with-benchmark`.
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
        self.assertEqual(loops["surface_audit"]["unresolved_touchpoints"], 0, loops["surface_audit"])
        self.assertTrue(loops["live_explore"]["passed"], loops["live_explore"])
        self.assertEqual(loops["live_explore"]["unwaived_fails"], 0, loops["live_explore"])
        self.assertTrue(loops["repair_convergence"]["converged"], loops["repair_convergence"])
        self.assertIn("A1.1/A7.3", payload["epistemic_boundary"])


if __name__ == "__main__":
    unittest.main()
