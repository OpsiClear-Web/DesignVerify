"""Tests for the Target-UI & Journey ontology, canonical IR, 12 deductive provers, umlxx bridge, CDP extractor, CLI, and MCP."""
from __future__ import annotations

from contextlib import redirect_stdout
import hashlib
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cli
import compare
import mcp_server
import ontology
import pagecheck
import test_browser
import ui_bridge
import ui_extract
import ui_model


def _clean_snapshot(*, provenance: str = "observed", state_id: str = "state:s0", framework: str = "web-dom") -> dict:
    return {
        "schema_version": "ui-snapshot/1",
        "state_id": state_id,
        "framework": framework,
        "provenance": provenance,
        "viewport": {"w": 1280, "h": 800, "scale": 1.0},
        "route": "/checkout",
        "title": "Checkout",
        "active_modal_id": None,
        "caveats": [],
        "root_id": "n0",
        "nodes": [
            {
                "id": "n0", "kind": "UISurface", "parent_id": None, "order": 0,
                "semantics": {"role": "document", "name": "Checkout", "states": {}},
                "visual": {"rect": [0, 0, 1280, 800], "visible": True},
                "affordance": {},
            },
            {
                "id": "n1", "kind": "UIRegion", "parent_id": "n0", "order": 1,
                "semantics": {"role": "main", "name": "Checkout", "states": {}},
                "visual": {"rect": [0, 0, 1280, 760], "visible": True},
                "affordance": {},
            },
            {
                "id": "n2", "kind": "UIContent", "parent_id": "n1", "order": 2,
                "semantics": {"role": "heading", "name": "Review order", "visible_text": "Review order", "level": 1, "states": {}},
                "visual": {"rect": [24, 24, 300, 40], "visible": True, "font_px": 28, "font_weight": 700},
                "affordance": {},
            },
            {
                "id": "n3", "kind": "UIContent", "parent_id": "n1", "order": 3,
                "semantics": {"role": "text", "name": "", "visible_text": "Subtotal $42.00", "states": {}},
                "visual": {"rect": [24, 72, 300, 24], "visible": True, "font_px": 16, "font_weight": 400},
                "affordance": {},
            },
            {
                "id": "n4", "kind": "UIContent", "parent_id": "n1", "order": 4,
                "semantics": {"role": "label", "name": "Email", "visible_text": "Email", "states": {}},
                "visual": {"rect": [24, 112, 120, 20], "visible": True, "font_px": 14, "font_weight": 600},
                "affordance": {},
            },
            {
                "id": "n5", "kind": "UIControl", "parent_id": "n1", "order": 5,
                "semantics": {"role": "textbox", "name": "Email", "visible_text": "", "states": {"disabled": False}},
                "visual": {"rect": [24, 136, 260, 40], "visible": True, "looks_like_control": True, "pointer_affordance": False},
                "affordance": {"focusable": True, "tab_index": 0, "keyboard_activatable": True, "pointer_activatable": True},
            },
            {
                "id": "n6", "kind": "UIControl", "parent_id": "n1", "order": 6,
                "semantics": {"role": "button", "name": "Place order", "visible_text": "Place order", "states": {"disabled": False}},
                "visual": {"rect": [24, 196, 160, 44], "visible": True, "looks_like_control": True, "pointer_affordance": True},
                "affordance": {"focusable": True, "tab_index": 0, "keyboard_activatable": True, "pointer_activatable": True, "action_hint": "submit"},
            },
        ],
        "edges": [
            {"rel": "labels", "src": "n4", "dst": "n5"},
            {"rel": "focus_next", "src": "n5", "dst": "n6"},
        ],
    }


def _clean_behavior() -> dict:
    return {
        "schema_version": "ui-behavior/1",
        "provenance": "observed",
        "initial_state_id": "state:s0",
        "states": {
            "state:s0": {"flags": {"dirty": False, "loading": False, "empty": False, "error": False, "offline": False}},
            "state:s1": {"flags": {"dirty": False, "loading": False, "empty": False, "error": False, "offline": False}},
        },
        "outcomes": {
            "out:ordered": {"kind": "goal", "description": "Order placed"},
        },
        "transitions": [
            {
                "id": "tr:submit",
                "from_state": "state:s0",
                "to_state": "state:s1",
                "control_id": "n6",
                "action": "submit",
                "idempotent": True,
                "irreversible": True,
                "confirmation_required": True,
                "outcomes": ["out:ordered"],
                "observed_delta": {"route_changed": True, "dom_changed": True, "aria_changed": True, "focus_before": "n6", "focus_after": "n10"},
                "provenance": "observed",
            },
        ],
    }


def _clean_intents() -> dict:
    return {
        "schema_version": "ui-intents/1",
        "provenance": "declared",
        "intentions": [
            {
                "id": "intent:buy",
                "actor": "shopper",
                "goal": "Place an order",
                "safety_class": "irreversible",
                "target_outcomes": ["out:ordered"],
                "max_steps": 3,
            },
        ],
        "journeys": [
            {
                "id": "journey:buy",
                "realizes_intent": "intent:buy",
                "entry_state": "state:s0",
                "steps": [
                    {
                        "id": "step:root",
                        "touchpoint": {"role": "main", "name": "Checkout"},
                        "next": [{"to": "step:submit", "kind": "happy"}],
                    },
                    {
                        "id": "step:submit",
                        "parent_step_id": "step:root",
                        "touchpoint": {"role": "button", "name": "Place order", "region": "Checkout"},
                    },
                ],
            },
        ],
    }


class UIOntologyAndClosureTests(unittest.TestCase):
    def test_ui_ontology_validates_with_exact_shape(self):
        ui_ont = ui_model.load_ui_ontology()
        self.assertEqual(ui_model.validate_ui_ontology(ui_ont), [])
        self.assertEqual(ui_ont["stats"], {"classes": 13, "relations": 21, "property_chains": 5, "disjoint_groups": 3})

        tbox = ui_ont["tbox_engine"]
        self.assertTrue(tbox.is_subkind("UIControl", "UINode"))
        self.assertTrue(tbox.is_subkind("UIControl", "UIEntity"))
        self.assertTrue(tbox.are_disjoint("UIControl", "UIRegion"))
        self.assertTrue(tbox.are_disjoint("UIEntity", "Rule"))
        self.assertTrue(tbox.relation_allows("uses_touchpoint", "JourneyStep", "UIControl"))
        self.assertFalse(tbox.relation_allows("triggers", "UIRegion", "UITransition"))

    def test_tbox_abox_rejects_algebra_violations(self):
        ui_ont = ui_model.load_ui_ontology()
        tbox = ui_ont["tbox"]
        members = {
            "UISurface": {"n0"}, "UIControl": {"c1", "c2"},
            "UIState": {"s0", "s1"}, "UITransition": {"t1", "t2"},
            "UIOutcome": {"o1"}, "Rule": {"color-contrast"},
        }
        bad_triples = [
            ("n0", "contains", "n0"),                 # irreflexive
            ("c1", "focus_next", "c2"),
            ("c2", "focus_next", "c1"),
            ("t1", "inverse_of", "t2"),               # missing symmetric edge
            ("t1", "transitions_from", "s0"),
            ("t1", "transitions_from", "s1"),         # functional violation
            ("c1", "triggers", "s0"),                 # range violation
        ]
        errs, _ = ontology.validate_tbox_and_abox(
            tbox["classes"], tbox["relations"], tbox["property_chains"],
            members, bad_triples,
            allowed_roles={"root", "tree", "behavior", "journey", "bridge"},
        )
        joined = "\n".join(errs)
        for needle in ("irreflexive", "symmetric", "functional", "range violation"):
            self.assertIn(needle, joined, joined)

    def test_multi_hop_fixpoint_closure_derives_journey_outcome(self):
        ui_ont = ui_model.load_ui_ontology()
        abox = ui_model.build_ui_abox(ui_ont, [_clean_snapshot()], _clean_behavior(), _clean_intents())
        self.assertEqual(abox["validation_errors"], [])
        closure = abox["closure"]
        self.assertFalse(closure["truncated"])
        derived_facts = {tuple(d["fact"]): d for d in closure["derived"]}

        self.assertIn(("uses_touchpoint", "journey:buy::step:root", "state:s0::n6"), derived_facts)
        self.assertIn(("exercises_transition", "journey:buy::step:submit", "tr:submit"), derived_facts)
        self.assertIn(("produces_outcome", "journey:buy::step:submit", "out:ordered"), derived_facts)
        self.assertIn(("achieves_outcome", "journey:buy", "out:ordered"), derived_facts)
        self.assertIn(("contains", "state:s0::n0", "state:s0::n6"), derived_facts)
        self.assertEqual(derived_facts[("achieves_outcome", "journey:buy", "out:ordered")]["rule"], "journey-achieves-outcome")

    def test_wai_aria_cross_kind_relations_and_abstract_enforcement(self):
        ui_ont = ui_model.load_ui_ontology()
        snap = _clean_snapshot()
        snap["nodes"].extend([
            {
                "id": "n_tablist", "kind": "UIRegion", "parent_id": "n1", "order": 7,
                "semantics": {"role": "tablist", "name": "Sections", "states": {}},
                "visual": {"rect": [24, 260, 300, 40], "visible": True}, "affordance": {},
            },
            {
                "id": "n_tab1", "kind": "UIControl", "parent_id": "n_tablist", "order": 8,
                "semantics": {"role": "tab", "name": "Details", "visible_text": "Details", "states": {}},
                "visual": {"rect": [24, 260, 100, 40], "visible": True, "looks_like_control": True},
                "affordance": {"focusable": True},
            },
            {
                "id": "n_panel1", "kind": "UIRegion", "parent_id": "n1", "order": 9,
                "semantics": {"role": "tabpanel", "name": "Details", "states": {}},
                "visual": {"rect": [24, 310, 400, 120], "visible": True},
                "affordance": {"focusable": True, "tab_index": 0},
            },
            {
                "id": "n_toolbar", "kind": "UIRegion", "parent_id": "n1", "order": 10,
                "semantics": {"role": "toolbar", "name": "Actions", "states": {}},
                "visual": {"rect": [24, 440, 300, 40], "visible": True}, "affordance": {},
            },
            {
                "id": "n_prog", "kind": "UIContent", "parent_id": "n1", "order": 11,
                "semantics": {"role": "progressbar", "name": "Loading", "states": {}},
                "visual": {"rect": [24, 490, 200, 16], "visible": True}, "affordance": {},
            },
        ])
        snap["edges"].extend([
            {"rel": "labels", "src": "n_tab1", "dst": "n_panel1"},
            {"rel": "describes", "src": "n_panel1", "dst": "n5"},
            {"rel": "controls", "src": "n_toolbar", "dst": "n_panel1"},
            {"rel": "focus_next", "src": "n_tab1", "dst": "n_panel1"},
        ])
        abox = ui_model.build_ui_abox(ui_ont, [snap])
        self.assertEqual(abox["validation_errors"], [])
        self.assertIn("tablist", ui_ont["vocabularies"]["node_roles"]["region"])
        self.assertIn("progressbar", ui_ont["vocabularies"]["node_roles"]["content"])

        # Strict triggers invariant & abstract UIEntity/UINode guard remain enforced.
        tbox = ui_ont["tbox"]
        errs, _ = ontology.validate_tbox_and_abox(
            tbox["classes"], tbox["relations"], tbox["property_chains"],
            {"UINode": {"ghost"}, "UIRegion": {"r1"}, "UITransition": {"t1"}},
            [("r1", "triggers", "t1")],
            allowed_roles={"root", "tree", "behavior", "journey", "bridge"},
            disjoint_groups=tbox["disjoint_groups"],
            direct_members={"UINode": {"ghost"}, "UIRegion": {"r1"}, "UITransition": {"t1"}},
        )
        joined = "\n".join(errs)
        self.assertIn("triggers", joined)
        self.assertIn("abstract tbox class 'UINode'", joined)


