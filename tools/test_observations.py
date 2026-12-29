import json
import sys
import unittest
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory

from measure import TRIALS, wilson
from policy import LIMITS
from verification.observations import (
    browser_contrast, evaluate, protocol_digest, required_score,
    validate_assertions, validate_assignments, validate_expectations,
)
from verification.scopecheck import digest


PROFILE = {"display": {"refresh_hz": 60}}
VIEWPORT = {"w": 60, "h": 20}
EXPECTED = dict(items={"title": "text", "icon": "ui"}, actions={"toggle": "undo"},
                events={"command": ["open"], "frame": ["drag"], "input": ["drag"]})
CASE = dict(device=dict(refresh_hz=100, viewport=VIEWPORT), expected=EXPECTED)
CONFIRM = dict(mode="confirm", target="Notes", loss="all drafts", control="delete")
REMOVE = dict(id="remove", before={"Notes": ["draft"]}, after={}, target="Notes", loss="all drafts",
              control="delete", confirmation="Delete Notes and all drafts?", intent="activate",
              committed_target="Notes", confirmed_ms=10, committed_ms=20)
CONTEXT = dict(cohort="new users", task="find help", data="large workspace")
P1, P2, P3, P4 = (f"p-{n:016x}" for n in range(1, 5))
READ = dict(study="read", truth={"a": "O0", "b": "O0"}, minimum=0.9, min_participant_success=0.5,
            margin=0.05, min_participants=1, max_interval_width=1,
            assignments={"a": {"primary": P1}, "b": {"primary": P1}}, **CONTEXT)
OUTCOME = dict(minimum=2 / 3, min_participant_success=0.5, margin=0, min_participants=2, min_attempts=3,
               max_interval_width=1, assignments={"a": {"primary": P1}, "b": {"primary": P1}, "c": {"primary": P2}},
               **CONTEXT)


def observe(rule, proof, method="auto", *, root=None, case=CASE, arm="primary", **spec):
    row = dict(build="B1", scope="editor", rule=rule, method=method, capture_id="capture1")
    pin = digest(case)
    data = json.dumps(dict(row, case_sha256=pin, proof=proof)).encode()
    return evaluate(data, row, pin, PROFILE, spec, root, case, arm=arm)


def score(rule, layout, *, case=CASE, **studies):
    method = "review" if rule == "state-undo-over-confirm" else "user-test" if rule in TRIALS else "auto"
    return observe(rule, layout, method, case=case, studies=studies)["score"]


