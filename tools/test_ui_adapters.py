"""Tests for non-web UI adapters (Flutter, Android XML, SwiftUI AX, Figma) and umlxx interchange IR pipeline."""
from __future__ import annotations

import json
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest

import calculus
import cli
import mcp_server
import ontology
import ui_adapters
import ui_bridge
import ui_model


class UIAdapterTests(unittest.TestCase):
    def test_flutter_semantics_clean_and_flawed(self):
        clean_tree = {
            "id": "root", "label": "App", "rect": {"left": 0, "top": 0, "right": 400, "bottom": 800},
            "children": [{
                "id": "main", "flags": ["scopesRoute"], "rect": [0, 0, 400, 760],
                "children": [
                    {"id": "hdr", "label": "Checkout", "flags": ["isHeader"], "rect": [16, 16, 200, 32]},
                    {"id": "pay", "label": "Continue", "flags": ["isButton"], "actions": ["tap"], "rect": [16, 64, 160, 48]},
                ],
            }],
        }
        snap = ui_adapters.adapt_ui(clean_tree, adapter="auto")
        self.assertEqual(snap["framework"], "flutter")
        self.assertEqual(ui_model.validate_snapshot(snap), [])
        report = ui_model.audit_ui_model([snap])
        self.assertEqual(report["counts"]["FAIL"], 0, report["findings"])

        flawed_tree = {
            "id": "root", "label": "App",
            "children": [
                {"id": "fake", "label": "Tap here", "actions": ["tap"], "rect": [0, 0, 120, 40]},
                {"id": "unnamed", "flags": ["isButton"], "actions": ["tap"], "rect": [0, 50, 40, 40]},
            ],
        }
        fsnap = ui_adapters.from_flutter_semantics(flawed_tree)
        freport = ui_model.audit_ui_model([fsnap])
        audits = {f["audit"] for f in freport["findings"]}
        self.assertIn("fake-control", audits)
        self.assertIn("missing-accessible-name", audits)

    def test_android_xml_adapter_and_xxe_guard(self):
        xml_doc = """<hierarchy rotation="0">
          <node class="android.widget.ScrollView" resource-id="com.app:id/main" bounds="[0,0][1080,1920]">
            <node class="android.widget.LinearLayout" resource-id="com.app:id/fake_card" clickable="true" bounds="[0,0][400,120]" text="Promo"/>
            <node class="android.widget.Button" resource-id="com.app:id/btn_ok" clickable="true" enabled="true" bounds="[0,200][200,280]" text=""/>
            <node class="android.widget.Button" resource-id="com.app:id/btn_del1" clickable="true" enabled="true" bounds="[0,300][200,380]" text="Delete"/>
            <node class="android.widget.Button" resource-id="com.app:id/btn_del2" clickable="true" enabled="true" bounds="[210,300][410,380]" text="Delete"/>
          </node>
        </hierarchy>"""
        snap = ui_adapters.adapt_ui(xml_doc, adapter="auto")
        self.assertEqual(snap["framework"], "android")
        self.assertEqual(ui_model.validate_snapshot(snap), [])
        report = ui_model.audit_ui_model([snap])
        audits = {f["audit"] for f in report["findings"]}
        self.assertTrue({"fake-control", "missing-accessible-name", "ambiguous-sibling-controls"} <= audits, audits)

        with self.assertRaisesRegex(ValueError, "DOCTYPE"):
            ui_adapters.from_android_xml('<!DOCTYPE foo [<!ENTITY xxe "bar">]><hierarchy/>')

    def test_swiftui_ax_adapter(self):
        doc = {
            "role": "AXWindow", "title": "Settings", "frame": {"x": 0, "y": 0, "width": 800, "height": 600},
            "children": [{
                "role": "AXGroup", "title": "Main",
                "children": [
                    {"role": "AXHeading", "title": "Preferences"},
                    {"role": "AXButton", "title": "Save", "enabled": True},
                    {"role": "AXTextField", "title": "", "enabled": True},
                ],
            }],
        }
        snap = ui_adapters.adapt_ui(doc, adapter="auto")
        self.assertEqual(snap["framework"], "swiftui")
        self.assertEqual(ui_model.validate_snapshot(snap), [])
        report = ui_model.audit_ui_model([snap])
        audits = {f["audit"] for f in report["findings"]}
        self.assertIn("missing-accessible-name", audits)

    def test_figma_json_enforces_axiom_a11_inferred_only(self):
        doc = {
            "document": {
                "id": "0:0", "type": "DOCUMENT", "name": "Mockup",
                "children": [{
                    "id": "1:1", "type": "FRAME", "name": "Hero",
                    "children": [
                        {"id": "1:2", "type": "FRAME", "name": "Primary Button", "interactions": [{"trigger": {"type": "ON_CLICK"}}]},
                        {"id": "1:3", "type": "RECTANGLE", "name": "Card CTA", "interactions": [{"trigger": {"type": "ON_CLICK"}}]},
                    ],
                }],
            }
        }
        snap = ui_adapters.adapt_ui(doc, adapter="auto")
        self.assertEqual(snap["framework"], "figma")
        self.assertEqual(snap["provenance"], "inferred")
        self.assertEqual(ui_model.validate_snapshot(snap), [])
        report = ui_model.audit_ui_model([snap])
        self.assertEqual(report["epistemic"]["authority"], "advisory")
        self.assertFalse(report["epistemic"]["can_certify_pass"])
        self.assertEqual(report["counts"]["FAIL"], 0)
        self.assertGreater(report["counts"]["REVIEW"], 0)

    def test_cli_mcp_and_umlxx_end_to_end_pipeline(self):
        from contextlib import redirect_stdout
        from io import StringIO

        xml_doc = (
            '<hierarchy><node class="android.widget.LinearLayout" clickable="true" '
            'bounds="[0,0][200,80]" text="Go"/></hierarchy>'
        )
        with TemporaryDirectory() as tmp:
            p = Path(tmp) / "dump.xml"
            p.write_text(xml_doc, encoding="utf-8")
            out = StringIO()
            with redirect_stdout(out):
                code = cli.main(["ui", "--from", str(p), "--adapter", "android-xml", "--json"])
            self.assertEqual(code, 1)
            payload = json.loads(out.getvalue())
            self.assertTrue(any(f["audit"] == "fake-control" for f in payload["findings"]))

        state = mcp_server.ServerState()
        resp = mcp_server.handle_request({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "audit_ui_model", "arguments": {"xml_text": xml_doc, "adapter": "android-xml"}},
        }, state)
        self.assertFalse(resp["result"]["isError"])
        p2 = json.loads(resp["result"]["content"][0]["text"])
        self.assertTrue(any(f["audit"] == "fake-control" for f in p2["findings"]))

        # End-to-end umlxx -> ui_model -> calculus.diagnose pipeline
        umlxx_graph = {
            "title": "Checkout Flow",
            "nodes": [
                {"id": "f1", "kind": "Form", "title": "Checkout"},
                {"id": "c1", "kind": "Control", "title": "Pay", "attrs": {"role": "button"}},
                {"id": "s0", "kind": "State", "attrs": {"flags": {}}},
                {"id": "s1", "kind": "State", "attrs": {"flags": {"error": True}}},
                {"id": "o1", "kind": "Outcome", "title": "Paid", "attrs": {"outcome_kind": "goal"}},
                {"id": "j1", "kind": "UserJourney", "title": "Buy", "attrs": {"safety_class": "irreversible"}},
                {"id": "st1", "kind": "JourneyStep", "title": "Pay step"},
            ],
            "edges": [
                {"kind": "submits", "src": "c1", "dst": "f1"},
                {"kind": "transitionsTo", "src": "s0", "dst": "s1", "attrs": {"id": "t1", "control_id": "c1", "irreversible": True}},
                {"kind": "hasStep", "src": "j1", "dst": "st1"},
                {"kind": "usesTouchpoint", "src": "st1", "dst": "c1"},
                {"kind": "producesOutcome", "src": "st1", "dst": "o1"},
            ],
        }
        snaps, beh, intents = ui_bridge.from_umlxx(umlxx_graph)
        ui_rep = ui_model.audit_ui_model(snaps, behavior=beh, intents=intents)
        self.assertTrue(ui_rep["ontology_validation"]["ok"], ui_rep["ontology_validation"]["errors"])
        ont = ontology.load_ontology()
        diag = calculus.diagnose(ont, findings=ui_rep["findings"])
        self.assertIn("abduction", diag)


if __name__ == "__main__":
    unittest.main()
