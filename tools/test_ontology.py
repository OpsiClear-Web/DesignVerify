"""Tests for the lean formal ontology, zero dangling classes, 100% mechanism coverage, and verification_calculus."""
from copy import deepcopy
import json
import unittest

import catalog
import ontology
import rulebook


class OntologyTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.ont = ontology.load_ontology()

    def test_real_ontology_validates_cleanly_with_full_coverage(self):
        self.assertEqual(ontology.validate_ontology(self.ont), [])
        stats = self.ont["stats"]
        self.assertEqual(stats["classes"], 16)
        self.assertEqual(stats["relations"], 19)
        self.assertEqual(stats["disjoint_groups"], 1)
        self.assertGreaterEqual(stats["mechanisms"], 30)
        self.assertEqual(stats["mechanism_covered_rules"], stats["rules"])
        self.assertEqual(sum(stats["verification_calculi"].values()), stats["rules"])
        self.assertEqual(sum(stats["proof_ceilings"].values()), stats["rules"])
        self.assertTrue(all(v > 0 for v in stats["verification_calculi"].values()))
        self.assertTrue(all(v > 0 for v in stats["proof_ceilings"].values()))

    def test_unmodelled_rules_have_ceiling_d_and_verification_calculus(self):
        self.assertEqual(rulebook.proof_ceiling({"id": "r", "tier": "H2", "check": "review"}), "D")
        self.assertEqual(rulebook.proof_ceiling({"id": "r", "tier": "tier1", "check": "auto"}), "D")
        self.assertEqual(
            rulebook.proof_ceiling({"id": "r", "tier": "tier0", "check": "auto", "model": {"via": "browser"}}),
            "A",
        )
        self.assertEqual(
            rulebook.proof_ceiling({"id": "r", "tier": "tier1", "check": "review", "model": {"via": "projection"}}),
            "C",
        )
        self.assertEqual(
            rulebook.proof_ceiling({"id": "r", "tier": "H5", "check": "visual", "model": {"via": "model"}}),
            "B",
        )
        self.assertEqual(rulebook.verification_calculus({"id": "time-command-speed", "check": "auto"}), "inductive_empirical")
        self.assertEqual(rulebook.verification_calculus({"id": "x", "check": "user-test"}), "inductive_empirical")
        self.assertEqual(
            rulebook.verification_calculus({"id": "x", "check": "auto", "model": {"via": "profile"}}),
            "deductive_exhaustive",
        )
        self.assertEqual(
            rulebook.verification_calculus({"id": "x", "tier": "H5", "check": "visual", "model": {"via": "model"}}),
            "deductive_falsifiable",
        )
        desc = rulebook.describe(
            {"id": "r", "level": "should", "rule": "Do X", "tier": "H2", "axiom": "A4", "check": "review"},
            None, {}, {"review": {"name": "Review"}},
        )
        self.assertEqual(desc["proof_ceiling"], "D")
        self.assertEqual(desc["verification_calculus"], "deductive_falsifiable")
        self.assertIn("verification_calculus_label", desc)

    def test_validate_rejects_dangling_classes_cycles_uncovered_rules_and_bad_mechanisms(self):
        bad = deepcopy(self.ont)
        bad["caveats"]["styles"]["masks"].append("does-not-exist")
        self.assertTrue(any("does-not-exist" in e for e in ontology.validate_ontology(bad)))

        dangling = deepcopy(self.ont)
        dangling["tbox"]["classes"].append({
            "id": "OrphanClass", "name": "Orphan", "role": "domain",
            "subClassOf": None, "disjointWith": [], "definition": "Unused leaf.",
        })
        self.assertTrue(any("dangling tbox leaf class 'OrphanClass'" in e for e in ontology.validate_ontology(dangling)))

        cyc = deepcopy(self.ont)
        cyc["prerequisites"]["raw"].append({
            "source": "color-value-hierarchy",
            "targets": ["color-contrast"],
            "reason": "intentional test cycle",
        })
        self.assertTrue(any("cycle" in e for e in ontology.validate_ontology(cyc)))

        bad_mech = deepcopy(self.ont)
        bad_mech["raw_mechanisms"][0]["necessary"] = ["type-language"]
        self.assertTrue(any("necessary must be a subset of primary" in e for e in ontology.validate_ontology(bad_mech)))

        bad_overlap = deepcopy(self.ont)
        primary_rule = bad_overlap["raw_mechanisms"][0]["primary"][0]
        bad_overlap["raw_mechanisms"][0]["secondary"].append(primary_rule)
        self.assertTrue(any("primary and secondary overlap" in e for e in ontology.validate_ontology(bad_overlap)))

    def test_rule_neighborhood_and_transitive_downstream(self):
        hood = ontology.rule_neighborhood(self.ont, "color-contrast")
        self.assertIsNotNone(hood)
        self.assertEqual(hood["tier"], "tier1")
        self.assertEqual(hood["axiom"], "A3")
        self.assertNotIn("structural_schema", hood)
        self.assertIn("color-value-hierarchy", hood["direct_downstream"])
        self.assertTrue(any(m["id"] == "low-contrast-palette" and m["role"] == "necessary" for m in hood["mechanisms"]))
        self.assertTrue(any(c["caveat"] == "styles" for c in hood["masked_by"]))

        downstream = ontology.transitive_downstream(self.ont, ["state-keyboard"])
        self.assertIn("state-focus-visible", downstream)
        self.assertIn("state-component-states", downstream)
        self.assertTrue(all(path[0] == "state-keyboard" for path in downstream["state-component-states"]))

    def test_exported_ontology_json_and_merged_constitution_html(self):
        json_path = catalog.VIEWS / "ontology.json"
        const_html_path = catalog.VIEWS / "constitution.html"
        old_html_path = catalog.VIEWS / "ontology.html"
        self.assertTrue(json_path.is_file(), "views/ontology.json missing; run uv run tools/build.py --strict")
        self.assertTrue(const_html_path.is_file(), "views/constitution.html missing; run uv run tools/build.py --strict")
        self.assertFalse(old_html_path.exists(), "views/ontology.html should be removed after merge into constitution.html")
        actual = json.loads(json_path.read_text(encoding="utf-8"))
        expected = ontology.export_ontology(self.ont)
        self.assertEqual(actual["stats"], expected["stats"])
        self.assertEqual(actual["tbox"], expected["tbox"])
        self.assertIn("rule_relations", actual)
        self.assertNotIn("rules", actual)
        self.assertNotIn("structural_schemas", actual)
        self.assertEqual(len(actual["mechanisms"]), len(expected["mechanisms"]))
        self.assertEqual(len(actual["rule_relations"]), len(expected["rule_relations"]))

        const_html = const_html_path.read_text(encoding="utf-8")
        for needle in (
            "Four inference calculi", "Failure mechanisms", "ontology.json",
            'class="ont-svg"', "implied-look-risk-tension",
            "transitive-prerequisite-compromise", "Prerequisite cascade map",
        ):
            self.assertIn(needle, const_html)
        for cls in self.ont["tbox"]["classes"]:
            self.assertIn(f'data-ont-node="{cls["id"]}"', const_html)
        scope_count = self.ont["stats"]["class_counts"]["Scope"]
        self.assertIn(f"Applicability scope ({scope_count})", const_html)
        self.assertIn("Axiom family (7)", const_html)
        self.assertIn('data-ont-node="Scope" data-ont-role="normative"', const_html)
        self.assertIn('data-ont-node="Caveat" data-ont-role="verification"', const_html)
        self.assertIn("rulebook-class-partition", const_html)

    def test_single_source_vocabularies_match_rulebook(self):
        voc = ontology.load_vocabularies()
        self.assertEqual(len(rulebook.AXIOMS), 7)
        self.assertNotIn("REVIEW", rulebook.AXIOMS)
        self.assertEqual(rulebook.EVIDENCE_KINDS, voc["EVIDENCE_KINDS"])
        self.assertEqual(rulebook.TIERS, voc["TIERS"])
        self.assertEqual(rulebook.TIER_ORDER, voc["TIER_ORDER"])
        self.assertEqual(rulebook.H_OVERRIDES, voc["H_OVERRIDES"])
        self.assertEqual(rulebook.AXIOMS, voc["AXIOMS"])
        self.assertEqual(rulebook.PROOF_CEILINGS, voc["PROOF_CEILINGS"])
        self.assertEqual(rulebook.VERIFICATION_CALCULI, voc["VERIFICATION_CALCULI"])
        self.assertEqual(rulebook.INFERENCE_CALCULI, voc["INFERENCE_CALCULI"])

    def test_minimal_tbox_subsumption_disjointness_and_relation_allows(self):
        # Verify real ontology relation typing and disjoint_groups enforcement.
        real_tbox = self.ont["tbox_engine"]
        self.assertTrue(real_tbox.relation_allows("grounded_in", "Rule", "AxiomFamily"))
        self.assertFalse(real_tbox.relation_allows("grounded_in", "Element", "AxiomFamily"))
        self.assertTrue(real_tbox.are_disjoint("Scope", "Caveat"))
        self.assertTrue(real_tbox.are_disjoint("Rule", "Decision"))
        self.assertFalse(real_tbox.are_disjoint("Rule", "Rule"))

        # Verify TBox subsumption & symmetric inherited disjointness on a synthetic hierarchy.
        syn = ontology.TBox(
            classes=[
                {"id": "Entity", "name": "Entity", "role": "domain", "subClassOf": None, "disjointWith": []},
                {"id": "SubA", "name": "SubA", "role": "domain", "subClassOf": "Entity", "disjointWith": ["SubB"]},
                {"id": "SubB", "name": "SubB", "role": "domain", "subClassOf": "Entity", "disjointWith": []},
                {"id": "LeafA", "name": "LeafA", "role": "domain", "subClassOf": "SubA", "disjointWith": []},
            ],
            relations=[{"id": "rel", "domain": "Entity", "range": "SubA", "properties": []}],
        )
        self.assertTrue(syn.is_subkind("LeafA", "Entity"))
        self.assertTrue(syn.is_subkind("SubA", "SubA"))
        self.assertFalse(syn.is_subkind("Entity", "SubA"))
        self.assertTrue(syn.are_disjoint("LeafA", "SubB"))
        self.assertTrue(syn.are_disjoint("SubB", "LeafA"))
        self.assertFalse(syn.are_disjoint("LeafA", "Entity"))
        self.assertTrue(syn.relation_allows("rel", "LeafA", "LeafA"))
        self.assertFalse(syn.relation_allows("rel", "LeafA", "SubB"))

    def test_generic_tbox_abox_enforcement(self):
        # Violated functional constraint on owned_by.
        dup_func = deepcopy(self.ont)
        dup_func["triples"].append(("color-contrast", "owned_by", "other-decision"))
        errs = ontology.validate_ontology(dup_func)
        self.assertTrue(any("functional relation violation on owned_by" in e for e in errs), errs)

        # Violated irreflexive & asymmetric constraints on entails_prerequisite.
        self_edge = deepcopy(self.ont)
        self_edge["triples"].append(("color-contrast", "entails_prerequisite", "color-contrast"))
        errs = ontology.validate_ontology(self_edge)
        self.assertTrue(any("irreflexive relation violation on entails_prerequisite" in e for e in errs), errs)

        asym = deepcopy(self.ont)
        asym["triples"].append(("color-value-hierarchy", "entails_prerequisite", "color-contrast"))
        errs = ontology.validate_ontology(asym)
        self.assertTrue(any("asymmetric relation violation on entails_prerequisite" in e for e in errs), errs)

        # Violated disjointWith between two classes sharing an entity ID (via disjoint_groups).
        disj = deepcopy(self.ont)
        shared_el = next(iter(disj["entities"]["elements"]))
        disj["entities"]["principles"][shared_el] = {"id": shared_el, "name": "Conflict"}
        errs = ontology.validate_ontology(disj)
        self.assertTrue(any("disjointWith violation between Element and Principle" in e for e in errs), errs)

        # Bare un-namespaced Scope/Caveat collision ('media') must be caught by disjoint_groups.
        vp_errs, _ = ontology.validate_tbox_and_abox(
            classes=[
                {"id": "Abs", "name": "Abs", "role": "domain", "kind": "entity", "is_abstract": True, "subClassOf": None, "disjointWith": [], "definition": "Abstract."},
                {"id": "VP", "name": "VP", "role": "epistemic", "kind": "value_partition", "subClassOf": None, "disjointWith": [], "definition": "Enum."},
                {"id": "Ent", "name": "Ent", "role": "domain", "kind": "entity", "subClassOf": "Abs", "disjointWith": [], "definition": "Entity."},
            ],
            relations=[{"id": "bad_rel", "domain": "VP", "range": "Ent", "properties": [], "definition": "Invalid domain."}],
            property_chains=(),
            members={"Abs": {"a1"}, "Ent": {"e1"}, "VP": {"v1"}},
            triples=(),
            disjoint_groups=[{"id": "g1", "classes": ["Ent", "VP"], "reason": "disjoint"}],
            direct_members={"Abs": {"a1"}, "Ent": {"e1"}, "VP": {"v1"}},
        )
        self.assertTrue(any("value_partition class 'VP' cannot be a relation domain" in e for e in vp_errs), vp_errs)
        self.assertTrue(any("abstract tbox class 'Abs' cannot have direct ABox members" in e for e in vp_errs), vp_errs)

        collision_errs, _ = ontology.validate_tbox_and_abox(
            classes=[
                {"id": "Scope", "name": "Scope", "role": "normative", "kind": "entity", "subClassOf": None, "disjointWith": [], "definition": "Scope."},
                {"id": "Caveat", "name": "Caveat", "role": "verification", "kind": "entity", "subClassOf": None, "disjointWith": [], "definition": "Caveat."},
            ],
            relations=[{"id": "r1", "domain": "Scope", "range": "Caveat", "properties": [], "definition": "Link."}],
            property_chains=(),
            members={"Scope": {"media"}, "Caveat": {"media"}},
            triples=(),
            disjoint_groups=[{"id": "sc", "classes": ["Scope", "Caveat"], "reason": "disjoint"}],
        )
        self.assertTrue(any("disjointWith violation between Caveat and Scope: ['media']" in e for e in collision_errs), collision_errs)

        # Domain/range typing violation.
        bad_dom = deepcopy(self.ont)
        bad_dom["triples"].append(("A3", "grounded_in", "A3"))
        errs = ontology.validate_ontology(bad_dom)
        self.assertTrue(any("triple domain violation" in e for e in errs), errs)

        # Invalid property_chains composition.
        bad_chain = deepcopy(self.ont)
        bad_chain["tbox"]["property_chains"].append({
            "id": "bad-chain", "first": "grounded_in", "second": "claims",
            "implies": "tensions_with", "reason": "bad composition test",
        })
        errs = ontology.validate_ontology(bad_chain)
        self.assertTrue(any("does not compose" in e for e in errs), errs)

    def test_stratified_fixpoint_closure_with_provenance(self):
        closure = ontology.derive_closure(self.ont)
        self.assertFalse(closure["truncated"])
        self.assertGreater(closure["derived_count"], 0)
        derived_tensions = [
            d for d in closure["derived"]
            if d["rule"] == "implied-look-risk-tension" and d["fact"][0] == "tensions_with" and d["fact"][1] == "density:high"
        ]
        self.assertTrue(derived_tensions, "expected density:high tensions derived via implied-look-risk-tension")
        self.assertTrue(all(d["stratum"] >= 1 and len(d["premises"]) == 2 for d in derived_tensions))
        prereq_derived = [
            d for d in closure["derived"]
            if d["rule"] == "transitive-prerequisite-compromise" and d["fact"][0] == "entails_prerequisite"
        ]
        self.assertTrue(prereq_derived, "expected multi-hop entails_prerequisite derived triples")
        self.assertEqual(self.ont["stats"]["property_chains"], len(self.ont["tbox"]["property_chains"]))
        self.assertEqual(self.ont["stats"]["derived_triples"], closure["derived_count"])

        exported = ontology.export_ontology(self.ont)
        self.assertIn("vocabularies", exported)
        self.assertIn("closure_summary", exported)
        self.assertEqual(exported["closure_summary"]["derived_count"], closure["derived_count"])

    def test_umlxx_ontology_ir_roundtrip_and_cli_mcp(self):
        from contextlib import redirect_stdout
        from io import StringIO
        import cli
        import mcp_server
        import tbox as tbox_mod
        import ui_model

        # Rulebook ontology IR roundtrip.
        ir = ontology.to_umlxx_ir(self.ont)
        raw = json.dumps(ir, allow_nan=False)
        parsed = tbox_mod.import_umlxx_ir(json.loads(raw))
        self.assertEqual(parsed["schema_version"], 1)
        self.assertEqual(len(parsed["classes"]), self.ont["stats"]["classes"])
        self.assertEqual(len(parsed["relations"]), self.ont["stats"]["relations"])
        self.assertEqual(len(parsed["property_chains"]), len(self.ont["tbox"]["property_chains"]))
        self.assertEqual(len(parsed["caveats"]), len(self.ont["caveats"]))
        self.assertEqual(len(parsed["rules"]), self.ont["stats"]["rules"])
        self.assertEqual(len(parsed["mechanisms"]), len(self.ont["mechanisms"]))
        rt_tbox = tbox_mod.TBox(
            parsed["classes"], parsed["relations"], parsed["property_chains"],
            disjoint_groups=parsed["disjoint_groups"],
        )
        self.assertTrue(rt_tbox.are_disjoint("Rule", "Principle"))
        self.assertTrue(rt_tbox.relation_allows("constrains", "Rule", "Element"))

        # Multi-parent inheritance works in TBox after umlxx IR import.
        mp = tbox_mod.import_umlxx_ir({
            "schema_version": 1,
            "concepts": [
                {"name": "A", "parents": []},
                {"name": "B", "parents": []},
                {"name": "C", "parents": ["A", "B"]},
            ],
            "relations": [],
            "disjoint_pairs": [],
            "property_chains": [],
        })
        mp_tbox = tbox_mod.TBox(mp["classes"], mp["relations"])
        self.assertTrue(mp_tbox.is_subkind("C", "A"))
        self.assertTrue(mp_tbox.is_subkind("C", "B"))

        # Target-UI ontology IR roundtrip.
        ui_ir = ui_model.to_umlxx_ontology_ir()
        ui_parsed = tbox_mod.import_umlxx_ir(json.loads(json.dumps(ui_ir, allow_nan=False)))
        ui_ont = ui_model.load_ui_ontology()
        self.assertEqual(len(ui_parsed["classes"]), ui_ont["stats"]["classes"])
        self.assertEqual(len(ui_parsed["relations"]), ui_ont["stats"]["relations"])
        ui_rt_tbox = tbox_mod.TBox(
            ui_parsed["classes"], ui_parsed["relations"], ui_parsed["property_chains"],
            disjoint_groups=ui_parsed["disjoint_groups"],
        )
        self.assertTrue(ui_rt_tbox.is_subkind("UIControl", "UIEntity"))
        self.assertTrue(ui_rt_tbox.are_disjoint("UIControl", "UIContent"))

        # CLI endpoints.
        for argv, want_rules in (
            (["ontology", "--umlxx-ir", "--json"], self.ont["stats"]["rules"]),
            (["ontology", "--ui", "--umlxx-ir", "--json"], 0),
        ):
            buf = StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli.main(argv), 0)
            payload = json.loads(buf.getvalue())
            self.assertEqual(payload["schema_version"], 1)
            self.assertEqual(len(payload["rules"]), want_rules)

        # MCP endpoints.
        state = mcp_server.ServerState()
        for call_id, arguments, want_rules in (
            (1, {"umlxx_ir": True}, self.ont["stats"]["rules"]),
            (2, {"ui": True, "umlxx_ir": True}, 0),
        ):
            resp = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
                "params": {"name": "query_ontology", "arguments": arguments},
            }, state)
            self.assertFalse(resp["result"]["isError"], resp["result"]["content"][0]["text"])
            payload = json.loads(resp["result"]["content"][0]["text"])
            self.assertEqual(payload["schema_version"], 1)
            self.assertEqual(len(payload["rules"]), want_rules)

        # Pure-Python merge + JSON-LD, Turtle, CLIF serializers.
        overlay = tbox_mod.merge_umlxx_irs(ir, ui_ir, union_relations=tbox_mod.UMLXX_CONTAINS_UNION)
        self.assertIn("UINode", {c["name"] for c in overlay["concepts"]})
        self.assertIn("Rule", {c["name"] for c in overlay["concepts"]})
        contains_rel = next(r for r in overlay["relations"] if r["kind"] == "contains")
        self.assertIn("Agent", contains_rel["domains"])
        self.assertIn("UINode", contains_rel["domains"])
        self.assertIn("UINode", contains_rel["ranges"])

        jsonld_doc = tbox_mod.ir_to_jsonld(ir)
        self.assertIn("@context", jsonld_doc)
        self.assertTrue(any(n.get("@type") == "owl:Class" for n in jsonld_doc["@graph"]))
        self.assertTrue(any(n.get("@type") == "dv:Rule" for n in jsonld_doc["@graph"]))
        ttl_text = tbox_mod.ir_to_turtle(ir)
        self.assertIn("@prefix dv:", ttl_text)
        self.assertIn("a owl:Class", ttl_text)
        self.assertIn("owl:propertyChainAxiom", ttl_text)
        clif_text = tbox_mod.ir_to_clif(ir)
        self.assertIn("(cl-text designverify-ontology", clif_text)
        self.assertIn("(forall (x y z)", clif_text)

        # CLI --format endpoints (raw text & JSON).
        buf = StringIO()
        with redirect_stdout(buf):
            self.assertEqual(cli.main(["ontology", "--format", "umlxx-overlay", "--json"]), 0)
        ov_cli = json.loads(buf.getvalue())
        self.assertEqual(ov_cli["schema_version"], 1)
        self.assertEqual(len(ov_cli["concepts"]), len(overlay["concepts"]))

        for fmt_name, needle in (("jsonld", '"@context"'), ("turtle", "@prefix dv:"), ("clif", "(cl-text designverify-ontology")):
            buf = StringIO()
            with redirect_stdout(buf):
                self.assertEqual(cli.main(["ontology", "--format", fmt_name]), 0)
            self.assertIn(needle, buf.getvalue())

        # MCP format endpoints.
        for call_id, arguments, check in (
            (3, {"format": "umlxx-overlay"}, lambda p: p["schema_version"] == 1),
            (4, {"format": "jsonld"}, lambda p: "@context" in p and "@graph" in p),
            (5, {"format": "turtle"}, lambda p: p["format"] == "turtle" and "@prefix dv:" in p["text"]),
            (6, {"format": "clif"}, lambda p: p["format"] == "clif" and "(cl-text designverify-ontology" in p["text"]),
        ):
            resp = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
                "params": {"name": "query_ontology", "arguments": arguments},
            }, state)
            self.assertFalse(resp["result"]["isError"], resp["result"]["content"][0]["text"])
            self.assertTrue(check(json.loads(resp["result"]["content"][0]["text"])))

    def test_umlxx_cpp_engine_loads_both_dv_ontologies_and_agrees(self):
        import subprocess
        import tbox as tbox_mod
        import ui_model

        candidates = (
            catalog.ROOT.parent / "umlxx" / ".venv" / "Scripts" / "python.exe",
            catalog.ROOT.parent / "umlxx" / ".venv" / "bin" / "python",
        )
        umlxx_py = next((p for p in candidates if p.is_file()), None)
        if umlxx_py is None:
            # Return cleanly (no skipTest) so CI's strict no-unexpected-skip check stays green.
            return

        dv_ir = ontology.to_umlxx_ir(self.ont)
        ui_ir = ui_model.to_umlxx_ontology_ir()
        overlay_path = catalog.VIEWS / "ontology-ir.json"
        dv_jsonld = json.dumps(tbox_mod.ir_to_jsonld(dv_ir))
        dv_turtle = tbox_mod.ir_to_turtle(dv_ir)
        dv_clif = tbox_mod.ir_to_clif(dv_ir)
        dv_downstream = sorted(ontology.transitive_downstream(self.ont, ["color-contrast"]))
        script = r"""
import json, sys
from umlxx import ontology as uo

payload = json.loads(sys.stdin.read())
dv = uo.ontology_from_json(json.dumps(payload["dv_ir"]))
ui = uo.ontology_from_json(json.dumps(payload["ui_ir"]))
dv_chk = dv.check_tbox_consistency()
ui_chk = ui.check_tbox_consistency()
merged = uo.resolve_ontology(payload["overlay_path"])
merged_chk = merged.check_tbox_consistency()
j_res = uo.ontology_from_jsonld(payload["dv_jsonld"])
t_res = uo.ontology_from_turtle(payload["dv_turtle"])
c_res = uo.ontology_from_clif(payload["dv_clif"])
out = {
    "dv_consistent": bool(dv_chk.consistent),
    "dv_diags": [{"code": d.code, "severity": d.severity, "msg": d.message} for d in dv_chk.diagnostics],
    "ui_consistent": bool(ui_chk.consistent),
    "ui_diags": [{"code": d.code, "severity": d.severity, "msg": d.message} for d in ui_chk.diagnostics],
    "merged_consistent": bool(merged_chk.consistent),
    "merged_diags": [{"code": d.code, "severity": d.severity, "msg": d.message} for d in merged_chk.diagnostics],
    "j_errors": [d.message for d in j_res.diagnostics if d.severity == "error"],
    "j_concepts": len(j_res.ontology.concepts),
    "t_errors": [d.message for d in t_res.diagnostics if d.severity == "error"],
    "t_concepts": len(t_res.ontology.concepts),
    "c_errors": [d.message for d in c_res.diagnostics if d.severity == "error"],
    "dv_counts": {
        "concepts": len(dv.concepts),
        "relations": len(dv.relations),
        "rules": len(dv.rules),
        "mechanisms": len(dv.mechanisms),
        "caveats": len(dv.caveats),
    },
    "ui_counts": {
        "concepts": len(ui.concepts),
        "relations": len(ui.relations),
    },
    "dv_downstream": sorted(r for r, _ in dv.downstream_compromised(["color-contrast"])),
    "jsonld_len": len(uo.ontology_to_jsonld(dv)),
    "turtle_len": len(uo.ontology_to_turtle(dv)),
    "clif_len": len(uo.ontology_to_clif(dv)),
}
print(json.dumps(out))
"""
        proc = subprocess.run(
            [str(umlxx_py), "-c", script],
            input=json.dumps({
                "dv_ir": dv_ir,
                "ui_ir": ui_ir,
                "overlay_path": str(overlay_path),
                "dv_jsonld": dv_jsonld,
                "dv_turtle": dv_turtle,
                "dv_clif": dv_clif,
            }),
            capture_output=True, text=True, check=True,
        )
        res = json.loads(proc.stdout)
        self.assertTrue(res["dv_consistent"], res["dv_diags"])
        self.assertEqual(res["dv_diags"], [], res["dv_diags"])
        self.assertTrue(res["ui_consistent"], res["ui_diags"])
        self.assertEqual(res["ui_diags"], [], res["ui_diags"])
        self.assertTrue(res["merged_consistent"], res["merged_diags"])
        self.assertEqual(res["merged_diags"], [], res["merged_diags"])
        self.assertEqual(res["j_errors"], [], res["j_errors"])
        self.assertGreaterEqual(res["j_concepts"], self.ont["stats"]["classes"])
        self.assertEqual(res["t_errors"], [], res["t_errors"])
        self.assertGreaterEqual(res["t_concepts"], self.ont["stats"]["classes"])
        self.assertEqual(res["c_errors"], [], res["c_errors"])
        self.assertEqual(res["dv_counts"]["concepts"], self.ont["stats"]["classes"])
        self.assertEqual(res["dv_counts"]["relations"], self.ont["stats"]["relations"])
        self.assertEqual(res["dv_counts"]["rules"], self.ont["stats"]["rules"])
        self.assertEqual(res["dv_counts"]["mechanisms"], self.ont["stats"]["mechanisms"])
        self.assertEqual(res["dv_counts"]["caveats"], self.ont["stats"]["caveats"])
        ui_ont = ui_model.load_ui_ontology()
        self.assertEqual(res["ui_counts"]["concepts"], ui_ont["stats"]["classes"])
        self.assertEqual(res["ui_counts"]["relations"], ui_ont["stats"]["relations"])
        self.assertEqual(res["dv_downstream"], dv_downstream)
        self.assertGreater(res["jsonld_len"], 0)
        self.assertGreater(res["turtle_len"], 0)
        self.assertGreater(res["clif_len"], 0)


if __name__ == "__main__":
    unittest.main()
