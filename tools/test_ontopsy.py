"""Tests for graph/art_reference.yaml completeness atlas and ../ontopsy IR/DSL/engine bridge."""
from __future__ import annotations

import json
import unittest

import catalog
import ontopsy_bridge


class OntopsyBridgeTests(unittest.TestCase):
    def test_art_reference_matrix_complete_and_valid(self):
        report = ontopsy_bridge.audit_completeness(use_engine=False)
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["primitives_count"], 13)
        self.assertEqual(report["operators_count"], 8)
        self.assertEqual(report["cells_total"], 104)
        self.assertEqual(report["uncovered_cells"], [])
        self.assertEqual(report["unmapped_rules"], [])
        self.assertEqual(report["unserved_principles"], [])
        self.assertEqual(report["lineages_count"], 25)

    def test_ontopsy_ir_and_dsl_generation(self):
        ir_doc = ontopsy_bridge.build_ontopsy_ir()
        self.assertEqual(ir_doc["ir"], "ontopsy-ir/0.1")
        for key in ("meta", "tbox", "epistemic", "logic", "alignments"):
            self.assertIn(key, ir_doc)
        self.assertIn("ArtPrimitive", ir_doc["tbox"]["concepts"])
        self.assertIn("FailureOperator", ir_doc["tbox"]["concepts"])
        dsl = ontopsy_bridge.export_ontopsy_dsl(ir_doc)
        self.assertIn("ontology <", dsl)
        self.assertIn("concept ArtPrimitive", dsl)
        self.assertIn("relation constrains_primitive", dsl)

    def test_exported_views_match_source(self):
        ir_path = catalog.VIEWS / "ontology.ontopsy.json"
        dsl_path = catalog.VIEWS / "ontology.ontopsy"
        if not ir_path.is_file() or not dsl_path.is_file():
            return
        loaded = json.loads(ir_path.read_text(encoding="utf-8"))
        self.assertEqual(loaded["ir"], "ontopsy-ir/0.1")
        self.assertIn("concept FailureOperator", dsl_path.read_text(encoding="utf-8"))

    def test_live_ontopsy_cpp_completeness_and_roundtrip(self):
        if ontopsy_bridge._find_ontopsy_python() is None:
            try:
                import ontopsy  # noqa: F401
            except ImportError:
                return
        report = ontopsy_bridge.audit_completeness(use_engine=True)
        self.assertEqual(report["engine"], "ontopsy-cpp")
        self.assertTrue(report["ok"], report["errors"])
        self.assertTrue(report["tbox_consistent"])
        self.assertTrue(report["dsl_roundtrip_exact"])
        self.assertTrue(report["fol_axioms_passed"])
        self.assertEqual(report["lint_error_count"], 0)
        self.assertTrue(report["differential_checks"]["epistemic_ok"])
        self.assertEqual(report["differential_checks"]["youden_j_20_0_0_20"], 1.0)

        # Verify committed views/ontology.ontopsy parses directly in C++20 and matches views/ontology.ontopsy.json SHA-256.
        ir_path = catalog.VIEWS / "ontology.ontopsy.json"
        dsl_path = catalog.VIEWS / "ontology.ontopsy"
        if ir_path.is_file() and dsl_path.is_file():
            import subprocess, sys
            py_exec = str(ontopsy_bridge._find_ontopsy_python() or sys.executable)
            code = (
                "import json, pathlib, ontopsy\n"
                "ir = ontopsy.ontology_from_json(pathlib.Path('views/ontology.ontopsy.json').read_text(encoding='utf-8'))\n"
                "dr = ontopsy.ontology_from_dsl(pathlib.Path('views/ontology.ontopsy').read_text(encoding='utf-8'))\n"
                "print(json.dumps({'ok': dr.ok(), 'diags': [d.message for d in dr.diagnostics[:5]], "
                "'json_sha': ir.content_sha256(), 'dsl_sha': dr.ontology.content_sha256() if dr.ok() else None}))\n"
            )
            proc = subprocess.run([py_exec, "-c", code], cwd=catalog.ROOT, capture_output=True, text=True, timeout=30)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            res = json.loads(proc.stdout)
            self.assertTrue(res["ok"], res["diags"])
            self.assertEqual(res["dsl_sha"], res["json_sha"])

    def test_cross_check_diagnosis_with_ontopsy_cpp(self):
        if ontopsy_bridge._find_ontopsy_python() is None:
            try:
                import ontopsy  # noqa: F401
            except ImportError:
                return
        import calculus
        import ontology

        ont_data = ontology.load_ontology()
        findings = [
            {"status": "FAIL", "rule": "color-contrast", "where": "p#a", "observed": "2.1:1"},
            {"status": "FAIL", "rule": "state-target-size", "where": "button#b", "observed": "14x14"},
        ]
        diag = calculus.diagnose(ont_data, findings=findings, caveats=[])
        ox = ontopsy_bridge.cross_check_diagnosis(
            ont_data, findings, [], diag["deduction"]["clean_unmasked_auto"],
            diag["deduction"], diag["abduction"],
        )
        self.assertTrue(ox["available"])
        self.assertEqual(ox["engine"], "ontopsy-cpp")
        self.assertTrue(ox["verdict_agree"], ox)
        self.assertTrue(ox["failed_rules_agree"], ox)
        self.assertTrue(ox["abduction_nonempty_agree"], ox)
        self.assertTrue(ox["unexplained_agree"], ox)

    def test_verify_ledger_coverage_fallback_and_live(self):
        from unittest.mock import patch

        sample = {
            "verdict": "verified",
            "rules": [{
                "id": "color-contrast",
                "level": "must",
                "status": "verified",
                "findings": [],
                "records": [{
                    "rule": "color-contrast",
                    "result": "pass",
                    "counted": True,
                    "earlier_version": False,
                    "made_by": "alice",
                    "checked_by": "bob",
                }],
            }],
        }
        with patch.dict("sys.modules", {"ontopsy": None}), patch.object(
            ontopsy_bridge, "_find_ontopsy_python", return_value=None
        ):
            fb = ontopsy_bridge.verify_ledger_coverage(sample)
        self.assertFalse(fb["available"])
        self.assertEqual(fb["engine"], "unavailable")

        if ontopsy_bridge._find_ontopsy_python() is None:
            try:
                import ontopsy  # noqa: F401
            except ImportError:
                return

        res_ok = ontopsy_bridge.verify_ledger_coverage(sample, subject="index.html", build="sha-ok", architecture="static")
        self.assertTrue(res_ok["available"])
        self.assertEqual(res_ok["engine"], "ontopsy-cpp")
        self.assertFalse(res_ok["certified"])
        self.assertTrue(res_ok["verdict_agree"], res_ok)

        sample_self = {
            "verdict": "unverified",
            "rules": [{
                "id": "color-contrast",
                "level": "must",
                "status": "unverified",
                "findings": [],
                "records": [{
                    "rule": "color-contrast",
                    "result": "pass",
                    "counted": False,
                    "earlier_version": False,
                    "made_by": "alice",
                    "checked_by": "alice",
                }],
            }],
        }
        res_self = ontopsy_bridge.verify_ledger_coverage(sample_self, subject="index.html", build="sha-self", architecture="static")
        self.assertTrue(res_self["available"])
        self.assertFalse(res_self["certified"])
        self.assertTrue(res_self["verdict_agree"], res_self)

        sample_fail = {
            "verdict": "failed",
            "rules": [{
                "id": "color-contrast",
                "level": "must",
                "status": "failed",
                "findings": [{"status": "FAIL", "rule": "color-contrast", "where": "p#a"}],
                "records": [],
            }],
        }
        res_fail = ontopsy_bridge.verify_ledger_coverage(sample_fail, subject="index.html", build="sha-fail", architecture="static")
        self.assertTrue(res_fail["available"])
        self.assertFalse(res_fail["certified"])
        self.assertTrue(res_fail["verdict_agree"], res_fail)


if __name__ == "__main__":
    unittest.main()
