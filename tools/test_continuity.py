import unittest
from copy import deepcopy
from datetime import date

from measure import wilson
from verification.continuity import (
    check_freshness, compare, effectiveness, environment_changes, environments, exceeds_margin,
    scenario_history, study_history,
)
from verification.observations import protocol_digest


TODAY = date(2030, 4, 2)
POLICY = "1" * 64
NEXT = "2" * 64
TRIAL = ("editor", "type-glyph-distinct")
AUTO = ("editor", "state-target-size")
REVIEW = ("editor", "state-undo-over-confirm")


def assignments(owners):
    return {f"t{i}": {"primary": f"p-{p:016x}"} for i, p in enumerate(owners)}


def reading(samples, participants):
    # Allow multiple errors to cluster on one reader.
    regular = max(participants, samples - 20)
    owners = assignments(i % participants if i < regular else 0 for i in range(samples))
    return dict(study="labels", cohort="readers", task="transcribe", data="identifiers", margin=.005,
                minimum=.95, min_participant_success=.95, min_participants=5, max_interval_width=1,
                assignments=owners, truth=dict.fromkeys(owners, "Il1"))


def binding(protocol):
    if "study" in protocol:
        history = study_history({"studies": {"legibility": protocol}}, TRIAL[1])
    else:
        history = study_history({"outcomes": {REVIEW[1]: protocol}}, REVIEW[1])
    return dict(protocol_sha256=protocol_digest(protocol), **history)


READING = reading(1000, 500)
READING_BINDING = binding(READING)
OUTCOME = dict(minimum=.5, min_participant_success=.6, margin=.05, min_participants=4, min_attempts=8, max_interval_width=.7,
               cohort="novices", task="undo", data="short", assignments=assignments((1, 2, 3, 4, 5, 6, 1, 1, 2, 3)))


def delivery(port):
    root = f"http://localhost:{port}"
    return dict(url=root + "/editor", browser_version="141.0.0.1", playwright_version="1.56.0",
                resources={root + "/editor": "a" * 64, root + "/style.css": "b" * 64})


def finding(key, method, **values):
    return dict(scope=key[0], rule=key[1], method=method, level="should", status="PASS", basis="attested",
                case_sha256="a" * 64, artifact_sha256="b" * 64, proof_sha256="e" * 64, protocol_sha256=None,
                samples=None, participants=None, score=None, interval=None) | values


