import unittest

import formal
from verification.trace_sets import CHECKS
from verification.traces import check


def passes(kind, plan, observed):
    return CHECKS[kind][1](plan, observed)[1]


def standalone(rule, via, plan, observed, certificates=None):
    rules = {rule: {"model": {"via": via}}}
    result = formal._trace_results(rules, {rule: {"page": plan}}, {rule: {"page": observed}}, certificates)
    return result[rule]["satisfied"]


class TraceSetTests(unittest.TestCase):
    def test_projection_is_exact_but_not_ordered(self):
        plan = dict(source=["a", "b", "c"], hidden=["b"])
        self.assertTrue(passes("projection", plan, dict(visible=["c", "a"])))
        for visible in ([], ["a"], ["a", "b"], ["a", "d"], ["a", "c", "d"]):
            with self.subTest(visible=visible):
                self.assertFalse(passes("projection", plan, dict(visible=visible)))
        self.assertTrue(passes("projection", dict(source=["a"], hidden=["a"]), dict(visible=[])))

    def test_required_cues_and_operations_are_not_exclusions(self):
        for rule, ids in (
            ("depth-effects", ["pay-label", "pay-focus"]),
            ("color-forced-colors", ["checked", "error"]),
            ("color-not-alone", ["delayed:clock", "cancelled:cross"]),
            ("type-spacing-override", ["address", "continue"]),
            ("type-error-wrap", ["enter-postcode", "choose-delivery"]),
            ("space-device-orientation", ["summary", "submit"]),
            ("state-label-in-name", ["search:search", "book:book"]),
        ):
            plan = dict(source=ids, hidden=[])
            with self.subTest(rule=rule):
                self.assertTrue(standalone(rule, "projection", plan, dict(visible=ids[::-1])))
                self.assertFalse(standalone(rule, "projection", plan, dict(visible=ids[:1])))
                self.assertFalse(standalone(rule, "projection", plan, dict(visible=[])))
                for n in (0, 1):
                    with self.assertRaisesRegex(ValueError, "hidden"):
                        standalone(rule, "projection", dict(plan, hidden=ids[n:]), dict(visible=ids[:n]))

    def test_deliberately_empty_redactions_filters_and_exemptions_are_exact(self):
        for rule in ("state-sensitive-data", "state-single-selection", "state-nonvisual-graph",
                     "state-gesture-alternative", "state-redundant-entry"):
            plan = dict(source=["row-17"], hidden=["row-17"])
            with self.subTest(rule=rule):
                self.assertTrue(standalone(rule, "projection", plan, dict(visible=[])))
                self.assertFalse(standalone(rule, "projection", plan, dict(visible=["row-17"])))

    def test_order_requires_two_shared_records_and_preserves_every_survivor(self):
        plan = dict(before=["a", "b", "c", "d"])
        self.assertTrue(passes("order", plan, dict(after=["new", "b", "other", "d"])))
        for after in ([], ["b", "other"], ["d", "b"], ["a", "d", "c"]):
            with self.subTest(after=after):
                self.assertFalse(passes("order", plan, dict(after=after)))

    def test_only_help_relative_to_shared_content_is_constrained(self):
        rule = "state-consistent-help"
        plan = dict(before=["orders", "cart", "chat"], help=["chat"])
        observed = dict(after=["cart", "orders", "chat"])
        self.assertTrue(standalone(rule, "order", plan, observed))
        self.assertFalse(standalone(rule, "order", plan, dict(after=["cart", "chat", "orders"])))
        # The same reversal is material in a tied sort, where all shared pairs matter.
        self.assertFalse(standalone("state-sort-stability", "order", {"before": plan["before"]}, observed))
        with self.assertRaises(ValueError):
            standalone("state-orientation", "order", plan, observed)

    def test_each_repeated_help_mechanism_is_checked_on_both_sides(self):
        rule = "state-consistent-help"
        plan = dict(before=["home", "faq", "cart", "orders", "chat", "terms"], help=["chat", "faq"])
        good = ["home", "faq", "orders", "local", "cart", "chat"]
        certificates = []
        self.assertTrue(standalone(rule, "order", plan, dict(after=good), certificates))
        for after in (["home", "orders", "faq", "cart", "chat"],
                      ["home", "faq", "orders", "chat", "cart"],
                      ["home", "chat", "faq", "terms"]):
            with self.subTest(after=after):
                reversed_pairs = []
                self.assertFalse(standalone(rule, "order", plan, dict(after=after), reversed_pairs))
                self.assertNotEqual(certificates, reversed_pairs)
        # No opaque content or help label may escape into a generated proof.
        self.assertNotIn("chat", "".join(certificates))
        self.assertNotIn("orders", "".join(certificates))

    def test_help_requires_covered_mechanisms_and_a_real_shared_anchor(self):
        rule = "state-consistent-help"
        plan = dict(before=["account", "chat", "faq"], help=["chat", "faq"])
        good = dict(after=plan["before"])
        for invalid in ({"before": plan["before"]}, dict(plan, help=[]), dict(plan, help=["support"]),
                        dict(plan, help=["chat", "chat"]), dict(plan, help=plan["before"]),
                        dict(plan, before=["account", "chat", "faq", "chat"])):
            with self.subTest(plan=invalid), self.assertRaises(ValueError):
                standalone(rule, "order", invalid, good)
        for after in ([], ["account", "chat"], ["account", "faq"], ["chat", "faq", "local"],
                      ["chat", "faq", "account", "account"]):
            examples = []
            with self.subTest(after=after), self.assertRaisesRegex(ValueError, "second"):
                check(rule, "order", dict(first=plan, second=plan),
                      dict(first=good, second=dict(after=after)), examples)
            self.assertEqual(examples, [])

    def test_bulk_results_cover_exactly_once_and_retry_only_failures(self):
        plan = dict(affected=["a", "b", "c", "d"])
        report = dict(success=["b"], skipped=["c"], failed=["d", "a"], retry=["a"])
        self.assertTrue(passes("partition", plan, report))
        for change in (dict(success=[]), dict(success=["x"]), dict(success=["b", "c"]),
                       dict(skipped=["b"]), dict(retry=["b"]), dict(retry=["c"]), dict(retry=["x"])):
            with self.subTest(change=change):
                self.assertFalse(passes("partition", plan, report | change))

    def test_preservation_rejects_drift_omitted_and_unplanned_keys(self):
        plan = dict(before={"a": "v", "b": "w", "c": "v"}, keep=["a", "b"], omit=["c"])
        self.assertTrue(passes("preserve", plan, dict(after={"b": "w", "a": "v"})))
        for after in ({}, {"b": "w"}, {"a": "w", "b": "v"}, plan["before"], {"a": "v", "b": "w", "x": "v"}):
            with self.subTest(after=after):
                self.assertFalse(passes("preserve", plan, dict(after=after)))
        redact = dict(before={"a": "v"}, keep=[], omit=["a"])
        self.assertTrue(passes("preserve", redact, dict(after={})))

    def test_invariant_state_binds_every_key_but_retry_and_expiry_allow_redaction(self):
        for rule, before in (
            ("time-motion", {"ticket": "Hikari-7A", "view": "open", "focus": "toggle"}),
            ("space-soft-keyboard", {"address": "v3", "postcode": "v1"}),
            ("state-no-focus-stealing", {"viewport": "row7", "focus": "pay"}),
        ):
            plan = dict(before=before, keep=list(before), omit=[])
            with self.subTest(rule=rule):
                self.assertTrue(standalone(rule, "preserve", plan, dict(after=before)))
                for key in before:
                    partial = {k: v for k, v in before.items() if k != key}
                    self.assertFalse(standalone(rule, "preserve", plan, dict(after=partial)))
                    self.assertFalse(standalone(rule, "preserve", plan, dict(after=before | {key: "changed"})))
                    with self.assertRaisesRegex(ValueError, "omit"):
                        standalone(rule, "preserve", dict(plan, keep=list(partial), omit=[key]), dict(after=partial))
        omit_only = dict(before={"focus": "toggle"}, keep=[], omit=["focus"])
        with self.assertRaisesRegex(ValueError, "omit"):
            standalone("time-motion", "preserve", omit_only, dict(after={}))
        for rule in ("time-session-expiry", "state-input-preservation"):
            plan = dict(before={"draft": "rev7", "token": "opaque"}, keep=["draft"], omit=["token"])
            with self.subTest(rule=rule):
                self.assertTrue(standalone(rule, "preserve", plan, dict(after={"draft": "rev7"})))
                self.assertFalse(standalone(rule, "preserve", plan, dict(after=plan["before"])))
                self.assertTrue(standalone(rule, "preserve", dict(plan, keep=[], omit=list(plan["before"])),
                                           dict(after={})))

    def test_opaque_names_and_values_never_enter_the_certificate(self):
        key, value = "private] --", "pseudonym\n#eval 123"
        plan = dict(before={key: value}, keep=[key], omit=[])
        evaluate = CHECKS["preserve"][1]
        accepted, ok = evaluate(plan, dict(after={key: value}))
        self.assertTrue(ok)
        rejected, ok = evaluate(plan, dict(after={key: key}))
        self.assertFalse(ok)
        self.assertNotEqual(accepted, rejected)
        for term in (accepted, rejected):
            self.assertRegex(term, r"\A[A-Za-z]+ [0-9\[\](), ]+\Z")

    def test_malformed_inputs_do_not_become_measurements(self):
        for kind, plan, observed in (
            ("projection", dict(source=[], hidden=[]), dict(visible=[])),
            ("projection", dict(source=["a"], hidden=["x"]), dict(visible=[])),
            ("projection", dict(source=["a", "a"], hidden=[]), dict(visible=["a"])),
            ("projection", dict(source=["a"], hidden=[]), dict(visible=["a", "a"])),
            ("projection", dict(source=["a"], hidden=[]), dict(visible=[True])),
            ("projection", dict(source=["a"], hidden=[]), dict(visible="a")),
            ("order", dict(before=["a", "b"]), dict(after=["a", "a", "b"])),
            ("order", dict(before=["a", "b"]), dict(after=["a", "b"], extra=[])),
            ("order", dict(before=["a", " "]), dict(after=[])),
            ("partition", dict(affected=["a"]), dict(success=["a"], skipped=[], failed=[])),
            ("partition", dict(affected=["a"]), dict(success=[], skipped=[], failed=["a"], retry=["a", "a"])),
            ("preserve", dict(before={}, keep=[], omit=[]), dict(after={})),
            ("preserve", dict(before={"a": "v"}, keep=["a"], omit=["a"]), dict(after={})),
            ("preserve", dict(before={"a": "v"}, keep=[], omit=[]), dict(after={})),
            ("preserve", dict(before={"a": "v"}, keep=["a"], omit=[]), dict(after={"a": 1})),
        ):
            with self.subTest(kind=kind, plan=plan, observed=observed), self.assertRaises(ValueError):
                passes(kind, plan, observed)


if __name__ == "__main__":
    unittest.main()
