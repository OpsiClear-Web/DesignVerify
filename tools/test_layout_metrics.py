import json
import unittest
from contextlib import redirect_stdout
from io import StringIO

import catalog
import design
import formal_cases
import measure
from layout_metrics import ablation, summarize


def metrics(layout, target_px=None):
    return summarize(layout, target_px, measure.inspect_items(layout, target_px))


class LayoutMetricTests(unittest.TestCase):
    def test_target_minimum_and_denominator_follow_input_mode(self):
        layout = {"items": [dict(x=0, y=0, w=24, h=25, interactive=True),
                            dict(x=0, y=30, w=60, h=23.5, interactive=True),
                            dict(x=0, y=60, w=4, h=4)]}
        pointer, = metrics(layout, 24)
        self.assertEqual((pointer["below"], pointer["interactive_count"], pointer["fraction"]), (1, 2, 0.5))
        self.assertEqual(pointer["smallest_side_px"], 23.5)
        touch, = metrics(layout, 44)
        self.assertEqual((touch["target_px"], touch["below"], touch["fraction"]), (44, 2, 1))
        self.assertEqual(metrics(layout, None), [])
        self.assertEqual(metrics({"items": layout["items"][2:]}, 24), [])
        self.assertEqual(metrics({}, 24), [])

    def test_edges_and_centers_use_dimensions_and_preserve_subpixels(self):
        items = [dict(id="a", x=-2, y=-1, w=12, h=8), dict(id="b", x=0.5, y=5, w=14.5, h=13)]
        expected = {"left": 2.5, "right": 5, "top": 6, "bottom": 11, "center-x": 3.75, "center-y": 8.5}
        peers = [dict(id=axis, items=["b", "a"], align=axis) for axis in expected]
        rows = metrics(dict(items=items, peers=peers))
        self.assertEqual({m["align"]: m["spread_px"] for m in rows if m["rule"] == "space-alignment-axes"}, expected)

    def test_reflow_changes_the_declared_set_not_implicit_groups(self):
        items = [dict(id=name, x=0, y=y, w=10, h=10, rank=1, group="row") for name, y in zip("abc", (0, 10, 0))]
        layout = dict(items=items, viewport=dict(w=200, h=100))
        self.assertEqual(metrics(layout), [])
        layout["peers"] = [dict(id="column", items=["a", "b"], align="left")]
        alignment, overlap = metrics(layout)
        self.assertEqual((alignment["spread_px"], overlap["intersections"], overlap["eligible_pairs"]), (0, 0, 1))
        layout["viewport"]["w"] = 100
        items[1].update(x=4, y=9.75)
        alignment, overlap = metrics(layout)
        self.assertEqual((alignment["spread_px"], overlap["fraction"]), (4, 1))

    def test_touching_edges_and_corners_count_as_pairs_but_only_duplicate_boxes_collide(self):
        box = dict(id="a", x=0, y=0, w=10, h=10)
        items = [box, dict(box, id="nested", w=5, h=5), dict(box, id="duplicate"),
                 dict(box, id="right", x=10), dict(box, id="below", y=10)]
        peer = dict(id="cards", items=[item["id"] for item in items])
        overlap, = metrics(dict(items=items, peers=[peer]))
        self.assertEqual((overlap["intersections"], overlap["eligible_pairs"], overlap["excluded_pairs"]), (1, 8, 2))
        self.assertEqual(overlap["fraction"], 1 / 8)
        peer["items"] = ["nested", "a"]
        nested, = metrics(dict(items=items, peers=[peer]))
        self.assertEqual((nested["eligible_pairs"], nested["excluded_pairs"]), (0, 1))
        self.assertIsNone(nested["fraction"])
        self.assertIn("unavailable", nested["detail"])

    def test_decimal_contact_and_viewport_limits_use_the_same_edges_as_parity(self):
        first = dict(id="a", x=12.8, y=0, w=25.6, h=16)
        next_card = dict(first, id="b", x=38.4)
        layout = dict(viewport=dict(w=38.4, h=16), items=[first, next_card],
                      peers=[dict(id="cards", items=["a", "b"])])
        self.assertEqual(measure.gap(first, next_card), 0)
        self.assertEqual(metrics(layout)[0]["intersections"], 0)
        inside, outside, contact = formal_cases._examples(formal_cases.layout_observations(layout))
        self.assertIn("= true", inside)
        self.assertIn("= false", outside)
        self.assertIn("= false", contact)
        next_card["x"] = 38.39999999999999
        self.assertEqual(metrics(layout)[0]["intersections"], 1)
        self.assertIn("= true", list(formal_cases._examples(formal_cases.layout_observations(layout)))[-1])

    def test_fractional_alignment_does_not_turn_containment_into_collision(self):
        card = dict(id="card", x=0, y=0, w=38.4, h=16)
        text = dict(card, id="text", x=12.8, w=25.6)
        peer = dict(id="row", items=["card", "text"], align="right")
        layout = dict(items=[card, text], peers=[peer])
        alignment, overlap = metrics(layout)
        self.assertEqual((alignment["spread_px"], overlap["excluded_pairs"]), (0, 1))
        card["w"] = 38.39999999999999
        alignment, overlap = json.loads(json.dumps(metrics(layout), allow_nan=False))
        self.assertEqual((alignment["spread_px"], overlap["intersections"]), (1e-14, 1))
        peer["align"] = "center-x"
        card.update(x=12.8, w=51.2)
        text.update(x=32, w=12.8)
        self.assertEqual(metrics(layout)[0]["spread_px"], 0)

    def test_invalid_peer_declarations_are_not_ignored(self):
        items = [dict(id="a", x=0, y=0, w=10, h=10), dict(id="b", x=10, y=0, w=10, h=10)]
        pair = dict(id="row", items=["a", "b"])
        invalid = [None, {}, [None], [pair, pair], [dict(items=["a", "b"])], [dict(id="row")],
                   [dict(pair, id=" ")], [dict(pair, id=1)], [dict(pair, layer="base")],
                   [dict(pair, align="baseline")], [dict(pair, align=None)], [dict(pair, align=[])]]
        for names in ("ab", [], ["a"], ["a", "a"], ["a", "missing"], ["a", 1], ["a", []]):
            invalid.append([dict(pair, items=names)])
        for peers in invalid:
            with self.subTest(peers=peers), self.assertRaisesRegex(ValueError, "peers"):
                metrics(dict(items=items, peers=peers))

    def test_nonfinite_bounds_and_spread_fail_even_with_finite_inputs(self):
        a = dict(id="a", x=-1e308, y=0, w=1e307, h=10)
        b = dict(a, id="b", x=1e308)
        peers = [dict(id="row", items=["a", "b"], align="left")]
        for item in (b, dict(b, w=1e308), dict(b, y=1e308, h=1e308), dict(b, w=1)):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, "peers"):
                metrics(dict(items=[a, item], peers=peers))

    def test_example_briefs_distinguish_column_spread_from_cross_column_overlap(self):
        examples = catalog.ROOT / "examples"

        def brief(name, *flags):
            output = StringIO()
            with redirect_stdout(output):
                code = design.main([str(examples / "editor.yaml"), "--layout", str(examples / name), *flags])
            self.assertEqual(code, 0)
            return output.getvalue()

        rows = json.loads(brief("messy.json", "--json"))["layout"]["metrics"]
        spreads = {m["peer_id"]: m["spread_px"] for m in rows if m["rule"] == "space-alignment-axes"}
        self.assertEqual(spreads, {"column-a": 18, "column-b": 47})
        cards = next(m for m in rows if m.get("peer_id") == "cards")
        self.assertEqual((cards["intersections"], cards["eligible_pairs"]), (1, 15))
        text = brief("tidy.json")
        self.assertIn("Measure [space-alignment-axes]: 'column-a': left spread 0 CSS px", text)
        self.assertIn("Measure [space-no-overlap]: 'cards': 0/15", text)
        self.assertIn("Measure [state-target-size]: 0/6 interactive boxes", text)


