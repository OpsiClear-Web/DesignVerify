"""Exercise the gate with an isolated, synthetic catalog and temporary evidence."""
import json
import unittest
from contextlib import redirect_stdout
from copy import deepcopy
from datetime import datetime, timezone
from hashlib import sha256
from io import StringIO
from pathlib import Path
from shutil import copyfile
from tempfile import TemporaryDirectory
from types import SimpleNamespace

import catalog as catalog_mod
import profile_checks
import release
from measure import TRIALS
from test_runtime import png
from verification.runtime import PLAYWRIGHT_VERSION


NOW = datetime(2030, 4, 2, 12, tzinfo=timezone.utc)


def save(path, obj):
    data = json.dumps(obj, sort_keys=True).encode() + b"\n"
    path.write_bytes(data)
    return sha256(data).hexdigest()


def assignment(person):
    return dict(primary=f"p-{person:016x}", repeat=f"p-{100 + person:016x}")


class ReleaseTests(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        self.folder = root / "capture"
        self.folder.mkdir()
        self.args = SimpleNamespace(plan=root / "plan.json", run=self.folder / "run.json",
                                    approval=root / "approval.json", repeat=root / "repeat" / "run.json",
                                    repeat_sha256=None, inventory=root / "inventory.json", profile="desk",
                                    build="B7", baseline=None)
        self.args.repeat.parent.mkdir()
        self.authorization = dict(approved_at="2030-04-02T09:00:00Z", reviewer="Research", disposals={})
        conditions = dict(display="1080p", input="touch", accessibility="default", language="fr",
                          data="dense", environment="online", lifecycle="initial")
        device = dict(refresh_hz=60, dpr=1, scale=1, viewport=dict(w=800, h=600),
                      forced_colors=False, reduced_motion=False)
        expected = dict(items={}, actions={}, events=dict(frame=["drag"], input=["drag"]))
        case = dict(screen="home", component="keypad", workflow="pay", conditions=conditions,
                    tags=["representative", "boundary", "high-risk"], device=device, expected=expected, browser=None,
                    flow=[dict(id="pay", kind="state", before={"paid": False}, after={"paid": True})])
        self.inventory = dict(product="Kiosk", build="B7", built_at="2030-04-01T12:00:00Z", implementer="Design",
                              screens=["home"], components=["keypad"], workflows=["pay"], cases={"home": case}, delivery={},
                              risks=[dict(workflow="pay", conditions=dict(input="touch", data="dense"))],
                              support={k: [v] for k, v in conditions.items()})
        self.profile = {"targets": {"pointer_min": 30, "touch_min": 50}, "display": {"refresh_hz": 60}}
        rules = {
            "state-target-size": dict(level="should", check="auto", params=["targets"],
                                      principles=["action"], evidence=["target"]),
            "time-direct-manipulation": dict(level="must", check="auto", params=["display.refresh_hz"],
                                             principles=["action"]),
            "type-glyph-distinct": dict(level="must", check="user-test", principles=["reading"]),
            "draft": dict(status="proposed"),
        }
        sources = {key: {"id": key, "claim": "étude"} for key in ("target", "protocol", "reading-test")}
        principles = {"action": {}, "reading": {"measure": {"evidence": ["reading-test"]}}}
        checks = {"auto": {}, "user-test": {"evidence": ["protocol"]}}
        self.catalog = self.profile, {}, principles, sources, checks, rules
        policy = release.digests(self.catalog)
        self.approval = dict(reason="Kiosk has a hardware controller", reviewer="QA", expires="2030-04-10")
        context = dict(cohort="new customers", task="read labels", data="payment examples")
        self.study = dict(study="labels", truth={"a": "O0", "b": "l1"}, minimum=0.4, margin=0.1,
                          assignments={"a": assignment(1), "b": assignment(2)}, min_participants=2,
                          min_participant_success=0.4, max_interval_width=1, **context)
        self.spec = dict(exclude={}, exceptions={}, studies={"legibility": self.study}, outcomes={},
                         assertions={"state-target-size": {"all_targets_large_enough": True}})
        reviews = {key: dict(sha256=sha256(f'{{"claim":"étude","id":"{key}"}}'.encode()).hexdigest(),
                             reviewer="Research", reviewed="2030-04-01", expires="2030-04-10")
                   for key in sources}
        self.plan = dict(product="Kiosk", profile="desk", scopes={"home": self.spec}, sources=reviews,
                         shared_exclusions={}, privacy=dict(reviewer="QA", purpose="Verify release", retain_until="2030-04-10"),
                         inventory_sha256=save(self.args.inventory, self.inventory), repeat=["home"],
                         scenarios={sid: dict(self.approval) for sid in policy["scenarios"]},
                         baseline=None, migration=None, feedback=None)
        self.run = dict(product="Kiosk", profile="desk", build="B7", policy_sha256=policy["policy_sha256"],
                        collector="CI", capture_id="B7-primary", captured_at="2030-04-02T10:00:00Z",
                        privacy=dict(reviewer="QA", synthetic_or_redacted=True),
                        runtime={"home": dict(device=deepcopy(device))}, scenarios={}, observations=[])
        self.layout = dict(study="labels", context=context, trial_plan={"legibility": ["a", "b"]}, trials={"legibility": [
            dict(id="a", participant=assignment(1)["primary"], expected="O0", observed="O0"),
            dict(id="b", participant=assignment(2)["primary"], expected="l1", observed="l1")]})
        self.proofs = {
            "state-target-size": {"actual": {"all_targets_large_enough": True}},
            "time-direct-manipulation": {"events": [dict(id="drag", kind="frame", ms=12),
                                                    dict(id="drag", kind="input", ms=16)]},
            "type-glyph-distinct": self.layout,
        }
        self.traces = {}
        self.targets = self.observe("state-target-size", "auto")
        self.drag = self.observe("time-direct-manipulation", "auto")
        self.reading = self.observe("type-glyph-distinct", "user-test")

    def detail_scope(self, *, repeated=True):
        self.inventory["screens"].append("detail")
        case = self.inventory["cases"]["detail"] = dict(deepcopy(self.inventory["cases"]["home"]), screen="detail")
        spec = self.plan["scopes"]["detail"] = deepcopy(self.spec)
        self.run["runtime"]["detail"] = deepcopy(self.run["runtime"]["home"])
        if repeated:
            self.plan["repeat"].append("detail")
        else:
            case["tags"] = ["representative"]
            for protocols in (spec["studies"], spec["outcomes"]):
                for protocol in protocols.values():
                    for codes in protocol["assignments"].values():
                        del codes["repeat"]
        self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
        return spec

    def capture(self, row, repeat=None):
        envelope = {k: row[k] for k in ("scope", "rule", "method", "build")}
        case = (dict(build=row["build"], rule=row["rule"]) if row["scope"] == "@build"
                else self.inventory["cases"][row["scope"]])
        run, folder = (self.run, self.folder) if repeat is None else (repeat, self.args.repeat.parent)
        proof = self.proofs[row["rule"]]
        if repeat is not None and row["method"] == "user-test":
            proof = deepcopy(proof)
            spec = self.plan["scopes"][row["scope"]]
            if row["rule"] in TRIALS:
                series = TRIALS[row["rule"]]
                protocol, attempts = spec["studies"][series], proof["trials"][series]
            else:
                protocol, attempts = spec["outcomes"][row["rule"]], proof["attempts"]
            for attempt in attempts:
                attempt["participant"] = protocol["assignments"][attempt["id"]]["repeat"]
        envelope.update(case_sha256=release.digest(case), proof=proof, capture_id=run["capture_id"])
        if row["rule"] in self.traces:
            envelope["trace"] = self.traces[row["rule"]]
        row["sha256"] = save(folder / row["artifact"], envelope)
        if repeat is not None and "attachment" in proof:
            copyfile(self.folder / proof["attachment"], folder / proof["attachment"])

    def observe(self, rule, method, scope="home"):
        row = dict(scope=scope, rule=rule, method=method, build=self.run["build"], reviewer="QA",
                   artifact=f"{scope}-{rule}.json", result="PASS", effort_minutes=1.5)
        self.capture(row)
        self.run["observations"].append(row)
        return row

    def reproduction(self, **changes):
        run = deepcopy(self.run)
        run.pop("retests", None)
        run.update(collector="Independent lab", capture_id=f"{run['build']}-second")
        scopes = self.plan["repeat"]
        run["runtime"] = {s: device for s, device in run["runtime"].items() if s in scopes}
        run["observations"] = [r for r in run["observations"] if r["scope"] == "@build" or r["scope"] in scopes]
        run.update(changes)
        for row in run["observations"]:
            if row["scope"] in self.inventory["cases"] or row["scope"] == "@build":
                row["artifact"] = f"{row['scope']}-{row['rule']}.json"
                self.capture(row, run)
        return run

    def decide(self, pin=None, *, repeat=None, repeat_pin=None, decisions=(), certificates=None):
        plan_pin = save(self.args.plan, self.plan)
        self.args.approval_sha256 = save(self.args.approval, dict(self.authorization, plan_sha256=plan_pin))

        def save_run(path, run):
            data = {"plan_sha256": plan_pin, **run}
            if "flows" not in data:
                data["flows"] = {}
                for scope in run["runtime"].keys() & self.inventory["cases"].keys():
                    name = f"{scope}-flow.json"
                    proof = dict(scope=scope, case_sha256=release.digest(self.inventory["cases"][scope]),
                                 build=run["build"], capture_id=run["capture_id"],
                                 steps=[dict(id="pay", ms=25, before={"paid": False}, after={"paid": True})])
                    data["flows"][scope] = dict(artifact=name, sha256=save(path.parent / name, proof))
            return save(path, data)

        digest = save_run(self.args.run, self.run)
        self.args.run_sha256 = digest if pin is None else pin
        if self.args.repeat is not None:
            second = save_run(self.args.repeat, self.reproduction() if repeat is None else repeat)
            self.args.repeat_sha256 = second if repeat_pin is None else repeat_pin
        return release.decide(self.args, self.catalog, NOW, decisions=decisions, certificates=certificates)

    def review_fix(self, item, proof_sha256, observed):
        result = dict(scope=item["scope"], rule=item["rule"], kind=item["kind"], reviewer="QA",
                      reviewed_at="2030-04-02T11:00:00Z", proof_sha256=proof_sha256, observed=observed)
        self.run["retests"] = [result]
        return result

    def baseline(self, build="B8"):
        accepted = self.decide()
        self.assertEqual(accepted["decision"], "ACCEPTED", accepted["errors"])
        self.args.baseline = self.args.plan.parent / "accepted.json"
        self.plan["baseline"] = save(self.args.baseline, accepted)
        self.plan["feedback"] = dict(build=self.args.build, reviewer="QA", items=[])
        self.run.pop("retests", None)
        self.args.build = self.run["build"] = self.inventory["build"] = build
        self.run["capture_id"] = f"{build}-primary"
        self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
        for row in self.run["observations"]:
            row["build"] = build
            self.capture(row)
        return accepted

    def test_command_speed_needs_the_payment_result_not_just_a_fast_response(self):
        rid = "time-command-speed"
        self.catalog[5][rid] = dict(level="should", check="auto", principles=["action"])
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        self.inventory["cases"]["home"]["expected"]["events"]["command"] = ["pay-retry"]
        self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
        for row in self.run["observations"]:
            self.capture(row)
        command = dict(id="pay-retry", kind="command", outcome="completed", ms=50)
        self.proofs[rid] = {"events": [command]}
        row = self.observe(rid, "auto")
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        for outcome in ("failed", "unfinished"):
            command["outcome"] = outcome
            self.capture(row)
            report = self.decide()
            finding = next(f for f in report["findings"] if f["rule"] == rid)
            self.assertEqual((report["decision"], finding["status"], finding["score"]), ("BLOCKED", "FAIL", 0))
            self.assertEqual(finding["command_misses"][outcome], 1)
            self.assertIn(f"{outcome} 1", str(report["errors"]))

        self.spec["exceptions"][rid] = dict(self.approval, reason="Payment retry unavailable during scheduled maintenance")
        command["outcome"] = "failed"  # Repeat fails outright rather than remaining unsettled.
        self.assertIn("repeat command outcomes differ", str(self.decide()["errors"]))
        self.capture(row)
        self.baseline()
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        del command["outcome"]
        self.capture(row)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual(next(f["status"] for f in report["findings"] if f["rule"] == rid), "INVALID")

    def test_same_frame_fails_only_at_higher_refresh_rate(self):
        self.detail_scope()
        detail = self.inventory["cases"]["detail"]
        detail["conditions"]["display"] = "1080p 120Hz"
        self.inventory["support"]["display"].append("1080p 120Hz")
        detail["device"]["refresh_hz"] = self.run["runtime"]["detail"]["device"]["refresh_hz"] = 120
        self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
        for row in (self.targets, self.drag, self.reading):
            self.observe(row["rule"], row["method"], "detail")
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual({f["scope"]: (f["status"], f["score"]) for f in report["findings"]
                          if f["rule"] == self.drag["rule"]}, {"home": ("PASS", 1), "detail": ("FAIL", 0.5)})

    def test_case_grid_uses_dpr_times_viewport_zoom_without_rounding_the_product(self):
        self.profile.update(grid=dict(unit=4), spacing=dict(inner_pad=[4, 4], outer_gap=[8, 8], scale={"gap": 8}))
        self.profile["display"].update(dpr_min=1, scale_factors=[1.25])
        rid = "space-grid"
        self.catalog[5][rid] = dict(level="must", check="auto", params=["grid.unit", "spacing", "display.scale_factors"],
                                    principles=["reading"])
        self.spec["assertions"][rid] = {"fixed_dimensions_aligned": True}
        self.proofs[rid] = {"actual": {"fixed_dimensions_aligned": True}}
        self.observe(rid, "auto")
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        for dpr, zoom, decision, projection in (
            (1.25, 1.25, "BLOCKED", "onGrid 4 25 16 = false"),  # 6.25 device px
            (1.2, 1.6666666666666667, "BLOCKED", "onGrid 4 50000000000000001 25000000000000000 = false"),
            (2, 1.125, "ACCEPTED", "onGrid 4 9 4 = true"),  # 9 device px
        ):
            with self.subTest(dpr=dpr, zoom=zoom):
                for obj in (self.inventory["cases"]["home"], self.run["runtime"]["home"]):
                    obj["device"].update(dpr=dpr, scale=zoom)
                self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
                for row in self.run["observations"]:
                    self.capture(row)
                certificates = []
                report = self.decide(certificates=certificates)
                self.assertEqual(report["decision"], decision, report["errors"])
                if decision == "BLOCKED":
                    self.assertIn("1080p/space-grid: profile FAIL", str(report["errors"]))
                self.assertIn(projection, "\n".join(certificates))
                self.assertEqual(json.loads(json.dumps(report, allow_nan=False))["decision"], decision)

        # An integral step on the actual device cannot waive another supported scale.
        self.profile["display"]["scale_factors"] = [1.125]
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertTrue(any(error.startswith("space-grid: profile FAIL") for error in report["errors"]))

    def test_device_stems_and_grid_cannot_inherit_passing_profile_defaults(self):
        self.profile.update(type_roles={"body": dict(size=10, weight=400)}, fonts={"sans": {"stem": {400: 0.1}}},
                            grid=dict(unit=4), spacing=dict(inner_pad=[4, 4], outer_gap=[8, 8], scale={"gap": 8}))
        self.profile["display"].update(dpr_min=1, scale_factors=[1])
        for rid, param in (("type-stem-floor", "display.dpr_min"), ("space-grid", "display.scale_factors")):
            self.catalog[5][rid] = dict(level="must", check="auto", params=[param], principles=["reading"])
            self.spec["assertions"][rid] = {"approved": True}
            self.proofs[rid] = {"actual": {"approved": True}}
            self.observe(rid, "auto")
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        for obj in (self.inventory["cases"]["home"], self.run["runtime"]["home"]):
            obj["device"].update(dpr=0.75, scale=1.1)
        self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
        for row in self.run["observations"]:
            self.capture(row)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        for rid in ("type-stem-floor", "space-grid"):
            self.assertIn(f"1080p/{rid}: profile FAIL", str(report["errors"]))

    def test_native_color_needs_evidence_but_browser_uses_the_pinned_capture_once(self):
        rid = "color-contrast"
        self.catalog[5][rid] = dict(level="must", check="auto", principles=["action"])
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        case = self.inventory["cases"]["home"]
        case["expected"]["items"] = {"badge": "ui"}
        self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
        for row in self.run["observations"]:
            self.capture(row)
        native = self.decide()
        self.assertEqual([f["rule"] for f in native["findings"] if f["status"] == "MISSING"], [rid])

        device = case["device"]
        device["viewport"] = dict(w=4, h=4)
        metadata = dict(role=None, name=None, labels=[], labelledby=[], describedby=[], description=None, controls=[])
        case["browser"] = dict(elements={"badge": dict(selector="#badge", font=None, **metadata)}, focus=[], peers=[])
        url = "https://example.org/"
        delivery = self.inventory["delivery"]["home"] = dict(
            url=url, resources={url: "a" * 64}, browser_version="141.0.7390.37", playwright_version=PLAYWRIGHT_VERSION)
        self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
        plan_pin = save(self.args.plan, self.plan)
        for row in self.run["observations"]:
            self.capture(row)
        white = b"\xff" * 3
        top, middle = b"\0" + white * 4, b"\0" + white + bytes(6) + white
        pixels = png(4, 4, top + middle * 2 + top)
        box = dict(x=1, y=1, w=2, h=2)
        element = dict(box=box, paint=box, visible=True, clipped=False, overflow=False, occluded=False, fonts=[],
                       ink=dict(x=1, y=1, rgb="#000000"), base=dict(x=1, y=0, rgb="#ffffff"), **metadata)
        contrast = dict(viewport=device["viewport"],
                        items=[dict(id="badge", foreground="#000000", background=["#ffffff"], **box)])
        repeat = self.reproduction()
        for run, folder in ((self.run, self.folder), (repeat, self.args.repeat.parent)):
            (folder / "screen.png").write_bytes(pixels)
            capture = dict(build=run["build"], plan_sha256=plan_pin, scope="home", capture_id=run["capture_id"],
                           case_sha256=release.digest(case), locale="fr", url=url, delivery=delivery, device=device,
                           max_touch_points=1,
                           screenshot=dict(artifact="screen.png", sha256=sha256(pixels).hexdigest()),
                           contrast=contrast, elements={"badge": element}, controls=[], focusable=[], focus=[], shifts=[])
            run["runtime"]["home"] = dict(device=device, artifact="capture.json", sha256=save(folder / "capture.json", capture))
        report = self.decide(repeat=repeat)
        self.assertEqual(report["decision"], "ACCEPTED", report["errors"])
        finding = next(f for f in report["findings"] if f["rule"] == rid)
        self.assertEqual((finding["basis"], finding["score"], finding["artifact_sha256"]),
                         ("measured", 1, self.run["runtime"]["home"]["sha256"]))
        stats = report["effectiveness"][rid]
        self.assertEqual((stats["observations"], stats["effort_minutes"]), (1, 0))
        # A fresh pin cannot turn a non-touch repeat into evidence for the touchscreen kiosk.
        repeat_path = self.args.repeat.parent / "capture.json"
        repeat["runtime"]["home"]["sha256"] = save(repeat_path, dict(capture, max_touch_points=0))
        with self.assertRaisesRegex(ValueError, "maxTouchPoints"):
            self.decide(repeat=repeat)
        repeat["runtime"]["home"]["sha256"] = save(repeat_path, capture)
        self.proofs[rid] = contrast
        self.observe(rid, "auto")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.decide(repeat=repeat)

    def test_read_only_diagram_still_needs_identity_and_group_evidence(self):
        case = self.inventory["cases"]["home"]
        case["graph_operations"] = []
        self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
        for row in self.run["observations"]:
            self.capture(row)
        for rid, field in (("shape-identity-stability", "changed_ids_on_reload"),
                           ("shape-groups", "out_of_bounds_children")):
            self.catalog[5][rid] = dict(level="must", check="auto", principles=["action"])
            self.spec["assertions"][rid] = {field: 0}
            self.proofs[rid] = dict(actual={field: 0})
            self.observe(rid, "auto")
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        report = self.decide()
        self.assertEqual(report["decision"], "ACCEPTED", report["errors"])
        self.run["observations"] = [row for row in self.run["observations"] if row["rule"] not in
                                    ("shape-identity-stability", "shape-groups")]
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual({row["rule"] for row in report["findings"] if row["status"] == "MISSING"},
                         {"shape-identity-stability", "shape-groups"})

    def test_flow_coverage_and_transitions_are_verified_in_both_runs(self):
        with self.assertRaisesRegex(ValueError, "flows"):
            self.decide(repeat=self.reproduction(flows={}))
        self.run["flows"] = {"home": {}, "extra": {}}
        with self.assertRaisesRegex(ValueError, "flows"):
            self.decide()
        del self.run["flows"]
        self.decide()
        other = json.loads(self.args.repeat.read_bytes())
        entry = other["flows"]["home"]
        path = self.args.repeat.parent / entry["artifact"]
        proof = json.loads(path.read_bytes())
        proof["steps"][0]["after"] = {"paid": 1}
        entry["sha256"] = save(path, proof)
        with self.assertRaisesRegex(ValueError, "flow"):
            self.decide(repeat=other)
        path = self.folder / entry["artifact"]
        path.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            release.decide(self.args, self.catalog, NOW)

    def test_runtime_and_scenario_coverage_cannot_be_skipped(self):
        for runtime in ({}, {"home": {"device": {}}}, {"unknown": self.run["runtime"]["home"]}):
            with self.subTest(runtime=runtime), self.assertRaises(ValueError):
                self.decide(repeat=self.reproduction(runtime=runtime))
        self.run["runtime"]["home"]["device"]["refresh_hz"] = 120
        with self.assertRaises(ValueError):
            self.decide()
        self.run["runtime"]["home"]["device"]["refresh_hz"] = 60
        self.plan["scenarios"].pop(next(iter(release.SCENARIOS)))
        with self.assertRaises(ValueError):
            self.decide()

    def test_repeat_is_pinned_and_required_for_every_high_risk_case(self):
        for repeat in ([], ["home", "home"], ["home", "unknown"], "home"):
            self.plan["repeat"] = repeat
            with self.subTest(repeat=repeat), self.assertRaisesRegex(ValueError, "repeat"):
                self.decide()
        self.plan["repeat"] = ["home"]
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.decide(repeat_pin="0" * 64)
        self.args.repeat = self.args.repeat_sha256 = None
        with self.assertRaisesRegex(ValueError, "--repeat"):
            self.decide()

    def test_repeat_collector_capture_and_reviewers_are_independent(self):
        for changes in (dict(collector=" c i "), dict(collector="Design"), dict(capture_id=" b7-PRIMARY "),
                        dict(collector="QA"), dict(policy_sha256="0" * 64), dict(build="B6")):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                self.decide(repeat=self.reproduction(**changes))
        repeat = self.reproduction()
        repeat["observations"][0]["reviewer"] = "CI"
        with self.assertRaisesRegex(ValueError, "collector"):
            self.decide(repeat=repeat)

    def test_privacy_must_be_reviewed_in_both_runs_by_neither_collector(self):
        accepted = self.decide()
        self.assertEqual(accepted["decision"], "ACCEPTED", accepted["errors"])
        self.assertEqual(accepted["retain_until"], "2030-04-10")
        self.assertEqual(accepted["scenarios"], dict.fromkeys(release.SCENARIOS))
        for reviewer in ("Design", "CI", "Independent lab"):
            self.plan["privacy"]["reviewer"] = reviewer
            with self.subTest(plan=reviewer), self.assertRaises(ValueError):
                self.decide()
        self.plan["privacy"]["reviewer"] = "QA"
        for run, reviewer in (("primary", "Independent lab"), ("repeat", " c i ")):
            other = self.reproduction()
            privacy = (self.run if run == "primary" else other)["privacy"]
            for changes in (dict(reviewer=reviewer), dict(synthetic_or_redacted=False)):
                with self.subTest(run=run, changes=changes), self.assertRaises(ValueError):
                    privacy.update(changes)
                    self.decide(repeat=other)
                privacy.update(reviewer="QA", synthetic_or_redacted=True)
        self.plan["privacy"]["retain_until"] = "2030-04-01"
        with self.assertRaises(ValueError):
            self.decide()

    def test_repeat_rechecks_evidence_not_byte_equality_or_just_a_pass(self):
        # The primary artifacts remain pinned. Only the independent captures use these changed readings.
        self.proofs[self.drag["rule"]]["events"][0]["ms"] = 8
        accepted = self.decide()
        self.assertEqual(accepted["decision"], "ACCEPTED")
        self.assertEqual(accepted["repeat"]["run_sha256"], self.args.repeat_sha256)
        self.layout["trials"]["legibility"][0]["observed"] = "00"
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("margin", str(report["errors"]))

    def test_participant_minimum_and_repeat_margin_are_independent_of_attempts(self):
        trials = self.layout["trials"]["legibility"]
        for name, person in (("c", 1), ("d", 3)):
            self.study["truth"][name] = name
            self.study["assignments"][name] = assignment(person)
            self.layout["trial_plan"]["legibility"].append(name)
            trials.append(dict(id=name, participant=assignment(person)["primary"], expected=name, observed=name))
        # Two mistakes by one person vs. one each by two people: both arms score 2/4.
        trials[0]["observed"] = trials[2]["observed"] = None
        self.capture(self.reading)
        trials[2]["observed"], trials[1]["observed"] = "c", None
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("min_participant_success", str(report["errors"]))
        self.study["min_participant_success"] = 0.3
        report = self.decide()
        finding = next(f for f in report["findings"] if f["rule"] == self.reading["rule"])
        self.assertEqual((finding["status"], finding["score"], finding["participant_score"]), ("PASS", 0.5, 2/3))
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("repeat participant_score", str(report["errors"]))

    def test_catalog_requires_raw_observations_before_attestations_regardless_of_model(self):
        rules = release.digests(catalog_mod.catalog("default"), details=True)["rules"]
        for rid, basis, required in (
            ("type-glyph-distinct", "measured", "legibility trials"),
            ("state-action-labels", "measured", "predictability trials"),
            ("time-command-speed", "measured", "command events with outcomes"),
            ("time-direct-manipulation", "measured", "frame and input events"),
            ("state-undo-over-confirm", "measured", "before/after states"),
            ("color-contrast", "measured", "browser capture only for web"),
            ("time-first-glance", "attested", "per assigned attempt"),
            ("shape-edge-direction", "attested", "per assigned attempt"),
            ("state-accessible-names", "attested", "assertions against approved values"),
            ("state-focus-visible", "attested", "reviewed attachment"),
        ):
            with self.subTest(rule=rid):
                self.assertEqual(rules[rid]["basis"], basis)
                self.assertIn(required, rules[rid]["required_evidence"])

    def test_trace_plans_only_cover_applicable_attested_nontrial_models(self):
        rules = release.digests(self.catalog)["rules"]
        target = self.targets["rule"]
        sample = {"tap": {"min": 50, "max": 80}}

        def validate(traces):
            spec = dict(self.spec, traces=traces)
            release.applicability({"home": spec}, self.inventory["cases"], rules, NOW.date())

        for plans in (None, [], {"draft": sample}, {target: sample}):
            with self.subTest(plans=plans), self.assertRaisesRegex(ValueError, "trace"):
                validate(plans)
        for rid, via in ((target, "profile"), (target, "trials"), (self.reading["rule"], "range"),
                         (self.drag["rule"], "range")):
            rules[rid]["model"] = {"via": via}
            with self.subTest(rid=rid, via=via), self.assertRaisesRegex(ValueError, "trace"):
                validate({rid: sample})
        rules[target]["model"] = {"via": "range"}
        with self.assertRaisesRegex(ValueError, "trace"):
            validate({target: {}})
        self.spec["exclude"][target] = self.approval
        del self.spec["assertions"][target]
        with self.assertRaisesRegex(ValueError, "trace"):
            validate({target: sample})

    def test_reduced_motion_trace_cannot_drop_focus_even_with_passing_assertions(self):
        rule = "time-motion"
        self.catalog[5][rule] = dict(level="must", check="auto", principles=["action"], model={"via": "preserve"})
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        self.spec["assertions"][rule] = {"animation_suppressed": True}
        self.proofs[rule] = {"actual": {"animation_suppressed": True}}
        instant = {"payment": "ready", "focus": "confirm"}
        plan = dict(before=instant, keep=list(instant), omit=[])
        self.spec["traces"] = {rule: {"reduce-during-open": plan}}
        self.traces[rule] = {"reduce-during-open": dict(after=instant)}
        row = self.observe(rule, "auto")
        accepted = self.decide(certificates=[])
        self.assertEqual(accepted["decision"], "ACCEPTED", accepted["errors"])

        self.traces[rule]["reduce-during-open"]["after"] = {"payment": "ready"}
        self.capture(row)
        for status in ("FAIL", "INVALID"):
            if status == "INVALID":
                plan.update(keep=["payment"], omit=["focus"])
            report = self.decide(certificates=[])
            with self.subTest(status=status):
                self.assertEqual(report["decision"], "BLOCKED")
                self.assertEqual([f["rule"] for f in report["findings"] if f["status"] == status], [rule])

    def test_trace_shortfalls_and_disagreement_under_a_waiver(self):
        rid = self.targets["rule"]
        self.catalog[5][rid]["model"] = {"via": "range"}
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        self.spec["traces"] = {rid: {"tap": {"min": 50, "max": 80}}}
        self.traces[rid] = {"tap": {"values": [50]}}
        self.capture(self.targets)
        self.traces[rid] = {"tap": {"values": [56]}}
        accepted = self.decide(certificates=[])
        self.assertEqual(accepted["decision"], "ACCEPTED", accepted["errors"])
        self.targets["result"] = "FAIL"
        self.assertEqual(self.decide()["decision"], "BLOCKED")
        self.targets["result"] = "PASS"

        self.traces[rid] = {"tap": {"values": [50, 49]}}
        self.capture(self.targets)
        report = self.decide(certificates=[])
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual([f["rule"] for f in report["findings"] if f["status"] == "FAIL"], [rid])
        self.spec["exceptions"][rid] = self.approval
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        # Both arms have EXCEPTION status, but only the repeat satisfies the projection.
        self.targets["result"] = "FAIL"
        self.traces[rid] = {"tap": {"values": [55]}}
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("repeat trace result differs", str(report["errors"]))

    def test_waiver_never_covers_missing_extra_or_invalid_trace_rows(self):
        rid = self.targets["rule"]
        self.catalog[5][rid]["model"] = {"via": "range"}
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        self.spec["exceptions"][rid] = self.approval
        bounds, observation = {"min": 50, "max": 80}, {"values": [60]}
        self.spec["traces"] = {rid: {"tap": bounds, "drag": bounds}}
        for captures in ({}, {rid: {"tap": observation}},
                         {rid: dict.fromkeys(("tap", "drag", "extra"), observation)},
                         {rid: {"tap": observation, "drag": {"values": [True]}}}):
            self.traces = captures
            self.capture(self.targets)
            report = self.decide(certificates=[])
            with self.subTest(captures=captures):
                self.assertEqual(report["decision"], "BLOCKED")
                self.assertEqual([f["rule"] for f in report["findings"] if f["status"] == "INVALID"], [rid])

    def test_trials_cannot_supply_their_own_truth_or_assignments(self):
        trial = self.layout["trials"]["legibility"][0]
        original = dict(trial)
        for changes in (dict(expected="00", observed="00"), dict(participant=assignment(9)["primary"])):
            trial.update(changes)
            self.capture(self.reading)
            report = self.decide()
            with self.subTest(changes=changes):
                self.assertEqual(report["decision"], "BLOCKED")
                self.assertEqual([f["rule"] for f in report["findings"] if f["status"] == "INVALID"],
                                 [self.reading["rule"]])
            trial.update(original)

    def test_an_extra_trial_per_reader_is_a_migration_not_a_participant_regression(self):
        self.study.update(minimum=.8, min_participant_success=.75, min_participants=100, margin=.005)

        def collect(load):
            trials = []
            self.study.update(assignments={}, truth={})
            for i in range(100):
                for j in range(load):
                    key = f"label-{i}-{j}"
                    text = "O0" if j == 0 else "Il1"
                    missed = i < 10 if j == 0 else 9 <= i < 19
                    owners = self.study["assignments"][key] = assignment(i + 1)
                    self.study["truth"][key] = text
                    trials.append(dict(id=key, participant=owners["primary"], expected=text,
                                       observed=None if missed else text))
            self.layout.update(trial_plan={"legibility": list(self.study["truth"])}, trials={"legibility": trials})
            self.capture(self.reading)

        collect(1)
        self.baseline()
        collect(2)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("approved migration", str(report["errors"]))
        pin = self.run["policy_sha256"]
        self.plan["migration"] = dict(self.approval, from_policy=pin, to_policy=pin, retired=[],
                                      reason="Add a second label for every reader in both arms")
        accepted = self.baseline("B9")
        row = next(c for c in accepted["comparisons"] if c["rule"] == self.reading["rule"])
        self.assertEqual((row["before_score"], row["after_score"]), (.9, .9))
        self.assertEqual((row["before_participant_score"], row["after_participant_score"]), (.9, .81))
        self.assertEqual((row["before_samples"], row["before_participants"]), (100, 100))
        self.assertEqual(row["changes"], ["protocol", "schedule"])
        self.assertFalse(row["comparable"] or row["regression"])

        # Under the now fixed schedule the same 180 hits can still conceal a real 81% → 80% drop.
        self.plan["migration"] = None
        trials = {r["id"]: r for r in self.layout["trials"]["legibility"]}
        trials["label-9-1"]["observed"] = "Il1"
        trials["label-19-1"]["observed"] = None
        self.capture(self.reading)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("regression or lost coverage (participant_score)", str(report["errors"]))

    def test_repeat_margin_is_inclusive_but_neither_arm_can_miss_its_minimum(self):
        self.study.update(minimum=0.6, margin=0.2)
        trials = self.layout["trials"]["legibility"]
        for i, name in enumerate("cde", 3):
            self.study["truth"][name] = name
            self.study["assignments"][name] = assignment(i)
            self.layout["trial_plan"]["legibility"].append(name)
            trials.append(dict(id=name, participant=assignment(i)["primary"], expected=name, observed=name))
        trials[0]["observed"] = None
        self.capture(self.reading)
        trials[1]["observed"] = None  # 4/5 primary, 3/5 repeat; binary subtraction exceeds 0.2.
        self.study["minimum"] = 0.7
        self.assertEqual(self.decide()["decision"], "BLOCKED")
        self.study.update(minimum=0.6, margin=0.19999999999999998)
        self.assertIn("repeat score differs", str(self.decide()["errors"]))
        self.study["margin"] = 0.2
        self.baseline()
        # The same approved margin applies to the next build's primary drop.
        report = self.decide()
        self.assertEqual(report["decision"], "ACCEPTED", report["errors"])

    def test_matching_user_test_waivers_do_not_prove_independent_passes(self):
        rid = self.reading["rule"]
        self.catalog[5][rid]["level"] = "should"
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        self.spec["exceptions"][rid] = self.approval
        self.reading["result"] = "FAIL"
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("both PASS", str(report["errors"]))

    def test_repeat_cannot_relabel_primary_proof_or_disagree_under_a_waiver(self):
        other = self.reproduction()
        original = self.folder / self.targets["artifact"]
        copyfile(original, self.args.repeat.parent / self.targets["artifact"])
        other["observations"][0]["sha256"] = self.targets["sha256"]
        report = self.decide(repeat=other)
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("capture_id", str(report["errors"]))
        self.spec["exceptions"][self.targets["rule"]] = self.approval
        other = self.reproduction()
        other["observations"][0]["result"] = "FAIL"
        report = self.decide(repeat=other)
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("repeat status", str(report["errors"]))

    def test_partial_repeat_covers_exact_subset_without_reducing_primary_coverage(self):
        self.detail_scope(repeated=False)
        for row in (self.targets, self.drag, self.reading):
            self.observe(row["rule"], row["method"], "detail")
        other = self.reproduction()
        report = self.decide(repeat=other)
        self.assertEqual(report["decision"], "ACCEPTED", report["errors"])
        self.assertEqual(report["repeat"]["scopes"], ["home"])
        self.assertEqual(report["coverage"], {"measured": 4, "attested": 2})
        with self.assertRaisesRegex(ValueError, "runtime"):
            self.decide(repeat=self.reproduction(runtime=self.run["runtime"]))
        with self.assertRaisesRegex(ValueError, "flows"):
            self.decide(repeat=self.reproduction(flows={"home": {}, "detail": {}}))
        detail = self.run["observations"].pop()
        other["observations"].append(detail)
        with self.assertRaisesRegex(ValueError, "unexpected observation"):
            self.decide(repeat=other)
        other["observations"].pop()
        report = self.decide(repeat=other)
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual([(f["scope"], f["rule"]) for f in report["findings"] if f["status"] == "MISSING"],
                         [("detail", self.reading["rule"])])

    def test_repeat_participants_cannot_come_from_nonrepeated_scope(self):
        spec = self.detail_scope(repeated=False)
        spec["studies"]["legibility"]["assignments"]["a"]["primary"] = assignment(1)["repeat"]
        with self.assertRaises(ValueError):
            self.decide()

    def test_concurrent_scenario_needs_concurrent_action_evidence(self):
        sid, undo, conflict = "undo-concurrent-edit", "state-undo-over-confirm", "state-edit-conflict"
        for rid in (undo, conflict):
            self.catalog[5][rid] = dict(level="must", check="auto", principles=["action"])
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        self.plan["scenarios"][sid] = {"scope": "home"}
        case = self.inventory["cases"]["home"]
        case["conditions"]["environment"] = "concurrent"
        self.inventory["support"]["environment"] = ["concurrent"]
        self.spec["assertions"][conflict] = {"first_version": "A", "second_version": "B", "after_reload": "AB"}
        self.proofs[conflict] = {"actual": {"first_version": "A", "second_version": "B", "after_reload": "AB"}}
        note, tag = dict(path=["note"], unit="note"), dict(path=["tag"], unit="tag")
        auto = dict(mode="concurrent", local=[note], remote=[tag])
        action = dict(id="edit", before={"note": ""}, after={"note": "A"},
                      local=[dict(path=["note"], before="", after="A")], remote=[dict(path=["tag"], after="new")],
                      concurrent={"note": "A", "tag": "new"}, restored={"note": "", "tag": "new"},
                      reloaded={"note": "", "tag": "new"})
        self.proofs[undo] = {"actions": [action]}
        self.observe(undo, "auto")
        self.observe(conflict, "auto")

        def decide(mode):
            case["expected"]["actions"] = {"edit": mode}
            self.plan["inventory_sha256"] = save(self.args.inventory, self.inventory)
            for row in self.run["observations"]:
                self.capture(row)
            other = self.reproduction()
            for run, folder in ((self.run, self.folder), (other, self.args.repeat.parent)):
                proof = dict(build=run["build"], capture_id=run["capture_id"], scope="home", scenario=sid,
                             case_sha256=release.digest(case), procedure="Undo, resolve if prompted, then reload",
                             observed="Checked the persisted note and remote edits",
                             attachment="state.json", sha256=save(folder / "state.json", action), result="PASS")
                run["scenarios"][sid] = dict(artifact="scenario.json", reviewer="QA",
                                             sha256=save(folder / "scenario.json", proof))
            return self.decide(repeat=other)

        report = decide(auto)
        self.assertEqual(report["decision"], "ACCEPTED", report["errors"])
        self.assertEqual(report["scenarios"][sid], "home")
        del action["concurrent"]
        self.assertEqual(decide(auto)["decision"], "BLOCKED")
        resolve = dict(mode="resolve", local=[note], remote=[note], control="merge", resolved={"note": "AB"})
        action.update(remote=[dict(path=["note"], before="A", after="B")], concurrent={"note": "B"},
                      shown_local={"note": "A"}, shown_remote={"note": "B"}, blocked={"note": "B"},
                      intent="activate", control="merge", conflict_ms=1, activated_ms=2, committed_ms=3, reloaded_ms=4,
                      restored={"note": "AB"}, reloaded={"note": "AB"})
        report = decide(resolve)
        self.assertEqual(report["decision"], "ACCEPTED", report["errors"])
        action["reloaded"] = {"note": "B"}
        self.assertEqual(decide(resolve)["decision"], "BLOCKED")
        action = dict(id="edit", before={"note": ""}, after={"note": "A"}, restored={"note": ""})
        self.proofs[undo]["actions"] = [action]
        with self.assertRaisesRegex(ValueError, "concurrent action"):
            decide("undo")

    def test_trusted_approval_and_both_runs_bind_exact_plan_bytes(self):
        accepted = self.decide()
        self.assertEqual(accepted["approval_sha256"], self.args.approval_sha256)
        self.assertEqual(accepted["pending_disposals"],
                         {self.args.run_sha256: "2030-04-10", self.args.repeat_sha256: "2030-04-10"})
        original = self.args.approval.read_bytes()
        self.args.approval.write_bytes(original + b" ")
        with self.assertRaisesRegex(ValueError, "approval.*SHA-256"):
            release.decide(self.args, self.catalog, NOW)
        self.args.approval.write_bytes(original)
        self.args.plan.write_bytes(self.args.plan.read_bytes() + b" ")
        with self.assertRaisesRegex(ValueError, "plan.*SHA-256"):
            release.decide(self.args, self.catalog, NOW)
        for change in (dict(plan_sha256="0" * 64), dict(captured_at=self.authorization["approved_at"])):
            with self.subTest(arm="repeat", change=change), self.assertRaises(ValueError):
                self.decide(repeat=self.reproduction(**change))
            valid = self.reproduction()
            self.run.update(change)
            with self.subTest(arm="primary", change=change), self.assertRaises(ValueError):
                self.decide(repeat=valid)
            self.run.pop("plan_sha256", None)
            self.run["captured_at"] = "2030-04-02T10:00:00Z"
        for reviewer in ("CI", "Independent lab", "Design"):
            self.authorization["reviewer"] = reviewer
            with self.subTest(reviewer=reviewer), self.assertRaises(ValueError):
                self.decide()

    def test_previous_disposals_carry_to_next_receipt(self):
        first = self.baseline()
        report = self.decide()
        self.assertEqual(report["decision"], "ACCEPTED", report["errors"])
        self.assertEqual(report["pending_disposals"], first["pending_disposals"] | {
            report["run_sha256"]: "2030-04-10", report["repeat"]["run_sha256"]: "2030-04-10"})
        self.assertEqual(report["environment_changes"], {})
        self.assertEqual(report["environments"]["home"]["device_sha256"],
                         release.digest(self.inventory["cases"]["home"]["device"]))

    def test_capture_time_is_bounded_by_build_and_clock_for_both_runs(self):
        for stamp in ("2030-04-01T11:59:59Z", "2030-04-02T12:00:01Z"):
            with self.subTest(stamp=stamp, run="repeat"), self.assertRaises(ValueError):
                self.decide(repeat=self.reproduction(captured_at=stamp))
            self.run["captured_at"] = stamp
            with self.subTest(stamp=stamp, run="primary"), self.assertRaises(ValueError):
                self.decide()
            self.run["captured_at"] = "2030-04-02T10:00:00Z"

    def test_new_build_cannot_reuse_either_prior_capture_or_move_backwards(self):
        prior = self.baseline()
        for capture_id in (prior["capture_id"], prior["repeat"]["capture_id"]):
            with self.subTest(capture_id=capture_id), self.assertRaises(ValueError):
                self.decide(repeat=self.reproduction(capture_id=capture_id))
        self.run["captured_at"] = "2030-04-02T09:59:59Z"
        with self.assertRaises(ValueError):
            self.decide()

    def test_shared_token_evidence_needs_identical_assertions_and_counts_effort_once(self):
        rid = "color-tokens"
        self.catalog[5][rid] = dict(level="must", check="auto", principles=["action"], model={"via": "projection"})
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        self.spec["traces"] = {rid: {"palette": {"source": ["ink"], "hidden": []}}}
        self.traces[rid] = {"palette": {"visible": ["ink"]}}
        self.spec["assertions"][rid] = {"literal_count": 0}
        self.proofs[rid] = {"actual": {"literal_count": 0}}
        shared = self.observe(rid, "auto", "@build")
        detail = self.detail_scope(repeated=False)
        for row in (self.targets, self.drag, self.reading):
            self.observe(row["rule"], row["method"], "detail")
        accepted = self.baseline()
        self.assertEqual(self.decide(certificates=[])["decision"], "ACCEPTED")
        self.assertEqual(accepted["effectiveness"][rid]["effort_minutes"], shared["effort_minutes"])
        self.assertEqual(accepted["effectiveness"][rid]["observations"], 1)
        traces = detail.pop("traces")
        with self.assertRaisesRegex(ValueError, "identical"):
            self.decide()
        detail["traces"] = traces
        detail["assertions"][rid]["literal_count"] = 1
        with self.assertRaisesRegex(ValueError, "identical"):
            self.decide()
        detail["assertions"][rid]["literal_count"] = 0
        specific = self.observe(rid, "auto", "detail")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.decide()
        # Even though only home repeats, the build-wide assertion must agree with detail.
        other = self.reproduction()
        shared["scope"] = "home"
        self.capture(shared)
        detail["assertions"][rid]["literal_count"] = 1
        self.proofs[rid]["actual"]["literal_count"] = 1
        self.capture(specific)
        with self.assertRaisesRegex(ValueError, "identical"):
            self.decide(repeat=other)

    def test_no_cross_case_reuse_for_ui_or_unaccounted_effort(self):
        self.targets["scope"] = "@build"
        self.capture(self.targets)
        with self.assertRaisesRegex(ValueError, "unexpected observation"):
            self.decide()
        self.targets["scope"] = "home"
        self.capture(self.targets)
        for value in (-1, True, "1"):
            self.targets["effort_minutes"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "effort_minutes"):
                self.decide()

    def test_attested_outcome_needs_an_approved_minimum_and_sufficient_attempts(self):
        rid = "state-recovery"
        self.catalog[5][rid] = dict(level="must", check="user-test", principles=["action"])
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        context = dict(cohort="customers", task="retry payment", data="timeout")
        codes = {"a": assignment(3), "b": assignment(4), "c": assignment(3)}
        protocol = self.spec["outcomes"][rid] = dict(minimum=0.8, min_attempts=3, min_participants=2, margin=0.1,
                                                    min_participant_success=0.5, assignments=codes,
                                                    max_interval_width=1, **context)
        attempts = [dict(id=k, participant=pair["primary"], completed=True) for k, pair in codes.items()]
        proof = self.proofs[rid] = dict(procedure="Retry after timeout", observed="Count receipts",
                                        attachment="receipts.json", sha256=save(self.folder / "receipts.json", [1, 2, 3]),
                                        attempts=attempts, context=context)
        row = self.observe(rid, "user-test")
        report = self.baseline()
        finding = next(f for f in report["findings"] if f["rule"] == rid)
        self.assertEqual((finding["score"], finding["participant_score"], finding["samples"], finding["participants"]),
                         (1, 1, 3, 2))
        self.assertIsNotNone(finding["interval"])
        # Preserve both participants and all three attempts, but move the retry to the other repeat participant.
        codes["c"]["repeat"] = codes["b"]["repeat"]
        with self.assertRaisesRegex(ValueError, "grouping"):
            self.decide()
        # Rotated pseudonyms preserve assignment groups and do not require migration.
        protocol["assignments"] = {"a": assignment(5), "b": assignment(6), "c": assignment(5)}
        for attempt in attempts:
            attempt["participant"] = protocol["assignments"][attempt["id"]]["primary"]
        self.capture(row)
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        for count, completed, status in ((3, 0, "FAIL"), (3, 2, "FAIL"), (2, 2, "INVALID")):
            proof["attempts"] = attempts[:count]
            for i, attempt in enumerate(proof["attempts"]):
                attempt["completed"] = i < completed
            self.capture(row)
            report = self.decide(certificates=[])
            self.assertEqual(report["decision"], "BLOCKED")
            finding = next(f for f in report["findings"] if f["rule"] == rid)
            self.assertEqual(finding["status"], status)

    def test_each_scope_needs_observations_even_for_profile_pass_and_review(self):
        self.detail_scope()
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual({f["rule"] for f in report["findings"] if f["status"] == "MISSING"},
                         {"time-direct-manipulation", "state-target-size", "type-glyph-distinct"})
        self.assertTrue(all(f["scope"] == "detail" for f in report["findings"] if f["status"] == "MISSING"))

    def test_design_scope_is_pinned_but_never_excuses_missing_evidence(self):
        rid = self.targets["rule"]
        decisions = [{"rules": [rid], "when": "graph"},
                     {"rules": [self.drag["rule"], self.reading["rule"]]}]
        policy = release.digests(self.catalog, decisions)
        self.run["policy_sha256"] = policy["policy_sha256"]
        self.assertEqual(policy["rules"][rid]["design_scope"], "graph")
        self.assertEqual(policy["rules"][self.drag["rule"]]["design_scope"], "universal")

        # The kiosk has no graph operations. Neither that nor a should exception excludes the rule.
        self.spec["exceptions"][rid] = self.approval
        self.run["observations"].remove(self.targets)
        report = self.decide(decisions=decisions)
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn(f"home/{rid}: missing observation", report["errors"])

        decisions[0]["when"] = "style:utility"
        with self.assertRaisesRegex(ValueError, "does not match current policy"):
            self.decide(decisions=decisions)

    def test_exclusion_is_scoped_and_expires(self):
        second = self.detail_scope()
        second["exclude"][self.targets["rule"]] = self.approval
        del second["assertions"][self.targets["rule"]]
        for row in (self.drag, self.reading):
            self.observe(row["rule"], row["method"], "detail")
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        self.approval["expires"] = "2030-04-01"
        with self.assertRaisesRegex(ValueError, "expired"):
            self.decide()

    def test_shared_exclusion_is_reviewed_by_neither_collector_and_preserves_plan_pin(self):
        detail = self.detail_scope(repeated=False)
        rid = self.targets["rule"]
        for spec in (self.spec, detail):
            del spec["assertions"][rid]
        self.run["observations"].remove(self.targets)
        for row in (self.drag, self.reading):
            self.observe(row["rule"], row["method"], "detail")
        approval = self.plan["shared_exclusions"][rid] = dict(self.approval, scopes=["home", "detail"])
        report = self.decide()
        self.assertEqual(report["decision"], "ACCEPTED", report["errors"])
        self.assertEqual({f["scope"] for f in report["findings"] if f["status"] == "EXCLUDED"}, {"home", "detail"})
        self.assertEqual(report["plan_sha256"], sha256(self.args.plan.read_bytes()).hexdigest())
        approval["reviewer"] = "Independent lab"
        with self.assertRaises(ValueError):
            self.decide()

    def test_only_a_proven_should_failure_can_be_waived(self):
        self.targets["result"] = "FAIL"
        self.assertEqual(self.decide()["decision"], "BLOCKED")
        self.spec["exceptions"][self.targets["rule"]] = self.approval
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        self.run["observations"].remove(self.targets)
        self.assertEqual(self.decide()["decision"], "BLOCKED")
        self.spec["exceptions"][self.drag["rule"]] = self.approval
        with self.assertRaisesRegex(ValueError, "must"):
            self.decide()

    def test_waived_failure_cannot_certify_missing_or_invalid_evidence(self):
        from formal_release import coverage

        rid = self.targets["rule"]
        key = "home", rid
        self.spec["exceptions"][rid] = self.approval
        self.targets["result"] = "FAIL"
        report = self.decide(certificates=[])
        finding = next(f for f in report["findings"] if f["rule"] == rid)
        self.assertEqual(finding["status"], "EXCEPTION")
        rules = {rid: self.catalog[5][rid]}
        for checked in ({}, {key: (self.targets, None, None)}):
            with self.subTest(checked=checked), self.assertRaisesRegex(ValueError, "conflicts with checked evidence"):
                list(coverage(self.plan["scopes"], rules, checked, {key: finding}, blocked=True))

    def test_profile_blocks_even_with_exception_and_current_run(self):
        self.spec["exceptions"][self.targets["rule"]] = self.approval
        self.targets["result"] = "FAIL"
        for targets, status in (({"pointer_min": 1, "touch_min": 50}, "FAIL"), ({}, "UNKNOWN")):
            self.profile["targets"] = targets
            self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
            report = self.decide()
            self.assertEqual(report["decision"], "BLOCKED")
            self.assertIn("profile " + status, str(report["errors"]))

    def test_reviewer_and_measurement_must_both_pass(self):
        self.proofs[self.drag["rule"]]["events"][0]["ms"] = 100
        self.capture(self.drag)
        self.reading["result"] = "FAIL"
        report = self.decide(certificates=[])
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual({f["rule"]: f["score"] for f in report["findings"] if f["status"] == "FAIL"},
                         {"time-direct-manipulation": 0.5, "type-glyph-distinct": 1})

    def test_review_cannot_override_an_assertion_mismatch_or_waive_a_missing_value(self):
        actual = self.proofs[self.targets["rule"]]["actual"]
        actual["all_targets_large_enough"] = False
        self.capture(self.targets)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual(report["coverage"], {"measured": 2, "attested": 1})
        self.spec["exceptions"][self.targets["rule"]] = self.approval
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        actual.clear()
        self.capture(self.targets)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual(report["coverage"]["attested"], 0)

    def test_source_reviews_cover_rule_check_and_measure_and_must_be_current(self):
        reviews = self.plan["sources"]
        reviews["target"]["sha256"] = "0" * 64
        reviews["protocol"]["reviewed"] = "2030-04-03"
        del reviews["reading-test"]
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        for reason in ("target: source changed", "protocol: source review not current", "reading-test: missing"):
            self.assertIn(reason, str(report["errors"]))

    def test_run_must_be_independently_pinned_and_bound_to_policy(self):
        self.decide()
        pin = self.args.run_sha256
        self.targets["reviewer"] = "Someone else"
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.decide(pin)
        self.profile["display"]["refresh_hz"] = 75
        with self.assertRaisesRegex(ValueError, "policy"):
            self.decide()

    def test_changed_proof_invalidates_collected_runs_and_missing_proof_blocks_pinning(self):
        from formal import SOURCES

        root = self.folder.parent / "verifier"
        for name in (*release.VERIFIER, *SOURCES):
            path = root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            copyfile(catalog_mod.ROOT / name, path)
        self.addCleanup(setattr, release.catalog_mod, "ROOT", catalog_mod.ROOT)
        release.catalog_mod.ROOT = root
        self.assertEqual(self.decide()["decision"], "ACCEPTED")

        model = root / "DesignVerify.lean"
        with model.open("ab") as stream:
            stream.write(b"\n-- Policy revision\n")
        with self.assertRaisesRegex(ValueError, "does not match current policy"):
            self.decide()
        model.unlink()
        with self.assertRaises(FileNotFoundError):
            release.digests(self.catalog)

    def test_inventory_cannot_be_replaced_with_another_valid_manifest(self):
        save(self.args.inventory, dict(self.inventory, implementer="Other"))
        with self.assertRaisesRegex(ValueError, "inventory.*SHA-256"):
            self.decide()

    def test_stale_artifact_cannot_be_reused_even_with_a_new_run_pin_and_exception(self):
        path = self.folder / self.targets["artifact"]
        old, pin = path.read_bytes(), self.targets["sha256"]
        self.baseline()
        path.write_bytes(old)
        self.targets["sha256"] = pin
        self.spec["exceptions"][self.targets["rule"]] = self.approval
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertEqual([f["rule"] for f in report["findings"] if f["status"] == "INVALID"], [self.targets["rule"]])

    def test_fix_requires_a_reviewed_new_capture_not_a_repackaged_one(self):
        rule = "color-not-alone"
        self.catalog[4]["visual"] = {}
        self.catalog[5][rule] = dict(level="must", check="visual", principles=["action"], model={"via": "projection"})
        self.run["policy_sha256"] = release.digests(self.catalog)["policy_sha256"]
        cues = ["ready:label", "late:clock"]
        self.spec["traces"] = {rule: {"status": {"source": cues, "hidden": []}}}
        self.traces[rule] = {"status": {"visible": cues}}
        capture = b"status shown by color"
        (self.folder / "old.png").write_bytes(capture)
        proof = self.proofs[rule] = dict(procedure="Inspect status", observed="Red",
                                        attachment="old.png", sha256=sha256(capture).hexdigest())
        row = self.observe(rule, "visual")
        prior = row["sha256"]
        self.baseline()
        retest = dict(prior_artifact_sha256=prior, procedure="View without color")
        item = dict(scope="home", rule=rule, kind="false-pass", action="fix", owner="Design",
                    reason="Status lacked a label", retest=retest)
        self.plan["feedback"]["items"].append(item)
        review = self.review_fix(item, proof["sha256"], "Text label visible")
        for renamed in (False, True):
            if renamed:
                proof.update(attachment="new.png", procedure="Inspect label", observed="Ready")
                self.traces[rule] = {"status": {"visible": cues[::-1]}}
                (self.folder / "new.png").write_bytes(capture)
                self.capture(row)
            self.assertNotEqual(prior, row["sha256"])
            report = self.decide()
            self.assertEqual(report["decision"], "BLOCKED")
            self.assertIn("fresh evidence", str(report["errors"]))

        fresh = b"status shown by color and text"
        (self.folder / "new.png").write_bytes(fresh)
        proof["sha256"] = sha256(fresh).hexdigest()
        self.capture(row)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        finding = next(f for f in report["findings"] if f["rule"] == rule)
        self.assertEqual(finding["proof_sha256"], proof["sha256"])
        review["proof_sha256"] = finding["proof_sha256"]
        retest["prior_artifact_sha256"] = row["sha256"]
        self.assertEqual(self.decide()["decision"], "BLOCKED")
        retest["prior_artifact_sha256"] = prior
        accepted = self.baseline("B9")
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        previous = accepted["feedback"]["items"][0]
        previous["retest"]["prior_artifact_sha256"] = "0" * 64
        self.plan["baseline"] = save(self.args.baseline, accepted)
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.decide()
        del previous["retest"]
        self.plan["baseline"] = save(self.args.baseline, accepted)
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.decide()

    def test_feedback_cannot_approve_unrelated_measurements_or_omit_retest(self):
        prior = self.drag["sha256"]
        events = self.proofs[self.drag["rule"]]["events"]
        retest = dict(prior_artifact_sha256=prior, procedure="Drag")
        baseline = self.baseline()
        original = next(f["proof_sha256"] for f in baseline["findings"] if f["rule"] == self.drag["rule"])
        item = dict(scope="home", rule=self.drag["rule"], kind="error", action="fix", owner="Design",
                    reason="Drag lag")
        self.plan["feedback"]["items"].append(item)
        with self.assertRaisesRegex(ValueError, "retest"):
            self.decide()
        item["retest"] = retest
        with self.assertRaisesRegex(ValueError, "retests"):
            self.decide()
        review = self.review_fix(item, original, "No lag")
        for change in (dict(reviewer="CI"), dict(reviewed_at="2030-04-02T09:59:59Z"),
                       dict(reviewed_at="2030-04-02T12:00:01Z"), dict(kind="recovery")):
            self.run["retests"] = [review | change]
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "retest"):
                self.decide()
        self.run["retests"] = [review]
        self.proofs[self.drag["rule"]]["viewport"] = self.inventory["cases"]["home"]["device"]["viewport"]
        self.capture(self.drag)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        self.assertIn("fresh evidence", str(report["errors"]))
        events.reverse()
        self.capture(self.drag)
        shuffled = self.decide()
        self.assertEqual(shuffled["decision"], "BLOCKED")
        self.assertIn("fresh evidence", str(shuffled["errors"]))
        events[1]["ms"] = 8
        self.capture(self.drag)
        candidate = self.decide()
        self.assertEqual(candidate["decision"], "BLOCKED")
        review["proof_sha256"] = next(f["proof_sha256"] for f in candidate["findings"] if f["rule"] == self.drag["rule"])
        accepted = self.decide()
        self.assertEqual(accepted["decision"], "ACCEPTED", accepted["errors"])
        self.assertEqual(accepted["plan_sha256"], candidate["plan_sha256"])
        item["action"] = "retain"
        with self.assertRaisesRegex(ValueError, "run"):
            self.decide()
        del self.run["retests"]
        with self.assertRaisesRegex(ValueError, "feedback item"):
            self.decide()

    def test_bad_observation_cannot_substitute_for_a_required_one(self):
        for field, value in (("scope", "other"), ("build", "B6"), ("method", "visual"), ("result", "N/A")):
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.run["observations"][0] = dict(self.targets, **{field: value})
                self.decide()
        self.run["observations"][0] = self.drag
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.decide()

    def test_evidence_cannot_escape_the_run_or_change_after_review(self):
        path = self.folder / self.targets["artifact"]
        outside = self.folder.parent / "other.json"
        outside.write_bytes(path.read_bytes())
        path.write_bytes(b"changed")
        for artifact in (path.name, "missing", "../other.json", "..\\other.json", str(outside)):
            self.targets["artifact"] = artifact
            with self.subTest(artifact=artifact):
                self.assertEqual(self.decide()["decision"], "BLOCKED")

    def test_drop_above_threshold_still_regresses(self):
        self.baseline()
        self.layout["trials"]["legibility"][1]["observed"] = None
        self.capture(self.reading)
        report = self.decide()
        self.assertEqual(report["decision"], "BLOCKED")
        losses = [c for c in report["comparisons"] if c["regression"]]
        self.assertEqual([(c["rule"], c["after"], c["after_score"]) for c in losses],
                         [("type-glyph-distinct", "PASS", 0.5)])

    def test_new_exception_or_withdrawn_coverage_does_not_erase_regression(self):
        self.baseline()
        self.assertEqual(self.decide()["decision"], "ACCEPTED")
        self.targets["result"] = "FAIL"
        self.spec["exceptions"][self.targets["rule"]] = self.approval
        self.assertEqual(self.decide()["decision"], "BLOCKED")
        self.spec["exclude"] = self.spec.pop("exceptions")
        self.spec["exceptions"] = {}
        del self.spec["assertions"][self.targets["rule"]]
        self.run["observations"].remove(self.targets)
        self.assertEqual(self.decide()["decision"], "BLOCKED")

    def test_prior_receipt_pin_is_not_optional_or_replaceable(self):
        self.baseline()
        self.args.baseline.write_bytes(b"{}")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.decide()
        self.args.baseline = None
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.decide()

    def test_digests_include_tier_axiom_and_proof_ceiling(self):
        rules = release.digests(catalog_mod.catalog("default"))["rules"]
        body = rules["type-body-size"]
        self.assertEqual(body["tier"], "tier1")
        self.assertEqual(body["axiom"], "A3")
        self.assertIn("proof_ceiling", body)
        self.assertTrue(body["proof_ceiling"])

        synthetic = release.digests(self.catalog)["rules"]["state-target-size"]
        self.assertIn("tier", synthetic)
        self.assertIn("axiom", synthetic)
        self.assertEqual(synthetic["proof_ceiling"], "D")
        self.assertIn("verification_calculus", synthetic)

    def test_scaffold_plan_cli(self):
        out = StringIO()
        with redirect_stdout(out):
            code = release.main(["--scaffold-plan", "--profile", "default"])
        self.assertEqual(code, 0)
        template = json.loads(out.getvalue())
        self.assertEqual(template["profile"], "default")
        for key in ("product", "inventory_sha256", "scopes", "shared_exclusions", "sources",
                    "scenarios", "repeat", "privacy", "baseline", "migration", "feedback"):
            self.assertIn(key, template)

    def test_validate_plan_cli_valid_and_infeasible(self):
        catalog = catalog_mod.catalog("default")
        conditions = dict(display="1080p", input="touch", accessibility="default", language="en",
                          data="dense", environment="online", lifecycle="initial")
        device = dict(refresh_hz=60, dpr=1, scale=1, viewport=dict(w=800, h=600),
                      forced_colors=False, reduced_motion=False)
        expected = dict(items={"title": "text"}, actions={"toggle": "undo"},
                        events=dict(command=["save"], frame=["drag"], input=["drag"]))
        case = dict(screen="home", component="editor", workflow="edit", conditions=conditions,
                    tags=["representative", "boundary", "high-risk"], device=device, expected=expected, browser=None,
                    graph_operations=[],
                    flow=[dict(id="edit", kind="state", before={"dirty": False}, after={"dirty": True})])
        inventory = dict(product="App", build="B1", built_at="2030-04-01T12:00:00Z", implementer="Design",
                         screens=["home"], components=["editor"], workflows=["edit"], cases={"home": case}, delivery={},
                         risks=[dict(workflow="edit", conditions=dict(input="touch", data="dense"))],
                         support={k: [v] for k, v in conditions.items()})
        inv_pin = save(self.args.inventory, inventory)
        _, _, _, _, _, rules = catalog
        live = {rid: r for rid, r in rules.items() if profile_checks.adopted(r)}
        context = dict(cohort="users", task="read", data="sample")
        study = dict(study="s", truth={"a": "O0", "b": "l1"}, minimum=0.5, margin=0.05,
                     assignments={"a": assignment(1), "b": assignment(2)}, min_participants=2,
                     min_participant_success=0.5, max_interval_width=1, **context)
        exclude = {"shape-aggregation": dict(reason="no collapsible graph", reviewer="QA", expires="2030-04-10")}
        assertions = {rid: {"ok": True} for rid, r in live.items()
                      if r["check"] == "auto" and rid not in release.MEASURED and rid not in exclude}
        outcomes = {rid: dict(minimum=0.5, margin=0.05, min_attempts=2, min_participants=2,
                              min_participant_success=0.5, max_interval_width=1,
                              assignments={"a": assignment(1), "b": assignment(2)}, **context)
                    for rid, r in live.items()
                    if r["check"] == "user-test" and rid not in release.MEASURED and rid not in exclude}
        plan = dict(product="App", profile="default", inventory_sha256=inv_pin,
                    scopes={"home": dict(exclude=exclude, exceptions={}, studies={"legibility": study, "predictability": study},
                                         assertions=assertions, outcomes=outcomes)},
                    shared_exclusions={}, sources={},
                    scenarios={sid: dict(reason="n/a", reviewer="QA", expires="2030-04-10") for sid in release.SCENARIOS},
                    repeat=["home"],
                    privacy=dict(reviewer="QA", purpose="Verify", retain_until="2030-04-10"),
                    baseline=None, migration=None, feedback=None)
        save(self.args.plan, plan)
        out = StringIO()
        with redirect_stdout(out):
            code = release.main(["--validate-plan", str(self.args.plan), "--inventory", str(self.args.inventory),
                                 "--today", "2030-04-02"])
        report = json.loads(out.getvalue())
        self.assertEqual(code, 0, report)
        self.assertEqual(report["decision"], "VALID")
        self.assertEqual(report["scopes"], ["home"])

        # Make min_participants mathematically infeasible for max_interval_width.
        study["max_interval_width"] = 0.5
        save(self.args.plan, plan)
        out = StringIO()
        with redirect_stdout(out):
            code = release.main(["--validate-plan", str(self.args.plan), "--inventory", str(self.args.inventory),
                                 "--today", "2030-04-02"])
        blocked = json.loads(out.getvalue())
        self.assertEqual(code, 1)
        self.assertEqual(blocked["decision"], "BLOCKED")
        self.assertIn("cannot satisfy max_interval_width", " ".join(blocked["errors"]))