class DeductiveProverTests(unittest.TestCase):
    def test_clean_model_has_zero_findings(self):
        report = ui_model.audit_ui_model([_clean_snapshot()], _clean_behavior(), _clean_intents())
        self.assertTrue(report["ontology_validation"]["ok"], report["ontology_validation"]["errors"])
        self.assertEqual(report["findings"], [])
        self.assertEqual(report["counts"]["FAIL"], 0)
        self.assertEqual(report["counts"]["REVIEW"], 0)
        self.assertFalse(report["epistemic"]["can_certify_pass"])

    def test_saved_gaps_are_state_specific_and_do_not_erase_observed_faults(self):
        partial = _clean_snapshot()
        partial["caveats"] = ["scripts", "limit", "scripts"]
        partial["nodes"][1]["semantics"]["role"] = "group"
        partial["nodes"][-1]["semantics"]["name"] = "Cancel order"
        partial["nodes"][-2]["semantics"]["name"] = ""
        other = _clean_snapshot(state_id="state:other")
        other["nodes"][-2]["semantics"]["name"] = ""
        report = ui_model.audit_ui_model([partial, other], adopted_rules=ui_model.UI_MODEL_RULES)
        ui_model.require_valid_audit(report)
        self.assertFalse(report["counts"]["complete"])
        self.assertEqual(report["counts"]["UNKNOWN"], 2)
        self.assertEqual(
            {(f["state"], f["reason"]) for f in report["findings"] if f["status"] == "UNKNOWN"},
            {("state:s0", "scripts"), ("state:s0", "limit")},
        )
        statuses = {(f["state"], f["audit"]): f["status"] for f in report["findings"]}
        self.assertEqual(statuses["state:s0", "landmark-orphan"], "REVIEW")
        self.assertEqual(statuses["state:s0", "missing-accessible-name"], "REVIEW")
        self.assertEqual(statuses["state:s0", "label-name-mismatch"], "FAIL")
        self.assertEqual(statuses["state:other", "missing-accessible-name"], "FAIL")

    def test_unsettled_state_cannot_prove_absence_but_keeps_observed_contradictions(self):
        pending, ready = _clean_snapshot(), _clean_snapshot(state_id="state:s1")
        pending["caveats"] = ["unsettled"]
        for snap in (pending, ready):
            snap["nodes"][1]["semantics"]["role"] = "group"
            snap["nodes"][2]["semantics"]["role"] = "text"
            snap["nodes"][-2]["semantics"]["name"] = ""
            snap["nodes"][-1]["semantics"]["name"] = "Cancel order"
            snap["nodes"][-1]["visual"].update(looks_like_control=False, pointer_affordance=False)
            snap["edges"] = []
        behavior = _clean_behavior()
        behavior["transitions"] = []
        behavior["probed_controls"] = ["state:s0::n6", "state:s1::n6"]
        report = ui_model.audit_ui_model([pending, ready], behavior, adopted_rules=ui_model.UI_MODEL_RULES)
        ui_model.require_valid_audit(report)
        self.assertFalse(report["counts"]["complete"])
        self.assertEqual([(f["state"], f["reason"]) for f in report["findings"] if f["status"] == "UNKNOWN"],
                         [("state:s0", "unsettled")])
        rows = {(f["state"], f["audit"]): f for f in report["findings"]}
        for audit in ("landmark-orphan", "visual-heading-mismatch", "missing-accessible-name",
                      "unlabelled-input", "missing-signifier", "dead-control"):
            self.assertEqual(rows["state:s0", audit]["status"], "REVIEW")
            self.assertEqual(rows["state:s0", audit]["unless"], ["unsettled"])
            self.assertEqual(rows["state:s1", audit]["status"], "FAIL")
        self.assertEqual(rows["state:s0", "label-name-mismatch"]["status"], "FAIL")

    def test_incomplete_tree_does_not_prove_absence_or_enter_comparison_frontier(self):
        partial = _clean_snapshot()
        partial["caveats"] = ["limit"]
        intents = _clean_intents()
        intents["journeys"][0]["steps"][1]["touchpoint"]["name"] = "Review purchase"
        graph = _clean_behavior()
        graph["transitions"] = []
        graph["probed_controls"] = ["state:s0::n6"]
        report = ui_model.audit_ui_model([partial], graph, intents, adopted_rules=ui_model.UI_MODEL_RULES)
        ui_model.require_valid_audit(report)
        self.assertFalse(report["reachability"]["unreachable_intents"])
        self.assertEqual(report["counts"]["FAIL"], 0)
        self.assertEqual(
            {f["audit"] for f in report["findings"] if f["status"] == "REVIEW"},
            {"intent-unreachable", "unresolved-touchpoint", "dead-control"},
        )
        abox = ui_model.build_ui_abox(ui_model.load_ui_ontology(), [partial], graph, intents, report["findings"])
        self.assertFalse(any(rel == "violates_rule" for _, rel, _ in abox["triples"]))
        page = {
            "counts": dict(text_runs=4, text_unmeasured=0, text_skipped=0, targets=2, targets_unmeasured=0, complete=True),
            "sampled_rules": {"color-contrast", "state-target-size"},
            "findings": [],
        }
        rows = []
        for label, snap in (("partial", partial), ("complete", _clean_snapshot())):
            audit = ui_model.audit_ui_model([snap], adopted_rules=ui_model.UI_MODEL_RULES)
            rows.append(compare._variant_row(label, label, page, audit, None))
        self.assertEqual(rows[0]["unknown_reasons"], ["limit"])
        self.assertEqual(compare._compute_pareto_frontier(rows), ["complete"])

    def test_inferred_gap_is_not_review_and_invalid_gap_is_rejected(self):
        snap = _clean_snapshot(provenance="inferred")
        snap["caveats"] = ["media"]
        report = ui_model.audit_ui_model([snap], adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertFalse(report["counts"]["complete"])
        self.assertEqual(report["findings"][0]["status"], "UNKNOWN")
        self.assertEqual(report["findings"][0]["disposition"], "unresolved")
        snap["caveats"] = "media"
        with self.assertRaisesRegex(ValueError, "snapshot.caveats"):
            ui_model.require_valid_audit(ui_model.audit_ui_model([snap], adopted_rules=ui_model.UI_MODEL_RULES))

    def test_all_cross_channel_snapshot_provers(self):
        snap = _clean_snapshot()
        # Drop landmarks to trigger landmark-orphan
        snap["nodes"][1]["semantics"]["role"] = "group"
        # Fake clickable content
        snap["nodes"].append({
            "id": "n_fake", "kind": "UIContent", "parent_id": "n1", "order": 7,
            "semantics": {"role": "text", "name": "", "visible_text": "Click me", "states": {}},
            "visual": {"rect": [24, 260, 100, 32], "visible": True, "pointer_affordance": True, "font_px": 16, "font_weight": 400},
            "affordance": {},
        })
        # Visual heading div
        snap["nodes"].append({
            "id": "n_hfake", "kind": "UIContent", "parent_id": "n1", "order": 8,
            "semantics": {"role": "text", "name": "", "visible_text": "Billing details", "states": {}},
            "visual": {"rect": [24, 300, 300, 36], "visible": True, "font_px": 28, "font_weight": 700},
            "affordance": {},
        })
        # Unnamed button with missing signifier
        snap["nodes"].append({
            "id": "n_noname", "kind": "UIControl", "parent_id": "n1", "order": 9,
            "semantics": {"role": "button", "name": "", "visible_text": "", "states": {"disabled": False}},
            "visual": {"rect": [24, 350, 32, 32], "visible": True, "looks_like_control": False, "pointer_affordance": False},
            "affordance": {"focusable": True},
        })
        # Label-in-name mismatch
        snap["nodes"].append({
            "id": "n_mismatch", "kind": "UIControl", "parent_id": "n1", "order": 10,
            "semantics": {"role": "button", "name": "Execute checkout", "visible_text": "Pay now", "states": {"disabled": False}},
            "visual": {"rect": [24, 390, 120, 40], "visible": True, "looks_like_control": True},
            "affordance": {"focusable": True},
        })
        # Unlabelled input
        snap["nodes"].append({
            "id": "n_inp", "kind": "UIControl", "parent_id": "n1", "order": 11,
            "semantics": {"role": "textbox", "name": "", "visible_text": "", "states": {"disabled": False}},
            "visual": {"rect": [24, 440, 200, 36], "visible": True, "looks_like_control": True},
            "affordance": {"focusable": True},
        })
        # Non-dialog overlay + active modal focus escape
        snap["nodes"].append({
            "id": "n_ov", "kind": "UIRegion", "parent_id": "n0", "order": 12,
            "semantics": {"role": "group", "name": "Overlay", "states": {"modal": False}},
            "visual": {"rect": [100, 100, 800, 500], "visible": True, "is_overlay": True},
            "affordance": {},
        })
        snap["active_modal_id"] = "n_ov"
        snap["nodes"].append({
            "id": "n_mbtn", "kind": "UIControl", "parent_id": "n_ov", "order": 13,
            "semantics": {"role": "button", "name": "Close", "visible_text": "Close", "states": {}},
            "visual": {"rect": [120, 120, 80, 36], "visible": True, "looks_like_control": True},
            "affordance": {"focusable": True},
        })
        snap["edges"].append({"rel": "focus_next", "src": "n_mbtn", "dst": "n6"})
        # Opaque unexposed canvas
        snap["nodes"].append({
            "id": "n_canvas", "kind": "UISurface", "parent_id": "n1", "order": 14,
            "semantics": {"role": "canvas", "name": "", "states": {}},
            "visual": {"rect": [24, 500, 400, 200], "visible": True, "opaque_canvas": True},
            "affordance": {},
        })
        # Ambiguous sibling controls
        for cid in ("n_del1", "n_del2"):
            snap["nodes"].append({
                "id": cid, "kind": "UIControl", "parent_id": "n1", "order": 15,
                "semantics": {"role": "button", "name": "Delete", "visible_text": "Delete", "states": {}},
                "visual": {"rect": [24, 720, 80, 32], "visible": True, "looks_like_control": True},
                "affordance": {"focusable": True},
            })

        report = ui_model.audit_ui_model([snap])
        audits = {f["audit"] for f in report["findings"]}
        expected = {
            "fake-control", "missing-signifier", "visual-heading-mismatch", "landmark-orphan",
            "missing-accessible-name", "label-name-mismatch", "unlabelled-input",
            "overlay-dialog-mismatch", "modal-focus-escape", "unexposed-canvas",
            "ambiguous-sibling-controls",
        }
        self.assertTrue(expected <= audits, f"Missing audits: {expected - audits}")
        self.assertTrue(all(f["status"] == "FAIL" for f in report["findings"]))
        for f in report["findings"]:
            self.assertEqual(f["disposition"], "violation")
            self.assertIn(f["observed"], f["disposition_reason"])

    def test_all_behavior_and_intent_provers(self):
        s0 = _clean_snapshot(state_id="state:s0")
        s_err = _clean_snapshot(state_id="state:err")
        s_load = _clean_snapshot(state_id="state:load")
        s_dead = _clean_snapshot(state_id="state:dead")
        s0["active_modal_id"] = "n1"

        behavior = {
            "schema_version": "ui-behavior/1",
            "provenance": "observed",
            "initial_state_id": "state:s0",
            "states": {
                "state:s0": {"flags": {"dirty": True, "error": False, "loading": False}},
                "state:err": {"flags": {"dirty": False, "error": True, "loading": False}},
                "state:load": {"flags": {"dirty": False, "error": False, "loading": True}},
                "state:dead": {"flags": {"dirty": False, "error": False, "loading": False}},
            },
            "outcomes": {
                "out:goal": {"kind": "goal", "description": "Done"},
                "out:unreachable": {"kind": "goal", "description": "Never reached"},
            },
            "probed_controls": ["state:s0::n5"],
            "transitions": [
                {
                    "id": "tr:destr", "from_state": "state:s0", "to_state": "state:err",
                    "control_id": "n6", "action": "click", "destructive": True,
                    "observed_delta": {"dom_changed": True, "focus_before": "n6", "focus_after": None},
                    "outcomes": [],
                },
                {
                    "id": "tr:load", "from_state": "state:s0", "to_state": "state:load",
                    "action": "system", "observed_delta": {"dom_changed": True},
                    "outcomes": [],
                },
                {
                    "id": "tr:bad-submit", "from_state": "state:load", "to_state": "state:dead",
                    "action": "submit", "idempotent": False,
                    "outcomes": [],
                },
                {
                    "id": "tr:noop", "from_state": "state:dead", "to_state": "state:dead",
                    "control_id": "n6", "action": "click",
                    "observed_delta": {"dom_changed": False, "route_changed": False, "aria_changed": False},
                    "outcomes": [],
                },
            ],
        }
        intents = {
            "schema_version": "ui-intents/1",
            "provenance": "declared",
            "intentions": [{
                "id": "intent:unreach", "actor": "user", "goal": "Reach impossible goal",
                "safety_class": "benign", "target_outcomes": ["out:unreachable"], "max_steps": 1,
            }],
            "journeys": [{
                "id": "journey:err", "realizes_intent": "intent:unreach", "entry_state": "state:s0",
                "steps": [
                    {"id": "a", "touchpoint": {"role": "button", "name": "Place order"}, "next": [{"to": "b", "kind": "error"}]},
                    {"id": "b", "touchpoint": {"role": "button", "name": "Nonexistent ghost"}},
                ],
            }],
        }
        report = ui_model.audit_ui_model([s0, s_err, s_load, s_dead], behavior, intents)
        audits = {f["audit"] for f in report["findings"]}
        expected = {
            "state-desync-error", "state-desync-loading",
            "destructive-unguarded", "dirty-exit-unguarded", "non-idempotent-submit",
            "focus-drop-on-transition", "error-dead-end",
            "dead-control", "intent-unreachable", "error-step-no-recovery",
            "unresolved-touchpoint",
        }
        self.assertTrue(expected <= audits, f"Missing audits: {expected - audits}")

    def test_dead_controls_require_visible_enabled_actions(self):
        snap = _clean_snapshot()
        hidden, inactive = snap["nodes"][-2:]
        hidden.pop("visual")
        hidden["semantics"]["states"]["hidden"] = True
        inactive["semantics"]["states"]["disabled"] = True
        behavior = _clean_behavior()
        behavior["transitions"] = []
        behavior["probed_controls"] = ["state:s0::n5", "state:s0::n6"]
        report = ui_model.audit_ui_model([snap], behavior, adopted_rules=ui_model.UI_MODEL_RULES)
        ui_model.require_valid_audit(report)
        self.assertEqual(report["findings"], [])

        inactive["semantics"]["states"].update(disabled=False, aria_disabled=True)
        report = ui_model.audit_ui_model([snap], behavior, adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertEqual(report["findings"], [])

        inactive["semantics"]["states"]["aria_disabled"] = False
        report = ui_model.audit_ui_model([snap], behavior, adopted_rules=ui_model.UI_MODEL_RULES)
        dead = [f["where"] for f in report["findings"] if f["audit"] == "dead-control"]
        self.assertEqual(dead, ["state:s0::n6"])

    def test_platform_disabled_does_not_require_web_state_fields(self):
        snap = _clean_snapshot(framework="flutter")
        button = snap["nodes"][-1]
        button["semantics"].update(name="", states={"disabled": True})
        button["visual"].update(looks_like_control=False, pointer_affordance=False)
        report = ui_model.audit_ui_model([snap], adopted_rules=ui_model.UI_MODEL_RULES)
        ui_model.require_valid_audit(report)
        self.assertEqual(report["findings"], [])

    def test_inferred_provenance_enforces_axiom_a11(self):
        snap = _clean_snapshot(provenance="inferred", framework="custom-wasm-dsl")
        snap["nodes"].append({
            "id": "n_bad", "kind": "UIControl", "parent_id": "n1", "order": 10,
            "semantics": {"role": "button", "name": "", "states": {}},
            "visual": {"visible": True},
            "affordance": {},
        })
        report = ui_model.audit_ui_model([snap])
        self.assertEqual(report["epistemic"]["authority"], "advisory")
        self.assertFalse(report["epistemic"]["can_certify_pass"])
        self.assertEqual(report["counts"]["FAIL"], 0)
        self.assertGreater(report["counts"]["REVIEW"], 0)
        self.assertTrue(all(f["status"] == "REVIEW" and f.get("inferred") for f in report["findings"]))
        for f in report["findings"]:
            self.assertEqual(f["disposition"], "unresolved")
            self.assertIn(f["observed"], f["disposition_reason"])


class BridgeAndAdversarialTests(unittest.TestCase):
    def test_multistate_dump_reloads_with_journey_and_provenance(self):
        snapshots = [_clean_snapshot(), _clean_snapshot(state_id="state:s1", provenance="inferred")]
        model = {"snapshots": snapshots, "behavior": _clean_behavior(), "intents": _clean_intents()}
        state = mcp_server.ServerState()
        with TemporaryDirectory() as tmp:
            path = Path(tmp) / "states.json"
            with redirect_stdout(StringIO()):
                self.assertEqual(cli.main(["ui", "--from", json.dumps(model), "--dump-snapshot", str(path), "--json"]), 0)
            out = StringIO()
            with redirect_stdout(out):
                self.assertEqual(cli.main(["ui", "--from", str(path), "--json"]), 0, out.getvalue())
            report = json.loads(out.getvalue())
            self.assertEqual(report["stats"]["snapshots"], 2)
            self.assertEqual(report["stats"]["journeys"], 1)
            self.assertIn("out:ordered", report["reachability"]["reachable_outcomes"])
            self.assertIn("inferred", report["epistemic"]["provenances"])
            for args in ({"snapshot_path": str(path)}, {"snapshot": model}, model):
                result, error = mcp_server.call_tool("audit_ui_model", args, state)
                self.assertFalse(error, result)
                self.assertEqual(result["reachability"], report["reachability"])
                self.assertEqual(result["stats"], report["stats"])
                self.assertNotIn("rules", result)
            single = {"snapshot": snapshots[1]}
            path.write_text(json.dumps(single), encoding="utf-8")
            for args in ({"snapshot_path": str(path)}, {"snapshot": single}):
                result, error = mcp_server.call_tool("audit_ui_model", args, state)
                self.assertFalse(error, result)
                self.assertEqual(result["epistemic"]["authority"], "advisory")

    def test_mcp_rejects_non_boolean_permissions_before_audit(self):
        state = mcp_server.ServerState()
        for key, value in (("live", "false"), ("explore", 1), ("allow_destructive", "false"), ("diagnose", None)):
            args = {"snapshot": _clean_snapshot(), "live": True, key: value}
            result, error = mcp_server.call_tool("audit_ui_model", args, state)
            self.assertTrue(error, result)
            self.assertIn(key, result["error"])

    def test_umlxx_round_trip(self):
        exported = ui_bridge.to_umlxx([_clean_snapshot()], _clean_behavior(), _clean_intents())
        self.assertEqual(exported["schema_version"], "umlxx-bridge/1")
        node_kinds = {n["kind"] for n in exported["nodes"]}
        self.assertTrue({"Control", "State", "Outcome", "UserJourney", "JourneyStep"} <= node_kinds)
        snaps, beh, intents = ui_bridge.from_umlxx(exported)
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["provenance"], "inferred")
        self.assertIsNotNone(beh)
        self.assertIsNotNone(intents)
        report = ui_model.audit_ui_model(snaps, beh, intents)
        self.assertTrue(report["ontology_validation"]["ok"], report["ontology_validation"]["errors"])

    def test_require_valid_audit_preserves_validation_errors(self):
        snap = _clean_snapshot()
        snap["root_id"] = "missing-root"
        snap["active_modal_id"] = "missing-dialog"
        report = ui_model.audit_ui_model([snap], adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertEqual(report["findings"], [])
        with self.assertRaises(ValueError) as caught:
            ui_model.require_valid_audit(report)
        self.assertIn("missing-root", str(caught.exception))
        self.assertIn("missing-dialog", str(caught.exception))

        with self.assertRaisesRegex(ValueError, "invalid UI audit"):
            ui_model.require_valid_audit({"ontology_validation": {"ok": True}, "epistemic": {"authority": "invalid"}})
        with self.assertRaisesRegex(ValueError, "bad triple"):
            ui_model.require_valid_audit({
                "ontology_validation": {"ok": False, "errors": ["bad triple"]},
                "epistemic": {"authority": "observed_partial"},
            })

    def test_malformed_ir_rejected_cleanly(self):
        bad_snap = _clean_snapshot()
        bad_snap["nodes"][1]["visual"]["rect"] = [0, 0, float("nan"), 100]
        self.assertTrue(any("visual.rect" in e for e in ui_model.validate_snapshot(bad_snap)))

        cyc_snap = _clean_snapshot()
        cyc_snap["nodes"][1]["parent_id"] = "n2"
        cyc_snap["nodes"][2]["parent_id"] = "n1"
        self.assertTrue(any("cycle" in e for e in ui_model.validate_snapshot(cyc_snap)))

        self_edge = _clean_snapshot()
        self_edge["edges"].append({"rel": "focus_next", "src": "n6", "dst": "n6"})
        self.assertTrue(any("self-edge" in e for e in ui_model.validate_snapshot(self_edge)))

        bad_beh = _clean_behavior()
        bad_beh["transitions"].append({
            "id": "tr:u1", "from_state": "state:s0", "to_state": "state:s1", "inverse_of": "tr:submit",
        })
        self.assertTrue(any("symmetry" in e for e in ui_model.validate_behavior(bad_beh)))


class CaptureIntegrityTests(unittest.TestCase):
    def setUp(self):
        folder = TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.page = Path(folder.name) / "state.html"

    def capture(self, html, **options):
        self.page.write_text(html, encoding="utf-8")
        wait, browser = test_browser.shared_chrome()
        return wait(ui_extract._extract_async(str(self.page), browser=browser, **options))

    def test_rejects_oversized_and_non_utf8_static_source(self):
        with self.page.open("wb") as stream:
            stream.truncate(pagecheck.HTML_LIMIT + 1)
        with self.assertRaisesRegex(ValueError, "the limit is"):
            ui_extract.extract_ui(self.page)
        self.page.write_bytes(b"<main>\xff</main>")
        with self.assertRaisesRegex(ValueError, "UTF-8"):
            ui_extract.extract_ui(self.page)

    def test_static_sheet_limits_and_scripts_recorded_before_digest(self):
        count, _, size = pagecheck._LIMITS["stylesheet"]
        links = []
        for i in range(count + 1):
            self.page.with_name(f"{i}.css").write_text(f"#item{i}{{display:none}}", encoding="utf-8")
            links.append(f'<link rel="stylesheet" href="{i}.css">')
        nodes = "".join(f'<p id="item{i}">Item</p>' for i in range(count + 1))
        snaps, _ = self.capture("".join(links) + f"<main>{nodes}</main>")
        self.assertIn("styles", snaps[0]["caveats"])
        self.assertEqual(sum(n["kind"] == "UIContent" for n in snaps[0]["nodes"]), 1)

        with self.page.with_name("big.css").open("wb") as stream:
            stream.write(b"button{display:none}")
            stream.truncate(size + 1)
        snaps, _ = self.capture("""
            <link rel="stylesheet" href="big.css">
            <script type="module">document.querySelector("button").remove()</script>
            <main><button>Still present</button></main>""")
        snap = snaps[0]
        self.assertTrue({"styles", "scripts"} <= set(snap["caveats"]))
        self.assertTrue(any(n["kind"] == "UIControl" and n["visual"]["visible"] for n in snap["nodes"]))
        body = {k: v for k, v in snap.items() if k != "capture_digest"}
        expected = hashlib.sha256(json.dumps(body, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
        self.assertEqual(snap["capture_digest"], "sha256:" + expected)

    def test_ui_anchors_follow_named_fields_and_full_text_not_replacements(self):
        prefix = "Read " * 50
        before, _ = self.capture(f"""<main>
            <input name="private-field" value="private-value">
            <div style="cursor:pointer">{prefix}more</div>
            <button>Other action</button></main>""")
        report = ui_model.audit_ui_model(before, adopted_rules=ui_model.UI_MODEL_RULES)
        failures = {f["audit"]: f for f in report["findings"] if f["status"] == "FAIL"}
        field = failures["unlabelled-input"]["anchor"]
        text = failures["fake-control"]["anchor"]
        self.assertRegex(field, r"^[0-9a-f]{64}$")
        self.assertRegex(text, r"^[0-9a-f]{64}$")
        captured = ui_model._node_anchors(json.loads(json.dumps(before)))
        self.assertEqual(captured[failures["unlabelled-input"]["entity_id"]], field)
        self.assertEqual(captured[failures["fake-control"]["entity_id"]], text)
        other, = set(captured.values()) - {field, text}
        self.assertNotIn(other, json.dumps(report))
        self.assertNotIn("private-", json.dumps(before))
        self.assertNotIn("private-", json.dumps(report))

        after, _ = self.capture(f"""<main>
            <button>Other action</button><div>{prefix}more</div>
            <input name="private-field" aria-label="Contact" value="new"></main>""")
        unnamed = {}
        identities = ui_model._node_anchors(after, unnamed=unnamed)
        self.assertEqual(set(unnamed.values()), {field})
        self.assertEqual({value for key, value in identities.items() if key not in unnamed}, {text, other})
        replaced, _ = self.capture(f"""<main>
            <input name="different" value="private-value">
            <div>{prefix}less</div><button>Other action</button></main>""")
        self.assertEqual(set(ui_model._node_anchors(replaced).values()) & {field, text}, set())

    def test_control_identity_requires_observed_unambiguous_evidence(self):
        snaps, _ = self.capture("""<main>
            <label>Contact<input></label><span id="address">Address</span>
            <input aria-labelledby="address"><button data-testid="private-action"></button>
            <div id="draft" contenteditable>Draft</div><input aria-labelledby="draft"></main>""")
        snap, = snaps
        controls = [f"{snap['state_id']}::{n['id']}" for n in snap["nodes"] if n["kind"] == "UIControl"]
        self.assertEqual(set(ui_model._node_anchors(snaps)).intersection(controls), set(controls[:3]))
        self.assertNotIn("private-action", json.dumps(snaps))
        self.assertFalse(ui_model._node_anchors([snap, snap]))
        self.assertFalse(ui_model._node_anchors([{**snap, "provenance": "inferred"}]))
        self.assertFalse(ui_model._node_anchors([{**snap, "framework": "flutter"}]))

    def test_ambiguous_or_value_only_nodes_have_no_repair_anchor(self):
        snaps, _ = self.capture("""<main>
            <div hidden id="dup"></div><input id="dup" name="otherwise-unique">
            <button aria-label="Wrong">Save now</button><button>Save   now</button>
            <input placeholder="Example" value="entered"><input type="submit" value="Send">
            <textarea>Draft</textarea><div contenteditable><span>Editable</span></div>
            <button id="stable">Continue</button></main>""")
        snap, = snaps
        stable = next(n for n in snap["nodes"] if n["selector"] == "#stable")
        self.assertEqual(set(ui_model._node_anchors(snaps)), {f"{snap['state_id']}::{stable['id']}"})
        report = ui_model.audit_ui_model(snaps, adopted_rules=ui_model.UI_MODEL_RULES)
        mismatch = next(f for f in report["findings"] if f["audit"] == "label-name-mismatch")
        self.assertNotIn("anchor", mismatch)
        self.assertFalse(any("anchor" in f for f in report["findings"] if f["status"] != "FAIL"))

    def test_ui_identity_binds_existing_names_interactions_and_record_context(self):
        html = """<main>
            <button id="label" aria-label="Open document">Open</button>
            <span id="caption">Work email</span><input id="field" aria-labelledby="caption">
            <a id="link" href="invoice.html?private=123">Invoice</a>
            <form action="save.html"><button id="save">Save</button></form>
            <article><h2>Record one</h2><button id="edit">Edit</button></article>
            <button id="inactive">Submit</button>
            <button id="disabled">Notify</button>
            <button id="role">Close</button>
            <button id="kept">Print</button></main>"""

        def actions(body):
            snaps, _ = self.capture(body)
            anchors = ui_model._node_anchors(snaps)
            return {n["selector"]: anchors.get(f"state:initial::{n['id']}") for n in snaps[0]["nodes"]
                    if n["kind"] == "UIControl"}

        before = actions(html)
        self.assertTrue(all(before.values()))
        after = actions(html.replace("Open document", "Open account").replace("Work email", "Personal email")
                        .replace("private=123", "private=456").replace("save.html", "delete.html")
                        .replace("Record one", "Record two").replace('id="inactive"', 'id="inactive" inert')
                        .replace('id="disabled"', 'id="disabled" aria-disabled="true"')
                        .replace('id="role"', 'id="role" role="presentation"')
                        .replace('id="kept"', 'id="kept" style="color:navy"'))
        self.assertEqual([key for key, value in before.items() if value == after.get(key)], ["#kept"])

    def test_only_truly_omitted_ui_nodes_trigger_the_limit(self):
        # Root + main + simple visible text nodes. Neither trailing wrapper emits a node.
        items = '<span class="item">Row </span>' * (ui_extract._MAX_NODES - 2)
        for extra in ("", "<button>Beyond the limit</button>"):
            with self.subTest(extra=extra):
                snaps, _ = self.capture(f"<main>{items}{extra}<div><br></div></main>")
                self.assertEqual(len(snaps[0]["nodes"]), ui_extract._MAX_NODES)
                report = ui_model.audit_ui_model(snaps, adopted_rules=ui_model.UI_MODEL_RULES)
                ui_model.require_valid_audit(report)
                self.assertEqual(report["counts"]["complete"], not extra)
                reasons = [f["reason"] for f in report["findings"] if f["status"] == "UNKNOWN"]
                self.assertEqual(reasons, ["limit"] if extra else [])

    def test_visible_frame_is_omitted_but_hidden_frame_and_json_are_not_gaps(self):
        html = """<script type="application/ld+json">{}</script>
            <main><iframe hidden srcdoc="<button>Only action</button>"></iframe></main>"""
        hidden, _ = self.capture(html)
        self.assertTrue(ui_model.audit_ui_model(hidden, adopted_rules=ui_model.UI_MODEL_RULES)["counts"]["complete"])
        shown, _ = self.capture(html.replace(" hidden", ""))
        self.assertFalse(any(n["kind"] == "UIControl" for n in shown[0]["nodes"]))
        report = ui_model.audit_ui_model(shown, adopted_rules=ui_model.UI_MODEL_RULES)
        ui_model.require_valid_audit(report)
        self.assertFalse(report["counts"]["complete"])
        self.assertTrue(any(f["status"] == "UNKNOWN" and f["reason"] == "media" for f in report["findings"]))

    def test_exploration_recovers_from_failed_navigation_without_recording_it(self):
        self.page.with_name("data.json").write_text("{}", encoding="utf-8")
        self.page.with_name("next.html").write_text(
            "<title>Next</title><main><button>Delete account</button></main>", encoding="utf-8",
        )
        # If clicked, either direct off-site link would cancel navigation and
        # appear to be a no-op control instead of remaining unexplored.
        html = """<title>Home</title><main>
            <a id="away" href="https://outside.invalid/" onclick="return false">Outside</a>
            <a id="bad" href="https://[" onclick="return false">Malformed</a>
            <a id="missing" href="missing.html">Missing page</a>
            <button id="script" onclick="location.href='https://outside.invalid/other'">Other page</button>
            <a id="api" href="data.json">Data</a>
            <a id="details" href="next.html">Details</a>
        </main>"""
        snaps, graph = self.capture(html, live=True, explore=True, max_states=3)
        self.assertEqual([s["title"] for s in snaps], ["Home", "Next"])
        self.assertTrue(graph["states"]["state:initial"]["unexpanded"])
        self.assertTrue(graph["states"][snaps[1]["state_id"]]["unexpanded"])
        report = ui_model.audit_ui_model(snaps, graph, adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertFalse(any(f["audit"] in {"dead-control", "journey-dead-end"} for f in report["findings"]))
        details = next(n["id"] for n in snaps[0]["nodes"] if n["selector"] == "#details")
        self.assertEqual(graph["probed_controls"], [f"state:initial::{details}"])
        self.assertEqual(
            [(t["control_id"], t["from_state"], t["to_state"]) for t in graph["transitions"]],
            [(details, "state:initial", snaps[1]["state_id"])],
        )
        # Enabling exploration must not make an explicitly requested bad navigation optional.
        with self.assertRaisesRegex(ValueError, "main document"):
            self.capture(html, live=True, explore=True, steps=[{"name": "data", "click": "#api"}])

    def test_declared_unavailability_keeps_focus_and_label_checks_without_probing(self):
        snaps, graph = self.capture("""<main><fieldset disabled>
            <legend><button id="preview" onclick="this.disabled=true; this.closest('fieldset').disabled=false;
              document.getElementById('save').focus()">Preview</button></legend>
            <div role="dialog" aria-modal="true">
              <button id="save" aria-disabled="true" aria-label="Confirm"
                      style="border:0;background:none;cursor:default">Save</button>
            </div>
            <div aria-disabled="TRUE">
              <input id="field">
              <button>Inspect</button><button>Inspect</button>
            </div>
            <div inert><button id="inert"></button></div>
            </fieldset></main>""", live=True, explore=True, max_states=3)
        before, after = snaps
        preview = next(n["id"] for n in before["nodes"] if n["selector"] == "#preview")
        self.assertEqual(graph["probed_controls"], [f"{before['state_id']}::{preview}"])
        self.assertTrue(graph["states"][after["state_id"]]["unexpanded"])
        controls = {n["selector"]: n for n in after["nodes"] if n["kind"] == "UIControl"}
        save, field = controls["#save"], controls["#field"]
        self.assertEqual(graph["transitions"][0]["observed_delta"]["focus_after"], save["id"])
        for node in (save, field):
            self.assertFalse(node["semantics"]["states"]["disabled"])
            self.assertTrue(node["semantics"]["states"]["aria_disabled"])
            self.assertTrue(node["affordance"]["focusable"])
            self.assertIsNone(node["affordance"]["keyboard_activatable"])
            self.assertIsNone(node["affordance"]["pointer_activatable"])
        self.assertFalse(controls["#inert"]["affordance"]["focusable"])
        self.assertIn({"rel": "focus_next", "src": save["id"], "dst": field["id"]}, after["edges"])
        self.assertFalse(ui_model._node_anchors([after]))

        report = ui_model.audit_ui_model(snaps, graph, adopted_rules=ui_model.UI_MODEL_RULES)
        ui_model.require_valid_audit(report)
        findings = report["findings"]
        self.assertCountEqual(
            [(f["state"], f["audit"], f["status"]) for f in findings],
            [(after["state_id"], audit, "FAIL") for audit in (
                "missing-accessible-name", "unlabelled-input", "label-name-mismatch",
                "ambiguous-sibling-controls", "modal-focus-escape",
            )] + [(after["state_id"], "missing-signifier", "REVIEW")],
        )
        signifier = next(f for f in findings if f["audit"] == "missing-signifier")
        self.assertEqual(signifier["disposition"], "unresolved")
        self.assertIn("aria-disabled", signifier["observed"])
        self.assertFalse(any("anchor" in f for f in findings))

    def test_exploration_replays_independent_presses_and_keeps_real_noops(self):
        snaps, graph = self.capture("""<main>
            <button class="command" onclick="this.dataset.testid='moved'">No operation</button>
            <button class="command" aria-pressed="false">Motion</button>
            <button class="command">Delete account</button>
            <script>
              let last = -Infinity;
              document.querySelector('[aria-pressed]').onclick = function (event) {
                if (event.timeStamp - last < 500) return;
                last = event.timeStamp;
                this.ariaPressed = String(this.ariaPressed !== 'true');
              };
            </script></main>""", live=True, explore=True, max_states=3)
        first, pressed = snaps
        noop, motion, delete = [n["id"] for n in first["nodes"] if n["kind"] == "UIControl"]
        start, end = first["state_id"], pressed["state_id"]
        toggles = [t for t in graph["transitions"] if t["control_id"] == motion]
        self.assertEqual([(t["from_state"], t["to_state"]) for t in toggles], [(start, end), (end, start)])
        for tr in toggles:
            self.assertTrue(tr["observed_delta"]["aria_changed"])
            self.assertFalse(tr["observed_delta"]["dom_changed"])
        self.assertFalse(any(t["control_id"] == delete for t in graph["transitions"]))
        report = ui_model.audit_ui_model(snaps, graph, adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertCountEqual(
            [f["where"] for f in report["findings"] if f["audit"] == "dead-control"],
            [f"{start}::{noop}", f"{end}::{noop}"],
        )

    def test_exploration_distinguishes_private_fragment_routes_but_not_a_bare_hash(self):
        snaps, graph = self.capture("""<main>
            <a id="link" href="#/private-first">First</a>
            <button id="route" onclick="history.pushState(null, '', location.hash ? location.pathname : '#/private-second')">Switch</button>
            <a id="blank" href="#">Placeholder</a>
            </main>""", live=True, explore=True, max_states=4)
        home, first, second = [s["state_id"] for s in snaps]
        ids = {n["selector"]: n["id"] for n in snaps[0]["nodes"]}
        by_control = {(t["from_state"], t["control_id"]): t["to_state"] for t in graph["transitions"]}
        for source in (home, first, second):
            self.assertEqual(by_control[source, ids["#link"]], first)
            self.assertEqual(by_control[source, ids["#route"]], second if source == home else home)
            self.assertEqual(by_control[source, ids["#blank"]], home)
        for tr in graph["transitions"]:
            delta = tr["observed_delta"]
            self.assertEqual(delta["route_changed"], tr["from_state"] != tr["to_state"])
            self.assertFalse(delta["dom_changed"] or delta["aria_changed"] or delta["document_changed"])
        report = ui_model.audit_ui_model(snaps, graph, adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertEqual([f["where"] for f in report["findings"] if f["audit"] == "dead-control"],
                         [f"{home}::{ids['#blank']}"])
        self.assertNotIn("private-", json.dumps([snaps, graph, report]))

    def test_exploration_checks_intermediate_sources_before_replaying_clicks(self):
        # The same selector becomes destructive on reload. Clicking it again
        # would remove the evidence and reproduce the expected child tree.
        snaps, graph = self.capture("""<main>
            <button id="go" onclick="sessionStorage.used='yes'; this.remove(); more.hidden=false">Open</button>
            <button id="other">Other choice</button>
            <button id="more" hidden>Continue</button>
            <script>if (sessionStorage.used) go.textContent = 'Delete account';</script>
            </main>""", live=True, explore=True, max_states=4)
        home, child = snaps
        go = next(n["id"] for n in home["nodes"] if n["selector"] == "#go")
        self.assertEqual(graph["probed_controls"], [f"{home['state_id']}::{go}"])
        self.assertEqual([(t["from_state"], t["to_state"]) for t in graph["transitions"]],
                         [(home["state_id"], child["state_id"])])
        self.assertTrue(all(state["unexpanded"] for state in graph["states"].values()))
        report = ui_model.audit_ui_model(snaps, graph, adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertFalse(any(f["audit"] in {"dead-control", "journey-dead-end"} for f in report["findings"]))

    def test_exploration_abandons_a_replay_that_lands_on_another_fragment(self):
        snaps, graph = self.capture("""<main>
            <button id="go" onclick="location.hash = sessionStorage.used ? '/other' : '/first'; sessionStorage.used='yes'">Open</button>
            <button id="next" onclick="if (location.hash) this.remove()">Continue</button>
            </main>""", live=True, explore=True, max_states=4)
        home, first = [s["state_id"] for s in snaps]
        self.assertEqual([(t["from_state"], t["to_state"]) for t in graph["transitions"]],
                         [(home, first), (home, home)])
        self.assertTrue(graph["states"][first]["unexpanded"])
        self.assertFalse(any(key.startswith(first + "::") for key in graph["probed_controls"]))

    def test_exploration_rejects_a_changed_action_under_the_same_label(self):
        snaps, graph = self.capture("""<main>
            <button id="start" onclick="this.remove(); choices.hidden=false;
                if (sessionStorage.used) preview.setAttribute('onclick', 'this.remove()');
                sessionStorage.used='yes'">Start</button>
            <section id="choices" hidden>
              <button id="first" onclick="this.remove()">One</button>
              <button id="preview">Preview</button>
            </section></main>""", live=True, steps=[{"name": "ready", "click": "#start"}],
            explore=True, max_states=4)
        home, ready, child = [s["state_id"] for s in snaps]
        self.assertEqual([(t["from_state"], t["to_state"]) for t in graph["transitions"]],
                         [(home, ready), (ready, child)])
        self.assertTrue(graph["states"][ready]["unexpanded"])
        self.assertTrue(graph["states"][child]["unexpanded"])

    def test_exploration_separates_document_replacement_from_spa_focus_loss(self):
        self.page.with_name("next.html").write_text("<main><h1>Next</h1></main>", encoding="utf-8")
        snaps, graph = self.capture("""<main>
            <a id="reload" href="state.html">Start over</a>
            <a id="next" href="next.html">Next</a>
            <button id="prepare" onclick="this.hidden=true; choice.hidden=false; choice.focus()">Prepare</button>
            <button id="choice" hidden onclick="history.pushState({}, '', '?done'); this.remove()">Finish</button>
            </main>""", live=True, steps=[{"name": "ready", "click": "#prepare"}], explore=True, max_states=5)
        prepared, reload_page, navigate, spa = graph["transitions"]
        for tr, route_changed in ((reload_page, False), (navigate, True), (spa, True)):
            delta = tr["observed_delta"]
            self.assertEqual(delta["route_changed"], route_changed)
            self.assertEqual(delta["document_changed"], tr is not spa)
            self.assertIsNotNone(delta["focus_before"])
            self.assertIsNone(delta["focus_after"])
        report = ui_model.audit_ui_model(snaps, graph, adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertEqual([f["where"] for f in report["findings"] if f["audit"] == "focus-drop-on-transition"], [spa["id"]])
        self.assertRegex(report["stats"]["step_outcomes"][prepared["id"]], r"^[0-9a-f]{64}$")

    def test_exploration_preserves_text_changes_and_repeated_live_feedback(self):
        snaps, graph = self.capture(f"""<main>
            <button id="check" onclick="message.textContent=message.textContent.replace('old','new')">Check</button>
            <p id="message" role="alert">{'Details ' * 40}old</p>
            <button id="quiet" onclick="quietText.textContent='Same'">Quiet</button>
            <p id="quietText" aria-live="off">Same</p>
            <button id="search" onclick="field.focus()">Search</button><input id="field" aria-label="Term">
            </main>""", live=True, explore=True, max_states=3)
        initial, updated = snaps
        ids = {n["selector"]: n["id"] for n in initial["nodes"]}
        check, repeated = [t for t in graph["transitions"] if t["control_id"] == ids["#check"]]
        self.assertTrue(check["observed_delta"]["dom_changed"])
        self.assertFalse(repeated["observed_delta"]["dom_changed"])
        self.assertEqual((repeated["from_state"], repeated["to_state"]), (updated["state_id"], updated["state_id"]))
        self.assertEqual(repeated["observed_delta"]["live_announcements"][0]["role"], "alert")
        report = ui_model.audit_ui_model(snaps, graph, adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertCountEqual(
            [f["where"] for f in report["findings"] if f["audit"] == "dead-control"],
            [f"{s['state_id']}::{ids['#quiet']}" for s in snaps],
        )

    def test_scripted_stop_is_not_an_error_dead_end(self):
        snaps, graph = self.capture("""
            <main><button id="show" onclick="document.querySelector('section').hidden = false">Show details</button>
            <section hidden><p role="alert">Please retry</p><button>Retry</button></section></main>""",
            live=True, steps=[{"name": "details", "click": "#show"}],
        )
        self.assertTrue(graph["states"]["state:details"]["flags"]["error"])
        self.assertTrue(all(state["unexpanded"] for state in graph["states"].values()))
        report = ui_model.audit_ui_model(snaps, graph, adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertFalse(any(f["audit"] == "error-dead-end" for f in report["findings"]))

    def test_live_step_localizes_failed_dependency_and_omitted_frame(self):
        self.page.write_text("""
            <main><button id="show">Show widget</button>
              <iframe hidden srcdoc="<button>Inner</button>"></iframe></main>
            <script>
              document.querySelector("#show").onclick = () => {
                document.querySelector("iframe").hidden = false;
                const script = document.createElement("script");
                script.src = "missing.js";
                document.head.append(script);
              };
            </script>""", encoding="utf-8")
        steps = [{"name": "widget", "click": "#show"}]
        with self.assertRaisesRegex(ValueError, "live=True"):
            ui_extract.extract_ui(self.page, steps=steps)
        with self.assertRaisesRegex(ValueError, "not both"):
            ui_extract.extract_ui(self.page, live=True, steps=steps, steps_path="steps.yaml")
        snaps, behavior = ui_extract.extract_ui(self.page, live=True, steps=steps)
        report = ui_model.audit_ui_model(snaps, behavior, adopted_rules=ui_model.UI_MODEL_RULES)
        ui_model.require_valid_audit(report)
        self.assertEqual(
            {(f["state"], f["reason"]) for f in report["findings"] if f["status"] == "UNKNOWN"},
            {("state:widget", "scripts"), ("state:widget", "media")},
        )
        self.assertEqual(report["counts"]["FAIL"], 0, report["findings"])
        self.assertFalse(report["counts"]["complete"])


class ChromeExtractorCliAndMcpTests(unittest.TestCase):
    def test_chrome_extract_clean_shadow_dom_and_llm_flaws(self):
        with TemporaryDirectory() as tmp:
            clean = Path(tmp) / "clean.html"
            clean.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Clean</title></head>
<body>
  <main>
    <h1>Checkout</h1>
    <p>Subtotal $42.00</p>
    <label for="email">Email</label>
    <input id="email" type="email">
    <button type="submit">Place order</button>
    <fieldset disabled>
      <legend><button type="button">Edit details</button></legend>
      <button type="button" style="border:0;background:none;cursor:default">Apply changes</button>
    </fieldset>
    <button type="button" aria-disabled="true">Awaiting payment</button>
    <div id="host"><button tabindex="-1" id="slotted">Edit amount</button></div>
  </main>
  <script>
    const sr = document.getElementById('host').attachShadow({mode: 'open'});
    sr.innerHTML = '<button>Shadow Action</button><div aria-disabled="true"><slot></slot></div>';
  </script>
</body></html>""", encoding="utf-8")
            snaps, beh = ui_extract.extract_ui(str(clean), live=True)
            self.assertIsNotNone(beh)
            self.assertEqual(snaps[0]["provenance"], "observed")
            controls = {n["semantics"]["name"]: n for n in snaps[0]["nodes"] if n["kind"] == "UIControl"}
            self.assertIn("Shadow Action", controls)
            inherited = controls["Apply changes"]
            self.assertTrue(inherited["semantics"]["states"]["disabled"])
            for affordance in ("focusable", "keyboard_activatable", "pointer_activatable"):
                self.assertFalse(inherited["affordance"][affordance])
            self.assertTrue(controls["Awaiting payment"]["affordance"]["focusable"])
            candidates, _, _ = ui_extract._candidate_controls(snaps[0])
            probe_ids = {nid for nid, _ in candidates}
            self.assertIn(controls["Edit details"]["id"], probe_ids)
            self.assertNotIn(inherited["id"], probe_ids)
            self.assertNotIn(controls["Awaiting payment"]["id"], probe_ids)
            slotted = controls["Edit amount"]
            self.assertTrue(slotted["semantics"]["states"]["aria_disabled"])
            self.assertNotIn(slotted["id"], probe_ids)
            self.assertFalse(any(e["rel"] == "focus_next" and slotted["id"] in (e["src"], e["dst"]) for e in snaps[0]["edges"]))
            report = ui_model.audit_ui_model(snaps, beh)
            self.assertEqual(report["counts"]["FAIL"], 0, report["findings"])

            flawed = Path(tmp) / "flawed.html"
            flawed.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Flawed</title>
<style>
  .fake { cursor: pointer; display: inline-block; padding: 6px; }
  .hfake { font-size: 28px; font-weight: 700; }
</style></head>
<body>
  <div class="hfake">Section Title</div>
  <p>Ordinary paragraph copy for median size calculation.</p>
  <p>Second paragraph copy for median size calculation.</p>
  <div class="fake">Click here</div>
  <input type="text">
  <canvas width="300" height="200"></canvas>
  <button>Delete</button>
  <button>Delete</button>
</body></html>""", encoding="utf-8")
            fsnaps, _ = ui_extract.extract_ui(str(flawed))
            freport = ui_model.audit_ui_model(fsnaps)
            audits = {f["audit"] for f in freport["findings"]}
            for want in ("visual-heading-mismatch", "fake-control", "unexposed-canvas", "ambiguous-sibling-controls"):
                self.assertIn(want, audits, audits)

    def test_chrome_live_modal_focus_drop(self):
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "modal.html"
            page.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Modal</title></head>
<body>
  <main>
    <h1>Demo</h1>
    <button id="openBtn" type="button">Open</button>
    <div id="dlg" role="dialog" aria-modal="true" hidden>
      <button id="closeBtn" type="button">Close</button>
    </div>
  </main>
  <script>
    const openBtn = document.getElementById('openBtn');
    const closeBtn = document.getElementById('closeBtn');
    const dlg = document.getElementById('dlg');
    openBtn.onclick = () => { dlg.hidden = false; closeBtn.focus(); };
    closeBtn.onclick = () => { dlg.hidden = true; openBtn.blur(); };
  </script>
</body></html>""", encoding="utf-8")
            steps = Path(tmp) / "steps.yaml"
            steps.write_text(
                "- name: open\n  click: '#openBtn'\n"
                "- name: close\n  click: '#closeBtn'\n",
                encoding="utf-8",
            )
            snaps, beh = ui_extract.extract_ui(str(page), live=True, steps_path=steps)
            self.assertEqual(len(snaps), 3)
            self.assertEqual(len(beh["transitions"]), 2)
            report = ui_model.audit_ui_model(snaps, beh)
            audits = {f["audit"] for f in report["findings"]}
            self.assertIn("focus-drop-on-transition", audits, report["findings"])

    def test_chrome_extract_wai_aria_tabs_scroll_region_and_progress(self):
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "tabs.html"
            page.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Tabs</title></head>
<body>
  <main>
    <h1>Details</h1>
    <div role="tablist" aria-label="Views">
      <button id="t1" role="tab" type="button" aria-controls="p1" aria-selected="true">Summary</button>
    </div>
    <div id="p1" role="tabpanel" aria-labelledby="t1" tabindex="0">Panel body</div>
    <progress value="50" max="100" aria-label="Progress"></progress>
  </main>
</body></html>""", encoding="utf-8")
            snaps, _ = ui_extract.extract_ui(str(page))
            report = ui_model.audit_ui_model(snaps)
            self.assertTrue(report["ontology_validation"]["ok"], report["ontology_validation"]["errors"])
            edges = snaps[0]["edges"]
            nodes = {n["id"]: n for n in snaps[0]["nodes"]}
            self.assertTrue(any(e["rel"] == "labels" and nodes[e["src"]]["semantics"]["role"] == "tab" and nodes[e["dst"]]["semantics"]["role"] == "tabpanel" for e in edges))
            self.assertTrue(any(e["rel"] == "focus_next" and nodes[e["dst"]]["semantics"]["role"] == "tabpanel" for e in edges))
            self.assertTrue(any(n["semantics"]["role"] == "progressbar" for n in nodes.values()))

    def test_cli_and_mcp_ui_endpoints(self):
        # CLI ontology --ui --check
        out = StringIO()
        with redirect_stdout(out):
            code = cli.main(["ontology", "--ui", "--check", "--json"])
        self.assertEqual(code, 0)
        ont_payload = json.loads(out.getvalue())
        self.assertTrue(ont_payload["ok"])
        self.assertEqual(ont_payload["stats"]["classes"], 13)

        # CLI ui --schema
        out = StringIO()
        with redirect_stdout(out):
            code = cli.main(["ui", "--schema", "--json"])
        self.assertEqual(code, 0)
        self.assertEqual(json.loads(out.getvalue())["schema_versions"]["snapshot"], "ui-snapshot/1")

        # CLI ui --from + --export-umlxx + --sarif + --diagnose
        with TemporaryDirectory() as tmp:
            bundle = Path(tmp) / "bundle.json"
            bundle.write_text(json.dumps({
                "snapshots": [_clean_snapshot()],
                "behavior": _clean_behavior(),
                "intents": _clean_intents(),
            }), encoding="utf-8")
            umlxx_out = Path(tmp) / "out-umlxx.json"
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["ui", "--from", str(bundle), "--export-umlxx", str(umlxx_out), "--sarif", "--diagnose"])
            self.assertEqual(code, 0)
            sarif = json.loads(out.getvalue())
            self.assertEqual(sarif["version"], "2.1.0")
            self.assertTrue(umlxx_out.is_file())

        # MCP audit_ui_model & query_ontology(ui=True)
        state = mcp_server.ServerState()
        resp = mcp_server.handle_request({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "query_ontology", "arguments": {"ui": True, "validate": True}},
        }, state)
        self.assertFalse(resp["result"]["isError"])
        self.assertTrue(json.loads(resp["result"]["content"][0]["text"])["ok"])

        resp2 = mcp_server.handle_request({
            "jsonrpc": "2.0", "id": 2, "method": "tools/call",
            "params": {"name": "audit_ui_model", "arguments": {
                "snapshot": _clean_snapshot(),
                "behavior": _clean_behavior(),
                "intents": _clean_intents(),
                "export_umlxx": True,
                "diagnose": True,
            }},
        }, state)
        self.assertFalse(resp2["result"]["isError"])
        p2 = json.loads(resp2["result"]["content"][0]["text"])
        self.assertEqual(p2["exit_code"], 0)
        self.assertIn("umlxx", p2)
        self.assertIn("diagnosis", p2)

    def test_autonomous_explore_and_unified_diagnose(self):
        with TemporaryDirectory() as tmp:
            spa = Path(tmp) / "spa.html"
            spa.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>SPA</title></head>
<body>
  <main>
    <h1>Workspace</h1>
    <button id="dead" type="button">No-op action</button>
    <button id="open" type="button">Open modal</button>
    <button id="del" type="button">Delete account</button>
    <div id="dlg" role="dialog" aria-modal="true" hidden>
      <button id="close" type="button">Close modal</button>
    </div>
    <p id="status" role="status"></p>
  </main>
  <script>
    const open = document.getElementById('open');
    const close = document.getElementById('close');
    const dlg = document.getElementById('dlg');
    const status = document.getElementById('status');
    open.onclick = () => { dlg.hidden = false; close.focus(); };
    close.onclick = () => { dlg.hidden = true; open.blur(); };
    document.getElementById('del').onclick = () => { status.textContent = 'DELETED'; };
  </script>
</body></html>""", encoding="utf-8")

            snaps, beh = ui_extract.extract_ui(str(spa), live=True, explore=True, max_states=6)
            self.assertGreaterEqual(len(snaps), 2)
            self.assertIn("skipped_destructive", beh)
            self.assertIn("#del", beh["skipped_destructive"])
            self.assertNotIn("DELETED", json.dumps(snaps))
            rep = ui_model.audit_ui_model(snaps, beh)
            audits = {f["audit"] for f in rep["findings"]}
            self.assertIn("dead-control", audits, rep["findings"])
            self.assertIn("focus-drop-on-transition", audits, rep["findings"])

            # Unified diagnose combines pagecheck + ui_model findings.
            mixed = Path(tmp) / "mixed.html"
            mixed.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Mixed</title>
<style>
  body { background: #fff; color: #111; font: 16px Arial; }
  .muted { color: #9a9a9a; }
  .fake { cursor: pointer; display: inline-block; padding: 8px; }
</style></head>
<body>
  <main>
    <h1>Mixed</h1>
    <p class="muted">Low contrast copy.</p>
    <div class="fake" onclick="void 0">Click me</div>
  </main>
</body></html>""", encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["diagnose", str(mixed), "--json"])
            self.assertEqual(code, 1, out.getvalue())
            diag = json.loads(out.getvalue())
            self.assertIn("ui_audit", diag)
            self.assertIn("color-contrast", diag["deduction"]["failed_rules"])
            self.assertIn("shape-signifiers", diag["deduction"]["failed_rules"])

            # --no-ui skips UI logic-tree audit.
            out2 = StringIO()
            with redirect_stdout(out2):
                cli.main(["diagnose", str(mixed), "--no-ui", "--json"])
            self.assertNotIn("ui_audit", json.loads(out2.getvalue()))

    def test_ancestor_guards_and_svg_control_visible_text(self):
        # (a) UIContent child inside UIControl with pointer_affordance=True does not emit fake-control.
        # (b) Large bold UIContent child inside heading does not emit visual-heading-mismatch.
        snap = _clean_snapshot()
        snap["nodes"].extend([
            {
                "id": "n_h1", "kind": "UIContent", "parent_id": "n1", "order": 10,
                "semantics": {"role": "heading", "name": "Design", "visible_text": "Design", "level": 1, "states": {}},
                "visual": {"rect": [0, 0, 200, 40], "visible": True, "font_px": 32, "font_weight": 700},
                "affordance": {"focusable": False},
            },
            {
                "id": "n_h1_span", "kind": "UIContent", "parent_id": "n_h1", "order": 11,
                "semantics": {"role": "text", "name": "", "visible_text": "f", "states": {}},
                "visual": {"rect": [0, 0, 20, 40], "visible": True, "font_px": 32, "font_weight": 700},
                "affordance": {"focusable": False},
            },
            {
                "id": "n_btn_child", "kind": "UIContent", "parent_id": "n6", "order": 12,
                "semantics": {"role": "text", "name": "", "visible_text": "Save", "states": {}},
                "visual": {"rect": [10, 10, 40, 20], "visible": True, "pointer_affordance": True, "looks_like_control": True},
                "affordance": {"focusable": False},
            },
        ])
        rep = ui_model.audit_ui_model([snap])
        audits = {f["audit"] for f in rep["findings"]}
        self.assertNotIn("fake-control", audits, rep["findings"])
        self.assertNotIn("visual-heading-mismatch", audits, rep["findings"])

        # (c) Inline SVG <g role="button"> with <title> and <text> yields no label-name-mismatch or fake-control.
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "svg_btn.html"
            page.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>SVG Button</title>
<style>svg g[role="button"] { cursor: pointer; }</style></head>
<body><main><h1>Graph</h1>
<svg width="200" height="80" role="img" aria-label="Ontology">
  <g role="button" tabindex="0" aria-label="Element — domain">
    <title>Element — domain</title>
    <rect x="0" y="0" width="120" height="40" fill="#eee"/>
    <text x="10" y="25">Element</text>
  </g>
</svg></main></body></html>""", encoding="utf-8")
            snaps, _ = ui_extract.extract_ui(str(page))
            srep = ui_model.audit_ui_model(snaps)
            saudits = {f["audit"] for f in srep["findings"]}
            self.assertNotIn("label-name-mismatch", saudits, srep["findings"])
            self.assertNotIn("fake-control", saudits, srep["findings"])

    def test_closed_details_visibility_article_and_same_href_links(self):
        # Closed <details> links must be marked hidden and produce no missing-accessible-name FAIL.
        # Links in distinct <article> cards and sibling links with identical target_href must not
        # emit ambiguous-sibling-controls, while distinct-href sibling links and duplicate buttons still do.
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "details_articles.html"
            page.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Details and Articles</title></head>
<body><main>
  <h1>Catalog</h1>
  <details><summary>More links</summary><ul><li><a href="#a">Hidden link</a></li></ul></details>
  <article><a href="examples.html#same">Read case</a></article>
  <article><a href="examples.html#same">Read case</a></article>
  <div>
    <a href="examples.html#same">Same target</a>
    <a href="examples.html#same">Same target</a>
  </div>
</main></body></html>""", encoding="utf-8")
            snaps, _ = ui_extract.extract_ui(str(page))
            nodes = snaps[0]["nodes"]
            hidden_links = [
                n for n in nodes
                if (n.get("affordance") or {}).get("target_href") == "#a"
            ]
            for hl in hidden_links:
                self.assertFalse(hl["visual"]["visible"], hl)
                self.assertTrue(hl["semantics"]["states"]["hidden"], hl)
            rep = ui_model.audit_ui_model(snaps)
            audits = {f["audit"] for f in rep["findings"] if f["status"] == "FAIL"}
            self.assertNotIn("missing-accessible-name", audits, rep["findings"])
            self.assertNotIn("ambiguous-sibling-controls", audits, rep["findings"])

            # Distinct hrefs with identical label still fail ambiguous-sibling-controls.
            bad_page = Path(tmp) / "bad_siblings.html"
            bad_page.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Bad Siblings</title></head>
<body><main>
  <h1>Actions</h1>
  <div>
    <a href="examples.html#one">Read case</a>
    <a href="examples.html#two">Read case</a>
  </div>
  <div>
    <button type="button">Delete</button>
    <button type="button">Delete</button>
  </div>
</main></body></html>""", encoding="utf-8")
            bsnaps, _ = ui_extract.extract_ui(str(bad_page))
            brep = ui_model.audit_ui_model(bsnaps)
            ambig = [f for f in brep["findings"] if f["audit"] == "ambiguous-sibling-controls"]
            self.assertEqual(len(ambig), 2, ambig)

    def test_figure_heading_exemption_unexpanded_frontier_and_same_page_link(self):
        snap = _clean_snapshot()
        snap["route"] = "/index.html"
        snap["nodes"].extend([
            {
                "id": "n_fig", "kind": "UIContent", "parent_id": "n1", "order": 10,
                "semantics": {"role": "figure", "name": "Mockup", "visible_text": "", "states": {}},
                "visual": {"rect": [0, 0, 200, 120], "visible": True},
                "affordance": {},
            },
            {
                "id": "n_kpi", "kind": "UIContent", "parent_id": "n_fig", "order": 11,
                "semantics": {"role": "text", "name": "", "visible_text": "08:12", "states": {}},
                "visual": {"rect": [10, 10, 80, 28], "visible": True, "font_px": 22, "font_weight": 700},
                "affordance": {},
            },
            {
                "id": "n_same_link", "kind": "UIControl", "parent_id": "n1", "order": 12,
                "semantics": {"role": "link", "name": "DesignVerify", "visible_text": "DesignVerify", "states": {}},
                "visual": {"rect": [0, 0, 100, 32], "visible": True, "looks_like_control": True, "pointer_affordance": True},
                "affordance": {"focusable": True, "target_href": "index.html"},
            },
            {
                "id": "n_dead_hash", "kind": "UIControl", "parent_id": "n1", "order": 13,
                "semantics": {"role": "link", "name": "Dead", "visible_text": "Dead", "states": {}},
                "visual": {"rect": [0, 40, 80, 32], "visible": True, "looks_like_control": True, "pointer_affordance": True},
                "affordance": {"focusable": True, "target_href": "#"},
            },
            {
                "id": "n_dead_btn", "kind": "UIControl", "parent_id": "n1", "order": 14,
                "semantics": {"role": "button", "name": "Noop", "visible_text": "Noop", "states": {}},
                "visual": {"rect": [0, 80, 80, 32], "visible": True, "looks_like_control": True, "pointer_affordance": True},
                "affordance": {"focusable": True},
            },
        ])
        beh = {
            "schema_version": "ui-behavior/1",
            "provenance": "observed",
            "initial_state_id": "state:s0",
            "states": {
                "state:s0": {"flags": {"dirty": False, "loading": False, "empty": False, "error": False, "offline": False}},
                "state:frontier": {"flags": {"dirty": False, "loading": False, "empty": False, "error": True, "offline": False}, "unexpanded": True},
            },
            "outcomes": {},
            "transitions": [
                {
                    "id": "tr:1", "from_state": "state:s0", "to_state": "state:frontier",
                    "control_id": "n6", "action": "click", "outcomes": [],
                    "observed_delta": {"route_changed": False, "dom_changed": True, "aria_changed": True},
                    "provenance": "observed",
                },
                {
                    "id": "tr:same", "from_state": "state:s0", "to_state": "state:s0",
                    "control_id": "n_same_link", "action": "click", "outcomes": [],
                    "observed_delta": {"route_changed": False, "dom_changed": False, "aria_changed": False},
                    "provenance": "observed",
                },
                {
                    "id": "tr:hash", "from_state": "state:s0", "to_state": "state:s0",
                    "control_id": "n_dead_hash", "action": "click", "outcomes": [],
                    "observed_delta": {"route_changed": False, "dom_changed": False, "aria_changed": False},
                    "provenance": "observed",
                },
                {
                    "id": "tr:btn", "from_state": "state:s0", "to_state": "state:s0",
                    "control_id": "n_dead_btn", "action": "click", "outcomes": [],
                    "observed_delta": {"route_changed": False, "dom_changed": False, "aria_changed": False},
                    "provenance": "observed",
                },
            ],
        }
        rep = ui_model.audit_ui_model([snap], beh)
        audits = {(f["audit"], f["where"]) for f in rep["findings"]}
        self.assertFalse(any(a == "visual-heading-mismatch" for a, _ in audits), rep["findings"])
        self.assertFalse(any(a in ("journey-dead-end", "error-dead-end") for a, _ in audits), rep["findings"])
        dead_wheres = {w for a, w in audits if a == "dead-control"}
        self.assertNotIn("state:s0::n_same_link", dead_wheres)
        self.assertIn("state:s0::n_dead_hash", dead_wheres)
        self.assertIn("state:s0::n_dead_btn", dead_wheres)

    def test_live_announcements_and_silent_error_transition(self):
        # Static aria-live region present in initial state, enters error state with ZERO mutations -> REVIEW.
        s0 = _clean_snapshot()
        s0["nodes"].append({
            "id": "n_live", "kind": "UIContent", "parent_id": "n1", "order": 10,
            "semantics": {"role": "status", "name": "", "visible_text": "", "live": "polite", "states": {}},
            "visual": {"rect": [0, 0, 100, 20], "visible": True},
        })
        s1 = _clean_snapshot()
        s1["state_id"] = "state:err"
        s1["nodes"].append({
            "id": "n_live", "kind": "UIContent", "parent_id": "n1", "order": 10,
            "semantics": {"role": "status", "name": "", "visible_text": "Oops", "live": "polite", "states": {}},
            "visual": {"rect": [0, 0, 100, 20], "visible": True},
        })
        beh_silent = {
            "schema_version": "ui-behavior/1",
            "provenance": "observed",
            "initial_state_id": "state:s0",
            "states": {
                "state:s0": {"flags": {"dirty": False, "loading": False, "empty": False, "error": False, "offline": False}},
                "state:err": {"flags": {"dirty": False, "loading": False, "empty": False, "error": True, "offline": False}},
            },
            "outcomes": {},
            "transitions": [{
                "id": "tr:err", "from_state": "state:s0", "to_state": "state:err",
                "control_id": "n6", "action": "click", "outcomes": [],
                "observed_delta": {"route_changed": False, "dom_changed": True, "aria_changed": True, "live_announcements": []},
                "provenance": "observed",
            }],
        }
        rep_silent = ui_model.audit_ui_model([s0, s1], beh_silent)
        self.assertTrue(
            any(f["audit"] == "silent-error-transition" and f["status"] == "REVIEW" for f in rep_silent["findings"]),
            rep_silent["findings"],
        )

        # With live_announcements populated, neither state-desync-error nor silent-error-transition fires.
        beh_ok = json.loads(json.dumps(beh_silent))
        beh_ok["transitions"][0]["observed_delta"]["live_announcements"] = [
            {"role": "status", "live": "polite", "text": "Oops"}
        ]
        rep_ok = ui_model.audit_ui_model([s0, s1], beh_ok)
        self.assertFalse(
            any(f["audit"] in ("state-desync-error", "silent-error-transition") for f in rep_ok["findings"]),
            rep_ok["findings"],
        )

        # End-to-end MutationObserver capture via ui_extract in live mode.
        with TemporaryDirectory() as tmp:
            page = Path(tmp) / "live_ann.html"
            page.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Live Announce</title></head>
<body><main>
  <button id="go" type="button">Trigger status</button>
  <div id="msg" role="status" aria-live="polite"></div>
</main><script>
  document.getElementById('go').addEventListener('click', () => {
    document.getElementById('msg').textContent = 'Saved 3 items';
  });
</script></body></html>""", encoding="utf-8")
            import ui_extract

            snaps, beh = ui_extract.extract_ui(str(page), live=True, explore=True, max_states=4)
            anns = [
                a
                for tr in beh["transitions"]
                for a in (tr.get("observed_delta") or {}).get("live_announcements") or ()
            ]
            self.assertTrue(any("Saved 3 items" in a["text"] for a in anns), beh["transitions"])

    def test_directory_site_crawl_cross_page_navigation_and_umlxx_export(self):
        with TemporaryDirectory() as tmp:
            site = Path(tmp)
            (site / "sub").mkdir()
            (site / "index.html").write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Home</title></head>
<body><main><h1>Home</h1><nav aria-label="Primary">
  <a href="settings.html">Settings</a>
  <a href="sub/help.html">Help</a>
</nav></main></body></html>""", encoding="utf-8")
            (site / "settings.html").write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Settings</title></head>
<body><main><h1>Settings</h1><nav aria-label="Primary">
  <a href="index.html">Home</a>
</nav><a href="sub/help.html" aria-disabled="true">Help</a></main></body></html>""", encoding="utf-8")
            (site / "sub" / "help.html").write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Help</title></head>
<body><main><h1>Help</h1><nav aria-label="Primary">
  <a href="../index.html">Back home</a>
</nav></main></body></html>""", encoding="utf-8")

            umlxx_out = site / "site-umlxx.json"
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["ui", str(site), "--export-umlxx", str(umlxx_out), "--json"])
            self.assertEqual(code, 0, out.getvalue())
            report = json.loads(out.getvalue())
            self.assertEqual(report["stats"]["snapshots"], 3)
            self.assertGreaterEqual(report["stats"]["transitions"], 3)
            self.assertTrue(report["ontology_validation"]["ok"])
            self.assertTrue(umlxx_out.is_file())
            bridge = json.loads(umlxx_out.read_text(encoding="utf-8"))
            node_ids = {n["id"] for n in bridge.get("nodes") or ()}
            for sid in ("page:index.html", "page:settings.html", "page:sub/help.html"):
                self.assertIn(sid, node_ids)
            edges = {(e["kind"], e["src"], e["dst"]) for e in bridge.get("edges") or ()}
            self.assertIn(("transitionsTo", "page:index.html", "page:settings.html"), edges)
            self.assertIn(("transitionsTo", "page:index.html", "page:sub/help.html"), edges)
            self.assertIn(("transitionsTo", "page:sub/help.html", "page:index.html"), edges)
            self.assertNotIn(("transitionsTo", "page:settings.html", "page:sub/help.html"), edges)

    def test_accessible_canvas_mirror_and_backend_code_traceability(self):
        with TemporaryDirectory() as tmp:
            repo = Path(tmp)
            (repo / "server.py").write_text(
                'from fastapi import FastAPI\n'
                'app = FastAPI()\n'
                '@app.post("/api/orders")\n'
                'def create_order():\n'
                '    return {}\n'
                '@app.delete("/api/orders/{order_id}")\n'
                'def delete_order(order_id: str):\n'
                '    return {}\n'
                '@app.get("/api/health")\n'
                'def health():\n'
                '    return {}\n',
                encoding="utf-8",
            )
            page = repo / "app.html"
            page.write_text("""<!doctype html>
<html lang="en"><head><meta charset="utf-8"><title>Orders</title>
<style>.sr-only{position:absolute;width:1px;height:1px;overflow:hidden;clip:rect(0,0,0,0);}</style>
</head>
<body><main>
  <h1>Orders</h1>
  <div class="graph-wrap">
    <canvas id="graph" width="400" height="260" aria-label="Order graph"></canvas>
    <div class="sr-only" role="treegrid" aria-label="Order graph table"></div>
  </div>
  <form action="/api/orders" method="post">
    <label for="item">Item</label><input id="item" name="item" type="text">
    <button type="submit">Create order</button>
  </form>
  <button type="button" hx-delete="/api/orders/42">Delete order</button>
  <form action="/api/nonexistent" method="post">
    <button type="submit">Missing route</button>
  </form>
</main></body></html>""", encoding="utf-8")

            umlxx_out = repo / "cross-layer.json"
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["ui", str(page), "--link-code", str(repo), "--export-umlxx", str(umlxx_out), "--json"])
            self.assertEqual(code, 0, out.getvalue())
            rep = json.loads(out.getvalue())
            # Accessible sr-only treegrid mirror prevents unexposed-canvas FAIL.
            self.assertFalse(any(f.get("audit") == "unexposed-canvas" for f in rep["findings"]), rep["findings"])
            ct = rep["code_traceability"]
            self.assertEqual(ct["backend_routes_discovered"], 3)
            matched_ids = {m["backend_id"] for m in ct["matched_links"]}
            self.assertEqual(matched_ids, {"api:POST:/api/orders", "api:DELETE:/api/orders/*"})
            self.assertEqual([u["ui_path"] for u in ct["unmatched_ui_targets"]], ["/api/nonexistent"])
            self.assertEqual([d["ui_path"] for d in ct["unguarded_destructive_links"]], ["/api/orders/42"])
            self.assertEqual([o["path"] for o in ct["orphaned_backend_routes"]], ["/api/health"])
            audits = {f["audit"] for f in rep["findings"]}
            self.assertIn("unmatched-backend-route", audits)
            self.assertIn("unguarded-destructive-endpoint", audits)
            for f in rep["findings"]:
                if f["audit"] in ("unmatched-backend-route", "unguarded-destructive-endpoint"):
                    self.assertEqual(f["disposition"], "unresolved")
                    self.assertIn(f["observed"], f["disposition_reason"])

            bridge = json.loads(umlxx_out.read_text(encoding="utf-8"))
            self.assertTrue(any(e["kind"] == "callsApi" for e in bridge["edges"]))
            self.assertTrue(any(n["kind"] == "ApiEndpoint" for n in bridge["nodes"]))

    def test_cross_view_nav_drift_detection_and_consistency(self):
        def _page_snap(sid, route, nav_items):
            nodes = [
                {
                    "id": "root", "kind": "UISurface", "parent_id": None, "order": 0,
                    "semantics": {"role": "main", "name": "Main", "states": {}},
                    "visual": {"rect": [0, 0, 1280, 800], "visible": True},
                },
                {
                    "id": "nav", "kind": "UIRegion", "parent_id": "root", "order": 1,
                    "semantics": {"role": "navigation", "name": "Primary", "states": {}},
                    "visual": {"rect": [0, 0, 1280, 56], "visible": True},
                },
            ]
            for idx, (label, href) in enumerate(nav_items, 2):
                nodes.append({
                    "id": f"l{idx}", "kind": "UIControl", "parent_id": "nav", "order": idx,
                    "semantics": {"role": "link", "name": label, "visible_text": label, "states": {}},
                    "visual": {"rect": [idx * 100, 10, 80, 32], "visible": True, "pointer_affordance": True},
                    "affordance": {"focusable": True, "target_href": href},
                })
            return {
                "schema_version": "ui-snapshot/1",
                "framework": "html",
                "root_id": "root",
                "state_id": sid,
                "route": route,
                "provenance": "observed",
                "nodes": nodes,
            }

        # Drift: billing.html renames /pricing -> "Plans" and drops "About".
        p1 = _page_snap("s1", "/index.html", [("Home", "index.html"), ("Pricing", "pricing.html"), ("Docs", "docs.html"), ("About", "about.html")])
        p2 = _page_snap("s2", "/pricing.html", [("Home", "index.html"), ("Pricing", "pricing.html"), ("Docs", "docs.html"), ("About", "about.html")])
        p3 = _page_snap("s3", "/billing.html", [("Home", "index.html"), ("Plans", "pricing.html"), ("Docs", "docs.html")])
        p3["provenance"] = "inferred"
        pages = [p1, p2, p3]
        rep = ui_model.audit_ui_model(pages)
        ui_model.require_valid_audit(rep)
        rule = "state-generative-consistency"
        drifts = [f for f in rep["findings"] if f.get("audit") == "cross-view-nav-drift"]
        expected = {"s1::l3", "s2::l3", "s3::l3", "s1::nav", "s2::nav", "s3::nav"}
        self.assertCountEqual((f["entity_id"] for f in drifts), expected)
        for f in drifts:
            self.assertEqual((f["rule"], f["status"], f["where"]), (rule, "REVIEW", f["entity_id"]))
            self.assertEqual(f["state"], f["entity_id"].split("::")[0])
            self.assertEqual(f.get("inferred", False), f["state"] == "s3")
        self.assertCountEqual((o["entity_id"] for o in rep["obligations"] if o["rule"] == rule), expected)
        abox = ui_model.build_ui_abox(ui_model.load_ui_ontology(), pages, findings=rep["findings"])
        self.assertEqual(
            {s for s, p, o in abox["triples"] if p == "violates_rule" and o == rule},
            expected,
        )

        # Order drift implicates the two regions, not any of their identically labelled links.
        reordered = _page_snap("s4", "/docs.html", [("Pricing", "pricing.html"), ("Home", "index.html"), ("Docs", "docs.html"), ("About", "about.html")])
        order_rep = ui_model.audit_ui_model([p1, reordered], adopted_rules=ui_model.UI_MODEL_RULES)
        self.assertCountEqual(
            (f["entity_id"] for f in order_rep["findings"] if f["rule"] == rule),
            ["s1::nav", "s4::nav"],
        )

        # Consistent pages emit zero drift.
        clean_rep = ui_model.audit_ui_model([p1, p2])
        self.assertFalse(any(f.get("audit") == "cross-view-nav-drift" for f in clean_rep["findings"]), clean_rep["findings"])

        # Same route (intra-page BFS states) emits zero drift even if nav differs transiently.
        bfs_a = _page_snap("b1", "/app.html", [("Home", "index.html"), ("Pricing", "pricing.html")])
        bfs_b = _page_snap("b2", "/app.html", [("Home", "index.html"), ("Plans", "pricing.html")])
        bfs_rep = ui_model.audit_ui_model([bfs_a, bfs_b])
        self.assertFalse(any(f.get("audit") == "cross-view-nav-drift" for f in bfs_rep["findings"]), bfs_rep["findings"])


if __name__ == "__main__":
    unittest.main()