class LabelAlignmentTests(unittest.TestCase):
    def setUp(self):
        self.button = dict(id="compare", x=10, y=20, w=120, h=40, text_px=16, interactive=True,
                           foreground="#000000", background=["#ffffff"])
        self.label = dict(x=14, y=32, w=45, h=16)

    def test_only_explicit_labels_are_measured_even_without_pointer_input(self):
        items = [self.button, dict(self.button, id="start", label_bounds=self.label)]
        rows = []
        self.assertEqual(measure.inspect_items(dict(items=items), None, label_metrics=rows), [])
        row, = rows
        self.assertEqual((row["item"], row["offset_px"], row["status"]), ("start", 0, "within"))
        self.assertEqual((row["top_gap_px"], row["bottom_gap_px"]), (12, 12))
        self.assertTrue(row["contained"])  # Flush towards one side, not horizontally centred.

    def test_compact_and_tall_controls_share_the_same_font_relative_limit(self):
        for height in (24, 80):
            for offset in (2, -2, 2.125, -2.125):
                with self.subTest(height=height, offset=offset):
                    y = self.button["y"] + (height - self.label["h"]) / 2 - offset
                    item = dict(self.button, h=height, label_bounds=dict(self.label, y=y))
                    issues = measure.inspect_items(dict(items=[item]), 24)
                    if abs(offset) == 2:
                        self.assertEqual(issues, [])
                    else:
                        row, = issues
                        self.assertEqual((row["offset_px"], row["tolerance_px"]), (offset, 2))
                        self.assertIn("too high" if offset > 0 else "too low", row["actual"])

    def test_scaled_offset_and_threshold_do_not_depend_on_screen_origin(self):
        for scale in (1, 1.25, 1.5, 2):
            label = dict(x=100, y=200 + 9.5 * scale, w=35 * scale, h=16 * scale)
            item = dict(x=100, y=200, w=90 * scale, h=40 * scale, label_bounds=label, text_px=20 * scale)
            row = measure.label_alignment(item)
            self.assertEqual((row["offset_px"], row["tolerance_px"], row["status"]),
                             (2.5 * scale, 2.5 * scale, "within"))
            del item["text_px"]
            row = measure.label_alignment(item)
            self.assertEqual((row["tolerance_px"], row["status"]), (2 * scale, "review"))
        small = dict(self.button, text_px=6, label_bounds=dict(self.label, y=36, h=6))
        self.assertEqual(measure.inspect_items(dict(items=[small]), None), [])

    def test_overflow_is_independent_of_centre_even_at_decimal_edges(self):
        item = dict(self.button, x=12.8, w=25.6, label_bounds=dict(self.label, x=12.8, w=25.6))
        self.assertEqual(measure.inspect_items(dict(items=[item]), None), [])
        for change in (dict(x=12.799999999999999), dict(w=25.600000000000005),
                       dict(y=19.5, h=41), dict(y=20, h=40.5)):
            with self.subTest(change=change):
                bad = dict(item, label_bounds=item["label_bounds"] | change)
                finding, = measure.inspect_items(dict(items=[bad]), None)
                self.assertFalse(finding["contained"])
                self.assertLessEqual(abs(finding["offset_px"]), finding["tolerance_px"])
                self.assertIn("outside", finding["actual"])

    def test_invalid_or_unrepresentable_observations_are_not_centred(self):
        invalid = [None, [], {}, self.label | {"unit": "px"}, dict(self.label, w=0), dict(self.label, h=-1),
                   dict(self.label, x=True), dict(self.label, y="32"), dict(self.label, h=float("inf")),
                   dict(self.label, x=float("nan")), dict(self.label, y=1e308, h=1e308)]
        for bounds in invalid:
            with self.subTest(bounds=bounds), self.assertRaisesRegex(ValueError, "label_bounds"):
                measure.validate_layout({"items": [dict(self.button, label_bounds=bounds)]})
        for item in (dict(x=1e308, w=1e308), dict(y=-1e308, label_bounds=dict(self.label, y=1e308)),
                     dict(y=0, h=4e-323, label_bounds=dict(self.label, y=0, h=4.4e-323))):
            with self.subTest(item=item), self.assertRaisesRegex(ValueError, "finite|too small"):
                measure.validate_layout(dict(items=[dict(self.button, label_bounds=self.label) | item]))

    def test_parity_distinguishes_overflow_and_signed_offset_from_optical_judgement(self):
        for y, offset, within in ((30, "2", "true"), (34.125, "(-17 / 8)", "false")):
            item = dict(self.button, label_bounds=dict(self.label, x=9, y=y))
            inside, centre, band = formal_cases._examples(formal_cases.layout_observations(dict(items=[item])))
            self.assertIn("insideBox", inside)
            self.assertIn("= false", inside)
            self.assertIn(f"= {offset} :=", centre)
            self.assertIn(f"= {within} :=", band)
        tiny = dict(self.button, x=1e-60, label_bounds=dict(self.label, x=1e-60))
        with self.assertRaisesRegex(ValueError, "128-bit rational"):
            list(formal_cases._examples(formal_cases.layout_observations(dict(items=[tiny]))))


