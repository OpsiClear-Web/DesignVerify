"""Pure-Python tests for ontology IR exports, 13x8 completeness atlas, diff, and DOT/Mermaid serialization."""
from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
import unittest

import catalog
import cli
import mcp_server
import ontology
import ontology_ir


class OntologyIRTests(unittest.TestCase):
    def test_art_reference_matrix_complete_and_valid(self):
        report = ontology_ir.audit_completeness()
        self.assertEqual(report["engine"], "python")
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["primitives_count"], 13)
        self.assertEqual(report["operators_count"], 8)
        self.assertEqual(report["cells_total"], 104)
        self.assertEqual(report["uncovered_cells"], [])
        self.assertEqual(report["unmapped_rules"], [])
        self.assertEqual(report["unserved_principles"], [])
        self.assertEqual(report["lineages_count"], 25)

    def test_ontopsy_ir_and_dsl_generation(self):
        import ui_model

        book = ontology.load_ontology()
        ui = ui_model.load_ui_ontology()
        ir_doc = ontology_ir.build_ontopsy_ir(book, ui)
        self.assertEqual(ir_doc["ir"], "ontopsy-ir/0.1")
        for key in ("meta", "tbox", "epistemic", "logic", "alignments"):
            self.assertIn(key, ir_doc)
        self.assertIn("ArtPrimitive", ir_doc["tbox"]["concepts"])
        self.assertIn("FailureOperator", ir_doc["tbox"]["concepts"])
        self.assertEqual(ir_doc["meta"]["version"], catalog.package_version())
        dsl = ontology_ir.export_ontopsy_dsl(ir_doc)
        self.assertIn("ontology <", dsl)
        self.assertIn("concept ArtPrimitive", dsl)
        self.assertIn("relation constrains_primitive", dsl)
        self.assertIn("disjoint ui-vs-rule : Rule | UIEntity", dsl)

        rules = ir_doc["epistemic"]["rules"]
        self.assertEqual(
            {rid: rule["requires"] for rid, rule in rules.items() if rule.get("requires")},
            {rid: sorted(set(reqs)) for rid, reqs in book["prerequisites"]["reverse"].items()},
        )
        logic = ir_doc["logic"]
        self.assertIn('served_principle(P) :- edge("serves", R, P).', logic["datalog"])
        self.assertIn('covered_rule(R) :- edge("manifests_as", M, R).', logic["datalog"])
        self.assertIn('forall p:Principle : exists r:Rule : edge("serves", r, p)', logic["axioms"])
        self.assertIn('forall r:Rule : exists m:FailureMechanism : edge("manifests_as", m, r)', logic["axioms"])

    def test_exported_views_match_source(self):
        ir_path = catalog.VIEWS / "ontology.ontopsy.json"
        dsl_path = catalog.VIEWS / "ontology.ontopsy"
        ir = ontology_ir.build_ontopsy_ir()
        self.assertEqual(
            ir_path.read_text(encoding="utf-8"),
            json.dumps(ir, ensure_ascii=False, separators=(",", ":")) + "\n",
        )
        self.assertEqual(dsl_path.read_text(encoding="utf-8"), ontology_ir.export_ontopsy_dsl(ir))

    def test_diff_ontology_ir_detects_breaking_changes(self):
        ont_data = ontology.load_ontology()
        current_ir = ontology_ir.build_ontopsy_ir(ont_data)

        same = ontology_ir.diff_ontology_ir(catalog.VIEWS / "ontology.ontopsy.json", ont_data)
        self.assertEqual(same["engine"], "python")
        self.assertFalse(same["has_breaking_changes"])
        self.assertEqual(same["invalidated_rule_ids"], [])

        old_ir = deepcopy(current_ir)
        old_ir["epistemic"]["rules"]["legacy-removed-rule"] = {"title": "Removed", "level": "must"}
        changed = ontology_ir.diff_ontology_ir(old_ir, ont_data)
        self.assertTrue(changed["has_breaking_changes"])
        self.assertIn("legacy-removed-rule", changed["invalidated_rule_ids"])

    def test_export_ontology_graph_dot_and_mermaid(self):
        ont_data = ontology.load_ontology()
        for fmt, marker in (("dot", "digraph Ontology"), ("mermaid", "graph LR")):
            unified = ontology_ir.export_ontology_graph(fmt, ont_data, ui_only=False)
            self.assertEqual(unified["engine"], "python")
            self.assertEqual(unified["scope"], "unified")
            self.assertIn(marker, unified["text"])
            self.assertIn("Rule", unified["text"])

            ui = ontology_ir.export_ontology_graph(fmt, ont_data, ui_only=True)
            self.assertEqual(ui["scope"], "ui")
            self.assertIn(marker, ui["text"])
            self.assertIn("UINode", ui["text"])

    def test_cli_and_mcp_ontology_ir_endpoints(self):
        for argv, check in (
            (["ontology", "--completeness", "--json"], lambda p: p["ok"] and p["cells_total"] == 104),
            (["ontology", "--format", "ontopsy-ir", "--json"], lambda p: p["ir"] == "ontopsy-ir/0.1"),
            (["ontology", "--format", "ontopsy-ir"], lambda p: p["ir"] == "ontopsy-ir/0.1"),
            (["ontology", "--format", "jsonld"], lambda p: "@graph" in p and "@context" in p),
            (["ontology", "--format", "umlxx-overlay"], lambda p: p["schema_version"] == 1 and p["concepts"]),
            (["ontology", "--format", "ontopsy-dsl", "--json"], lambda p: p["format"] == "ontopsy-dsl" and "concept ArtPrimitive" in p["text"]),
            (["ontology", "--format", "dot", "--json"], lambda p: p["format"] == "dot" and "digraph Ontology" in p["text"]),
            (["ontology", "--format", "mermaid", "--json"], lambda p: p["format"] == "mermaid" and "graph LR" in p["text"]),
            (["ontology", "--diff", str(catalog.VIEWS / "ontology.ontopsy.json"), "--json"], lambda p: not p["has_breaking_changes"]),
        ):
            buf = StringIO()
            with redirect_stdout(buf):
                code = cli.main(argv)
            self.assertEqual(code, 0, argv)
            self.assertTrue(check(json.loads(buf.getvalue())), argv)

        state = mcp_server.ServerState()
        for call_id, arguments, check in (
            (1, {"completeness": True}, lambda p: p["ok"] and p["cells_total"] == 104),
            (2, {"format": "ontopsy-ir"}, lambda p: p["ir"] == "ontopsy-ir/0.1"),
            (3, {"format": "ontopsy-dsl"}, lambda p: p["format"] == "ontopsy-dsl"),
            (4, {"format": "dot"}, lambda p: "digraph Ontology" in p["text"]),
            (5, {"format": "mermaid"}, lambda p: "graph LR" in p["text"]),
            (6, {"diff_path": str(catalog.VIEWS / "ontology.ontopsy.json")}, lambda p: not p["has_breaking_changes"]),
        ):
            resp = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
                "params": {"name": "query_ontology", "arguments": arguments},
            }, state)
            self.assertFalse(resp["result"]["isError"], resp["result"]["content"][0]["text"])
            self.assertTrue(check(json.loads(resp["result"]["content"][0]["text"])), arguments)


if __name__ == "__main__":
    unittest.main()