class ContinuityTests(unittest.TestCase):
    def setUp(self):
        self.policy = POLICY
        self.inventory = dict(cases={"editor": dict(device={"dpr": 1})}, delivery={})
        self.prior = {
            TRIAL: finding(TRIAL, "user-test", level="must", basis="measured",
                           samples=1000, participants=500, score=.99, participant_score=499/500,
                           interval=list(wilson(499, 500)), **READING_BINDING),
            AUTO: finding(AUTO, "auto", samples=2, protocol_sha256="d" * 64),
            REVIEW: finding(REVIEW, "review"),
        }
        self.old = dict(decision="ACCEPTED", date="2030-04-01", product="App", profile="desk", build="B1",
                        policy_sha256=POLICY, plan_sha256="3" * 64, run_sha256="4" * 64, errors=[],
                        capture_id="primary", captured_at="2030-04-01T12:00:00Z", repeat=None,
                        scenarios={"interaction": None}, retain_until="2030-04-01",
                        approval_sha256="7" * 64, pending_disposals={"4" * 64: "2030-04-01"},
                        environments=environments(self.inventory), environment_changes={},
                        findings=list(self.prior.values()), comparisons=[], feedback=None,
                        coverage={"measured": 1, "attested": 2})
        self.summarize()
        self.plan = dict(product="App", profile="desk", baseline="5" * 64, migration=None,
                         scenarios={"interaction": dict(reason="Not offered", reviewer="QA", expires="2030-04-02")},
                         feedback=dict(build="B1", reviewer="Research", items=[]))
        self.current = {key: dict(row, artifact_sha256="f" * 64) for key, row in self.prior.items()}

    def add_outcome(self):
        for row in (self.prior[REVIEW], self.current[REVIEW]):
            row.update(method="user-test", samples=10, participants=6, score=.8, participant_score=5/6,
                       interval=list(wilson(5, 6)), **binding(OUTCOME))

    def add_repeat(self):
        self.old["repeat"] = dict(capture_id="second", captured_at="2030-04-01T13:30:00Z",
                                  run_sha256="6" * 64, scopes=["editor"])
        self.old["pending_disposals"]["6" * 64] = self.old["retain_until"]

    def summarize(self):
        rows = self.old["findings"]
        collected = [dict(rule=row["rule"], effort_minutes=1) for row in rows if row["status"] != "EXCLUDED"]
        self.old["effectiveness"] = effectiveness(rows, self.old["feedback"], collected)

    def decide(self):
        self.errors = []
        return compare(self.old, self.plan, self.current, self.policy, TODAY, self.errors,
                       environments=environments(self.inventory))

    def migrate(self, policy=POLICY, retired=()):
        self.policy = policy
        self.plan["migration"] = dict(from_policy=POLICY, to_policy=policy, reason="Revised study protocol",
                                      reviewer="QA", expires=TODAY.isoformat(), retired=list(retired))

    def feedback(self, action, key=REVIEW):
        item = dict(scope=key[0], rule=key[1], kind="error", action=action, owner="Editor team",
                    reason="Users lost edits when undoing a deletion")
        if action == "fix":
            item["retest"] = dict(prior_artifact_sha256=self.prior[key]["artifact_sha256"],
                                  proof_sha256=self.current[key]["proof_sha256"],
                                  procedure="Undo deletion", observed="Restored edits")
        self.plan["feedback"]["items"].append(item)
        return item

    def test_legacy_or_inconsistent_receipts_do_not_reset_evidence(self):
        original = self.old
        for update in ({"coverage": {"measured": True, "attested": 2}}, {"coverage": {"measured": 1, "attested": 1}},
                       {"date": "2030-04-03"}, {"run_sha256": "abc"}, {"approval_sha256": "abc"}, {"errors": ["blocked"]},
                       {"comparisons": [{}]}, {"findings": original["findings"] * 2},
                       {"findings": original["findings"][1:], "coverage": {"measured": 0, "attested": 2}}):
            self.old = original | update
            with self.subTest(update=update), self.assertRaisesRegex(ValueError, "baseline"):
                self.decide()
        self.old = original
        for field in ("capture_id", "captured_at", "repeat", "effectiveness", "scenarios", "retain_until",
                      "pending_disposals", "approval_sha256", "environments", "environment_changes"):
            value = self.old.pop(field)
            with self.subTest(missing=field), self.assertRaisesRegex(ValueError, "requalify"):
                self.decide()
            self.old[field] = value
        for field in ("participants", "participant_score", "proof_sha256", "context_sha256", "schedule_sha256", "margin"):
            value = self.prior[TRIAL].pop(field)
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "requalify"):
                self.decide()
            self.prior[TRIAL][field] = value

    def test_minimized_receipt_outlives_evidence_but_not_an_invalid_retention_date(self):
        self.assertTrue(all(c["comparable"] for c in self.decide()))
        self.assertFalse(self.errors)
        for value in ("2030-03-31", "20300401", None):
            self.old["retain_until"] = value
            with self.subTest(value=value), self.assertRaisesRegex(ValueError, "baseline"):
                self.decide()

    def test_disposal_obligations_cover_both_pins_and_cannot_change_expiry(self):
        self.add_repeat()
        primary, repeat = self.old["run_sha256"], self.old["repeat"]["run_sha256"]
        deadline = self.old["retain_until"]
        for invalid in (None, {}, {primary: deadline}, {repeat: deadline}, {primary: deadline, repeat: "2030-04-02"},
                        {primary: deadline, repeat: deadline, "8" * 64: deadline}):
            self.old["pending_disposals"] = invalid
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "pending_disposals"):
                self.decide()

    def test_carried_obligations_must_be_live_at_issuance_not_at_next_review(self):
        rows = self.decide()
        self.old.update(build="B2", comparisons=rows, findings=list(self.current.values()), feedback=self.plan["feedback"])
        self.plan["feedback"] = dict(build="B2", reviewer="QA", items=[])
        self.old["pending_disposals"]["8" * 64] = self.old["date"]
        self.decide()
        self.assertFalse(self.errors)
        for pin, deadline in (("8" * 64, "2030-03-31"), ("bad", "2030-04-01"), ("8" * 64, None)):
            self.old["pending_disposals"] = {self.old["run_sha256"]: self.old["retain_until"], pin: deadline}
            with self.subTest(pin=pin, deadline=deadline), self.assertRaisesRegex(ValueError, "baseline"):
                self.decide()

    def test_receipt_requires_consistent_environment_per_scope(self):
        native = self.old["environments"]["editor"]
        browser = environments(dict(self.inventory, delivery={"editor": delivery(4123)}))["editor"]
        for invalid in ({}, {"other": native}, {"editor": native | {"device_sha256": "bad"}},
                        {"editor": native | {"browser_version": "141.0.0.1"}},
                        {"editor": browser | {"resources_sha256": None}},
                        {"editor": browser | {"playwright_version": "latest"}},
                        {"editor": browser | {"browser_version": True}}):
            self.old["environments"] = invalid
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "environment"):
                self.decide()
        self.old["environments"] = {"editor": native}
        for changes in ({"other": ["device"]}, {"editor": ["device"]}, {"editor": []}):
            self.old["environment_changes"] = changes
            with self.subTest(changes=changes), self.assertRaisesRegex(ValueError, "environment"):
                self.decide()

    def test_resource_bodies_are_bound_to_paths_but_not_serving_ports(self):
        self.inventory["delivery"]["editor"] = delivery(4123)
        self.old["environments"] = environments(self.inventory)
        self.inventory["delivery"]["editor"] = delivery(5180)
        self.assertEqual(environment_changes(self.old, environments(self.inventory)), {})
        resources = self.inventory["delivery"]["editor"]["resources"]
        html, css = resources
        resources[html], resources[css] = resources[css], resources[html]
        self.assertEqual(environment_changes(self.old, environments(self.inventory)), {"editor": ["resources"]})
        rows = self.decide()
        self.assertFalse(self.errors)
        self.assertTrue(all(not r["environment_changed"] and r["comparable"] for r in rows))
        self.current[TRIAL].update(participant_score=496/500, interval=list(wilson(496, 500)))
        self.decide()
        self.assertIn("participant_score", str(self.errors))

    def test_browser_and_playwright_migrations_do_not_waive_comparable_losses(self):
        entry = self.inventory["delivery"]["editor"] = delivery(4123)
        self.old["environments"] = environments(self.inventory)
        entry.update(browser_version="142.0.0.1", playwright_version="1.57.0")
        env = environments(self.inventory)
        changes = environment_changes(self.old, env)
        self.assertEqual(changes, {"editor": ["browser", "playwright"]})
        self.decide()
        self.assertIn("measurement environment", str(self.errors))
        self.migrate()
        self.current[TRIAL].update(score=.98)
        self.decide()
        self.assertIn("score", str(self.errors))
        self.current[TRIAL].update(score=.99)
        rows = self.decide()
        self.assertFalse(self.errors)
        self.assertTrue(all(r["environment_changed"] and r["comparable"] for r in rows))
        self.old.update(build="B2", comparisons=rows, findings=list(self.current.values()), feedback=self.plan["feedback"],
                        environments=env, environment_changes=changes)
        self.plan.update(feedback=dict(build="B2", reviewer="QA", items=[]), migration=None)
        self.decide()
        self.assertFalse(self.errors)
        rows[0]["environment_changed"] = False
        with self.assertRaisesRegex(ValueError, "comparison"):
            self.decide()

    def test_device_change_keeps_status_sample_and_precision_guards(self):
        self.inventory["cases"]["editor"]["device"]["dpr"] = 2
        self.assertEqual(environment_changes(self.old, environments(self.inventory)), {"editor": ["device"]})
        for row in self.current.values():
            row["case_sha256"] = "9" * 64
        self.migrate()
        self.current[REVIEW]["status"] = "EXCEPTION"
        self.current[AUTO]["samples"] = 1
        self.current[TRIAL].update(participants=5, participant_score=1, score=1, interval=list(wilson(5, 5)),
                                   **binding(reading(1000, 5)))
        rows = self.decide()
        self.assertTrue(all(r["environment_changed"] and r["regression"] for r in rows))
        self.assertIn("wider participant interval", str(self.errors))
        self.assertIn("samples", str(self.errors))
        self.assertIn("status", str(self.errors))

    def test_scenario_archive_must_name_real_repeated_scopes_and_match_the_policy(self):
        for scenarios in (None, [], {}, {"other": None}, {"interaction": {"scope": "editor"}},
                          {"interaction": "unknown"}, {"interaction": "editor"}, {"interaction": ""}):
            self.old["scenarios"] = scenarios
            with self.subTest(scenarios=scenarios), self.assertRaisesRegex(ValueError, "baseline"):
                self.decide()

    def test_added_coverage_is_allowed_but_old_scenarios_cannot_be_lost(self):
        self.plan["scenarios"]["interaction"] = {"scope": "editor"}
        self.decide()
        self.assertFalse(self.errors)
        self.add_repeat()
        self.old["scenarios"] = scenario_history(self.plan)
        self.migrate(NEXT)
        self.plan["scenarios"]["new"] = dict(reason="Not offered", reviewer="QA", expires="2030-04-02")
        self.assertEqual(scenario_history(self.plan), {"interaction": "editor", "new": None})
        self.decide()
        self.assertFalse(self.errors)
        self.plan["scenarios"]["interaction"] = self.plan["scenarios"]["new"]
        self.decide()
        self.assertIn("lost scenario coverage", str(self.errors))
        del self.plan["scenarios"]["interaction"]
        self.decide()
        self.assertIn("lost scenario coverage", str(self.errors))

    def test_scenario_scope_change_needs_a_reviewed_migration(self):
        self.add_repeat()
        self.old["scenarios"] = {"interaction": "editor"}
        self.inventory["cases"]["library"] = self.inventory["cases"]["editor"]
        self.current.update({("library", rule): dict(row, scope="library") for (_, rule), row in self.current.items()})
        self.plan["scenarios"]["interaction"] = {"scope": "library"}
        self.decide()
        self.assertIn("scenario scope change requires approved migration", str(self.errors))
        self.migrate()
        self.plan["migration"]["reason"] = "Exercise the interaction in the library workflow"
        self.decide()
        self.assertFalse(self.errors)

    def test_freshness_checks_both_runs_against_both_prior_captures(self):
        self.add_repeat()
        current = dict(capture_id="next", captured_at="2030-04-01T13:30:00Z",
                       repeat=dict(capture_id="next-repeat", captured_at="2030-04-02T09:00:00Z"))
        check_freshness(self.old, current)
        for capture in (current, current["repeat"]):
            for field, bad in (("capture_id", " PRIMARY "), ("capture_id", "second"),
                               ("captured_at", "2030-04-01T13:29:59.999999Z")):
                saved = capture[field]
                capture[field] = bad
                with self.subTest(field=field, bad=bad), self.assertRaisesRegex(ValueError, "baseline"):
                    check_freshness(self.old, current)
                capture[field] = saved
        current["repeat"]["capture_id"] = "Ne xt"
        with self.assertRaisesRegex(ValueError, "distinct"):
            check_freshness(None, current)

    def test_receipt_rejects_unbound_repeat_and_future_capture(self):
        self.add_repeat()
        repeat = self.old["repeat"]
        self.assertTrue(all(row["comparable"] for row in self.decide()))
        for patch in ({"capture_id": "primary"}, {"captured_at": "2030-04-02T00:00:00Z"},
                      {"run_sha256": self.old["run_sha256"]}, {"run_sha256": "not pinned"},
                      {"scopes": ["editor", "editor"]}, {"scopes": []}, {"scopes": ["unknown"]}):
            self.old["repeat"] = repeat | patch
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, "requalify"):
                self.decide()
        self.old.update(repeat=None, captured_at="2030-04-02T00:00:00Z")
        del self.old["pending_disposals"][repeat["run_sha256"]]
        with self.assertRaisesRegex(ValueError, "after receipt"):
            self.decide()

    def test_effort_and_observed_failures_do_not_multiply_for_shared_checks(self):
        shared = finding(("editor", "color-tokens"), "auto", status="EXCEPTION")
        rows = [shared, dict(shared, scope="library"), self.prior[REVIEW],
                dict(self.prior[REVIEW], scope="library", status="FAIL", artifact_sha256="7" * 64)]
        observations = [dict(rule="color-tokens", scope="@build", effort_minutes=2),
                        dict(rule=REVIEW[1], scope="editor", effort_minutes=4),
                        dict(rule=REVIEW[1], scope="library", effort_minutes=1.5)]
        items = [dict(rule=REVIEW[1], kind="false-pass", action="fix"),
                 dict(rule=REVIEW[1], kind="cost", action="retain"),
                 dict(rule=REVIEW[1], kind="false-pass", action="retain")]
        stats = effectiveness(rows, dict(items=items), observations)
        self.assertEqual(stats["color-tokens"], dict(observations=1, effort_minutes=2, failed_checks=1,
                                                    exceptions=2, feedback={}, fixes=0))
        self.assertEqual(stats[REVIEW[1]], dict(observations=2, effort_minutes=5.5, failed_checks=1,
                                              exceptions=0, feedback={"false-pass": 2, "cost": 1}, fixes=1))

    def test_automatic_browser_contrast_counts_once_without_collection_effort(self):
        row = finding(("editor", "color-contrast"), "auto", basis="measured", samples=3, score=1)
        stats = effectiveness([row], None, [])["color-contrast"]
        self.assertEqual((stats["observations"], stats["effort_minutes"]), (1, 0))

    def test_receipt_counts_and_cost_must_be_credible(self):
        stats = self.old["effectiveness"]
        prior = stats[TRIAL[1]]
        for change in (dict(observations=True), dict(observations=2), dict(exceptions=1), dict(failed_checks=1),
                       dict(feedback={"cost": 1}), dict(fixes=1), dict(effort_minutes=True),
                       dict(effort_minutes=-1), dict(effort_minutes=float("inf"))):
            stats[TRIAL[1]] = prior | change
            with self.subTest(change=change), self.assertRaisesRegex(ValueError, "requalify"):
                self.decide()

    def test_dropping_a_review_projection_requires_migration_not_a_fabricated_score(self):
        self.prior[REVIEW]["protocol_sha256"] = "9" * 64
        comparison = next(row for row in self.decide() if row["rule"] == REVIEW[1])
        self.assertEqual(comparison["changes"], ["protocol"])
        self.assertIn("approved migration", str(self.errors))
        self.migrate()
        self.decide()
        self.assertFalse(self.errors)
        for patch in ({"protocol_sha256": "bad"}, {"samples": 1}, {"basis": "measured", "samples": 1, "score": 1}):
            self.old["findings"] = [row | patch if key == REVIEW else row for key, row in self.prior.items()]
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, "protocol digest|invalid samples"):
                self.decide()

    def test_attested_completion_must_match_counts_and_an_approved_outcome(self):
        self.add_outcome()
        self.assertEqual(next(r for r in self.decide() if r["rule"] == REVIEW[1])["before_score"], .8)
        for patch in (dict(score=None), dict(score=.85), dict(score=True), dict(score=0),
                      dict(participants=11), dict(participants=0), dict(samples=None),
                      dict(participant_score=4/6), dict(participant_score=True), dict(participant_score=.85),
                      dict(interval=None), dict(interval=list(wilson(6, 6))), dict(interval=list(wilson(8, 10))),
                      dict(interval=[.5, 1]), dict(protocol_sha256=None), dict(context_sha256="bad"),
                      dict(schedule_sha256="bad"),
                      dict(margin=True), dict(margin=-.01), dict(margin=.8), dict(margin=1)):
            self.old["findings"] = [row | patch if key == REVIEW else row for key, row in self.prior.items()]
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, "baseline"):
                self.decide()

    def test_equal_attempt_scores_do_not_hide_participant_regressions(self):
        self.add_outcome()
        self.current[TRIAL].update(participant_score=496/500, interval=list(wilson(496, 500)))
        self.current[REVIEW].update(participant_score=4/6, interval=list(wilson(4, 6)))
        losses = [row for row in self.decide() if row["regression"]]
        self.assertEqual({row["rule"] for row in losses}, {TRIAL[1], REVIEW[1]})
        self.assertTrue(all(row["before_score"] == row["after_score"] and
                            row["before_participant_score"] > row["after_participant_score"] for row in losses))
        self.assertTrue(all("participant_score" in error for error in self.errors))

    def test_different_outcome_context_needs_migration_and_cannot_hide_lower_precision(self):
        self.add_outcome()
        now = self.current[REVIEW]
        now["score"] = .7
        self.decide()
        self.assertIn("score", str(self.errors))
        for change in (dict(cohort="experts"), dict(task="redo"), dict(data="long")):
            protocol = OUTCOME | change
            now.update(**binding(protocol))
            self.plan["migration"] = None
            self.decide()
            self.assertIn("migration", str(self.errors))
            self.migrate()
            result = next(r for r in self.decide() if r["rule"] == REVIEW[1])
            self.assertFalse(self.errors)
            self.assertEqual(result["changes"], ["protocol", "context"])
            self.assertFalse(result["comparable"])
        now.update(participants=5, participant_score=4/5, interval=list(wilson(4, 5)),
                   **binding(dict(protocol, assignments=assignments((1, 2, 3, 4, 5, 1, 1, 1, 2, 3)))))
        self.decide()
        self.assertIn("participants: wider participant interval", str(self.errors))
        now.update(samples=8, participants=6, score=.75, participant_score=4/6, interval=list(wilson(4, 6)),
                   **binding(dict(protocol, assignments=assignments((1, 2, 3, 4, 5, 6, 1, 2)))))
        self.decide()
        self.assertIn("samples: wider participant interval", str(self.errors))

    def test_smaller_attested_study_requires_justification_and_retained_precision(self):
        self.add_outcome()
        now = self.current[REVIEW]
        now.update(samples=8, score=.875, **binding(dict(OUTCOME, assignments=assignments((1, 2, 3, 4, 5, 6, 1, 2)))))
        self.decide()
        self.assertIn("smaller study requires approved migration", str(self.errors))
        self.migrate()
        self.plan["migration"]["reason"] = " "
        with self.assertRaisesRegex(ValueError, "migration"):
            self.decide()
        self.plan["migration"]["reason"] = "Remove two redundant attempts; retain six independent participants"
        self.decide()
        self.assertFalse(self.errors)
        now.update(score=.75, participant_score=4/6, interval=list(wilson(4, 6)))
        self.decide()
        self.assertIn("wider participant interval", str(self.errors))

    def test_fewer_participants_can_pass_with_improved_precision_and_review(self):
        self.current[TRIAL].update(participants=450, score=1, participant_score=1, interval=list(wilson(450, 450)),
                                   **binding(reading(1000, 450)))
        self.decide()
        self.assertIn("participants: smaller study requires approved migration", str(self.errors))
        self.migrate()
        self.plan["migration"]["reason"] = "Eliminate duplicate tasks and retain interval precision"
        self.decide()
        self.assertFalse(self.errors)

    def test_prior_counts_scores_and_intervals_must_agree(self):
        for key, updates in ((TRIAL, {"samples": True}), (TRIAL, {"participants": 501.0}),
                             (TRIAL, {"samples": 999}), (TRIAL, {"participants": 1001}),
                             (TRIAL, {"interval": list(wilson(500, 500))}), (TRIAL, {"interval": None}),
                             (TRIAL, {"participant_score": 489/500, "interval": list(wilson(489, 500))}),
                             (TRIAL, {"participant_score": 1, "interval": list(wilson(500, 500))}),
                             (TRIAL, {"participant_score": .997}), (TRIAL, {"participant_score": None}),
                             (TRIAL, {"status": "EXCEPTION"}), (TRIAL, {"score": False}),
                             (AUTO, {"samples": None}), (AUTO, {"protocol_sha256": None}),
                             (REVIEW, {"artifact_sha256": None}), (REVIEW, {"proof_sha256": None}),
                             (REVIEW, {"proof_sha256": "old"}), (REVIEW, {"status": "EXCLUDED", "artifact_sha256": None})):
            self.old["findings"] = [row | updates if k == key else row for k, row in self.prior.items()]
            with self.subTest(key=key, updates=updates), self.assertRaisesRegex(ValueError, "baseline"):
                self.decide()

    def test_five_perfect_trials_cannot_replace_990_of_1000_even_after_migration(self):
        self.migrate(NEXT)
        self.current[TRIAL].update(samples=5, participants=5, score=1, participant_score=1, interval=list(wilson(5, 5)),
                                   **binding(reading(5, 5)))
        comparisons = self.decide()
        self.assertIn("samples", str(self.errors))
        self.assertEqual([c["rule"] for c in comparisons if c["regression"]], [TRIAL[1]])
        self.current[TRIAL].update(samples=1000, **binding(reading(1000, 5)))
        self.decide()
        self.assertIn("participants", str(self.errors))

    def test_study_lower_bound_is_not_an_independent_regression_veto(self):
        self.current[TRIAL].update(participant_score=497/500, interval=list(wilson(497, 500)))
        self.decide()
        self.assertFalse(self.errors)

    def test_approved_margin_includes_the_boundary_but_zero_is_exact(self):
        self.assertFalse(exceeds_margin(.8, .7, .1, 10))
        self.assertTrue(exceeds_margin(.8, .7, .09999999999999999, 10))
        self.assertTrue(exceeds_margin(5/6, 4/6, .16666666666666666, 6))
        self.assertFalse(exceeds_margin(5/6, 4/6, .16666666666666669, 6))
        self.assertTrue(exceeds_margin(1, .9999999999999999, 0, 10**16))
        self.assertFalse(exceeds_margin(.7, .8, 0, 10))

    def test_accepted_margin_drop_is_reusable_but_not_an_unbounded_historical_waiver(self):
        self.current[TRIAL].update(score=.985, participant_score=497/500, interval=list(wilson(497, 500)))
        rows = self.decide()
        self.assertFalse(self.errors)
        study = next(r for r in rows if r["rule"] == TRIAL[1])
        self.assertEqual(study["margin"], .005)
        self.old.update(build="B2", comparisons=rows, findings=deepcopy(list(self.current.values())),
                        feedback=self.plan["feedback"])
        self.summarize()
        self.plan["feedback"] = dict(build="B2", reviewer="QA", items=[])
        self.decide()
        self.assertFalse(self.errors)
        for key, bad in (("margin", .02), ("margin", False), ("before_score", 1), ("before_score", None),
                         ("before_participant_score", 1), ("before_participant_score", None),
                         ("after_participant_score", 1), ("before_samples", 2000), ("before_participants", 1000),
                         ("before_context_sha256", "a" * 64), ("before_schedule_sha256", "b" * 64)):
            original = study[key]
            study[key] = bad
            with self.subTest(key=key, bad=bad), self.assertRaisesRegex(ValueError, "baseline"):
                self.decide()
            study[key] = original

    def test_targets_cannot_explain_different_counts_for_the_same_schedule(self):
        self.migrate()
        for field, count in (("samples", 2000), ("participants", 250)):
            self.current[TRIAL] = self.prior[TRIAL] | {field: count, "protocol_sha256": "8" * 64}
            with self.subTest(field=field), self.assertRaisesRegex(ValueError, "identical schedule"):
                self.decide()

    def test_only_comparable_schedules_support_regression_claims(self):
        self.add_outcome()
        now = self.current[REVIEW]
        rotated = dict(OUTCOME, assignments=assignments((7, 8, 9, 10, 11, 12, 7, 7, 8, 9)))
        now.update(score=.7, **binding(rotated))
        row = next(r for r in self.decide() if r["rule"] == REVIEW[1])
        self.assertEqual(row["changes"], [])
        self.assertTrue(row["comparable"] and row["regression"])
        self.assertIn("score", str(self.errors))

        # The same aggregate load can hide new tasks or a different allocation of the hard attempts.
        replaced = dict(OUTCOME["assignments"])
        replaced["redo-after-conflict"] = replaced.pop("t9")
        regrouped = assignments((1, 2, 3, 4, 5, 6, 1, 1, 3, 2))
        for schedule in (replaced, regrouped):
            now.update(**binding(dict(OUTCOME, assignments=schedule)))
            self.plan["migration"] = None
            row = next(r for r in self.decide() if r["rule"] == REVIEW[1])
            self.assertEqual(row["changes"], ["protocol", "schedule"])
            self.assertFalse(row["comparable"] or row["regression"])
            self.assertNotIn("margin", row)
            self.assertIn("approved migration", str(self.errors))
            self.migrate()
            self.decide()
            self.assertFalse(self.errors)
        now.update(status="EXCEPTION")
        self.decide()
        self.assertIn("status", str(self.errors))

    def test_replacing_the_displayed_strings_is_not_a_target_change(self):
        revised = dict(READING, truth=dict(READING["truth"], t0="O0"))
        now = self.current[TRIAL]
        now.update(score=.98, **binding(revised))
        self.migrate()
        rows = self.decide()
        row = next(r for r in rows if r["rule"] == TRIAL[1])
        self.assertEqual(row["changes"], ["protocol", "schedule"])
        self.assertFalse(self.errors or row["comparable"])
        self.old.update(build="B2", comparisons=rows, findings=list(self.current.values()), feedback=self.plan["feedback"])
        self.plan.update(migration=None, feedback=dict(build="B2", reviewer="QA", items=[]))
        self.decide()
        self.assertFalse(self.errors)
        row["before_schedule_sha256"] = now["schedule_sha256"]
        with self.assertRaisesRegex(ValueError, "comparison conditions"):
            self.decide()

    def test_changed_thresholds_still_use_the_smaller_margin(self):
        now = self.current[TRIAL]
        now.update(protocol_sha256="8" * 64, score=.98, participant_score=497/500, interval=list(wilson(497, 500)),
                   margin=.02)
        self.migrate()
        study = next(r for r in self.decide() if r["rule"] == TRIAL[1])
        self.assertTrue(study["comparable"])
        self.assertEqual(study["margin"], .005)
        self.assertIn("score", str(self.errors))
        now.update(score=.985)
        self.decide()
        self.assertFalse(self.errors)
        now.update(protocol_sha256="9" * 64, margin=.002)
        self.decide()
        self.assertIn("score", str(self.errors))
        now["protocol_sha256"] = self.prior[TRIAL]["protocol_sha256"]
        with self.assertRaisesRegex(ValueError, "inconsistent baseline"):
            self.decide()

    def test_distinct_study_id_is_not_a_comparable_score(self):
        protocol = READING | {"study": "names"}
        self.current[TRIAL].update(score=.98, participant_score=490/500,
                                   interval=list(wilson(490, 500)), **binding(protocol))
        self.migrate()
        study = next(r for r in self.decide() if r["rule"] == TRIAL[1])
        self.assertFalse(study["comparable"])
        self.assertFalse(self.errors)

    def test_deterministic_scores_and_sample_counts_do_not_borrow_study_exceptions(self):
        key = ("editor", "time-command-speed")
        timing = finding(key, "auto", basis="measured", status="EXCEPTION", samples=1000,
                         score=.999, interval=list(wilson(999, 1000)), command_misses=dict(late=1, failed=0, unfinished=0))
        self.old["findings"].append(timing)
        self.old["coverage"]["measured"] += 1
        self.summarize()
        self.migrate(NEXT)
        self.current[key] = dict(timing, score=.998, interval=list(wilson(998, 1000)),
                                 command_misses=dict(late=1, failed=0, unfinished=1))
        misses = timing.pop("command_misses")
        with self.assertRaisesRegex(ValueError, "requalify"):
            self.decide()
        for invalid in (dict(misses, late=True), dict(misses, failed=1), dict(misses, late=-1, failed=2)):
            timing["command_misses"] = invalid
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "command_misses"):
                self.decide()
        timing["command_misses"] = misses
        self.decide()
        self.assertIn("score", str(self.errors))
        self.current[key].update(status="PASS", score=1, samples=999, interval=list(wilson(999, 999)),
                                 command_misses=dict(late=0, failed=0, unfinished=0))
        self.decide()
        self.assertIn("samples", str(self.errors))

    def test_policy_change_alone_cannot_waive_comparable_loss(self):
        self.migrate(NEXT)
        self.current[TRIAL].update(score=.98, participant_score=490/500, interval=list(wilson(490, 500)))
        self.current[REVIEW].update(status="EXCEPTION", method="visual")
        rows = self.decide()
        self.assertEqual({r["rule"] for r in rows if r["regression"]}, {TRIAL[1], REVIEW[1]})
        self.assertIn("score", str(self.errors))

    def test_incompatible_measurements_need_an_explicit_bound_migration(self):
        for row in self.current.values():
            row["case_sha256"] = "6" * 64
        self.current[TRIAL].update(protocol_sha256="7" * 64, score=.98, participant_score=490/500,
                                   interval=list(wilson(490, 500)))
        self.current[REVIEW].update(method="visual")
        self.decide()
        self.assertIn("migration", str(self.errors))
        self.migrate()
        rows = self.decide()
        self.assertFalse(self.errors)
        self.assertFalse(any(row["comparable"] for row in rows))
        self.assertEqual({reason for row in rows for reason in row["changes"]}, {"case", "protocol", "method"})
        for invalid in ({"expires": "2030-04-01"}, {"from_policy": NEXT}, {"to_policy": NEXT}, {"reason": " "}):
            self.migrate()
            self.plan["migration"].update(invalid)
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, "migration"):
                self.decide()

    def test_no_blanket_reset_or_sample_loss_when_changing_proof_basis(self):
        self.migrate()
        with self.assertRaisesRegex(ValueError, "migration"):
            self.decide()
        self.current[REVIEW].update(basis="measured", samples=3, score=1)
        self.decide()
        self.assertFalse(self.errors)
        self.current[AUTO].update(protocol_sha256="7" * 64, samples=1)
        self.decide()
        self.assertIn("samples", str(self.errors))

    def test_feedback_must_be_current_specific_and_resolved(self):
        self.plan["feedback"]["build"] = "B0"
        with self.assertRaisesRegex(ValueError, "feedback"):
            self.decide()
        self.plan["feedback"]["build"] = "B1"
        item = self.feedback("reassess")
        self.decide()
        self.assertIn("reassessment", str(self.errors))
        item["action"] = "retain"
        self.decide()
        self.assertFalse(self.errors)
        for field, bad in (("rule", "unknown"), ("kind", "misc"), ("owner", ""), ("reason", "  ")):
            saved = item[field]
            item[field] = bad
            with self.subTest(field=field), self.assertRaises(ValueError):
                self.decide()
            item[field] = saved
        self.feedback("fix")
        with self.assertRaisesRegex(ValueError, "duplicate"):
            self.decide()

    def test_a_fix_needs_new_passing_evidence_not_a_reused_artifact_or_exception(self):
        self.current[REVIEW]["proof_sha256"] = "7" * 64
        self.feedback("fix")
        self.prior[REVIEW]["status"] = "EXCEPTION"
        self.summarize()
        self.current[REVIEW]["status"] = "EXCEPTION"
        self.decide()
        self.assertIn("feedback fix", str(self.errors))
        self.current[REVIEW].update(status="PASS", artifact_sha256=self.prior[REVIEW]["artifact_sha256"])
        self.decide()
        self.assertIn("fresh evidence", str(self.errors))
        self.current[REVIEW]["artifact_sha256"] = "7" * 64
        self.decide()
        self.assertFalse(self.errors)

    def test_retest_needs_both_pins_and_an_observed_prior_finding(self):
        self.current[REVIEW]["proof_sha256"] = "7" * 64
        item = self.feedback("fix")
        retest = item["retest"]
        for field in retest:
            item["retest"] = retest.copy()
            del item["retest"][field]
            with self.subTest(missing=field), self.assertRaisesRegex(ValueError, "retest"):
                self.decide()
            item["retest"][field] = " "
            with self.subTest(blank=field), self.assertRaisesRegex(ValueError, "retest"):
                self.decide()
        item["retest"] = retest
        self.prior[REVIEW].update(status="EXCLUDED", artifact_sha256=None, proof_sha256=None)
        self.old["coverage"]["attested"] -= 1
        self.summarize()
        self.decide()
        self.assertIn("retest", str(self.errors))

    def test_retirement_requires_policy_removal_and_matching_review(self):
        self.migrate(NEXT, [REVIEW[1]])
        self.current[REVIEW].update(status="EXCLUDED", artifact_sha256=None, proof_sha256=None)
        self.feedback("retire")
        with self.assertRaisesRegex(ValueError, "removed rule"):
            self.decide()
        del self.current[REVIEW]
        for ids in ([], [REVIEW[1], REVIEW[1]], [AUTO[1]]):
            self.migrate(NEXT, ids)
            with self.subTest(ids=ids), self.assertRaisesRegex(ValueError, "retirement"):
                self.decide()
        self.migrate(NEXT, [REVIEW[1]])
        rows = self.decide()
        self.assertFalse(self.errors)
        self.assertIn("retired", next(r for r in rows if r["rule"] == REVIEW[1])["changes"])
        # The accepted decision is itself usable as the next baseline, but not if tampered with.
        self.old.update(build="B2", policy_sha256=NEXT, comparisons=rows, findings=deepcopy(list(self.current.values())),
                        feedback=self.plan["feedback"], coverage={"measured": 1, "attested": 1})
        self.summarize()
        self.assertEqual(self.old["effectiveness"][REVIEW[1]]["feedback"], {"error": 1})
        self.plan.update(feedback=dict(build="B2", reviewer="QA", items=[]), migration=None)
        self.decide()
        self.assertFalse(self.errors)
        rows[0]["regression"] = True
        with self.assertRaisesRegex(ValueError, "baseline"):
            self.decide()

    def test_a_migration_cannot_rename_away_a_scope_or_drop_an_unreviewed_rule(self):
        self.migrate(NEXT)
        del self.current[REVIEW]
        self.current = {("other", rule): dict(row, scope="other") for (_, rule), row in self.current.items()}
        self.inventory["cases"]["other"] = self.inventory["cases"].pop("editor")
        rows = self.decide()
        self.assertTrue(all(r["regression"] for r in rows))
        self.assertIn("lost scope", str(self.errors))
        self.assertIn("without approved retirement", str(self.errors))


if __name__ == "__main__":
    unittest.main()
