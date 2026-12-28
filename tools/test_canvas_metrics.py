import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import catalog
import canvas_metrics
import design

FLOORS = {"cardTitle": 18}


def node(name, x=0, y=0, **fields):
    return dict(id=name, x=x, y=y, w=80, h=40, **fields)


def inspect(floors=FLOORS, **canvas):
    metrics, findings = canvas_metrics.inspect(dict(viewport=dict(w=800, h=600), canvas=canvas), floors)
    return {row["check"]: row for row in metrics}, findings


class CanvasMetricTests(unittest.TestCase):
    def test_blank_opening_needs_complete_evidence(self):
        unnamed = [node("a", rendered=""), node("b", rendered="…")]
        rows, findings = inspect(initial_fit=True, nodes=unnamed)
        self.assertTrue(rows["identities"]["blank"])
        self.assertEqual([f["item"] for f in findings], ["canvas"])

        rows, findings = inspect(initial_fit=True, nodes=[*unnamed, node("c")])
        self.assertFalse(rows["identities"]["blank"])
        self.assertEqual((rows["identities"]["missing"], rows["identities"]["unknown"]), (["a", "b"], ["c"]))
        self.assertEqual([f["item"] for f in findings], ["a", "b"])

    def test_offscreen_names_do_not_rescue_a_blank_opening(self):
        # Edge contact shows no pixels of the node.
        offscreen = node("named", x=800, rendered="Plan.run")
        for nodes, count in (([], 0), ([offscreen], 1), ([node("a", rendered=""), offscreen], 1)):
            with self.subTest(nodes=nodes):
                rows, _ = inspect(initial_fit=True, nodes=nodes)
                self.assertTrue(rows["identities"]["blank"])
                self.assertEqual(rows["identities"]["offscreen"], count)
        rows, _ = inspect(bounds=dict(x=300, y=0, w=200, h=600), nodes=[node("a", rendered="fft")])
        self.assertEqual((rows["identities"]["total"], rows["identities"]["offscreen"]), (0, 1))

    def test_zoom_boundary_switches_from_summary_to_detail(self):
        def check(slot, **fields):
            rows, findings = inspect(nodes=[node("a", role="cardTitle", slot_px=slot, **fields)])
            return rows["zoom"], [f for f in findings if f["check"] == "zoom"]

        for slot, fields in ((18, dict(rendered="fft")), (17.99, dict(rendered="", summary="12 items"))):
            row, findings = check(slot, **fields)
            self.assertEqual((row["measured"], findings), (1, []))
        for slot, fields in ((18, dict(rendered="", summary="12 items")), (17.99, dict(rendered="", summary="")),
                             (17.99, dict(rendered="fft", summary="12 items"))):
            with self.subTest(slot=slot, fields=fields):
                self.assertEqual(check(slot, **fields)[0]["missing"], ["a"])
        # The renderer dropped the title; whether a summary replaced it was not observed.
        row, findings = check(17.99, rendered="")
        self.assertEqual((row["missing"], row["unknown"], findings), ([], ["a"], []))

    def test_minimap_counts_unselected_cards_but_not_contact_or_groups(self):
        nodes = [node("card", rendered="encode_png"), node("beside", x=100, rendered="fft"),
                 node("frame", kind="group", rendered="io")]
        rows, findings = inspect(nodes=nodes, minimap=dict(x=79, y=39, w=21, h=50))
        self.assertEqual((rows["minimap"]["missing"], rows["minimap"]["total"]), (["card"], 2))
        self.assertEqual([(f["check"], f["item"]) for f in findings], [("minimap", "card")])
        rows, findings = inspect(nodes=nodes, minimap=None)
        self.assertTrue(rows["minimap"]["hidden"])
        self.assertEqual(findings, [])
        self.assertNotIn("minimap", inspect(nodes=nodes)[0])

    def test_quantities_and_roles_match_whole_values_only(self):
        kept = [("36", "×36"), ("36", "36 com…"), ("36", "Call 36, 2 ms"), ("+4.03 s", "Plan.run +4.03 s"),
                ("A · Baseline", "A\u00a0· Baseline · 14 ms")]
        lost = [("36", "136"), ("36", "36…"), ("36", "36k"), ("36", "36.5"), ("36", "1,36"), ("36", "-36"),
                ("36", "Call ×…"), ("36", ""), ("A · Baseline", "A · Base…"), ("A", "Actor"),
                ("A · Baseline", "Topology")]
        rows = [dict(id=str(i), expected=expected, rendered=rendered)
                for i, (expected, rendered) in enumerate(kept + lost)]
        for check in ("roles", "quantities"):
            result, findings = inspect(**{check: rows})
            self.assertEqual(result[check]["missing"], [str(i) for i in range(len(kept), len(rows))])
            self.assertEqual(len(findings), len(lost))

    def test_lost_detail_is_a_finding_only_where_room_was_not_ruled_out(self):
        row = dict(expected="Ctrl+P", rendered="Ctrl…")
        rows, findings = inspect(details=[dict(row, id="fits", required_px=45, available_px=45),
                                          dict(row, id="tight", required_px=45, available_px=44),
                                          dict(row, id="unsized"), dict(id="unread", expected="3")])
        self.assertEqual(rows["details"]["missing"], ["fits", "tight", "unsized"])
        self.assertEqual((rows["details"]["avoidable"], rows["details"]["unknown"]), (["fits"], ["unread"]))
        self.assertEqual([f["item"] for f in findings], ["fits", "unsized"])

    def test_incomplete_or_misspelled_evidence_is_rejected(self):
        for canvas in (dict(initial_fit=True), dict(minimap=None), dict(nodes=[dict(id="a")]),
                       dict(nodes=[node("a", label="intended")]), dict(nodes=[node("a", rendered=None)]),
                       dict(nodes=[node("a", role="cardTitle")]), dict(nodes=[node("a", role="typo", slot_px=9)]),
                       dict(details=[dict(id="a", expected="3", required_px=9)]), dict(quantity=[])):
            with self.subTest(canvas=canvas), self.assertRaises(ValueError):
                inspect(**canvas)

    def test_design_report_uses_profile_floor_and_keeps_specific_remedies(self):
        canvas = dict(nodes=[node("a", rendered="fft", role="cardTitle", slot_px=17.6)],
                      minimap=dict(x=0, y=0, w=9, h=9))
        with TemporaryDirectory() as folder:
            path = Path(folder) / "frame.json"
            path.write_text(json.dumps(dict(viewport=dict(w=800, h=600), canvas=canvas)), encoding="utf-8")
            output = StringIO()
            with redirect_stdout(output):
                code = design.main([str(catalog.ROOT / "examples" / "editor.yaml"), "--layout", str(path), "--json"])
        self.assertEqual(code, 0)
        findings = {f["check"]: f for f in json.loads(output.getvalue())["layout"]["findings"]}
        self.assertEqual(findings.keys(), {"zoom", "minimap"})
        self.assertIn("18 CSS px", findings["zoom"]["expected"])
        self.assertIn("corner", findings["minimap"]["remedy"])
