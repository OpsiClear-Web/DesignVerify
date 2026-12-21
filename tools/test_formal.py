import json
import unittest
from contextlib import redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import formal
from verification import traces


def diagnostic(data, severity="information"):
    return json.dumps({"severity": severity, "data": data}) + "\r\n"


def dependency_message(rows):
    return diagnostic("DesignVerify: dependencies " + json.dumps(rows))


class AuditTests(unittest.TestCase):
    module = diagnostic("DesignVerify: module audit complete")
    lines = {"base": 4, "z_step": 8, "a_step": 15, "conclusion": 16}
    links = dependency_message([["conclusion", ["a_step", "z_step"]], ["a_step", ["base"]],
                                ["base", []], ["z_step", ["base"]]])
    parity = diagnostic("DesignVerify: parity audit complete (certificates: 2)")
    complete = module + links + parity

    def test_support_includes_shared_ancestors_once_in_source_order(self):
        support = {}
        formal._audit_messages(self.complete, 2, self.lines, support)
        self.assertEqual(support, {"base": (), "z_step": ("base",), "a_step": ("base",),
                                   "conclusion": ("base", "z_step", "a_step")})

    def test_every_stage_is_required_exactly_once_in_order(self):
        for output in ("", self.module, self.parity, self.module * 2, self.parity + self.module,
                       self.module + self.parity, self.module + self.links, self.links + self.parity,
                       self.module + self.parity + self.links, self.links + self.module + self.parity,
                       self.module + self.links * 2 + self.parity, self.complete + self.parity,
                       self.module + diagnostic("unrelated") + self.parity):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "audit completion"):
                formal._audit_messages(output, 2, self.lines)

    def test_diagnostic_invalidates_otherwise_complete_run(self):
        for severity in ("warning", "error"):
            output = self.module + self.links + diagnostic("unapproved axiom", severity) + self.parity
            with self.subTest(severity=severity), self.assertRaisesRegex(ValueError, "unapproved axiom"):
                formal._audit_messages(output, 2, self.lines)

    def test_stage_data_must_be_an_information_string(self):
        for malformed in ("[]\n", diagnostic(None), diagnostic([["base", []]])):
            output = self.module + malformed + self.parity
            with self.subTest(malformed=malformed), self.assertRaisesRegex(ValueError, "Lean diagnostic"):
                formal._audit_messages(output, 2, self.lines)

    def test_invalid_or_ambiguous_json_cannot_report_success(self):
        duplicate = '{"severity":"error","severity":"information","data":"DesignVerify: module audit complete"}\n'
        for output in (self.complete + '{"severity":"error"', duplicate + self.links + self.parity,
                       self.module + diagnostic("DesignVerify: dependencies [") + self.parity):
            with self.subTest(output=output), self.assertRaisesRegex(ValueError, "Invalid Lean diagnostic"):
                formal._audit_messages(output, 2, self.lines)

    def test_parity_success_cannot_hide_a_discarded_observation(self):
        for reported in (self.parity, diagnostic("DesignVerify: parity audit complete")):
            with self.subTest(reported=reported), self.assertRaisesRegex(ValueError, "3 generated certificates"):
                formal._audit_messages(self.module + self.links + reported, 3, self.lines)

    def test_even_unrequested_dependencies_must_be_an_exact_public_graph(self):
        leaf, root = ["leaf", []], ["root", ["leaf"]]
        for rows in (None, {"leaf": [], "root": ["leaf"]}, [], [leaf], [root],
                     [leaf, root, ["other", []]], [leaf, root, root], [leaf, root, ["leaf", ["root"]]],
                     [leaf, "root"], [leaf, ["root"]], [leaf, ["root", [], []]], [leaf, [[], []]],
                     [leaf, ["root", "leaf"]], [leaf, ["root", [[]]]], [leaf, ["root", ["other"]]],
                     [leaf, ["root", ["leaf", "leaf"]]]):
            output = self.module + dependency_message(rows) + self.parity
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "Lean dependenc"):
                formal._audit_messages(output, 2, {"leaf": 1, "root": 2})

    def test_cycles_including_self_edges_publish_nothing(self):
        for rows in ([["a", ["a"]], ["b", []]], [["a", ["b"]], ["b", ["a"]]]):
            output = self.module + dependency_message([["leaf", []], *rows]) + self.parity
            for support in (None, {}):
                with self.subTest(rows=rows, support=support), self.assertRaisesRegex(ValueError, "cycle"):
                    formal._audit_messages(output, 2, {"leaf": 1, "a": 2, "b": 3}, support)
                self.assertFalse(support)

    def test_identical_readings_still_require_distinct_certificates(self):
        plan = {phase: {"min": 0, "max": 100} for phase in ("open", "submit")}
        observed = {phase: {"values": [100]} for phase in plan}
        certificates = []
        self.assertTrue(traces.check("latency", "range", plan, observed, certificates))
        self.assertEqual(len(set(formal._retained(certificates))), len(plan))

    def test_unsupported_or_compound_certificate_is_not_evidence(self):
        goal = "example : sampleRangeOK 0 100 [101] = false"
        proof = " := by decide +kernel"
        for bad in (None, "example : True" + proof, goal + " := by decide", goal + " := by native_decide",
                    goal + " := by sorry --" + proof, goal + proof + "\n" + goal + proof,
                    goal + " --" + proof, "example : false = (by exact false)" + proof):
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "Lean certificate"):
                list(formal._retained([bad]))

    range_rule = {"model": dict(via="range", claim="Every offset fits.", assumes="Offsets in CSS px.",
                                open="Inspect the reference edges."), "proofs": ["sample_range_exact"]}

    def test_strict_verifier_rejects_unauditable_links_even_without_graph_validation(self):
        for proofs in (["share_bounds]\nrun_cmd auditProofs 0"], ["sample_range_exact"] * 2,
                       [False], ["sample_range_exact", "not_a_model_theorem"], ["share_bounds"]):
            rules = {"manual": {}, "type-flush-left": self.range_rule,
                     "type-tracking": dict(self.range_rule, status="proposed", proofs=proofs)}
            with self.subTest(proofs=proofs), self.assertRaisesRegex(ValueError, "proofs"):
                formal.verify(rules, [], {"name": "test"})

    def test_matching_projection_and_theorem_cannot_replace_the_rules_range_check(self):
        model = dict(self.range_rule["model"], via="projection")
        rules = {"type-flush-left": {"model": model, "proofs": [traces.THEOREMS["projection"]]}}
        with self.assertRaisesRegex(ValueError, "type-flush-left"):
            formal.verify(rules, [], {"name": "test"})

    def test_strict_audit_needs_an_adopted_link_not_just_a_proposal(self):
        for rules in ({"manual": {}}, {"manual": {}, "type-tracking": dict(self.range_rule, status="proposed")}):
            with self.subTest(rules=rules), self.assertRaisesRegex(ValueError, "adopted rule"):
                formal.verify(rules, [], {"name": "test"})

    def test_large_partition_checks_the_last_reference(self):
        from formal_cases import _partition

        rules = {str(i): {} for i in range(256)}
        refs = list(rules)
        refs[-1] = "unknown"
        with self.assertRaisesRegex(ValueError, "unknown or unadopted"):
            list(_partition(rules, [{"rules": refs}]))

    def test_soft_keyboard_audit_rejects_a_mobile_only_partition(self):
        import build
        from decisions import load_decisions
        from formal_cases import _selection

        *_, rules = build.catalog("default")
        decisions = load_decisions(build.GRAPH / "decisions.yaml", rules)
        keyboard = next(d for d in decisions if "space-soft-keyboard" in d["rules"])
        keyboard["when"] = "platform:mobile"
        with self.assertRaisesRegex(ValueError, "space-soft-keyboard"):
            list(_selection(rules, decisions))

    def test_missing_profile_is_an_input_error(self):
        with self.assertRaisesRegex(ValueError, "profile"):
            formal.verify({"rule": {"proofs": ["share_bounds"]}}, [], None)

    def test_link_alone_does_not_describe_what_is_checked(self):
        with self.assertRaisesRegex(ValueError, "model"):
            formal.verify({"type-flush-left": {"proofs": ["sample_range_exact"]}}, [], {"name": "test"})


