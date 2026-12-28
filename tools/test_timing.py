import unittest

from verification import traces


def _check(rule, plan, observed, certificates=None):
    return traces.check(rule, "range", {"trial": plan}, {"trial": observed}, certificates)


class TimingTests(unittest.TestCase):
    window = {"start_s": 12.5}
    flashes = dict(start_s=12.5, end_s=13.5, general=4, red=3, peak_union_sr=0.006)
    action = {"simple_action": "stay"}

    def test_counts_are_separate_but_simultaneous_area_is_combined(self):
        large = {"peak_union_sr": 0.006000000000000001}
        for change, expected in (({}, True), (large, False), (dict(large, general=3), True),
                                 (dict(large, general=0, red=4), False), (dict(red=5), True),
                                 (dict(general=0, red=0, peak_union_sr=0), True)):
            with self.subTest(change=change):
                self.assertIs(_check("time-flashing", self.window, self.flashes | change, []), expected)

    def test_flash_window_and_both_inputs_required_even_if_one_branch_would_pass(self):
        for change in (dict(start_s=12.6, end_s=13.6), dict(end_s=13.49), dict(general=-1),
                       dict(red=False), dict(red=3.5), dict(general=4.0), dict(peak_union_sr=-0.001),
                       dict(general=0, peak_union_sr=float("inf")), dict(general_sr=0.003, red_sr=0.004)):
            with self.subTest(change=change), self.assertRaises(ValueError):
                _check("time-flashing", self.window, self.flashes | change)
        with self.assertRaises(ValueError):
            _check("time-flashing", self.window, dict(start_s=12.5, end_s=13.5, general=3, red=2))

    def test_ten_consecutive_effective_extensions_not_warning_lead_or_later_retries(self):
        ready = [25, 5, 25, True]
        nine = [ready] * 9
        for rows, expected in (([], False), (nine, False), (nine + [ready], True),
                               (nine + [[32.3, 12.3, 32.3, True]], True),
                               (nine + [ready, [25, 0, 0, False]], True),
                               (nine + [[25, 10, 25, True]], False),
                               (nine + [[25, 5, 24.9, True]], False),
                               (nine + [[25, 5.000000000000001, 25, True]], False),
                               (nine + [[25, 5, 25, False], ready], False)):
            with self.subTest(rows=rows):
                self.assertIs(_check("time-limits", self.action, dict(self.action, extensions=rows), []), expected)

    def test_malformed_intervals_and_outcomes_cannot_hide_after_a_shortfall_or_success(self):
        for bad in ([25, -1, 23, True], [25, 23, 22, False], [25, 5, 26, True], [25, 5, 25],
                    [25, 5, 25, 1], [25, False, 25, True], [float("nan"), 0, 25, True]):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                rows = [[25, 5, 25, True]] * 10 + [bad]
                _check("time-limits", self.action, dict(self.action, extensions=rows))
        for observed in (dict(self.action, extensions=[[25, 5, 25, False], [25, 5, 26, True]]),
                         dict(simple_action="other", extensions=[]), dict(self.action, extensions=10), self.action):
            with self.subTest(observed=observed), self.assertRaises(ValueError):
                _check("time-limits", self.action, observed)

    def test_neither_rule_allows_caller_chosen_range_limits(self):
        for rule in ("time-flashing", "time-limits"):
            with self.subTest(rule=rule), self.assertRaises(ValueError):
                _check(rule, dict(min=0, max=1000), dict(values=[15]))