class ObservationTests(unittest.TestCase):
    def test_every_artifact_needs_a_bound_json_envelope(self):
        row = dict(build="B1", scope="editor", rule="time-command-speed", method="auto", capture_id="capture1")
        proof = {"events": [{"id": "open", "kind": "command", "outcome": "completed", "ms": 1}]}
        pin = digest(CASE)
        envelope = dict(row, case_sha256=pin, proof=proof)
        for patch in ({"build": "B0"}, {"scope": "list"}, {"rule": "other"}, {"method": "review"},
                      {"capture_id": "old"}, {"case_sha256": "b" * 64}, {"result": "PASS"},
                      {"proof": proof | {"score": 1}}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                evaluate(json.dumps(envelope | patch).encode(), row, pin, PROFILE, {"studies": {}}, None, CASE)
        for data in (b"review notes", b'[]', json.dumps(proof).encode(),
                     json.dumps({k: v for k, v in envelope.items() if k != "capture_id"}).encode(),
                     json.dumps(envelope).replace('"events":', '"events": [], "events":').encode(),
                     json.dumps(envelope).replace('"ms": 1', '"ms": NaN').encode()):
            with self.subTest(data=data), self.assertRaises(ValueError):
                evaluate(data, row, pin, PROFILE, {"studies": {}}, None, CASE)
        with self.assertRaises(ValueError):
            evaluate(b"review notes", dict(row, rule="type-face", method="review"), pin, PROFILE, {}, None, CASE)

    def test_approval_covers_exactly_applicable_external_auto_checks(self):
        rules = {"size": {"method": "auto"}, "color-contrast": {"method": "auto"},
                 "labels": {"method": "visual"}, "icons": {"method": "auto"}}
        applicable = rules.keys() - {"icons"}
        for bad in ({}, {"color-contrast": {"ratio": 21}}, {"labels": {"visible": True}},
                    {"icons": {"n": 3}}, {"size": {}}, {"size": {" ": 1}}, {"size": {"n": None}},
                    {"size": {"n": float("inf")}}, {"size": {"n": []}}, {"size": {"n": " "}}):
            assertions = bad if not bad or "size" in bad else {"size": {"px": 16}, **bad}
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                validate_assertions({"assertions": assertions}, rules, applicable)

    def test_wrong_values_fail_but_missing_or_malformed_assertions_are_invalid(self):
        expected = {"visible": True, "px": 16, "font": "body"}
        spec = {"assertions": {"size": expected}}
        validate_assertions(spec, {"size": {"method": "auto"}}, {"size"})
        result = observe("size", {"actual": expected}, **spec)
        self.assertEqual(result, dict(basis="attested", passed=True, samples=3, proof_sha256=digest(expected),
                                      participants=None, score=None, interval=None))
        for wrong in ({"visible": 1}, {"px": 16.0}, {"font": "other"}):
            self.assertFalse(observe("size", {"actual": expected | wrong}, **spec)["passed"])
        for proof in ({}, {"actual": {"px": 16}}, {"actual": expected | {"other": False}},
                      {"actual": expected | {"px": [16]}}, {"actual": expected, "result": "PASS"}):
            with self.subTest(proof=proof), self.assertRaises(ValueError):
                observe("size", proof, **spec)

    def test_a_projection_neither_replaces_assertions_nor_selects_its_own_rule(self):
        row = dict(build="B1", scope="editor", rule="labels", method="auto", capture_id="capture1")
        spec = {"assertions": {"labels": {"bound": True}}}
        model = {"via": "projection"}
        pin = digest(CASE)

        def result(actual):
            envelope = dict(row, case_sha256=pin, proof={"actual": actual}, trace={"header": {"visible": ["title"]}})
            return evaluate(json.dumps(envelope).encode(), row, pin, PROFILE, spec, None, CASE, model=model)

        with self.assertRaises(ValueError):
            result({"bound": True})
        spec["traces"] = {"labels": {"header": {"source": ["title"], "hidden": []}}}
        self.assertFalse(result({"bound": False})["passed"])
        with self.assertRaises(ValueError):
            result({"different": True})

    def test_reviewed_help_trace_ignores_local_reordering_but_not_a_moved_help_link(self):
        rule = "state-consistent-help"
        row = dict(build="B1", scope="editor", rule=rule, method="review", capture_id="capture1")
        plan = dict(before=["orders", "account", "support"], help=["support"])
        spec = {"traces": {rule: {"desktop": plan}}}
        pin = digest(CASE)
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            path = root / "order.txt"
            proof = dict(procedure="Compare desktop serial order", observed="Support link present",
                         attachment=path.name)

            def evaluate_order(after):
                data = "\n".join(after).encode()
                path.write_bytes(data)
                envelope = dict(row, case_sha256=pin, proof=dict(proof, sha256=sha256(data).hexdigest()),
                                trace={"desktop": dict(after=after)})
                return evaluate(json.dumps(envelope).encode(), row, pin, PROFILE, spec, root, CASE,
                                model={"via": "order"}, certificates=[])

            self.assertTrue(evaluate_order(["account", "orders", "support"])["passed"])
            moved = evaluate_order(["account", "support", "orders"])
            self.assertFalse(moved["trace_passed"])
            self.assertFalse(moved["passed"])
            with self.assertRaisesRegex(ValueError, "help"):
                evaluate_order(["account", "orders"])

    def test_capture_must_be_pinned_nonempty_and_inside_run(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            path = root / "render.png"
            data = b"render"
            path.write_bytes(data)
            proof = dict(procedure="Review narrow pane", observed="No overlap",
                         attachment=path.name, sha256=sha256(data).hexdigest())
            result = observe("labels", proof, "visual", root=root)
            self.assertEqual(result, dict(basis="attested", passed=True, samples=None, proof_sha256=proof["sha256"],
                                          participants=None, score=None, interval=None))
            for patch in ({"procedure": ""}, {"observed": " "}, {"result": "PASS"},
                          {"attachment": "../render.png"}, {"attachment": "dir\\render.png"},
                          {"sha256": "0" * 64}):
                with self.subTest(patch=patch), self.assertRaises(ValueError):
                    observe("labels", proof | patch, "review", root=root)
            path.write_bytes(b"")
            with self.assertRaises(ValueError):
                observe("labels", dict(proof, sha256=sha256(b"").hexdigest()), "review", root=root)

    def test_inventory_and_outcomes_must_cover_only_applicable_rules(self):
        rules = {"color-contrast": {"method": "auto"}, "state-undo-over-confirm": {"method": "review"},
                 "time-command-speed": {"method": "auto"}, "time-direct-manipulation": {"method": "auto"},
                 "type-glyph-distinct": {"method": "user-test"}, "help": {"method": "user-test"}}
        spec = {"outcomes": {"help": OUTCOME}}
        validate_expectations(CASE, spec, rules, rules.keys())
        confirm = dict(CASE, expected=dict(EXPECTED, actions={"remove": CONFIRM}))
        validate_expectations(confirm, spec, rules, rules.keys())
        for excluded in rules.keys() - {"type-glyph-distinct"}:
            with self.subTest(excluded=excluded), self.assertRaises(ValueError):
                validate_expectations(CASE, spec, rules, rules.keys() - {excluded})
        for patch in ({"items": {}}, {"actions": {}}, {"actions": ["toggle"]}, {"actions": {"toggle": "skip"}},
                      {"actions": {" ": "undo"}}, {"actions": {"remove": "confirm"}}, {"events": {"command": ["open"]}},
                      {"events": dict(EXPECTED["events"], input=[])}, {"events": dict(EXPECTED["events"], extra=["x"])}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_expectations(dict(CASE, expected=EXPECTED | patch), spec, rules, rules.keys())
        for outcomes in (None, {}, {"help": OUTCOME, "type-glyph-distinct": OUTCOME}):
            with self.subTest(outcomes=outcomes), self.assertRaises(ValueError):
                validate_expectations(CASE, {"outcomes": outcomes}, rules, rules.keys())
        for patch in ({"minimum": 0}, {"minimum": True}, {"minimum": 1.1}, {"min_participants": False},
                      {"min_participants": 4}, {"min_attempts": 3.0}, {"min_attempts": 0},
                      {"min_attempts": sys.maxsize + 1}, {"min_attempts": 4}, {"extra": 1},
                      {"margin": 2 / 3}, {"margin": -0.01}, {"max_interval_width": 0}, {"assignments": []},
                      {"cohort": ""}, {"task": 42}, {"data": " "}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                validate_expectations(CASE, {"outcomes": {"help": OUTCOME | patch}}, rules, rules.keys())

    def test_both_protocols_require_a_positive_participant_floor(self):
        for plan, validate in ((READ, lambda p: required_score("type-glyph-distinct", {"legibility": p})),
                               (OUTCOME, lambda p: validate_assignments(
                                   {"editor": {"studies": {}, "outcomes": {"help": p}}}, set()))):
            validate(dict(plan, min_participant_success=1))
            missing = {k: v for k, v in plan.items() if k != "min_participant_success"}
            with self.assertRaisesRegex(ValueError, "min_participant_success"):
                validate(missing)
            for value in (None, True, -0.1, 0, 1.01, float("nan")):
                with self.subTest(value=value), self.assertRaisesRegex(ValueError, "min_participant_success"):
                    validate(dict(plan, min_participant_success=value))

    def test_attested_score_interval_and_retest_proof_use_the_assigned_rows(self):
        with TemporaryDirectory() as folder:
            root = Path(folder).resolve()
            (root / "session").write_bytes(b"log")
            rows = [dict(id=i, participant=owners["primary"], completed=i != "a")
                    for i, owners in OUTCOME["assignments"].items()]
            proof = dict(procedure="Find help", observed="One abandonment", attachment="session", context=CONTEXT,
                         sha256=sha256(b"log").hexdigest(), attempts=rows)
            spec = {"outcomes": {"help": OUTCOME}}
            result = observe("help", proof, "user-test", root=root, **spec)
            pin = digest({"sha256": proof["sha256"], "attempts": {"a": False, "b": True, "c": True}})
            self.assertEqual(result, dict(basis="attested", passed=True, samples=3, proof_sha256=pin,
                                          participants=2, participant_score=0.5, score=2 / 3, interval=list(wilson(1, 2))))
            for patch in ({"min_participant_success": 0.51}, {"minimum": 0.7}):
                failed = observe("help", proof, "user-test", root=root, outcomes={"help": OUTCOME | patch})
                self.assertEqual(failed, dict(result, passed=False))
            reordered = dict(proof, attempts=rows[::-1], observed="Reworded")
            self.assertEqual(observe("help", reordered, "user-test", root=root, **spec)["proof_sha256"], pin)
            for completed in (0, 1):
                changed = [dict(row, completed=i < completed) for i, row in enumerate(rows)]
                failed = observe("help", dict(proof, attempts=changed), "user-test", root=root, **spec)
                self.assertFalse(failed["passed"])
                self.assertEqual(failed["score"], completed / 3)
                self.assertNotEqual(failed["proof_sha256"], pin)
            with self.assertRaisesRegex(ValueError, "interval"):
                observe("help", proof, "user-test", root=root, outcomes={"help": dict(OUTCOME, max_interval_width=0.8)})
            for patch in ({"participants": 2}, {"attempts": 3}, {"attempts": rows[:2]}, {"attempts": []},
                          {"attempts": [rows[1], *rows[1:]]}, {"completed": 2}, {"score": 1},
                          {"context": dict(CONTEXT, data="tiny")}, {"context": None}, {"sha256": "f" * 64}):
                with self.subTest(patch=patch), self.assertRaises(ValueError):
                    observe("help", proof | patch, "user-test", root=root, **spec)
            for bad in (None, {}, dict(rows[0], id="other"), dict(rows[0], participant=P2),
                        dict(rows[0], completed=1), dict(rows[0], extra=True)):
                with self.subTest(bad=bad), self.assertRaises(ValueError):
                    observe("help", dict(proof, attempts=[bad, *rows[1:]]), "user-test", root=root, **spec)
            with self.assertRaises(ValueError):
                observe("help", proof, "user-test", root=root)
            (root / "session").write_bytes(b"new log")
            updated = dict(proof, sha256=sha256(b"new log").hexdigest())
            self.assertNotEqual(observe("help", updated, "user-test", root=root, **spec)["proof_sha256"], pin)

    def test_assignments_cover_each_arm_and_keep_runs_globally_disjoint(self):
        assignments = {"a": {"primary": P1, "repeat": P3}, "b": {"primary": P1, "repeat": P3},
                       "c": {"primary": P2, "repeat": P4}}
        study = {"studies": {"legibility": READ}, "outcomes": {}}
        task = {"studies": {}, "outcomes": {"help": dict(OUTCOME, assignments=assignments)}}
        scopes = {"read": study, "help": task}
        validate_assignments(scopes, {"help"})
        for repeated in (set(), {"read", "help"}):
            with self.subTest(repeated=repeated), self.assertRaises(ValueError):
                validate_assignments(scopes, repeated)
        # The overlap is between a primary-only study and a different scope's repeat.
        shared = dict(READ, assignments={"a": {"primary": P3}, "b": {"primary": P1}})
        with self.assertRaisesRegex(ValueError, "disjoint"):
            validate_assignments(dict(scopes, read=dict(study, studies={"legibility": shared})), {"help"})
        for owner in ({"primary": P2}, {"repeat": P4}, {"primary": P2, "repeat": P3},
                      {"primary": P1, "repeat": P4}, {"primary": P2, "repeat": P1},
                      {"primary": P2, "repeat": P4, "pilot": P3}):
            bad = dict(OUTCOME, assignments=dict(assignments, c=owner))
            with self.subTest(owner=owner), self.assertRaises(ValueError):
                validate_assignments(dict(scopes, help=dict(task, outcomes={"help": bad})), {"help"})

    def test_repeat_keeps_the_same_tasks_together_not_just_the_same_group_sizes(self):
        def approve(owners):
            assignments = {k: dict(primary=p, repeat=r) for k, p, r in zip("abcd", (P1, P2, P2, P1), owners)}
            cases = {"editor": {"studies": {"legibility": dict(READ, truth=dict(zip("abcd", "O0Il")),
                                                               assignments=assignments)},
                                "outcomes": {"help": dict(OUTCOME, assignments=assignments)}}}
            validate_assignments(cases, {"editor"})

        approve((P4, P3, P3, P4))
        for owners in ((P4, P3, P4, P3), (P4, P3, P3, P3)):
            with self.subTest(owners=owners), self.assertRaisesRegex(ValueError, "grouping"):
                approve(owners)

    def test_protocol_digest_preserves_groups_and_targets_but_not_cohort_codes(self):
        refresh = dict(OUTCOME, assignments={"c": {"primary": P3}, "b": {"primary": P4}, "a": {"primary": P4}})
        self.assertEqual(protocol_digest(OUTCOME), protocol_digest(refresh))
        for patch in ({"margin": 0.1}, {"max_interval_width": 0.9}, {"minimum": 0.8}, {"task": "new task"},
                      {"min_participant_success": 0.6},
                      {"assignments": dict(refresh["assignments"], b={"primary": P3})},
                      {"assignments": {k: dict(v, repeat=P1) for k, v in refresh["assignments"].items()}}):
            with self.subTest(patch=patch):
                self.assertNotEqual(protocol_digest(OUTCOME), protocol_digest(refresh | patch))
        self.assertNotEqual(protocol_digest(READ), protocol_digest(dict(READ, truth={"a": "00", "b": "O0"})))

    def test_contrast_needs_actual_colors_for_every_item(self):
        colors = dict(foreground="#000000", background=["#ffffff"])
        item = dict(id="title", x=0, y=0, w=30, h=20, text_px=16, **colors)
        faint = dict(id="icon", x=30, y=0, w=30, h=20, foreground="#ffffff", background=["#ffffff"])
        layout = dict(items=[item, faint], viewport=VIEWPORT)
        result = browser_contrast(layout, CASE, PROFILE)
        self.assertEqual(result, observe("color-contrast", layout, studies={}))
        self.assertEqual(result, dict(basis="measured", passed=False, score=0.5, samples=2,
                                      proof_sha256=digest([dict(colors, id="icon", foreground="#ffffff"),
                                                           dict(colors, id="title", text_px=16)]),
                                      participants=None, interval=None))
        for bad in (dict(faint, contrast=21), dict(id="icon", x=0, y=0, w=30, h=20), dict(faint, id=" "),
                    dict(faint, id="title"), dict(faint, id="other"), dict(faint, text_px=16),
                    dict(faint, x=31), dict(faint, x=-1), dict(faint, y=-1), dict(faint, h=21)):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                score("color-contrast", {"items": [item, bad]})
        without_size = {k: v for k, v in item.items() if k != "text_px"}
        for items in ([item], [without_size, faint], [item, {k: v for k, v in faint.items() if k != "id"}]):
            with self.subTest(items=items), self.assertRaises(ValueError):
                score("color-contrast", {"items": items})
        with self.assertRaisesRegex(ValueError, "viewport"):
            score("color-contrast", dict(layout, viewport=dict(VIEWPORT, w=1000)))
        with self.assertRaisesRegex(ValueError, "viewport"):
            browser_contrast(dict(layout, viewport=dict(VIEWPORT, h=1000)), CASE, PROFILE)

    def test_invalid_weight_cannot_relax_a_text_contrast_proof(self):
        case = dict(CASE, expected=dict(EXPECTED, items={"title": "text"}))
        title = dict(id="title", text_px=20, x=0, y=0, w=60, h=20, foreground="#888888", background=["#ffffff"])
        self.assertEqual(score("color-contrast", dict(items=[title]), case=case), 0)
        self.assertEqual(score("color-contrast", dict(items=[dict(title, weight=700.5)]), case=case), 1)
        with self.assertRaisesRegex(ValueError, "weight"):
            score("color-contrast", dict(items=[dict(title, weight=4000)]), case=case)

    def test_contrast_item_edges_must_actually_fit_the_approved_viewport(self):
        case = dict(CASE, expected=dict(EXPECTED, items={"title": "text"}))
        title = dict(id="title", text_px=16, x=0.3, y=0.3, w=59.7, h=19.7, foreground="#000000", background=["#ffffff"])
        self.assertTrue(browser_contrast(dict(items=[title]), case, PROFILE)["passed"])
        for axis in ("x", "y"):
            outside = title | {axis: 0.30000000000000004}
            with self.subTest(axis=axis), self.assertRaisesRegex(ValueError, "outside"):
                browser_contrast(dict(items=[outside]), case, PROFILE)

    def test_contrast_retest_binds_ids_and_paint_order_not_row_order(self):
        case = dict(CASE, expected=dict(EXPECTED, items={"a": "ui", "b": "ui"}))
        a = dict(id="a", x=0, y=0, w=30, h=20, foreground="#000000", background=["#ffffff", "#eeeeee"])
        b = dict(a, id="b", x=30, background=["#ffffff"])

        def pin(first, second):
            return browser_contrast(dict(items=[first, second], viewport=VIEWPORT), case, PROFILE)["proof_sha256"]

        original = pin(a, b)
        self.assertEqual(original, pin(b, a))
        self.assertNotEqual(original, pin(dict(a, id="b"), dict(b, id="a")))
        self.assertNotEqual(original, pin(dict(a, background=a["background"][::-1]), b))

    def test_latency_rules_score_only_their_own_events(self):
        command = {"kind": "command", "id": "open", "outcome": "completed", "ms": LIMITS["command_ms"] + 1}
        frame = {"kind": "frame", "id": "drag", "ms": 10}
        lag = {"kind": "input", "id": "drag", "ms": LIMITS["lag_ms"]}
        layout = {"events": [command, frame, lag]}
        for rule, hits, rows in (("time-command-speed", 0, [command]), ("time-direct-manipulation", 1, [frame, lag])):
            result = observe(rule, layout, studies={})
            samples = len(rows)
            expected = dict(basis="measured", passed=False, score=hits / samples, proof_sha256=digest(rows),
                            samples=samples, participants=None, interval=list(wilson(hits, samples)))
            if rule == "time-command-speed":
                expected["command_misses"] = dict(late=1, failed=0, unfinished=0)
            self.assertEqual(result, expected)
        self.assertEqual(required_score("time-direct-manipulation", {}), 1)
        for events in ([command], [frame, command], [lag, command]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                score("time-direct-manipulation", {"events": events})
        for events in ([], [frame, lag], [dict(command, budget_ms=9999)], [dict(kind="command", id="open", ms=1)],
                       [dict(command, id=" ")], [command, command], [dict(command, id="other")],
                       [command, dict(frame, outcome="completed")]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                score("time-command-speed", {"events": events})

    def test_command_proof_binds_each_outcome_and_keeps_all_invocations(self):
        rule = "time-command-speed"
        planned = ["open", "save", "close", "sync"]
        case = dict(CASE, expected=dict(EXPECTED, events={"command": planned}))
        events = [dict(kind="command", id=key, outcome="completed", ms=50) for key in planned]

        def measure_commands(rows):
            return observe(rule, {"events": rows}, case=case, studies={})

        good = measure_commands(events)
        self.assertTrue(good["passed"])
        events[1]["outcome"] = "failed"
        fast_failure = measure_commands(events)
        self.assertNotEqual(fast_failure["proof_sha256"], good["proof_sha256"])
        self.assertFalse(fast_failure["passed"])
        self.assertEqual(fast_failure["score"], 3/4)
        events[2]["ms"] = LIMITS["command_ms"] + 1
        events[3].update(outcome="unfinished", ms=LIMITS["command_ms"] + 200)
        result = measure_commands(events)
        self.assertEqual((result["score"], result["samples"], result["interval"]), (1/4, 4, list(wilson(1, 4))))
        self.assertEqual(result["command_misses"], dict(late=1, failed=1, unfinished=1))
        self.assertEqual(result, measure_commands(events[::-1]))
        with self.assertRaisesRegex(ValueError, "approved IDs"):
            measure_commands(events[:-1])

    def test_direct_manipulation_needs_complete_ids_and_the_actual_display_budget(self):
        frame = dict(id="drag", kind="frame", ms=12)
        lag = dict(id="drag", kind="input", ms=1)
        layout = {"events": [frame, lag]}
        rule = "time-direct-manipulation"
        for hz, passed, fraction in ((60, True, 1), (120, False, 0.5)):
            case = dict(CASE, device=dict(CASE["device"], refresh_hz=hz))
            result = observe(rule, layout, case=case, studies={})
            self.assertIs(result["passed"], passed)
            self.assertEqual(result["score"], fraction)
        expected = dict(EXPECTED, events={"frame": ["drag", "drop"], "input": ["drag"]})
        case = dict(CASE, expected=expected)
        drop = dict(frame, id="drop", ms=2)
        first = observe(rule, {"events": [lag, drop, frame]}, case=case, studies={})
        shuffled = observe(rule, {"events": [frame, drop, lag]}, case=case, studies={})
        self.assertEqual(first["score"], 2 / 3)
        self.assertEqual(first, shuffled)
        self.assertEqual(first["proof_sha256"], digest([frame, drop, lag]))
        for events in ([frame, lag], [frame, lag, frame], [frame, drop, dict(lag, id="drop")],
                       [frame, lag, drop, dict(id="open", kind="command", outcome="completed", ms=1)]):
            with self.subTest(events=events), self.assertRaises(ValueError):
                score(rule, {"events": events}, case=case)

    def test_incorrect_restoration_is_a_failure_not_missing_proof(self):
        row = dict(id="toggle", before={"on": True}, after={"on": False})
        self.assertEqual(score("state-undo-over-confirm", {"actions": [dict(row, restored={"on": 1})]}), 0)
        restored = dict(row, restored=row["before"])
        for bad in (dict(row, reversible=True), dict(restored, id=" "), dict(restored, id="other"), row):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                score("state-undo-over-confirm", {"actions": [bad]})
        case = dict(CASE, expected=dict(EXPECTED, actions={"toggle": "undo", "reset": "undo"}))
        reset = dict(restored, id="reset")
        first = observe("state-undo-over-confirm", {"actions": [restored, reset]}, "review", case=case, studies={})
        shuffled = observe("state-undo-over-confirm", {"actions": [reset, restored]}, "review", case=case, studies={})
        self.assertEqual(first, shuffled)
        self.assertEqual(first["proof_sha256"], digest([reset, restored]))
        for actions in ([restored], [restored, restored]):
            with self.subTest(actions=actions), self.assertRaises(ValueError):
                score("state-undo-over-confirm", {"actions": actions}, case=case)

    def test_loss_requires_approved_confirmation_before_commit(self):
        rule = "state-undo-over-confirm"
        case = dict(CASE, expected=dict(EXPECTED, actions={"remove": CONFIRM}))
        self.assertEqual(score(rule, {"actions": [REMOVE]}, case=case), 1)
        for patch in ({"confirmed_ms": 20}, {"intent": "dismiss"}, {"committed_target": "Notebook"},
                      {"target": "notes"}, {"loss": "drafts"}, {"control": "remove"}):
            with self.subTest(patch=patch):
                self.assertEqual(score(rule, {"actions": [REMOVE | patch]}, case=case), 0)
        for missing in ("confirmed_ms", "target", "loss", "control", "intent", "committed_target"):
            with self.subTest(missing=missing), self.assertRaises(ValueError):
                score(rule, {"actions": [{k: v for k, v in REMOVE.items() if k != missing}]}, case=case)

    def test_action_cannot_select_its_own_proof_mode(self):
        rule = "state-undo-over-confirm"
        change = dict(id="toggle", before={"on": True}, after={"on": False})
        undo = dict(change, restored=change["before"])
        result = {"on": True, "new": 2}
        concurrent = dict(change, concurrent={"on": False, "new": 2}, restored=result, reloaded=result,
                          local=[dict(path=["on"], before=True, after=False)], remote=[dict(path=["new"], after=2)])
        plan = dict(mode="concurrent", local=[dict(path=["on"], unit="switch")],
                    remote=[dict(path=["new"], unit="metadata")])
        proofs = {"undo": undo, "concurrent": concurrent, "confirm": dict(REMOVE, id="toggle")}
        for mode, approved in (("undo", "undo"), ("concurrent", plan), ("confirm", CONFIRM)):
            case = dict(CASE, expected=dict(EXPECTED, actions={"toggle": approved}))
            self.assertEqual(score(rule, {"actions": [proofs[mode]]}, case=case), 1)
            for other in proofs.keys() - {mode}:
                with self.subTest(mode=mode, other=other), self.assertRaises(ValueError):
                    score(rule, {"actions": [proofs[other]]}, case=case)

    def test_explicit_resolution_is_bound_to_approved_history_and_reload(self):
        rule = "state-undo-over-confirm"
        note = dict(path=["note"], unit="text")
        mode = dict(mode="resolve", local=[note], remote=[note], control="merge", resolved={"note": "AB"})
        case = dict(CASE, expected=dict(EXPECTED, actions={"edit": mode}))
        row = dict(id="edit", before={"note": ""}, after={"note": "A"}, concurrent={"note": "B"},
                   local=[dict(path=["note"], before="", after="A")], remote=[dict(path=["note"], before="A", after="B")],
                   blocked={"note": "B"}, shown_local={"note": "A"}, shown_remote={"note": "B"},
                   intent="activate", control="merge", conflict_ms=2, activated_ms=5, committed_ms=8, reloaded_ms=12,
                   restored={"note": "AB"}, reloaded={"note": "AB"})
        self.assertEqual(score(rule, {"actions": [row]}, case=case), 1)
        for patch in (dict(reloaded={"note": "B"}), dict(blocked={"note": ""}),
                      dict(restored={"note": "A"}, reloaded={"note": "A"})):
            with self.subTest(patch=patch):
                self.assertEqual(score(rule, {"actions": [row | patch]}, case=case), 0)
        for invalid in (dict(row, remote=[]), dict(row, remote=[dict(path=["note"], before="", after="B")]),
                        {k: v for k, v in row.items() if k != "intent"}):
            with self.subTest(invalid=invalid), self.assertRaises(ValueError):
                score(rule, {"actions": [invalid]}, case=case)

    def test_target_requires_a_complete_independent_study_plan(self):
        self.assertEqual(required_score("type-glyph-distinct", {"legibility": READ}), 0.9)
        for patch in ({"study": " "}, {"ids": ["a", "b"]}, {"truth": {}}, {"truth": ["a", "b"]},
                      {"truth": {"a": "O0"}}, {"truth": {"a": "O0", "b": " "}}, {"truth": {"a": 1, "b": "O0"}},
                      {"assignments": {}}, {"assignments": {"a": {"primary": P1}}},
                      {"minimum": False}, {"minimum": 0}, {"minimum": 1.1}, {"minimum": float("nan")},
                      {"min_participants": 0}, {"min_participants": True}, {"min_participants": 3},
                      {"cohort": " "}, {"task": None}, {"data": False}, {"margin": True},
                      {"margin": -0.1}, {"margin": 0.9}, {"margin": float("nan")},
                      {"max_interval_width": 0}, {"max_interval_width": 1.1},
                      {"max_interval_width": float("nan")}, {"max_interval_width": False}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                required_score("type-glyph-distinct", {"legibility": READ | patch})
        for code in ("Ada", P1 + " ", "p-00000000000000AF", "p-0001", 1, None, []):
            assignments = dict(READ["assignments"], a={"primary": code})
            with self.subTest(code=code), self.assertRaises(ValueError):
                required_score("type-glyph-distinct", {"legibility": dict(READ, assignments=assignments)})

    def test_trial_artifact_cannot_choose_its_own_sample(self):
        plan = READ
        hit = dict(id="a", participant=P1, expected="O0", observed="O0")
        miss = dict(hit, id="b", observed=None)
        layout = dict(study="read", context=CONTEXT, trial_plan={"legibility": ["b", "a"]},
                      trials={"legibility": [hit, miss]})
        rule = "type-glyph-distinct"
        self.assertEqual(score(rule, layout, legibility=plan), 0.5)
        with self.assertRaises(ValueError):
            score(rule, layout)
        for patch in ({"study": "pilot"}, {"context": None}, {"context": dict(CONTEXT, cohort="experts")},
                      {"context": dict(CONTEXT, task="pilot")}, {"context": dict(CONTEXT, extra=1)},
                      {"trials": {"legibility": [hit]}},
                      {"trials": {"legibility": [hit, hit]}},
                      {"trials": {"legibility": [dict(hit, name="Ada"), miss]}},
                      {"trials": {"legibility": [hit, dict(miss, participant=P2)]}},
                      {"trials": {"legibility": [hit, dict(miss, expected="00", observed="00")]}},
                      {"trials": {"legibility": [hit, miss], "predictability": [{"participant": "Ada"}]}},
                      {"trial_plan": {"legibility": ["a"]}, "trials": {"legibility": [hit]}}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                score(rule, layout | patch, legibility=plan)

    def test_repeat_uses_only_its_assignment_and_new_codes_do_not_make_a_retest(self):
        plan = dict(READ, assignments={k: {"primary": P1, "repeat": P2} for k in READ["truth"]})
        rows = [dict(id=k, participant=P1, expected=v, observed=v) for k, v in plan["truth"].items()]
        layout = dict(study="read", context=CONTEXT, trial_plan={"legibility": list(plan["truth"])},
                      trials={"legibility": rows})
        spec = {"studies": {"legibility": plan}}
        first = observe("type-glyph-distinct", layout, "user-test", **spec)
        with self.assertRaisesRegex(ValueError, "participant"):
            observe("type-glyph-distinct", layout, "user-test", arm="repeat", **spec)
        repeat = dict(layout, trials={"legibility": [dict(row, participant=P2) for row in reversed(rows)]})
        second = observe("type-glyph-distinct", repeat, "user-test", arm="repeat", **spec)
        self.assertEqual(first["proof_sha256"], second["proof_sha256"])

    def test_precision_is_over_people_not_repeated_trials(self):
        plan = dict(READ, truth=dict.fromkeys("abcd", "O"), minimum=0.75, min_participants=2,
                    assignments={i: {"primary": p} for i, p in zip("abcd", (P1, P1, P2, P2))})
        rows = [dict(id=i, participant=owners["primary"], expected="O", observed=None if i == "a" else "O")
                for i, owners in plan["assignments"].items()]
        layout = dict(study="read", context=CONTEXT, trial_plan={"legibility": list(plan["truth"])},
                      trials={"legibility": rows})
        rule = "type-glyph-distinct"
        result = observe(rule, layout, "user-test", studies={"legibility": plan})
        self.assertEqual(result, dict(basis="measured", passed=True, score=0.75, samples=4,
                                      participants=2, participant_score=0.5, interval=list(wilson(1, 2)),
                                      proof_sha256=digest({r["id"]: dict(expected="O", observed=r["observed"])
                                                           for r in rows})))
        for patch in ({"min_participant_success": 0.51}, {"minimum": 0.76}):
            failed = observe(rule, layout, "user-test", studies={"legibility": plan | patch})
            self.assertEqual(failed, dict(result, passed=False))
        with self.assertRaisesRegex(ValueError, "interval"):
            score(rule, layout, legibility=dict(plan, max_interval_width=0.8))
        with self.assertRaisesRegex(ValueError, "participants"):
            score(rule, layout, legibility=dict(plan, min_participants=3))

    def test_rounded_scores_cannot_promote_a_trial_or_participant_shortfall(self):
        truth = dict.fromkeys("abcdef", "O")
        assignments = {k: {"primary": f"p-{i:016x}"} for i, k in enumerate(truth)}
        rows = [dict(id=k, participant=owners["primary"], expected="O", observed=None if k == "a" else "O")
                for k, owners in assignments.items()]
        layout = dict(study="read", context=CONTEXT, trial_plan={"legibility": list(truth)}, trials={"legibility": rows})
        for field in ("minimum", "min_participant_success"):
            plan = dict(READ, truth=truth, assignments=assignments, minimum=0.5)
            plan[field] = 0.8333333333333334  # Rounded 5/6 is strictly above the exact fraction.
            verdict = observe("type-glyph-distinct", layout, "user-test", studies={"legibility": plan})
            with self.subTest(field=field):
                self.assertEqual((verdict["score"], verdict["participant_score"]), (5/6, 5/6))
                self.assertFalse(verdict["passed"])

    def test_prediction_must_precede_the_action(self):
        plan = dict(READ, study="labels", truth={"a": "save"}, assignments={"a": {"primary": P1}}, minimum=1)
        row = dict(id="a", participant=P1, expected="save", observed="save",
                   predicted_ms=1, acted_ms=2, outcome_ms=3)
        layout = dict(study="labels", context=CONTEXT, trial_plan={"predictability": ["a"]}, trials={"predictability": [row]})
        self.assertEqual(score("state-action-labels", layout, predictability=plan), 1)
        for prediction in (None, "delete"):
            miss = dict(layout, trials={"predictability": [dict(row, expected=prediction)]})
            self.assertEqual(score("state-action-labels", miss, predictability=plan), 0)
        for patch in ({"predicted_ms": 2}, {"outcome_ms": 1}, {"acted_ms": None},
                      {"expected": "delete", "observed": "delete"}):
            with self.subTest(patch=patch), self.assertRaises(ValueError):
                score("state-action-labels", dict(layout, trials={"predictability": [row | patch]}),
                      predictability=plan)

    def test_wilson_feasibility_counts_distinct_people_in_each_arm(self):
        # Two people can reach width 0.7; two rows assigned to one person cannot.
        first = dict(primary=P1, repeat=P3)
        second = dict(primary=P2, repeat=P4)
        study = dict(READ, assignments={"a": first, "b": second}, max_interval_width=0.7)
        self.assertEqual(required_score("type-glyph-distinct", {"legibility": study}), READ["minimum"])
        for arm in first:
            study["assignments"]["b"] = second | {arm: first[arm]}
            with self.subTest(arm=arm), self.assertRaisesRegex(ValueError, arm + ".*cannot satisfy max_interval_width"):
                required_score("type-glyph-distinct", {"legibility": study})

        for patch, problem in ((dict(max_interval_width=0.6), "cannot satisfy max_interval_width"),
                               (dict(min_participants=3), "too few distinct primary participants")):
            with self.subTest(patch=patch), self.assertRaisesRegex(ValueError, problem):
                validate_assignments({"editor": {"studies": {}, "outcomes": {"help": OUTCOME | patch}}}, set())
