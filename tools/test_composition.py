import unittest

import composition
import measure


def box(name, **changes):
    return dict(id=name, x=0, y=0, w=10, h=10) | changes


def layout(*items, **options):
    spec = dict(items=[item["id"] for item in items], **options)
    return dict(items=list(items), viewport=dict(w=100, h=50), composition=spec)


def metrics(data, observations=None):
    measure.validate_layout(data)
    return {m["rule"]: m for m in composition.inspect(data, observations)}


class CompositionTests(unittest.TestCase):
    def test_only_explicit_items_contribute_and_decimal_centres_are_exact(self):
        data = layout(box("left", x=0.1, y=-1, w=0.2, h=1), box("right", x=4.7, y=2, w=1, h=2))
        data["viewport"] = dict(w=5.4, h=4)
        data["items"].append(box("outside cohort", x=100, y=400))
        observations = []
        rows = metrics(data, observations)
        self.assertEqual(set(rows), {"space-balance", "color-palette", "time-first-glance"})
        for row in rows.values():
            self.assertEqual((row["item_count"], row["grade"]), (2, "heuristic"))
        balance = rows["space-balance"]
        self.assertEqual((balance["displacement_x"], balance["displacement_y"]), (0, -3 / 16))
        self.assertEqual(observations, [
            ("centroidDisplacement [((1 / 5), 1), ((26 / 5), 1)] (27 / 10) (27 / 5)", "some 0"),
            ("centroidDisplacement [((-1 / 2), 1), (3, 1)] 2 4", "some (-3 / 16)"),
        ])
        del data["composition"]
        self.assertEqual(metrics(data), {})

    def test_displacement_is_signed_unclipped_and_scale_independent(self):
        for k in (1, 3):
            data = layout(box("a", x=100*k, y=-125*k, w=10*k, h=10*k),
                          box("b", x=150*k, y=-85*k, w=30*k, h=10*k))
            data["viewport"] = dict(w=100*k, h=50*k)
            row = metrics(data)["space-balance"]
            self.assertEqual((row["displacement_x"], row["displacement_y"]), (0.85, -2.5))

    def test_cancellation_does_not_hide_out_of_bound_formal_inputs(self):
        data = layout(box("a", x=-1e-40, w=2e-40), box("b", x=90, w=20))
        self.assertEqual(metrics(data)["space-balance"]["displacement_x"], 0)
        with self.assertRaisesRegex(ValueError, "128-bit"):
            metrics(data, [])

    def test_unrepresentable_offsets_do_not_become_infinity_or_zero(self):
        for x, width, extent in ((1e308, 1, 1e-100), (5e-324, 1e308, 1e308)):
            data = layout(box("a", x=x, w=width), box("b", x=x, w=width))
            data["viewport"]["w"] = extent
            with self.subTest(x=x), self.assertRaisesRegex(ValueError, "displacement"):
                metrics(data)

    def test_same_opaque_ink_is_compared_by_composited_not_source_ground(self):
        data = layout(box("solid", foreground="#dd5500", background=["#808080"]),
                      box("layer", foreground="#Dd5500fF", background=["#FFFFFF", "#0000007f"]),
                      box("subtle", foreground="#DD5500", background=["#808080", "#81808001"]),
                      box("other ink", foreground="#EEEEEE", background=["#000000"]),
                      box("ghost", foreground="#DD550080", background=["#FFFFFF"]),
                      box("shadow", foreground="#DD550080", background=["#000000"]),
                      box("missing", foreground="#DD5500"))
        row = metrics(data)["color-palette"]
        self.assertEqual(row["insufficient"], ["ghost", "shadow", "missing"])
        self.assertEqual((row["sampled_count"], row["comparable_pairs"], row["context_pairs"]), (4, 3, 2))
        group, = row["groups"]
        self.assertEqual(group["foreground"], "#DD5500")
        first, second = group["grounds"]
        self.assertEqual(first, dict(rgb=[128, 128, 128], items=["solid", "layer"]))
        self.assertEqual(second["items"], ["subtle"])
        self.assertGreater(second["rgb"][0], 128)

    def test_incomplete_or_tied_ranks_do_not_imply_a_successful_comparison(self):
        data = layout(box("a", rank=1, text_px=16, weight=500, foreground="#333333"),
                      box("b", rank=2, text_px=18, weight=600, foreground="#333333", background=["#FFFFFF"]))
        rows = metrics(data)
        palette, hierarchy = rows["color-palette"], rows["time-first-glance"]
        self.assertEqual((palette["comparable_pairs"], palette["context_pairs"]), (0, None))
        self.assertEqual((hierarchy["eligible_pairs"], hierarchy["comparable_pairs"]), (1, 0))
        self.assertEqual(hierarchy["insufficient"], ["a"])
        self.assertIn("No comparable", hierarchy["detail"])
        data["items"][0].update(rank=2, background=["#000000"])
        hierarchy = metrics(data)["time-first-glance"]
        self.assertEqual((hierarchy["eligible_pairs"], hierarchy["comparable_pairs"]), (0, 0))

    def test_only_lower_priority_matching_or_exceeding_every_cue_competes(self):
        def text(name, **changes):
            return box(name, rank=2, text_px=18, weight=600, foreground="#555555", background=["#FFFFFF"]) | changes

        data = layout(text("tie"), text("stronger", text_px=19, weight=650, foreground="#444444"),
                      text("faint", text_px=25, weight=800, foreground="#00000080"),
                      text("light", text_px=25, weight=500, foreground="#000000"),
                      text("small", text_px=16, weight=800, foreground="#000000"),
                      text("primary", rank=1), text("peer", rank=1, text_px=24, weight=700, foreground="#222222"),
                      box("weight?", rank=3, text_px=24), box("size?", rank=3, weight=700), box("rank?"))
        row = metrics(data)["time-first-glance"]
        self.assertEqual((row["eligible_pairs"], row["comparable_pairs"]), (24, 10))
        self.assertEqual(row["insufficient"], ["weight?", "size?", "rank?"])
        self.assertEqual(row["conflicts"], [dict(higher="primary", lower="tie"),
                                            dict(higher="primary", lower="stronger")])

    def test_signals_and_form_role_variation_are_separate_with_opaque_parity(self):
        private = 'private"]\n#eval 123'
        cues = {
            "open": dict(form="rail", role="link", offers=["open", private], signals=["open", "rename"]),
            "status": dict(form="rail", role="status", offers=[], signals=["hover"]),
            "press": dict(form="button", role="link", offers=["press"], signals=[]),
            private: dict(form="rail", role="status", offers=[], signals=[]),
            "save": dict(form="disk", role="save", offers=["save", "copy"], signals=["copy", "save"]),
        }
        data = layout(*(box(name, interactive=bool(cue["offers"])) for name, cue in cues.items()), cues=cues)
        observations = []
        rows = metrics(data, observations)
        actions, identity = rows["shape-signifiers"], rows["shape-identity-cue"]
        self.assertEqual((actions["offer_count"], actions["signal_count"]), (5, 5))
        self.assertEqual(actions["missing"], {"open": [private], "press": ["press"]})
        self.assertEqual(actions["unsupported"], {"open": ["rename"], "status": ["hover"]})
        self.assertEqual((identity["form_count"], identity["role_count"]), (3, 3))
        self.assertEqual(identity["shared_forms"], {"rail": {"link": ["open"], "status": ["status", private]}})
        self.assertEqual(identity["varied_roles"], {"link": {"rail": ["open"], "button": ["press"]}})
        self.assertNotIn("private", str(observations))
        self.assertEqual(observations[2:], [("projectionOK [0, 1] [] [0, 2]", "false"),
                                            ("projectionOK [0] [] []", "false"),
                                            ("projectionOK [0] [] []", "false"),
                                            ("projectionOK [0, 1] [] [1, 0]", "true")])

    def test_invalid_composition_or_cue_coverage_is_not_ignored(self):
        data = layout(box("a"), box("b"))
        spec = data["composition"]
        with self.assertRaisesRegex(ValueError, "viewport"):
            metrics(dict(items=data["items"], composition=spec))
        invalid = [None, {}, [], dict(spec, weights=[])]
        invalid.extend(dict(items=ids) for ids in (None, "ab", [], ["a"], ["a", "a"], ["a", " "],
                                                   ["a", "missing"], ["a", []]))
        invalid.extend(dict(spec, cues=cues) for cues in (None, [], {}, {"a": {}}, {"a": {}, "b": {}, "c": {}}))
        for bad in invalid:
            with self.subTest(spec=bad), self.assertRaisesRegex(ValueError, "composition"):
                metrics(dict(data, composition=bad))

    def test_bad_late_cue_cannot_leave_partial_parity_evidence(self):
        active = dict(form="line", role="link", offers=["open"], signals=["open"])
        passive = dict(form="dot", role="status", offers=[], signals=[])
        bad = [None, {}, dict(passive, style="round"), dict(passive, form=" "), dict(passive, role=1), active]
        for field in ("offers", "signals"):
            bad.extend(passive | {field: ids} for ids in (None, "open", {}, [""], [False], ["go", "go"]))
        for cue, item in ([(cue, box("b", interactive=False)) for cue in bad] +
                          [(passive, box("b")), (passive, box("b", interactive=True))]):
            data = layout(box("a", interactive=True), item, cues={"a": active, "b": cue})
            observations = []
            with self.subTest(cue=cue, item=item), self.assertRaisesRegex(ValueError, "composition.cues"):
                metrics(data, observations)
            self.assertEqual(observations, [])


if __name__ == "__main__":
    unittest.main()
