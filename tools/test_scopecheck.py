"""Exercise inventory coverage and separation of release responsibilities."""
import unittest
from datetime import date, datetime, timezone
from hashlib import sha256

from verification.runtime import PLAYWRIGHT_VERSION
from verification.scopecheck import (
    digest, expand_exclusions, governance, inventory_cases, utc_time, validate_inventory, validate_privacy,
)


TODAY = date(2026, 1, 2)


class InventoryTests(unittest.TestCase):
    def setUp(self):
        typical = dict(display="desktop", input="mouse", accessibility="standard", language="en",
                       data="small", environment="online", lifecycle="start")
        boundary = dict(display="phone", input="touch", accessibility="zoom", language="ar",
                        data="max", environment="offline", lifecycle="resume")
        desktop = dict(refresh_hz=60, dpr=1, scale=1, viewport=dict(w=1280, h=800),
                       forced_colors=False, reduced_motion=False)
        phone = dict(desktop, refresh_hz=120, dpr=2.5, scale=2, viewport=dict(w=360, h=640), reduced_motion=True)
        self.cases = {
            "browse": dict(screen="index", component="list", workflow="search", conditions=typical,
                           tags=["representative"], device=desktop, browser=None,
                           flow=[dict(id="find", kind="state", before={"query": ""}, after={"query": "a"})],
                           expected=dict(items={}, actions={}, events={})),
            "edit": dict(screen="detail", component="form", workflow="save", conditions=boundary,
                         tags=["boundary", "high-risk"], device=phone, browser=None,
                         flow=[dict(id="save", kind="state", before={"dirty": True}, after={"dirty": False})],
                         expected=dict(items={"title": "text", "save": "ui"}, actions={"save": "undo"},
                                       events=dict(frame=["drag"], input=["drag"]))),
        }
        self.inventory = dict(product="Desk", build="B7", implementer="Straße", screens=["index", "detail"],
                              built_at="2026-01-02T03:04:05.1Z", delivery={},
                              risks=[dict(workflow="save", conditions=dict(input="touch", environment="offline"))],
                              components=["list", "form"], workflows=["search", "save"], cases=self.cases,
                              support={key: [value, boundary[key]] for key, value in typical.items()})
        self.plan = dict(product="Desk", scopes={key: dict(exclude={}, exceptions={}) for key in self.cases},
                         scenarios={"active": dict(scope="edit"), "omitted": dict(reviewer="QA")},
                         privacy=dict(reviewer="Privacy", purpose="Release verification", retain_until="2026-01-02"),
                         shared_exclusions={}, sources={}, migration=None, feedback=None)
        self.run = dict(product="Desk", build="B7", collector="Test CI", observations=[dict(reviewer="QA")],
                        capture_id="session-1", captured_at="2026-01-02T03:04:06Z",
                        privacy=dict(reviewer="QA", synthetic_or_redacted=True),
                        scenarios={"active": dict(reviewer="QA")})

    def validate(self):
        validate_privacy(self.plan, self.run, TODAY)
        return validate_inventory(self.inventory, self.plan, self.run)

    def test_representative_subset_binds_each_scope_to_its_own_conditions(self):
        before = self.validate()
        self.cases["edit"]["conditions"]["language"] = "中文"
        self.inventory["support"]["language"] = ["中文", "en"]
        after = self.validate()
        self.assertEqual(before["browse"], after["browse"])
        self.assertNotEqual(before["edit"], after["edit"])
        self.assertEqual(digest({"z": "中文", "a": 2}), sha256('{"a":2,"z":"中文"}'.encode()).hexdigest())

    def test_capture_requires_id_and_cannot_predate_build(self):
        self.run["captured_at"] = "2026-01-02T03:04:05.100000Z"
        self.assertEqual(utc_time(self.inventory["built_at"]), datetime(2026, 1, 2, 3, 4, 5, 100000, timezone.utc))
        self.assertEqual(self.validate()["edit"], digest(self.cases["edit"]))
        for value in (None, " ", 1):
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "capture_id"):
                validate_inventory(self.inventory, self.plan, dict(self.run, capture_id=value))
        self.run["captured_at"] = "2026-01-02T03:04:05.099999Z"
        with self.assertRaisesRegex(ValueError, "predates"):
            self.validate()

    def test_only_unambiguous_utc_timestamps_are_accepted(self):
        for value in (None, 123, "2026-01-02", "2026-01-02Z", "2026-02-29T00:00:00Z", "2026-01-02T01:00:00",
                      "2026-01-02T03:04:05+00:00", "2026-01-02T03:04:05+01:00Z", "2026-01-02T03:04:05.1234567Z"):
            with self.subTest(value=value), self.assertRaises(ValueError):
                inventory_cases(dict(self.inventory, built_at=value))
            with self.subTest(value=value), self.assertRaises(ValueError):
                validate_inventory(self.inventory, self.plan, dict(self.run, captured_at=value))

    def test_risks_need_simultaneous_coverage_in_the_right_high_risk_workflow(self):
        for workflow, conditions in (("save", dict(input="touch", language="en")),
                                     ("search", dict(input="touch", language="ar")),
                                     ("search", dict(input="mouse", language="en")),
                                     ("unknown", dict(input="touch", language="ar")),
                                     ("save", dict(input="touch", browser="mobile")),
                                     ("save", dict(input="touch", language="unknown")),
                                     ("save", dict(input="touch")), ("save", [])):
            risks = [*self.inventory["risks"], dict(workflow=workflow, conditions=conditions)]
            with self.subTest(workflow=workflow, conditions=conditions), self.assertRaisesRegex(ValueError, "risk"):
                inventory_cases(dict(self.inventory, risks=risks))
        for risks in ([], {}, [None], [dict(self.inventory["risks"][0], other=True)]):
            with self.subTest(risks=risks), self.assertRaisesRegex(ValueError, "risk"):
                inventory_cases(dict(self.inventory, risks=risks))

    def test_device_parameters_are_typed_finite_and_physical(self):
        case = self.cases["edit"]
        device = case["device"]
        for key, values in (("refresh_hz", [0, -1, True, "120", float("inf")]),
                            ("dpr", [False, 0, -2, float("nan")]), ("scale", [0.99, True, float("inf")]),
                            ("forced_colors", [0, "false"]), ("reduced_motion", [1, None]),
                            ("viewport", [None, {"w": 10}, dict(w=1, h=2, x=0), dict(w=True, h=2),
                                          dict(w=20, h=2.0), dict(w=0, h=10)]), ("extra", [True])):
            for value in values:
                case["device"] = {**device, key: value}
                with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "device"):
                    inventory_cases(self.inventory)

    def test_labels_cannot_hide_different_devices_or_flags(self):
        base = self.cases["browse"]
        for key, value in (("refresh_hz", 120), ("dpr", 2), ("scale", 1.5), ("viewport", dict(w=1280, h=720)),
                           ("forced_colors", True), ("reduced_motion", True)):
            self.cases["other"] = dict(base, device={**base["device"], key: value})
            axis = "accessibility" if isinstance(value, bool) else "display"
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, axis):
                inventory_cases(self.inventory)

    def test_explicit_refresh_rates_must_match_even_on_a_unique_display(self):
        case = self.cases["browse"]
        for display in ("desktop-120Hz", "59.94 HZ", "60hz / 120hz"):
            case["conditions"]["display"] = self.inventory["support"]["display"][0] = display
            with self.subTest(display=display), self.assertRaisesRegex(ValueError, "refresh_hz"):
                inventory_cases(self.inventory)
        case["conditions"]["display"] = self.inventory["support"]["display"][0] = "desktop-59.94 Hz"
        case["device"]["refresh_hz"] = 59.94
        self.assertEqual(self.validate()["browse"], digest(case))

    def test_inventory_requires_an_approved_flow_and_pins_its_effect(self):
        case = self.cases["browse"]
        before = inventory_cases(self.inventory)
        case["flow"][0]["after"]["query"] = "b"
        self.assertNotEqual(before["browse"], inventory_cases(self.inventory)["browse"])
        case["flow"] = []
        with self.assertRaises(ValueError):
            inventory_cases(self.inventory)
        del case["flow"]
        with self.assertRaisesRegex(ValueError, "flow"):
            inventory_cases(self.inventory)

    def test_graph_capabilities_are_pinned_independently_of_the_observations(self):
        case = self.cases["browse"]
        ordinary = inventory_cases(self.inventory)["browse"]
        case["graph_operations"] = []
        self.assertNotEqual(inventory_cases(self.inventory)["browse"], ordinary)
        for operations in (None, False, {}, "move", ["edit"], ["move", "move"], ["move"], ["port-delete"]):
            case["graph_operations"] = operations
            with self.subTest(operations=operations), self.assertRaisesRegex(ValueError, "graph_operations"):
                inventory_cases(self.inventory)

    def test_case_targets_and_action_modes_are_bound_before_planning(self):
        case = self.cases["edit"]
        expected = case["expected"]
        hashes = set()
        confirm = dict(mode="confirm", target="Atlas", loss="all files", control="delete-project")
        name = dict(path=["project", "name"], unit="identity")
        tag = dict(path=["project", "tag"], unit="metadata")
        auto = dict(mode="concurrent", local=[name], remote=[tag])
        resolve = dict(mode="resolve", local=[name], remote=[name], control="merge", resolved={"project": {"name": "AB"}})
        for mode in ("undo", auto, dict(auto, remote=[tag, tag]), resolve, dict(resolve, control="keep-other"),
                     dict(resolve, resolved={"project": {"name": "B"}}), confirm, dict(confirm, target="Orion")):
            expected["actions"]["save"] = mode
            hashes.add(inventory_cases(self.inventory)["edit"])
        self.assertEqual(len(hashes), 8)
        for mode in ("confirm", {"mode": "confirm"}, dict(confirm, mode="undo"), dict(confirm, target=" "),
                     dict(confirm, loss=None), dict(confirm, control=1), dict(confirm, extra=True),
                     "concurrent", "resolve", dict(auto, local=[]), dict(auto, remote=[name]),
                     dict(auto, remote=[dict(tag, unit="identity")]), dict(auto, remote=[dict(name, unit="other")]),
                     dict(auto, remote=[dict(tag, path=["project"])]), dict(auto, local=[dict(name, path=["project"])]),
                     dict(auto, remote=[dict(tag, path=["project", 0])]), dict(auto, local=[dict(name, path=[])]),
                     dict(auto, local=[dict(name, unit=" ")]), dict(auto, resolved={}), dict(resolve, remote=[tag]),
                     dict(resolve, resolved=True), dict(resolve, control=" "), dict(resolve, automatic=True)):
            expected["actions"]["save"] = mode
            with self.subTest(mode=mode), self.assertRaisesRegex(ValueError, "expected.actions"):
                inventory_cases(self.inventory)
        expected["actions"]["save"] = "undo"
        for key, value in (("items", []), ("items", {" ": "text"}), ("items", {"title": "image"}),
                           ("actions", None), ("actions", []), ("actions", ["save"]), ("actions", {" ": "undo"}),
                           ("actions", {"save": "other"}), ("actions", {"save": []}),
                           ("events", []), ("events", {"pointer": ["drag"]}), ("events", {"input": []}),
                           ("events", {"frame": [None]}), ("events", {"command": ["a", "a"]}), ("extra", {})):
            case["expected"] = {**expected, key: value}
            with self.subTest(key=key, value=value), self.assertRaisesRegex(ValueError, "expected"):
                inventory_cases(self.inventory)

    def test_delivery_is_required_only_for_browser_cases_and_separate_from_case_identity(self):
        del self.inventory["delivery"]
        with self.assertRaisesRegex(ValueError, "delivery"):
            inventory_cases(self.inventory)
        case = self.cases["browse"]
        case["expected"]["items"] = {"panel": "ui"}
        panel = dict(selector="#panel", role=None, name=None, font=None, description=None,
                     labels=[], labelledby=[], describedby=[], controls=[])
        case["browser"] = dict(elements=dict(panel=panel), focus=[], peers=[])
        url = "https://example.org/"
        manifest = dict(url=url, resources={url: "a" * 64}, browser_version="123.0.0.0",
                        playwright_version=PLAYWRIGHT_VERSION)
        self.inventory["delivery"] = {"browse": manifest}
        cases, inventory = self.validate(), digest(self.inventory)
        manifest["resources"][url] = "b" * 64
        self.assertEqual(cases, self.validate())
        self.assertNotEqual(inventory, digest(self.inventory))
        for delivery in (None, {}, {"edit": manifest}, {"browse": manifest, "edit": manifest},
                         {"browse": manifest, "unknown": manifest}, {"browse": dict(manifest, resources={})}):
            with self.subTest(delivery=delivery), self.assertRaises(ValueError):
                inventory_cases(dict(self.inventory, delivery=delivery))
        case["browser"] = {}
        with self.assertRaises(ValueError):
            inventory_cases(self.inventory)

    def test_inventory_and_scopes_cannot_be_silently_reused(self):
        for obj, field in ((self.run, "product"), (self.plan, "product"), (self.run, "build")):
            original = obj[field]
            obj[field] = "different"
            with self.assertRaisesRegex(ValueError, "inventory"):
                self.validate()
            obj[field] = original
        del self.plan["scopes"]["edit"]
        with self.assertRaisesRegex(ValueError, "scopes"):
            self.validate()
        self.plan["scopes"]["edit"] = dict(exclude={}, exceptions={})
        self.plan["scopes"]["unapproved"] = dict(exclude={}, exceptions={})
        with self.assertRaisesRegex(ValueError, "scopes"):
            self.validate()
        self.cases["@build"] = self.cases.pop("browse")
        with self.assertRaisesRegex(ValueError, "@build"):
            inventory_cases(self.inventory)

    def test_every_axis_requires_declared_and_only_declared_values(self):
        for group, keys in ((self.inventory, ("screens", "components", "workflows")),
                            (self.inventory["support"], self.inventory["support"].keys())):
            for key in keys:
                names = group[key]
                with self.subTest(axis=key):
                    group[key] = [*names, "untested"]
                    with self.assertRaisesRegex(ValueError, "uncovered.*untested"):
                        inventory_cases(self.inventory)
                    group[key] = names[:1]
                    with self.assertRaisesRegex(ValueError, "unknown.*" + names[1]):
                        inventory_cases(self.inventory)
                    group[key] = names

    def test_rejects_missing_extra_and_malformed_inventory_fields(self):
        case = self.cases["edit"]
        for obj, key, value in ((self.inventory, "cases", {}), (self.inventory, "screens", ["index", " "]),
                                (self.inventory["support"], "input", ["mouse", "touch", "touch"]),
                                (case["conditions"], "data", ["max"]), (case, "tags", []),
                                (case, "tags", ["boundary"]), (case, "tags", ["boundary", "high-risk", "risk"]),
                                (case, "tags", ["boundary", "boundary", "high-risk"])):
            original = obj[key]
            obj[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                inventory_cases(self.inventory)
            obj[key] = original
        with self.assertRaises(ValueError):
            inventory_cases(dict(self.inventory, extra=True))
        with self.assertRaises(ValueError):
            inventory_cases(dict(self.inventory, support=dict(self.inventory["support"], other=["x"])))
        del self.inventory["support"]["language"]
        for case in self.cases.values():
            del case["conditions"]["language"]
        with self.assertRaisesRegex(ValueError, "language"):
            inventory_cases(self.inventory)

    def test_shared_exclusions_apply_only_to_named_scopes_and_need_independent_review(self):
        self.cases["preview"] = self.cases["browse"]
        scopes = self.plan["scopes"]
        scopes["preview"] = dict(exclude={}, exceptions={})
        approval = dict(reason="No media controls", reviewer="Media QA", expires="2026-01-02")
        scopes["browse"]["exclude"]["local"] = approval
        rules = {"play": {}, "pause": {}}
        self.plan["shared_exclusions"] = {rid: dict(approval, scopes=["browse", "edit"]) for rid in rules}
        expanded = expand_exclusions(self.plan, rules, TODAY)
        for scope in scopes:
            expected = {} if scope == "preview" else {"play": approval, "pause": approval}
            if scope == "browse":
                expected["local"] = approval
            self.assertEqual(expanded["scopes"][scope]["exclude"], expected)
        self.assertEqual(scopes["edit"]["exclude"], {})
        self.assertEqual(scopes["browse"]["exclude"], {"local": approval})
        self.assertEqual(validate_inventory(self.inventory, expanded, self.run), inventory_cases(self.inventory))
        scopes["browse"]["exclude"].clear()
        expanded = expand_exclusions(self.plan, rules, TODAY)
        with self.assertRaisesRegex(ValueError, "reviewer"):
            validate_inventory(self.inventory, expanded, dict(self.run, collector="mediaqa"))

    def test_shared_approvals_must_be_explicit_current_and_unambiguous(self):
        entry = dict(scopes=["browse", "edit"], reviewer="QA", reason="Not available", expires="2026-01-02")
        rules = {"play": {}}
        del self.plan["shared_exclusions"]
        with self.assertRaisesRegex(ValueError, "shared_exclusions"):
            expand_exclusions(self.plan, rules, TODAY)
        for shared in (None, [], {"draft": entry}, {"play": None}, {"play": dict(entry, extra=True)},
                       {"play": dict(entry, reason=" ")}, {"play": dict(entry, expires="2026-01-01")}):
            with self.subTest(shared=shared), self.assertRaises(ValueError):
                expand_exclusions(dict(self.plan, shared_exclusions=shared), rules, TODAY)
        self.plan["scopes"]["all"] = dict(exclude={}, exceptions={})
        for scopes in (None, "all", [], ["browse"], ["browse", "browse"], ["browse", "missing"],
                       ["browse", "all"], ["browse", "*"]):
            self.plan["shared_exclusions"] = {"play": dict(entry, scopes=scopes)}
            with self.subTest(scopes=scopes), self.assertRaises(ValueError):
                expand_exclusions(self.plan, rules, TODAY)
        self.plan["shared_exclusions"] = {"play": entry}
        for kind in ("exclude", "exceptions"):
            local = self.plan["scopes"]["edit"][kind]
            local["play"] = dict(reason="Other", reviewer="QA", expires="2026-01-03")
            with self.subTest(kind=kind), self.assertRaisesRegex(ValueError, "overlap"):
                expand_exclusions(self.plan, rules, TODAY)
            local.clear()

    def test_privacy_requires_current_retention_and_explicit_minimization(self):
        with self.assertRaisesRegex(ValueError, "expired"):
            validate_privacy(self.plan, self.run, date(2026, 1, 3))
        with self.assertRaisesRegex(ValueError, "predates capture"):
            validate_privacy(self.plan, dict(self.run, captured_at="2026-01-03T00:00:00Z"), TODAY)
        for obj, changes in ((self.plan, dict(purpose=" ")), (self.plan, dict(retain_until="20260102")),
                             (self.plan, dict(retain_until="2026-02-29")), (self.run, dict(extra=True)),
                             (self.run, dict(synthetic_or_redacted=False)), (self.run, dict(synthetic_or_redacted=1)),
                             (self.run, dict(synthetic_or_redacted="true"))):
            policy = obj["privacy"]
            obj["privacy"] = policy | changes
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                validate_privacy(self.plan, self.run, TODAY)
            obj["privacy"] = policy
        for obj in (self.plan, self.run):
            policy = obj.pop("privacy")
            with self.assertRaisesRegex(ValueError, "privacy"):
                validate_privacy(self.plan, self.run, TODAY)
            obj["privacy"] = policy

    def test_separation_includes_every_approval_even_outside_observations(self):
        scope = self.plan["scopes"]["edit"]
        self.plan["feedback"] = dict(reviewer="QA")
        self.plan["migration"] = dict(reviewer="QA")
        self.plan["sources"]["source"] = dict(reviewer="QA")
        scope["exclude"]["a"] = dict(reviewer="QA")
        scope["exceptions"]["b"] = dict(reviewer="QA")
        for review in (self.run["observations"][0], self.plan["feedback"], self.plan["migration"],
                       self.plan["privacy"], self.run["privacy"],
                       self.plan["scenarios"]["omitted"], self.run["scenarios"]["active"],
                       self.plan["sources"]["source"], scope["exclude"]["a"], scope["exceptions"]["b"]):
            for identity in (" STRA\u2003SSE ", "TEST\tci", " ", None, ["QA"]):
                review["reviewer"] = identity
                with self.assertRaisesRegex(ValueError, "reviewer"):
                    self.validate()
            review["reviewer"] = "QA"
        self.run["collector"] = " strasse "
        with self.assertRaisesRegex(ValueError, "collector"):
            self.validate()

    def test_malformed_review_groups_are_not_treated_as_empty(self):
        for obj, key, value in ((self.plan, "sources", []), (self.plan, "migration", False),
                                (self.plan, "scenarios", None), (self.run, "scenarios", {"active": {"scope": "edit"}}),
                                (self.plan["scopes"]["browse"], "exclude", None), (self.run, "observations", {}),
                                (self.run, "observations", [None]), (self.run, "collector", [])):
            original = obj[key]
            obj[key] = value
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                self.validate()
            obj[key] = original


class GovernanceTests(unittest.TestCase):
    def setUp(self):
        self.now = datetime(2026, 1, 2, 12, tzinfo=timezone.utc)
        self.plan = dict(privacy=dict(retain_until="2026-01-31"))
        self.inventory = dict(implementer="Dev", built_at="2026-01-02T08:00:00Z")
        self.approval = dict(plan_sha256="a" * 64, approved_at=self.inventory["built_at"],
                             reviewer="QA", disposals={})
        self.primary = dict(plan_sha256="a" * 64, collector="Team A", captured_at="2026-01-02T10:00:00Z")
        self.repeat = dict(plan_sha256="a" * 64, collector="Team B", captured_at="2026-01-02T09:00:00Z")
        self.current = {"1" * 64: "2026-01-31", "2" * 64: "2026-01-31"}
        self.old = dict(date="2026-01-01", captured_at="2026-01-01T09:00:00Z",
                        repeat=dict(captured_at="2026-01-01T10:00:00Z"),
                        pending_disposals={"3" * 64: "2026-01-20", "4" * 64: "2026-01-20",
                                           "5" * 64: "2026-01-02", "6" * 64: "2026-01-02"})
        self.deletion = dict(disposed_at="2026-01-02T11:00:00Z", reviewer="Auditor", record_sha256="b" * 64)

    def decide(self, old=None):
        return governance(self.approval, "a" * 64, self.inventory, self.plan, self.primary, self.repeat,
                          old, self.now, run_sha256="1" * 64, repeat_sha256="2" * 64)

    def test_first_release_needs_explicit_independent_approval_of_exact_plan(self):
        self.assertEqual(self.decide(), self.current)
        valid = self.approval
        for value in (None, {}, dict(valid, extra=True), dict(valid, disposals=None),
                      dict(valid, disposals={"3" * 64: self.deletion})):
            self.approval = value
            with self.subTest(approval=value), self.assertRaisesRegex(ValueError, "approval"):
                self.decide()
        self.approval = valid
        for obj in (self.approval, self.primary, self.repeat):
            obj["plan_sha256"] = "f" * 64
            with self.assertRaisesRegex(ValueError, "plan_sha256"):
                self.decide()
            obj["plan_sha256"] = "a" * 64

    def test_approval_between_build_and_each_capture_not_at_capture(self):
        for value in ("2026-01-02T07:59:59.999999Z", self.repeat["captured_at"], "2026-01-02T12:01:00Z"):
            self.approval["approved_at"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "approved_at"):
                self.decide()
        self.approval["approved_at"] = self.inventory["built_at"]
        for run in (self.primary, self.repeat):
            capture = run["captured_at"]
            for value in (self.approval["approved_at"], "2026-01-02T12:00:00.000001Z"):
                run["captured_at"] = value
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "precede|future"):
                    self.decide()
            run["captured_at"] = capture

    def test_approvals_and_disposals_exclude_both_collectors_and_implementer(self):
        self.approval["disposals"]["5" * 64] = self.deletion
        for obj in (self.approval, self.deletion):
            for name in (" D e v ", "TEAMa", " Team\tB", ""):
                obj["reviewer"] = name
                with self.subTest(name=name), self.assertRaisesRegex(ValueError, "reviewer"):
                    self.decide(self.old)
            obj["reviewer"] = "QA"

    def test_old_debt_survives_intervening_release_until_each_pin_is_disposed(self):
        prior = self.old["pending_disposals"]
        self.assertEqual(self.decide(self.old), prior | self.current)
        self.now = self.now.replace(day=3)
        with self.assertRaisesRegex(ValueError, "missing disposal"):
            self.decide(self.old)
        disposals = self.approval["disposals"]
        disposals["5" * 64] = self.deletion
        with self.assertRaisesRegex(ValueError, "missing disposal"):
            self.decide(self.old)
        disposals["6" * 64] = dict(self.deletion, record_sha256="c" * 64, disposed_at="2026-01-03T12:00:00Z")
        remaining = {"3" * 64: "2026-01-20", "4" * 64: "2026-01-20"}
        self.assertEqual(self.decide(self.old), remaining | self.current)
        self.assertIn("5" * 64, prior)

    def test_only_distinct_prior_deletion_records_between_receipt_and_decision(self):
        for entry in (None, {}, dict(self.deletion, extra=True), dict(self.deletion, record_sha256="B" * 64),
                      dict(self.deletion, record_sha256="5" * 64), dict(self.deletion, disposed_at="2026-01-01T09:59:59Z"),
                      dict(self.deletion, disposed_at="2026-01-02T12:00:00.000001Z")):
            self.approval["disposals"] = {"5" * 64: entry}
            with self.subTest(entry=entry), self.assertRaisesRegex(ValueError, "disposal"):
                self.decide(self.old)
        for peer in ("1", "6", "9"):
            self.approval["disposals"] = {"5" * 64: self.deletion, peer * 64: self.deletion}
            with self.subTest(peer=peer), self.assertRaisesRegex(ValueError, "disposal"):
                self.decide(self.old)
        self.old["date"] = "2026-01-02"
        self.approval["disposals"] = {"5" * 64: dict(self.deletion, disposed_at="2026-01-01T23:59:59Z")}
        with self.assertRaisesRegex(ValueError, "predates baseline"):
            self.decide(self.old)


if __name__ == "__main__":
    unittest.main()