class TraceTests(unittest.TestCase):
    bounds = {"min": 0, "max": 1}
    reading = {"values": [1]}

    def test_rule_selection_requires_matching_adopted_trace_ids(self):
        rule = {"model": {"via": "range"}}
        rules = {"first": rule, "second": rule, "draft": dict(rule, status="proposed"),
                 "configured": {"model": {"via": "profile"}}}
        for planned, observed in ((None, None), ("first", "second"), ("draft", "draft"),
                                  ("configured", "configured"), ("range", "range")):
            plan = {planned: {"sample": self.bounds}} if planned else {}
            actual = {observed: {"sample": self.reading}} if observed else {}
            with self.subTest(planned=planned), self.assertRaises(ValueError):
                formal._trace_results(rules, plan, actual, [])

    def test_negative_trace_reports_the_comparison_separately_from_the_claim(self):
        rid = "type-flush-left"
        plan = {rid: {"first": self.bounds, "second": self.bounds}}
        observed = {rid: {"first": self.reading, "second": {"values": [2]}}}
        row = formal._trace_results({rid: AuditTests.range_rule}, plan, observed, [])[rid]
        self.assertFalse(row["satisfied"])
        self.assertEqual(row["samples"], 2)
        self.assertEqual(row["theorem"], "sample_range_exact")
        self.assertTrue(row["computed"].strip())
        self.assertNotEqual(row["computed"], row["claim"])

    def test_unmodeled_rule_cannot_receive_a_standalone_trace_result(self):
        rules = {"manual": {}, "type-flush-left": AuditTests.range_rule}
        plan = {"manual": {"sample": self.bounds}}
        observed = {"manual": {"sample": self.reading}}
        with self.assertRaisesRegex(ValueError, "manual: no standalone trace check"):
            formal._trace_results(rules, plan, observed, [])

    def test_missing_extra_and_blank_samples_cannot_satisfy_a_plan(self):
        plan, actual = {"a": self.bounds}, {"a": self.reading}
        for expected, observed in (({}, {}), (plan, {}), (plan, dict(actual, b=self.reading)),
                                   (plan, {"A": self.reading}), ({" ": self.bounds}, {" ": self.reading})):
            with self.subTest(observed=observed), self.assertRaises(ValueError):
                traces.check("timing", "range", expected, observed, None)

    def test_shortfall_does_not_hide_invalid_later_samples(self):
        plan = dict(first=self.bounds, second=self.bounds)
        observed = dict(first={"values": [2]}, second=self.reading)
        self.assertFalse(traces.check("timing", "range", plan, observed, None))
        for bad in (None, {"values": [True]}, dict(self.reading, via="range")):
            certificates = []
            with self.subTest(bad=bad), self.assertRaisesRegex(ValueError, "timing.*second"):
                traces.check("timing", "range", plan, dict(observed, second=bad), certificates)
            self.assertEqual(certificates, [])

    def test_renaming_opaque_ids_cannot_change_kernel_input(self):
        def project(name, visible):
            certificates = []
            plan = {name: {"source": [name], "hidden": []}}
            observed = {name: {"visible": [name] if visible else []}}
            self.assertIs(traces.check("selection", "projection", plan, observed, certificates), visible)
            return certificates

        accepted = project("item", True)
        self.assertEqual(project('"]\\nrun_cmd auditProofs "parity"', True), accepted)
        self.assertNotEqual(project("item", False), accepted)

    def test_duplicate_plan_keys_return_only_an_error(self):
        output = StringIO()
        with TemporaryDirectory() as directory, redirect_stdout(output):
            path = Path(directory) / "samples.json"
            path.write_text('{"r":{"row":1,"row":2}}', encoding="utf-8")
            status = formal.main([str(path), str(path)])
        self.assertEqual(status, 2)
        report = json.loads(output.getvalue())
        self.assertIn("duplicate JSON key", report["error"])
        self.assertNotIn("rules", report)
