"""An approved ordered workflow cannot be replaced by a bag of successful observations."""
import json
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from verification.scopecheck import digest
from verification.workflow import validate_coverage, validate_flow, verify_flows


class WorkflowTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name).resolve()
        start, edited, saved = {"value": [False]}, {"value": [0]}, {"value": [0], "saved": True}
        self.edit = dict(kind="state", id="edit", before=start, after=edited)
        self.save = dict(kind="state", id="save", before=edited, after=saved)
        self.case = dict(workflow="settings", flow=[self.edit, self.save])
        self.run = dict(build="B1", capture_id="session-1", flows={})
        self.first = dict(id="edit", ms=0, before=start, after=edited)
        self.last = dict(id="save", ms=1.5, before=edited, after=dict(saved=True, value=[0]))
        self.proof = dict(scope="form", build="B1", capture_id="session-1", case_sha256=digest(self.case),
                          steps=[self.first, self.last])

    def pin(self, proof):
        data = json.dumps(proof).encode() if isinstance(proof, dict) else proof
        (self.root / "flow.json").write_bytes(data)
        self.run["flows"]["form"] = dict(artifact="flow.json", sha256=sha256(data).hexdigest())

    def verify(self):
        cases = {"form": self.case}
        verify_flows(cases, cases, self.run, self.root)

    def test_inventory_needs_distinct_identified_transitions_and_a_typed_chain(self):
        validate_flow(self.case)
        for flow in (None, {}, [], [None], [dict(self.edit, id=" ")], [dict(self.edit, kind=[])],
                     [dict(self.edit, kind="open")], [dict(self.edit, passed=True)],
                     [dict(self.edit, before={})], [dict(self.edit, after=[1])],
                     [dict(self.edit, after={"value": [False]})], [self.edit, dict(self.save, id="edit")],
                     [self.edit, dict(self.save, before={"value": [False]})]):
            with self.subTest(flow=flow), self.assertRaises(ValueError):
                validate_flow(dict(flow=flow))

    def test_ignored_callbacks_and_duplicate_submissions_preserve_the_exact_approved_state(self):
        pending = dict(payment="pending", receipts=0)
        paid = dict(payment="paid", receipts=1)
        paid_step = dict(id="ack", kind="state", before=pending, after=paid)
        for reason in ("ignored-callback", "duplicate-submission"):
            ignore = dict(id="late", kind="state", before=paid, after=paid, invariant=reason)
            self.case["flow"] = [paid_step, ignore]
            validate_flow(self.case)
            first = dict(id="ack", ms=10, before=pending, after=paid)
            last = dict(id="late", ms=20, before=paid, after=paid)
            proof = dict(self.proof, case_sha256=digest(self.case), steps=[first, last])
            self.pin(proof)
            self.verify()
            for wrong in (pending, dict(paid, receipts=2), dict(paid, receipts=True)):
                self.pin(dict(proof, steps=[first, dict(last, after=wrong)]))
                with self.subTest(reason=reason, wrong=wrong), self.assertRaisesRegex(ValueError, "after differs"):
                    self.verify()
            for flow in ([ignore], [paid_step, dict(ignore, after=pending)],
                         [paid_step, dict(ignore, invariant=True)], [paid_step, dict(ignore, invariant="skip")]):
                with self.subTest(flow=flow), self.assertRaisesRegex(ValueError, "invariant"):
                    validate_flow(dict(flow=flow))

    def test_trace_is_pinned_to_this_case_and_capture_without_submitted_verdicts(self):
        self.pin(self.proof)
        self.verify()
        (self.root / "flow.json").write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.verify()
        for key in ("scope", "case_sha256", "build", "capture_id", "result"):
            self.pin(self.proof | {key: "other"})
            with self.subTest(key=key), self.assertRaises(ValueError):
                self.verify()
        self.pin(b'{"steps":[], "steps":[]}')
        with self.assertRaisesRegex(ValueError, "duplicate JSON key"):
            self.verify()
        self.pin(self.proof)
        self.run["flows"]["form"]["passed"] = True
        with self.assertRaisesRegex(ValueError, "flow"):
            self.verify()

    def test_trace_must_include_every_transition_in_order_with_the_approved_types(self):
        first, last = self.first, self.last
        for steps in ([first], [first, last, last], [last, first], [first, dict(last, id="edit")],
                      [dict(first, before={"value": [0]}), last], [first, dict(last, before={"value": [False]})],
                      [first, dict(last, after={"saved": 1, "value": [0]})], [first, dict(last, result="PASS")],
                      [dict(first, after={"value": [0.0]}), dict(last, before={"value": [0.0]})]):
            self.pin(dict(self.proof, steps=steps))
            with self.subTest(steps=steps), self.assertRaises(ValueError):
                self.verify()

    def test_times_are_nonnegative_finite_and_strictly_increasing(self):
        for start, end in ((-1, 1), (1, 1), (2, 1), (True, 2), (0, "1"), (0, float("inf"))):
            self.pin(dict(self.proof, steps=[dict(self.first, ms=start), dict(self.last, ms=end)]))
            with self.subTest(start=start, end=end), self.assertRaises(ValueError):
                self.verify()


class CoverageTests(unittest.TestCase):
    def test_case_capabilities_match_its_own_operations_and_applicable_rules(self):
        rules = dict.fromkeys(("shape-aggregation", "shape-identity-stability", "shape-groups", "space-no-overlap"))
        scopes = {"inspect": dict(exclude={}), "edit": dict(exclude={"shape-aggregation": {}})}
        inspect = dict(graph_operations=["collapse"], flow=[dict(kind="collapse")])
        edit = dict(graph_operations=["copy", "port-reorder", "move", "route"],
                    flow=[dict(kind="copy"), dict(kind="ports", edit="reorder"), dict(kind="move"), dict(kind="route")])
        cases = {"inspect": inspect, "edit": edit}
        validate_coverage(cases, scopes, rules)
        for scope, case in cases.items():
            for i in range(len(case["flow"])):
                for field in ("graph_operations", "flow"):
                    reduced = dict(case, **{field: case[field][:i] + case[field][i + 1:]})
                    with self.subTest(scope=scope, field=field, i=i), self.assertRaisesRegex(ValueError, "graph_operations"):
                        validate_coverage(cases | {scope: reduced}, scopes, rules)
        edit["graph_operations"].append("collapse")
        edit["flow"].append(dict(kind="collapse"))
        with self.assertRaisesRegex(ValueError, "edit.*shape-aggregation"):
            validate_coverage(cases, scopes, rules)

    def test_read_only_needs_explicit_capabilities_not_edit_commands_or_rule_exclusions(self):
        case = dict(flow=[dict(kind="state")])
        cases, scopes = {"map": case}, {"map": dict(exclude={})}
        rules = {"space-no-overlap": {}}
        validate_coverage(cases, scopes, rules)  # Also applies to ordinary screens.
        rules.update({"shape-groups": {}, "shape-identity-stability": {}})
        with self.assertRaisesRegex(ValueError, "approve graph_operations"):
            validate_coverage(cases, scopes, rules)
        case["graph_operations"] = []
        validate_coverage(cases, scopes, rules)
        rules["shape-aggregation"] = {}
        with self.assertRaisesRegex(ValueError, "missing collapse"):
            validate_coverage(cases, scopes, rules)
        case.update(graph_operations=["collapse"], flow=[dict(kind="collapse")])
        validate_coverage(cases, scopes, rules)


if __name__ == "__main__":
    unittest.main()
