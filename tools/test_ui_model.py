"""Tests for the Target-UI & Journey ontology, canonical IR, 12 deductive provers, umlxx bridge, CDP extractor, CLI, and MCP."""
from __future__ import annotations

from contextlib import redirect_stdout
from copy import deepcopy
from io import StringIO
import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import cli
import mcp_server
import ontology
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


class BridgeAndAdversarialTests(unittest.TestCase):
    def test_umlxx_round_trip(self):
        exported = ui_model.to_umlxx([_clean_snapshot()], _clean_behavior(), _clean_intents())
        self.assertEqual(exported["schema_version"], "umlxx-bridge/1")
        node_kinds = {n["kind"] for n in exported["nodes"]}
        self.assertTrue({"Control", "State", "Outcome", "UserJourney", "JourneyStep"} <= node_kinds)
        snaps, beh, intents = ui_model.from_umlxx(exported)
        self.assertEqual(len(snaps), 1)
        self.assertEqual(snaps[0]["provenance"], "inferred")
        self.assertIsNotNone(beh)
        self.assertIsNotNone(intents)
        report = ui_model.audit_ui_model(snaps, beh, intents)
        self.assertTrue(report["ontology_validation"]["ok"], report["ontology_validation"]["errors"])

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
    <div id="host"></div>
  </main>
  <script>
    const sr = document.getElementById('host').attachShadow({mode: 'open'});
    sr.innerHTML = '<button>Shadow Action</button>';
  </script>
</body></html>""", encoding="utf-8")
            snaps, beh = ui_extract.extract_ui(str(clean), live=True)
            self.assertIsNotNone(beh)
            self.assertEqual(snaps[0]["provenance"], "observed")
            names = {n["semantics"]["name"] for n in snaps[0]["nodes"] if n["kind"] == "UIControl"}
            self.assertIn("Shadow Action", names)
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


if __name__ == "__main__":
    unittest.main()