class AblationTests(unittest.TestCase):
    def setUp(self):
        def attempt(available, errors, ms):
            return dict(available=available, completed=True, errors=errors, ms=ms)

        self.spec = {
            "removed": "second border",
            "tasks": {"find": ["section", "focus"], "save": ["undo"]},
            "with": {"find": attempt(["section", "focus", "shadow"], 2, 100), "save": attempt(["undo"], 0, 10.25)},
            "without": {"find": attempt(["focus", "section"], 0, 20), "save": attempt(["undo"], 0, 10.25)},
        }

    def test_ignore_extras_and_order_but_not_substitutions_even_when_faster(self):
        result = ablation(self.spec)
        self.assertEqual((result["status"], result["case_count"]), ("candidate", 2))
        self.spec["without"]["find"]["available"] = ["section", "extra"]
        observations = []
        result = ablation(self.spec, observations)
        self.assertEqual(result["status"], "loss")
        self.assertEqual(result["cases"]["find"]["missing"]["without"], ["focus"])
        self.assertIn("'find': without missing 'focus'", result["detail"])
        self.assertEqual({v for t, v in observations if t.startswith("projectionOK")}, {"true", "false"})
        self.assertFalse(any("focus" in t or "extra" in t or "section" in t for t, _ in observations))

    def test_incomplete_or_unusable_baseline_is_not_evidence_for_removal(self):
        for arm, expected in (("with", "inconclusive"), ("without", "loss")):
            rows = self.spec[arm]
            for change in (dict(completed=False), dict(available=[])):
                with self.subTest(arm=arm, change=change):
                    result = ablation(self.spec | {arm: dict(rows, find=rows["find"] | change)})
                    self.assertEqual(result["status"], expected)
                    self.assertEqual(result["cases"]["find"]["status"], expected)

    def test_inconclusive_case_does_not_hide_another_cases_loss(self):
        self.spec["with"]["save"]["completed"] = False
        self.spec["without"]["find"].update(available=[], completed=False)
        result = ablation(self.spec)
        self.assertEqual(result["cases"]["find"]["status"], "loss")
        self.assertEqual(result["cases"]["save"]["status"], "inconclusive")
        self.assertIn("without missing 'section', 'focus'; without incomplete", result["detail"])

    def test_better_averages_cannot_cancel_one_slower_or_more_error_prone_case(self):
        rows = self.spec["without"]
        for key, value in (("ms", 10.5), ("errors", 1)):
            with self.subTest(key=key):
                observations = []
                spec = self.spec | {"without": dict(rows, save=rows["save"] | {key: value})}
                result = ablation(spec, observations)
                self.assertEqual(result["status"], "tradeoff")
                self.assertEqual(result["cases"]["save"]["increased"], [key])
                self.assertIn(f"'save': {key} increased", result["detail"])
                self.assertTrue(any(t.startswith("sampleRangeOK") and v == "false" for t, v in observations))

    def test_mixed_integer_decimal_comparison_uses_submitted_values(self):
        # The binary float underlying 1e23 is smaller than the integer below.
        self.spec["with"]["save"]["ms"] = 10**23 - 1
        self.spec["without"]["save"]["ms"] = 1e23
        self.assertEqual(ablation(self.spec)["status"], "tradeoff")

    def test_plans_and_arms_must_match_exactly(self):
        bad = [None, {}, self.spec | {"extra": 1}, self.spec | {"removed": " "}, self.spec | {"removed": ["a", "b"]}]
        for case in (None, " "):
            bad.append(self.spec | {key: {case: self.spec[key]["find"]} for key in ("tasks", "with", "without")})
        for required in ([], ["x", "x"], [" "], [1], "section"):
            bad.append(self.spec | {"tasks": dict(self.spec["tasks"], find=required)})
        bad.append(dict.fromkeys(("tasks", "with", "without"), {}) | {"removed": "border"})
        for arm in ("with", "without"):
            rows = self.spec[arm]
            for invalid in (None, {"find": rows["find"]}, dict(rows, other=rows["save"])):
                bad.append(self.spec | {arm: invalid})
        for spec in bad:
            with self.subTest(spec=spec), self.assertRaisesRegex(ValueError, "ablation"):
                ablation(spec)

    def test_each_attempt_requires_unambiguous_evidence(self):
        for arm in ("with", "without"):
            rows = self.spec[arm]
            trial = rows["find"]
            invalid = [None, {}, dict(trial, extra=True), dict(trial, completed=1)]
            for key, values in (("available", (None, "x", [" "], [1], ["x", "x"])),
                                ("errors", (True, -1, 1.0, float("inf"))),
                                ("ms", (True, -1, "1", float("nan"), float("inf")))):
                invalid.extend(trial | {key: value} for value in values)
            for row in invalid:
                with self.subTest(arm=arm, row=row), self.assertRaisesRegex(ValueError, f"ablation.{arm}"):
                    ablation(self.spec | {arm: dict(rows, find=row)})
