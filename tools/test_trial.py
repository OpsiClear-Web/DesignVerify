import json
import math
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

import measure
from verification.observations import evaluate, validate_assignments
from verification.scopecheck import digest
from verification.trial import certify


CONTEXT = dict(cohort="new readers", task="choose a label", data="catalogue")
A, B, C, D = (f"p-{i:016x}" for i in range(1, 5))
PLAN = dict(**CONTEXT, minimum=2 / 3, min_participant_success=0.5, margin=0, max_interval_width=1,
            min_attempts=3, min_participants=2,
            assignments={"first": {"primary": A}, "second": {"primary": B}, "third": {"primary": A}})
ROWS = [dict(id=key, participant=owner["primary"], completed=key != "third")
        for key, owner in PLAN["assignments"].items()]
OBSERVED = dict(context=CONTEXT, attempts=ROWS)


class TrialTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        directory = TemporaryDirectory()
        cls.addClassCleanup(directory.cleanup)
        cls.root = Path(directory.name).resolve()
        log = b"Session notes: label choices"
        (cls.root / "session").write_bytes(log)
        cls.capture = dict(procedure="Choose a label", observed="Recorded choices", attachment="session",
                           sha256=sha256(log).hexdigest())

    def outcome(self, plan, observed):
        row = dict(build="B1", scope="home", rule="state-recognition", method="user-test", capture_id="session")
        spec = {"studies": {}, "outcomes": {row["rule"]: plan}}
        validate_assignments({"home": spec}, set())
        pin = digest({})
        envelope = dict(row, case_sha256=pin, proof=self.capture | observed)
        certificates = []
        verdict = evaluate(json.dumps(envelope).encode(), row, pin, {}, spec, self.root, {}, certificates=certificates)
        certificate, = certificates
        return certificate, verdict["passed"]

    def test_one_miss_affects_the_whole_person_not_the_other_reader(self):
        accepted = self.outcome(PLAN, OBSERVED)
        self.assertTrue(accepted[1])
        self.assertEqual(self.outcome(PLAN, dict(OBSERVED, attempts=ROWS[::-1])), accepted)
        for patch in ({"minimum": 0.67}, {"min_participant_success": 0.51}):
            with self.subTest(patch=patch):
                self.assertFalse(self.outcome(PLAN | patch, OBSERVED)[1])

    def test_renaming_people_preserves_accounting_but_regrouping_misses_does_not(self):
        def attempts(people):
            assignments = {k: {"primary": p} for k, p in zip("abcdef", people)}
            rows = [dict(id=k, participant=owner["primary"], completed=k not in "ab")
                    for k, owner in assignments.items()]
            return self.outcome(dict(PLAN, assignments=assignments, min_participant_success=2/3),
                                dict(OBSERVED, attempts=rows))

        concentrated = attempts((A, A, B, B, C, C))
        self.assertTrue(concentrated[1])
        self.assertEqual(attempts((D, D, C, C, A, A)), concentrated)
        # Still four successes in six attempts, but now only one of three people succeeded throughout.
        self.assertFalse(attempts((A, B, A, B, C, C))[1])

    def test_a_rounded_up_displayed_rate_does_not_meet_that_decimal_floor(self):
        owners = {str(i): {"primary": f"p-{i:016x}"} for i in range(6)}
        plan = dict(PLAN, minimum=0.8, min_participant_success=0.8, assignments=owners)
        observed = dict(OBSERVED, attempts=[dict(id=k, participant=v["primary"], completed=k != "0")
                                             for k, v in owners.items()])
        self.assertTrue(self.outcome(plan, observed)[1])
        for field in ("minimum", "min_participant_success"):
            with self.subTest(field=field):
                self.assertFalse(self.outcome(plan | {field: 0.8333333333333334}, observed)[1])

    def test_precision_and_sample_minima_are_not_per_attempt_votes(self):
        lo, hi = measure.wilson(1, 2)
        self.assertTrue(self.outcome(dict(PLAN, max_interval_width=hi - lo), OBSERVED)[1])
        with self.assertRaisesRegex(ValueError, "interval"):
            self.outcome(dict(PLAN, max_interval_width=math.nextafter(hi - lo, 0)), OBSERVED)
        for patch in ({"min_participants": 3}, {"min_attempts": 4}, {"min_attempts": True},
                      {"assignments": {}}, {"assignments": dict(PLAN["assignments"], first={"primary": A, "repeat": C})}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                self.outcome(PLAN | patch, OBSERVED)

    def test_only_the_exact_assigned_attempts_and_context_are_admissible(self):
        first, *rest = ROWS
        for rows in ([], rest, [first, first, *rest], [rest[0], *rest], [dict(first, id="other"), *rest],
                     [dict(first, participant=B), *rest], [dict(first, participant=C), *rest],
                     [dict(first, completed=None), *rest], [dict(first, completed=1), *rest]):
            with self.subTest(rows=rows), self.assertRaises(ValueError):
                self.outcome(PLAN, dict(OBSERVED, attempts=rows))
        for observed in ({"attempts": ROWS}, dict(OBSERVED, context=dict(CONTEXT, data="different")),
                         dict(OBSERVED, passed=True)):
            with self.subTest(observed=observed), self.assertRaises(ValueError):
                self.outcome(PLAN, observed)

    def test_private_measured_answers_and_arm_codes_never_enter_the_certificate(self):
        keys = ["private-id", "second", "third"]
        assignments = {k: dict(primary=p, repeat=r) for k, p, r in zip(keys, (A, B, A), (D, C, D))}
        truth = dict.fromkeys(keys, "private answer\n#check False")
        plan = dict(PLAN, study="read", assignments=assignments, truth=truth)
        del plan["min_attempts"]

        def certificate(series, arm, omission):
            rows = []
            for k in reversed(keys):
                response = omission if k == "third" else truth[k]
                row = dict(id=k, participant=assignments[k][arm], expected=truth[k], observed=response)
                if series == "predictability":
                    row.update(expected=response, observed=truth[k], predicted_ms=1, acted_ms=2, outcome_ms=3)
                rows.append(row)
            layout = dict(study=plan["study"], trial_plan={series: keys}, trials={series: rows})
            counts = measure.trial_counts(layout, series, expected_ids=truth.keys())
            certificates = []
            certify(plan, rows, arm, counts, certificates, series=series)
            result, = certificates
            return result

        primary = certificate("legibility", "primary", None)
        repeat = certificate("predictability", "repeat", None)
        self.assertEqual(primary, repeat)
        self.assertNotEqual(primary, certificate("legibility", "primary", "wrong"))
        for text in (A, B, C, D, "private", "#check", "second", "third"):
            self.assertNotIn(text, primary)
