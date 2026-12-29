"""Interaction reviews must cover the approved risk, not just its individual rules."""
import json
import unittest
from datetime import date
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from verification.scenarios import SCENARIOS, scenario_scopes, verify_scenarios
from verification.scopecheck import digest


MOTION = "reduced-motion-progress"
TODAY = date(2026, 3, 1)


class ScenarioTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name).resolve()
        edit = dict(mode="concurrent", local=[dict(path=["note"], unit="note")], remote=[dict(path=["tag"], unit="tag")])
        self.case = dict(tags=["boundary", "high-risk"], device=dict(reduced_motion=True, forced_colors=True),
                         expected=dict(actions={"edit": edit}),
                         conditions=dict(accessibility="forced text-200%", input="keyboard", data="virtualized aggregated",
                                         lifecycle="revoked-restore", environment="offline concurrent"))
        self.spec = dict(exclude={})
        self.approval = dict(reason="No such workflow", reviewer="QA", expires=TODAY.isoformat())
        self.plan = dict(scopes={"edit": self.spec}, scenarios=dict.fromkeys(SCENARIOS, self.approval))
        self.run = dict(build="B1", capture_id="capture-1", scenarios={})

    def verify(self):
        scopes = scenario_scopes(self.plan, {"edit": self.case}, TODAY)
        verify_scenarios(scopes, self.run, {"edit": digest(self.case)}, self.root)

    def pin(self, name, data):
        (self.root / name).write_bytes(data)
        return sha256(data).hexdigest()

    def approve(self, sid=MOTION):
        self.plan["scenarios"][sid] = dict(scope="edit")
        attachment = sid + ".txt"
        proof = dict(scenario=sid, scope="edit", case_sha256=digest(self.case), build="B1", capture_id="capture-1",
                     procedure="Exercise the workflow", observed="Recorded both states", result="PASS",
                     attachment=attachment, sha256=self.pin(attachment, b"recorded trace"))
        self.submit(proof, sid)
        return proof

    def submit(self, proof, sid=MOTION):
        data = json.dumps(proof).encode() if isinstance(proof, dict) else proof
        name = sid + ".json"
        self.run["scenarios"][sid] = dict(artifact=name, sha256=self.pin(name, data), reviewer="QA")

    def test_each_interaction_needs_its_own_review_and_both_rules_in_scope(self):
        reviews = self.run["scenarios"]
        for sid in SCENARIOS:
            self.approve(sid)
        self.verify()
        for sid, scenario in SCENARIOS.items():
            review = reviews.pop(sid)
            with self.subTest(sid=sid), self.assertRaisesRegex(ValueError, sid + ".*missing"):
                self.verify()
            reviews[sid] = review
            for rid in scenario["rules"]:
                self.spec["exclude"][rid] = self.approval
                with self.subTest(rule=rid), self.assertRaisesRegex(ValueError, "excludes " + rid):
                    self.verify()
                del self.spec["exclude"][rid]

    def test_case_must_exercise_the_required_condition_even_if_proof_is_rebound(self):
        for sid, group, field, wrong in (
                ("text-scaling-fixed-cards", "conditions", "accessibility", "zoom-200%"),
                ("focus-virtualized-list", "conditions", "input", "mouse"),
                ("focus-virtualized-list", "conditions", "data", "not-virtualized"),
                (MOTION, "device", "reduced_motion", False),
                ("restored-selection-revoked-permissions", "conditions", "lifecycle", "resume"),
                ("undo-concurrent-edit", "conditions", "environment", "single-user"),
                ("aggregation-search", "conditions", "data", "unaggregated"),
                ("semantic-forced-colors", "device", "forced_colors", False),
                ("offline-retry-duplicate", "conditions", "environment", "online")):
            original = self.case[group][field]
            self.case[group][field] = wrong
            self.approve(sid)
            with self.subTest(sid=sid, field=field), self.assertRaisesRegex(ValueError, sid + ".*requires"):
                self.verify()
            self.case[group][field] = original
            self.plan["scenarios"][sid] = self.approval
            del self.run["scenarios"][sid]
        self.case["tags"] = ["boundary"]
        self.approve()
        with self.assertRaisesRegex(ValueError, "high-risk"):
            self.verify()

    def test_only_explicit_current_preapproval_allows_omitting_proof(self):
        self.verify()
        approvals = self.plan["scenarios"]
        del approvals[MOTION]
        with self.assertRaisesRegex(ValueError, "plan.scenarios"):
            self.verify()
        for invalid in (None, {}, dict(scope="nonexistent"), dict(self.approval, scope="edit"),
                        dict(self.approval, reason=" "), dict(self.approval, reviewer=""),
                        dict(self.approval, expires="2026-02-29"), dict(self.approval, expires="2026-02-28")):
            approvals[MOTION] = invalid
            with self.subTest(approval=invalid), self.assertRaises(ValueError):
                self.verify()
        self.approve()
        approvals[MOTION] = self.approval
        with self.assertRaisesRegex(ValueError, "excluded"):
            self.verify()
        self.run["scenarios"]["unknown"] = self.run["scenarios"].pop(MOTION)
        with self.assertRaisesRegex(ValueError, "unknown"):
            self.verify()
        approvals["unknown"] = self.approval
        with self.assertRaisesRegex(ValueError, "plan.scenarios"):
            self.verify()

    def test_review_cannot_transfer_to_another_case_build_capture_or_scenario(self):
        proof = self.approve()
        for key in ("build", "scope", "capture_id", "case_sha256", "scenario"):
            self.submit(proof | {key: "unrelated"})
            with self.subTest(key=key), self.assertRaisesRegex(ValueError, key + " mismatch"):
                self.verify()
        self.submit(proof)
        self.case["conditions"]["input"] = "touch"
        with self.assertRaisesRegex(ValueError, "case_sha256 mismatch"):
            self.verify()

    def test_missing_observations_or_failed_outcomes_never_pass(self):
        proof = self.approve()
        for invalid in (dict(proof, result="FAIL"), dict(proof, result=True), dict(proof, observed=" "),
                        dict(proof, procedure=None), dict(proof, extra=True), b'[]',
                        b'{"result":"FAIL",' + json.dumps(proof).encode()[1:]):
            self.submit(invalid)
            with self.subTest(proof=invalid), self.assertRaises(ValueError):
                self.verify()
        self.submit(proof)
        self.run["scenarios"][MOTION]["reviewer"] = " "
        with self.assertRaisesRegex(ValueError, "reviewer"):
            self.verify()

    def test_both_review_and_capture_are_pinned_nonempty_files_in_the_run(self):
        proof = self.approve()
        row = self.run["scenarios"][MOTION]
        self.pin(row["artifact"], b"changed review")
        with self.assertRaisesRegex(ValueError, "SHA-256"):
            self.verify()
        for patch in (dict(attachment="../capture"), dict(attachment="missing"), dict(sha256="wrong")):
            self.submit(proof | patch)
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.verify()
        self.submit(dict(proof, sha256=self.pin(proof["attachment"], b"")))
        with self.assertRaisesRegex(ValueError, "empty"):
            self.verify()
