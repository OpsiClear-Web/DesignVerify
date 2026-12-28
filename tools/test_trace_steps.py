import unittest

from measure import parse_json
from policy import LIMITS
from verification.trace_steps import CHECKS
from verification.traces import check


def _passes(kind, plan, **observed):
    return CHECKS[kind][1](plan, observed)[1]


class TraceStepsTests(unittest.TestCase):
    def test_cancel_requires_the_complete_ordered_path(self):
        key = ["edit", "key", "edit"]
        undo = ["edit", "undo", "edit"]
        cancel = ["edit", "cancel", "closed"]
        late = ["closed", "commit", "closed"]
        other = ["elsewhere", "undo", "edit"]
        plan = dict(start="edit", end="closed", edges=[key, undo, cancel, late, other],
                    events=["key", "undo", "key", "cancel"])
        steps = [key, undo, key, cancel]
        self.assertTrue(_passes("transition", plan, steps=steps))
        for wrong in ([key, key, undo, cancel], [key, other, key, cancel], [key, undo, cancel], steps + [late]):
            with self.subTest(steps=wrong):
                self.assertFalse(_passes("transition", plan, steps=wrong))
        for change in (dict(start="elsewhere"), dict(end="edit"), dict(edges=[key, cancel, other])):
            with self.subTest(change=change):
                self.assertFalse(_passes("transition", dict(plan, **change), steps=steps))

    def test_transition_requires_real_triples_and_nonblank_ids(self):
        plan = dict(start="a", end="c", events=["b"], edges=[["a", "b", "c"]])
        for steps in ([], ["abc"], [["a", " ", "c"]], [["a", False, "c"]]):
            with self.subTest(steps=steps), self.assertRaises(ValueError):
                _passes("transition", plan, steps=steps)
        with self.assertRaises(ValueError):
            _passes("transition", plan, steps=plan["edges"], passed=True)

    def test_edit_removes_one_supplied_cluster_in_code_points_not_utf16_units(self):
        plan = dict(text="A\U0001D11E\u0301B", boundaries=[0, 1, 3, 4], start=1, stop=3)
        self.assertTrue(_passes("edit", plan, result="AB"))
        for result in ("A\u0301B", "A\U0001D11EB", "A", "BA", "AB "):
            with self.subTest(result=result):
                self.assertFalse(_passes("edit", plan, result=result))
        self.assertTrue(_passes("edit", dict(text="e\u0301", boundaries=[0, 2], start=0, stop=2), result=""))

    def test_incomplete_boundaries_and_split_or_merged_spans_are_not_plans(self):
        plan = dict(text="e\u0301x", boundaries=[0, 2, 3], start=0, stop=2)
        for bounds in ([0, 2], [2, 3], [0, 2, 2, 3], [0, 2, 1, 3], [False, 2, 3]):
            with self.subTest(bounds=bounds), self.assertRaises(ValueError):
                _passes("edit", dict(plan, boundaries=bounds), result="x")
        for stop in (True, 1, 3):
            with self.subTest(stop=stop), self.assertRaises(ValueError):
                _passes("edit", dict(plan, stop=stop), result=plan["text"][stop:])

    def test_range_includes_both_endpoints_but_no_outlier(self):
        plan = dict(min=-1, max=0.3)
        self.assertTrue(_passes("range", plan, values=[-1, 0, 0.3]))
        self.assertTrue(_passes("range", dict(min=2, max=2), values=[2]))
        for outlier in (-2, 0.30000000000000004):
            self.assertFalse(_passes("range", plan, values=[-1, outlier, 0.3]))
        for values in ([], [False], [float("nan")], [float("inf")]):
            with self.subTest(values=values), self.assertRaises(ValueError):
                _passes("range", plan, values=values)
        with self.assertRaises(ValueError):
            _passes("range", dict(min=2, max=1), values=[1])

    def test_fixed_count_ceilings_cannot_be_relaxed_by_the_plan(self):
        for rule, minimum, maximum in (
            ("type-card-tiers", 0, LIMITS["card_tiers"]),
            ("color-accent-budget", 0, LIMITS["accent_limit"]),
            ("type-pill-labels", 1, 1),
            ("shape-single-divider", 0, 1),
            ("depth-flat-claim", 0, 0),
        ):
            plan = {"card": dict(min=minimum, max=maximum)}
            with self.subTest(rule=rule):
                self.assertTrue(check(rule, "range", plan, {"card": dict(values=[minimum, maximum])}, None))
                too_many = {"card": dict(values=[maximum + 1])}
                self.assertFalse(check(rule, "range", plan, too_many, []))
                with self.assertRaisesRegex(ValueError, "bounds"):
                    check(rule, "range", {"card": dict(min=minimum, max=maximum + 1)}, too_many, [])
                for value in (-1, 0.5):
                    with self.assertRaisesRegex(ValueError, "counts"):
                        check(rule, "range", plan, {"card": dict(values=[value])}, None)
        with self.assertRaisesRegex(ValueError, "bounds"):
            check("type-pill-labels", "range", {"pill": dict(min=0, max=1)}, {"pill": dict(values=[0])}, [])

    def test_a_dense_screen_cannot_lower_its_own_floor(self):
        floor = LIMITS["dense_things"]
        plan = {"worklist": dict(min=floor, max=400)}
        self.assertTrue(check("space-dense-claim", "range", plan, {"worklist": dict(values=[floor])}, []))
        self.assertFalse(check("space-dense-claim", "range", plan, {"worklist": dict(values=[floor - 1])}, []))
        with self.assertRaisesRegex(ValueError, "bounds"):
            check("space-dense-claim", "range", {"worklist": dict(min=floor - 1, max=400)},
                  {"worklist": dict(values=[floor])}, [])

    def test_narrow_reflow_counts_characters_but_tracking_is_signed_and_fractional(self):
        plan = {"narrow": dict(min=10, max=40)}
        self.assertTrue(check("type-measure", "range", plan, {"narrow": dict(values=[16, 30])}, []))
        with self.assertRaisesRegex(ValueError, "counts"):
            check("type-measure", "range", plan, {"narrow": dict(values=[16.5])}, [])
        plan = {"display": dict(min=-0.025, max=-0.015)}
        self.assertTrue(check("type-tracking", "range", plan, {"display": dict(values=[-0.02])}, []))
        self.assertFalse(check("type-tracking", "range", plan, {"display": dict(values=[-0.03])}, []))

    def test_a_signed_offset_is_not_an_absolute_deviation_or_digit_spread(self):
        plan = {"style": dict(min=0, max=0.125)}
        negative = {"style": dict(values=[-0.125])}
        signed = {"style": dict(min=-0.125, max=0.125)}
        self.assertTrue(check("type-flush-left", "range", signed, negative, []))
        for rule in ("type-tabular-numerals", "shape-radius-stroke"):
            with self.subTest(rule=rule):
                self.assertTrue(check(rule, "range", plan, {"style": dict(values=[0, 0.125])}, []))
                self.assertFalse(check(rule, "range", plan, {"style": dict(values=[0.25])}, []))
                for bounds in (plan, signed):
                    with self.assertRaisesRegex(ValueError, "nonnegative"):
                        check(rule, "range", bounds, negative, [])

    def test_json_decimals_cannot_round_into_a_range_or_scaled_mark(self):
        for rule, via, plan, key in (
            ("shape-radius-stroke", "range", dict(min=0, max=1), "values"),
            ("shape-data-integrity", "scale", dict(source=[10], factor=0.1), "marks"),
        ):
            def evaluate(value):
                observed = parse_json(f'{{"sample":{{"{key}":[{value}]}}}}'.encode())
                return check(rule, via, {"sample": plan}, observed, [])

            with self.subTest(rule=rule):
                self.assertTrue(evaluate("1.0"))
                self.assertFalse(evaluate("1.0000000000000002"))
                with self.assertRaisesRegex(ValueError, "decimal"):
                    evaluate("1.0000000000000001")

    def test_safety_checks_cannot_fall_back_to_an_unrelated_kind(self):
        for rule in ("time-limits", "time-flashing", "time-motion", "state-consistent-help"):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                check(rule, "projection", {"run": dict(source=["posted"], hidden=[])},
                      {"run": dict(visible=["posted"])}, [])

    def test_scale_uses_exact_decimal_products_at_every_index(self):
        plan = dict(source=[-3, 0, 3], factor=0.1)
        self.assertTrue(_passes("scale", plan, marks=[-0.3, 0, 0.3]))
        for marks in ([-0.3, 0], [-0.3, 0, 0.3, 0], [-0.3, 0.01, 0.3],
                      [0.3, 0, -0.3], [-0.3, 0, 0.30000000000000004]):
            with self.subTest(marks=marks):
                self.assertFalse(_passes("scale", plan, marks=marks))
        for factor in (0, -1, True, float("inf")):
            with self.subTest(factor=factor), self.assertRaises(ValueError):
                _passes("scale", dict(plan, factor=factor), marks=[0, 0, 0])
