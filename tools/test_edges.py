from base64 import b64decode
from hashlib import sha256
from html import escape
import json
import math
import re
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

import yaml

import build
import catalog
import ci_report
import formal
from measure import MEASURES, action_lines, gap, inspect_actions, inspect_items, parse_json, same_state, score_layout, validate_layout
import model_checks
from policy import LIMITS
import profile_checks
import rulebook
import views_html


class MeasurementTests(unittest.TestCase):
    def test_exact_matches_count_all_planned_trials_including_nonresponses(self):
        timing = dict(predicted_ms=0, acted_ms=1, outcome_ms=1)
        layout = {
            "study": "synthetic",
            "trial_plan": {"legibility": ["a", "b", "c", "d"], "predictability": ["x", "y", "z"]},
            "trials": {
                "legibility": [
                    dict(id="a", participant="A", expected="A7", observed="A7"),
                    dict(id="b", participant="A", expected="B8", observed="b8"),
                    dict(id="c", participant="B", expected="9", observed="9 "),
                    dict(id="d", participant="B", expected="8", observed=None),
                ],
                "predictability": [
                    dict(id="x", participant="A", expected="save", observed="save", **timing),
                    dict(id="y", participant="B", expected=None, observed="delete", **timing),
                    dict(id="z", participant="C", expected="open", observed="open", **timing),
                ],
            },
        }
        self.assertEqual(MEASURES["legibility"](layout, {})[0], 1 / 4)
        self.assertEqual(MEASURES["predictability"](layout, {})[0], 2 / 3)

    def test_absent_trials_are_unscored_and_partial_trials_are_rejected(self):
        for name in ("legibility", "predictability"):
            score = MEASURES[name]
            self.assertIsNone(score({}, {})[0])
            self.assertIsNone(score({"trials": {name: []}}, {})[0])
            row = dict(id="a", participant="A")
            if name == "predictability":
                row.update(predicted_ms=1, acted_ms=2, outcome_ms=3)
            layout = {"study": "synthetic", "trial_plan": {name: ["a"]}}
            for bad in ({}, {"expected": "OK"}, {"observed": "OK"}, {"expected": None, "observed": None},
                        {"expected": " ", "observed": " "}, {"expected": 1, "observed": 1}):
                with self.subTest(name=name, bad=bad), self.assertRaises(ValueError):
                    score(dict(layout, trials={name: [row | bad]}), {})
            with self.assertRaises(ValueError):
                score(layout, {})

    def test_contrast_floors_follow_exact_size_and_weight(self):
        large, bold = LIMITS["large_pt"] * 4 / 3, LIMITS["bold_pt"] * 4 / 3
        weight = LIMITS["bold_weight"]
        # Against white, #959595 is just below 3:1 and #777777 below 4.5:1.
        for item, foreground, expected in (
            ({}, "#949494", 1),
            ({}, "#959595", 0),
            ({"text_px": large}, "#949494", 1),
            ({"text_px": math.nextafter(large, 0)}, "#949494", 0),
            ({"text_px": bold, "weight": weight}, "#949494", 1),
            ({"text_px": math.nextafter(bold, 0), "weight": weight}, "#949494", 0),
            ({"text_px": bold, "weight": weight - 1}, "#949494", 0),
            ({"text_px": bold}, "#949494", 0),
            ({"text_px": 12, "large": False}, "#767676", 1),
            # This composites to 118.537...; rounding to #777777 would fail.
            ({"text_px": 12}, "#01010189", 1),
            ({"text_px": 12}, "#777777", 0),
            ({"text_px": large, "large": True}, "#959595", 0),
        ):
            with self.subTest(item=item, foreground=foreground):
                row = dict(item, foreground=foreground, background=["#FFFFFF"])
                self.assertEqual(MEASURES["contrast"]({"items": [row]}, {})[0], expected)

    def test_contradictory_large_flags_are_rejected_even_without_colours(self):
        for size, weight, large in ((12, 400, True), (24, 400, False), (19, 700, False)):
            item = dict(x=0, y=0, w=30, h=30, text_px=size, weight=weight, large=large)
            with self.subTest(item=item):
                with self.assertRaisesRegex(ValueError, "large"):
                    validate_layout({"items": [item]})
                for row in (item, dict(item, foreground="#000000", background=["#FFFFFF"])):
                    with self.assertRaisesRegex(ValueError, "large"):
                        MEASURES["contrast"]({"items": [{}, row]}, {})

    def test_composited_colours_drive_contrast_and_item_findings(self):
        # 80% white over black gives #CCC; 2/3 black over that gives #444.
        opaque = dict(x=0, y=0, w=40, h=30, text_px=16, weight=400,
                      foreground="#444444", background=["#CCCCCC"])
        alpha = dict(opaque, foreground="#000000AA", background=["#000000FF", "#FFFFFFCC"])
        faint = dict(opaque, id="faint", foreground="#CCCCCC")
        layout = {"items": [opaque, alpha, faint]}
        self.assertEqual(score_layout(layout, {})["contrast"][0], 2 / 3)
        self.assertEqual([row["item"] for row in inspect_items(layout, None)], ["faint"])

    def test_missing_colours_do_not_hide_other_failures_or_count_as_success(self):
        box = dict(x=0, y=0, w=40, h=30)
        layout = {"items": [dict(box, id="label", text_px=12, foreground="#000000"),
                            dict(box, background=["#FFFFFF"]),
                            dict(box, id="cue"),
                            dict(box, id="low", foreground="#FFFFFF", background=["#FFFFFF"])]}
        self.assertIsNone(score_layout(layout, {})["contrast"][0])
        findings = inspect_items(layout, None)
        self.assertEqual([(r["item"], r["status"], r["actual"]) for r in findings],
                         [("label", "unknown", "missing background"),
                          ("items[1]", "unknown", "missing foreground"),
                          ("cue", "unknown", "missing foreground and background"),
                          ("low", "below", "1:1")])
        self.assertIn("4.5:1", findings[0]["expected"])
        self.assertIn("3:1", findings[1]["expected"])
        for layout in ({}, {"items": []}):
            self.assertEqual(inspect_items(layout, LIMITS["pointer_px"]), [])
            self.assertIsNone(score_layout(layout, {})["contrast"][0])

    def test_contrast_boundary_keeps_alpha_precision_and_does_not_round_up_a_failure(self):
        box = dict(x=0, y=0, w=40, h=30, text_px=12, background=["#FFFFFF"])
        # The first composites to 118.537... per channel; the second is just under 4.5:1.
        layout = {"items": [dict(box, id="alpha", foreground="#01010189"),
                            dict(box, id="near", foreground="#777773")]}
        findings = inspect_items(layout, None)
        self.assertEqual([(r["item"], r["status"], r["actual"]) for r in findings],
                         [("near", "below", "<4.5:1")])
        self.assertEqual(score_layout(layout, {})["contrast"][0], 0.5)

    def test_contrast_rejects_self_reports_and_invalid_layers(self):
        item = dict(foreground="#000000", background=["#FFFFFF"])
        for bad in (dict(contrast=21), dict(foreground="#FFF"), dict(background="#FFFFFF"),
                    dict(background=[]), dict(background=["#FFFFFF80"]), dict(background=["#FFFFFF", None])):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                MEASURES["contrast"]({"items": [item | bad]}, {})

    def test_feedback_uses_unrounded_profile_and_policy_limits(self):
        profile = {"display": {"refresh_hz": 60}}
        for kind, limit, at_limit in (("frame", 1000 / 60, 1), ("command", LIMITS["command_ms"], 1),
                                      ("input", LIMITS["lag_ms"], 0)):
            for ms, expected in ((math.nextafter(limit, 0), 1), (limit, at_limit),
                                 (math.nextafter(limit, math.inf), 0)):
                with self.subTest(kind=kind, ms=ms):
                    event = dict(kind=kind, ms=ms)
                    if kind == "command":
                        event["outcome"] = "completed"
                    self.assertEqual(MEASURES["feedback"]({"events": [event]}, profile)[0], expected)
        mixed = {"events": [dict(kind="command", outcome="completed", ms=1), dict(kind="frame", ms=1)]}
        self.assertIsNone(MEASURES["feedback"](mixed, {})[0])

    def test_only_command_events_have_an_explicit_outcome(self):
        assess = MEASURES["feedback"]
        command = dict(kind="command", ms=50)
        for outcome, expected in (("completed", 1), ("failed", 0), ("unfinished", 0)):
            with self.subTest(outcome=outcome):
                self.assertEqual(assess({"events": [dict(command, outcome=outcome)]}, {})[0], expected)
        for event in (command, dict(command, outcome=True), dict(command, outcome="success"),
                      dict(command, outcome=None), dict(command, outcome=["completed"]),
                      dict(kind="frame", outcome="completed", ms=10), dict(kind="input", outcome=None, ms=10)):
            with self.subTest(event=event), self.assertRaisesRegex(ValueError, "outcome"):
                assess({"events": [event]}, {"display": {"refresh_hz": 60}})

    def test_feedback_ids_are_optional_and_unique_within_each_kind(self):
        profile = {"display": {"refresh_hz": 120}}
        frame = dict(id="drag", kind="frame", ms=12)
        lag = dict(id="drag", kind="input", ms=1)
        events = [frame, lag, dict(kind="command", outcome="completed", ms=1)]
        self.assertEqual(MEASURES["feedback"]({"events": events}, profile)[0], 2 / 3)
        for extra in (frame, dict(frame, id=" "), dict(lag, id=1), dict(lag, other=1), None):
            with self.subTest(extra=extra), self.assertRaises(ValueError):
                MEASURES["feedback"]({"events": events + [extra]}, profile)

    def test_undo_requires_a_change_and_exact_nested_restoration(self):
        action = dict(id="edit", before={"a": [False], "b": 2}, after={"a": [True], "b": 2})
        score = MEASURES["forgiveness"]
        for restored, expected in (({"b": 2, "a": [False]}, 1), ({"b": 2, "a": [0]}, 0)):
            self.assertEqual(score({"actions": [dict(action, restored=restored)]}, {})[0], expected)
        with self.assertRaises(ValueError):
            score({"actions": [dict(action, after=action["before"], restored=action["before"])]}, {})

    def test_action_inspection_reports_the_failed_field_without_snapshot_values(self):
        actions = [
            dict(id="ok", before={"a": 1}, after={}, restored={"a": 1}),
            dict(id="collapse", before={"open": True}, after={}, restored={"open": False}),
            dict(id="delete", before={"edges": ["private endpoint"]}, after={}, restored={"edges": []}),
            dict(id="type", before={"node": {"flags": [True]}}, after={}, restored={"node": {"flags": [1]}}),
            dict(id="lost", before={"note": None}, after={}, restored={}),
            dict(id="added", before={}, after={"note": None}, restored={"note": None}),
            dict(id="edit\n\x1b[31m", before={"title": "private title"}, after={}, restored={"title": "private edit"}),
        ]
        findings = []
        self.assertEqual(score_layout({"actions": actions}, {}, action_findings=findings)["forgiveness"][0], 1 / 7)
        self.assertEqual([row["action"] for row in findings], [row["id"] for row in actions[1:]])
        for row, (field, expected, actual) in zip(findings, [
                ("open", "true", "false"), ("edges", "1 entry", "0 entries"),
                ("node.flags[0]", "true", "integer"), ("note", "null", "missing"),
                ("note", "missing", "null"), ("title", "string", "different string")]):
            with self.subTest(action=row["action"]):
                self.assertIn(field, row["expected"])
                self.assertIn(expected, row["expected"])
                self.assertIn(actual, row["actual"])
                self.assertIn("undo", row["retry"])
                self.assertEqual((row["status"], row["rule"]), ("failed", "state-undo-over-confirm"))
        self.assertNotIn("private", str(findings))
        lines = list(action_lines(findings[-1]))
        self.assertTrue(all(line.isprintable() for line in lines))
        self.assertIn(r"edit\n\x1b", lines[0])
        self.assertEqual(inspect_actions({}), [])

    @staticmethod
    def _deletion():
        details = dict(target="project 1", loss="all files", control="delete")
        action = dict(id="remove", before={"project": "project 1"}, after={}, **details,
                      confirmation="Delete project 1 and all files?", intent="activate",
                      committed_target="project 1", confirmed_ms=1, committed_ms=2)
        return dict(mode="confirm", **details), action

    def test_confirmation_binds_affirmative_activation_to_approved_loss_and_commit(self):
        approval, action = self._deletion()
        score = MEASURES["forgiveness"]
        modes = {"remove": approval}
        self.assertEqual(score({"actions": [action]}, {}, modes=modes)[0], 1)
        for change in (
                dict(target="project 2", committed_target="project 2", confirmation="Delete project 2 and all files?"),
                dict(loss="All files", confirmation="All files in project 1 will be lost."),
                dict(control="Delete"), dict(control="cancel"), dict(committed_target="project 10"),
                dict(intent="display"), dict(intent="default"), dict(intent="dismiss"), dict(intent="cancel"),
                dict(confirmed_ms=2), dict(committed_ms=0), dict(confirmation="Delete project 1?"),
                dict(confirmation="Delete all files?"), dict(confirmation="Delete Project 1 and all files?"),
                dict(confirmation="Delete project 10 and all files?"), dict(confirmation="Delete project 1 and all filesets?")):
            with self.subTest(change=change):
                self.assertEqual(score({"actions": [action | change]}, {}, modes=modes)[0], 0)

    def test_confirmation_requires_separate_literal_mentions_even_without_inventory(self):
        _, action = self._deletion()
        action.update(target="A.1", committed_target="A.1", before={"project": "A.1"}, loss="A.1 files")
        for text, expected in (("Delete A.1 files?", 0), ("Delete A.1 files from Ax1?", 0),
                               ("Delete A.1 files from A.1?", 1), ("Delete A.1 and A.1 files?", 1)):
            with self.subTest(text=text):
                proof = dict(action, confirmation=text)
                self.assertEqual(MEASURES["forgiveness"]({"actions": [proof]}, {})[0], expected)

    def test_confirmation_findings_distinguish_wrong_words_target_intent_and_order(self):
        _, action = self._deletion()
        self.assertEqual(inspect_actions({"actions": [action]}), [])
        for changes, reason in (
                (dict(confirmation="Delete project 1?"), "loss"),
                (dict(confirmation="Delete all files?"), "target"),
                (dict(confirmation="Continue?"), "target and loss"),
                (dict(loss="project 1 files", confirmation="Delete project 1 files?"), "overlap"),
                (dict(committed_target="private target"), "committed target"),
                (dict(intent="dismiss"), "explicit activation"),
                (dict(committed_ms=1), "simultaneous"),
                (dict(confirmed_ms=3), "preceded")):
            with self.subTest(changes=changes):
                finding, = inspect_actions({"actions": [action | changes]})
                self.assertIn(reason, finding["actual"])
                self.assertIn("dismiss", finding["retry"])
                for value in ("project 1", "private target", "all files", "Continue?"):
                    self.assertNotIn(value, str(finding))

    def test_confirmation_requires_complete_independent_approval_and_proof(self):
        approval, action = self._deletion()
        score = MEASURES["forgiveness"]
        for mode in ("confirm", {"mode": "confirm"}, dict(approval, mode="undo"), dict(approval, control=" "),
                     dict(approval, loss=approval["target"]), dict(approval, intent="activate")):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                score({"actions": [action]}, {}, modes={"remove": mode})
        for field in action:
            proof = action.copy()
            del proof[field]
            with self.subTest(missing=field), self.assertRaises(ValueError):
                score({"actions": [proof]}, {}, modes={"remove": approval})
        for change in (dict(confirmation=" "), dict(intent=True), dict(committed_target=None),
                       dict(confirmed_ms=-1), dict(committed_ms=False), dict(after=action["before"])):
            with self.subTest(change=change), self.assertRaises(ValueError):
                score({"actions": [action | change]}, {}, modes={"remove": approval})

    def test_action_proof_cannot_choose_a_different_safeguard(self):
        score = MEASURES["forgiveness"]
        approval, confirm = self._deletion()
        change = {key: confirm[key] for key in ("id", "before", "after")}
        undo = dict(change, restored=change["before"])
        plan = dict(mode="concurrent", local=[dict(path=["project"], unit="project")],
                    remote=[dict(path=["tag"], unit="tag")])
        result = dict(change["before"], tag="new")
        concurrent = dict(undo, concurrent={"tag": "new"}, restored=result, reloaded=result,
                          local=[dict(path=["project"], before="project 1")], remote=[dict(path=["tag"], after="new")])
        proofs = (("undo", undo), (approval, confirm), (plan, concurrent))
        for mode, action in proofs:
            for approved, _ in proofs:
                with self.subTest(proof=mode, approved=approved):
                    if approved == mode:
                        self.assertEqual(score({"actions": [action]}, {}, modes={"remove": approved})[0], 1)
                    else:
                        with self.assertRaises(ValueError):
                            score({"actions": [action]}, {}, modes={"remove": approved})
        for modes in ({}, {"other": "undo"}, {"remove": None}, {"remove": "skip"}, {"remove": "undo", "x": "undo"}):
            with self.subTest(modes=modes), self.assertRaises(ValueError):
                score({"actions": [undo]}, {}, modes=modes)
        with self.assertRaises(ValueError):
            score({"actions": [confirm | undo]}, {}, modes={"remove": approval})

    @staticmethod
    def _move():
        before = {"x": 0, "note": None, "title": "Old", "group": "A"}
        after = {"x": 1, "pin": None, "title": "Old", "group": "A"}
        current = {"x": 1, "pin": None, "title": "New", "flags": [False]}
        expected = {"x": 0, "note": None, "title": "New", "flags": [False]}
        plan = dict(mode="concurrent",
                    local=[dict(path=["node", k], unit="move") for k in ("x", "note", "pin")],
                    remote=[dict(path=["node", k], unit="metadata") for k in ("title", "group", "flags")])
        action = dict(id="move", before={"node": before}, after={"node": after}, concurrent={"node": current},
                      local=[dict(path=["node", "x"], before=0, after=1),
                             dict(path=["node", "note"], before=None), dict(path=["node", "pin"], after=None)],
                      remote=[dict(path=["node", "title"], before="Old", after="New"),
                              dict(path=["node", "group"], before="A"), dict(path=["node", "flags"], after=[False])],
                      restored={"node": expected}, reloaded={"node": expected})
        return plan, action

    def test_concurrent_undo_reverses_only_local_changes_in_nested_records(self):
        plan, action = self._move()
        expected = action["restored"]["node"]
        for restored in (expected, action["before"]["node"], action["concurrent"]["node"],
                         dict(expected, group="A"), dict(expected, title="Old"), dict(expected, flags=[0]),
                         dict(expected, x=0.0), dict(expected, pin=None), {"x": 0, "title": "New", "flags": [False]}):
            with self.subTest(restored=restored):
                row = dict(action, restored={"node": restored}, reloaded={"node": restored})
                self.assertEqual(MEASURES["forgiveness"]({"actions": [row]}, {}, modes={"move": plan})[0],
                                 1 if restored is expected else 0)
        stale = dict(action, reloaded=action["before"])
        self.assertEqual(MEASURES["forgiveness"]({"actions": [stale]}, {}, modes={"move": plan})[0], 0)

    def test_concurrent_writes_must_be_complete_ordered_and_bound_to_both_snapshots(self):
        plan, action = self._move()
        local, remote = action["local"], action["remote"]
        for change in (dict(before=action["after"]), dict(concurrent=action["after"]), dict(concurrent=[]),
                       dict(restored=None), dict(reloaded=True), dict(local=[]), dict(remote=remote[::-1]),
                       dict(local=[dict(local[0], before=False), *local[1:]]),
                       dict(local=[dict(local[0], after=0), *local[1:]]),
                       dict(remote=[*remote[:-1], dict(remote[-1], after=[0])]),
                       dict(remote=[dict(remote[0], success=True), *remote[1:]]),
                       dict(concurrent=dict(action["concurrent"], extra="unrecorded")),
                       dict(before={"node": []})):
            with self.subTest(change=change), self.assertRaises(ValueError):
                MEASURES["forgiveness"]({"actions": [action | change]}, {}, modes={"move": plan})
        for mode in ("concurrent", dict(plan, local=[]), dict(plan, remote=[{"path": ["node"]}])):
            with self.subTest(mode=mode), self.assertRaises(ValueError):
                MEASURES["forgiveness"]({"actions": [action]}, {}, modes={"move": mode})
        for diagnostic in (inspect_actions, lambda layout: score_layout(layout, {})):
            with self.assertRaisesRegex(ValueError, "independently approved"):
                diagnostic({"actions": [action]})

    def test_automatic_undo_rejects_shared_atomic_paths_including_containers(self):
        for key, before, after, current in (
                ("x", {"x": 1}, {"x": 2}, {"x": 1}),
                ("x", {"x": 1}, {"x": 2}, {"x": 2.0}),
                ("node", {"node": {"x": 1}}, {"node": {"x": 2}}, {}),
                ("node", {}, {"node": {"x": 1}}, {"node": {"x": 1, "y": 2}}),
                ("node", {"node": None}, {}, {"node": None}),
                ("xy", {"xy": [1, 1]}, {"xy": [2, 1]}, {"xy": [2, 2]})):
            def write(a, b):
                row = {"path": [key]}
                if key in a:
                    row["before"] = a[key]
                if key in b:
                    row["after"] = b[key]
                return row

            edit = dict(path=[key], unit="object")
            plan = dict(mode="concurrent", local=[edit], remote=[edit])
            row = dict(id="edit", before=before, after=after, concurrent=current, restored=before, reloaded=before,
                       local=[write(before, after)], remote=[write(after, current)])
            with self.subTest(row=row), self.assertRaisesRegex(ValueError, "conflict"):
                MEASURES["forgiveness"]({"actions": [row]}, {}, modes={"edit": plan})

    def test_coupled_dates_require_comparison_choice_and_durable_resolution(self):
        before, after, current = (dict(start=a, end=b) for a, b in ((10, 20), (1, 20), (1, 5)))
        writes = dict(local=[dict(path=["start"], unit="stay")], remote=[dict(path=["end"], unit="stay")])
        invalid = dict(start=10, end=5)
        auto = dict(id="dates", before=before, after=after, concurrent=current,
                    local=[dict(path=["start"], before=10, after=1)], remote=[dict(path=["end"], before=20, after=5)],
                    restored=invalid, reloaded=invalid)
        score = MEASURES["forgiveness"]
        with self.assertRaisesRegex(ValueError, "conflict"):
            score({"actions": [auto]}, {}, modes={"dates": dict(mode="concurrent", **writes)})
        plan = dict(mode="resolve", **writes, control="apply-range", resolved=dict(start=3, end=5))
        result = dict(start=3, end=5)
        row = dict(auto, blocked=current, shown_local=after, shown_remote=current,
                   control="apply-range", intent="activate", conflict_ms=12, activated_ms=24,
                   committed_ms=32, reloaded_ms=65, restored=result, reloaded=result)
        self.assertEqual(score({"actions": [row]}, {}, modes={"dates": plan})[0], 1)
        for change in (dict(blocked=invalid), dict(shown_local=before), dict(shown_remote=after),
                       dict(control="keep-local"), dict(intent="default"), dict(activated_ms=12),
                       dict(committed_ms=20), dict(reloaded_ms=32), dict(restored=invalid, reloaded=invalid),
                       dict(reloaded=current)):
            with self.subTest(change=change):
                self.assertEqual(score({"actions": [row | change]}, {}, modes={"dates": plan})[0], 0)
        for bad in (dict(auto, resolved=True), dict(row, blocked=False), dict(row, conflict_ms=-1),
                    dict(row, activated_ms=True), dict(row, control=" ")):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                score({"actions": [bad]}, {}, modes={"dates": plan})

    def test_remote_round_trip_is_a_conflict_even_when_only_another_field_differs(self):
        x = dict(path=["x"], unit="position")
        y = dict(path=["title"], unit="title")
        pin = dict(path=["pin"], unit="pin")
        writes = dict(local=[x, pin], remote=[x, x, y])
        before = dict(x=0, title="A", pin=False)
        after = dict(before, x=1, pin=True)
        current = dict(after, title="B")
        unsafe = dict(before, title="B")
        auto = dict(id="move", before=before, after=after, concurrent=current, restored=unsafe, reloaded=unsafe,
                    local=[dict(path=["x"], before=0, after=1), dict(path=["pin"], before=False, after=True)],
                    remote=[dict(path=["x"], before=1, after=2), dict(path=["x"], before=2, after=1),
                            dict(path=["title"], before="A", after="B")])
        score = MEASURES["forgiveness"]
        for plan in (dict(mode="concurrent", **writes), dict(mode="concurrent", local=[x, pin], remote=[y])):
            with self.subTest(plan=plan), self.assertRaises(ValueError):
                score({"actions": [auto]}, {}, modes={"move": plan})
        result = dict(x=1, title="B", pin=False)
        plan = dict(mode="resolve", **writes, control="keep-remote", resolved=result)
        row = dict(auto, blocked=current, shown_local=after, shown_remote=current, control="keep-remote",
                   intent="activate", conflict_ms=1, activated_ms=2, committed_ms=3, reloaded_ms=4,
                   restored=result, reloaded=result)
        self.assertEqual(score({"actions": [row]}, {}, modes={"move": plan})[0], 1)
        for broken in (row["remote"][2:], [row["remote"][0], dict(row["remote"][1], before=3), row["remote"][2]]):
            with self.subTest(broken=broken), self.assertRaises(ValueError):
                score({"actions": [dict(row, remote=broken)]}, {}, modes={"move": plan})
        # Even the resolution approval cannot excuse changing an independent field.
        for wrong in (dict(result, title="A"), dict(result, pin=True), dict(result, extra=True)):
            bad = dict(row, restored=wrong, reloaded=wrong)
            with self.subTest(wrong=wrong):
                self.assertEqual(score({"actions": [bad]}, {}, modes={"move": dict(plan, resolved=wrong)})[0], 0)

    def test_inspection_rejects_duplicate_ids_malformed_proofs_and_late_unlogged_changes(self):
        action = dict(id="edit", before={"first": 0, "last": 0}, after={"first": 1, "last": 1}, restored={})
        for actions in ([action, action], [dict(action, restored=None)], [dict(action, extra=True)]):
            with self.subTest(actions=actions), self.assertRaises(ValueError):
                inspect_actions({"actions": actions})
        plan, proof = self._move()
        bad = dict(proof, restored={}, concurrent=dict(proof["concurrent"], extra=True))
        with self.assertRaisesRegex(ValueError, "unrecorded remote"):
            MEASURES["forgiveness"]({"actions": [bad]}, {}, modes={"move": plan})

    def test_inspection_checks_both_hit_dimensions_at_the_supplied_minimum(self):
        for minimum in (LIMITS["pointer_px"], LIMITS["touch_px"], 45.25):
            with self.subTest(minimum=minimum):
                short = math.nextafter(minimum, 0)
                box = dict(x=0, y=0, w=minimum, h=minimum, interactive=True, text_px=10,
                           foreground="#000000", background=["#FFFFFF"])
                layout = {"items": [dict(box, id="exact"), dict(box, id="narrow", w=short),
                                    dict(box, id="short", h=short), dict(box, id="text", interactive=False, w=8)]}
                findings = inspect_items(layout, minimum)
                self.assertEqual([(r["item"], r["rule"], r["status"]) for r in findings],
                                 [("narrow", "state-target-size", "below"), ("short", "state-target-size", "below")])
                self.assertIn(str(short), findings[0]["actual"])
                self.assertIn(str(minimum), findings[0]["expected"])
                self.assertEqual(inspect_items(layout, None), [])

    def test_target_size_and_contrast_are_independent_of_reading_performance(self):
        box = dict(x=0, y=0, w=40, h=18, interactive=True, text_px=16, id="save",
                   foreground="#00000060", background=["#FFFFFF"])
        layout = {"items": [box]}
        self.assertEqual([r["rule"] for r in inspect_items(layout, LIMITS["pointer_px"])],
                         ["color-contrast", "state-target-size"])
        self.assertEqual([r["rule"] for r in inspect_items(layout, None)], ["color-contrast"])
        self.assertIsNone(score_layout(layout, {})["legibility"][0])

    def test_inspection_rejects_malformed_geometry_and_minima(self):
        box = dict(x=0, y=0, w=40, h=30)
        for changes in ({"w": 0}, {"interactive": 1}, {"background": ["#FFFFFF80"]}):
            with self.subTest(changes=changes), self.assertRaises(ValueError):
                inspect_items({"items": [box | changes]}, None)
        for value in (0, -1, True, "24", math.inf, math.nan):
            with self.subTest(value=value), self.assertRaises(ValueError):
                inspect_items({"items": [box]}, value)

    def test_decimal_input_cannot_lower_an_approval_or_hide_a_state_change(self):
        approved = parse_json(b'{"minimum":0.33333333333333330,"price":[1.00,1.0000000000000002],"unit":8e-1}')
        self.assertEqual((approved["minimum"], approved["unit"]), (0.3333333333333333, 0.8))
        self.assertIs(type(approved["price"][0]), float)
        self.assertFalse(same_state(*approved["price"]))
        for record in (b'{"minimum":0.33333333333333334}', b'{"restored":{"price":1.0000000000000001}}',
                       b'{"delta":-1e-500}', b'{"floor":9007199254740993.0}'):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "decimal.*round-trip"):
                parse_json(record)

    def test_yaml_rejects_changed_decimal_values_at_their_source(self):
        with TemporaryDirectory() as directory:
            path = Path(directory) / "display.yaml"
            path.write_text("display:\n  scale_factors: [1.250_0, 1.5e+0]\n", encoding="utf-8")
            self.assertEqual(catalog.load(path)["display"]["scale_factors"], [1.25, 1.5])
            for value in ("1.0000000000000001", "!!float '0.33333333333333334'", "1.0e-500", ".inf", ".nan"):
                with self.subTest(value=value):
                    path.write_text(f"display:\n  scale_factors: [{value}]\n", encoding="utf-8")
                    with self.assertRaises(yaml.YAMLError) as error:
                        catalog.load(path)
                    self.assertIn("float", str(error.exception))
                    self.assertIn("line 2", str(error.exception))

    def test_proximity_preserves_subpixel_ties_and_distinguishes_a_diagonal_gap(self):
        items = [dict(group=g, x=x, y=0, w=16, h=16) for g, x in zip("aabb", (0, 17.6, 35.2, 52.8))]
        self.assertEqual(gap(items[0], items[1]), 1.6)
        score, note = score_layout({"items": items}, {})["proximity"]
        self.assertEqual(score, 0.5)
        self.assertIn("ties: 2", note)
        # The diagonal gap is strictly larger even though its square root rounds to 1.6.
        items[2]["y"] = items[3]["y"] = 16.000000001
        score, note = score_layout({"items": items}, {})["proximity"]
        self.assertEqual(score, 1)
        self.assertIn("ties: 0", note)

    def test_proximity_counts_strictly_nearer_group_peers_by_edge_gap(self):
        def item(group, x, w=1):
            return dict(x=x, y=0, w=w, h=1, group=group)

        row = [item("a", 0, 30), item("a", 31), item("b", 34), item("b", 36)]
        # The second box has a closer peer by gap, not by centre distance.
        layout = {"items": [*row, dict(x=31, y=0, w=1, h=1)]}
        self.assertEqual(score_layout(layout, {})["proximity"][0], 1)
        row[2]["x"], row[3]["x"] = 33, 35
        self.assertEqual(score_layout(layout, {})["proximity"][0], 0.5)  # two ties
        row[1]["group"], row[2]["group"] = "b", "a"
        self.assertEqual(score_layout(layout, {})["proximity"][0], 0)
        row[3]["group"] = "c"
        self.assertIsNone(score_layout(layout, {})["proximity"][0])


class ProfileTests(unittest.TestCase):
    def setUp(self):
        self.profile = catalog.load(catalog.PROFILES / "default.yaml")
        self.profile["viewing"] = {"distance_cm": 57.3, "css_px_per_inch": 100}
        self.profile["display"]["dpr_min"] = 1
        self.profile["fonts"]["sans"].update(x_height=0.55, cap_height=0.77, stem={400: 0.1})
        self.profile["type_roles"] = {
            "body": {"size": 14, "weight": 400},
            "label": {"size": 10, "weight": 600, "case": "upper"},
        }

    def statuses(self, rule):
        return {s for s, rid, _ in profile_checks.check_profile(self.profile) if rid == rule}

    def test_missing_weight_prevents_stem_pass(self):
        self.assertEqual(self.statuses("type-stem-floor"), {"UNKNOWN"})

    def test_stem_just_below_one_pixel_does_not_round_up_to_a_pass(self):
        self.profile["display"]["dpr_min"] = 1.25
        self.profile["fonts"]["sans"]["stem"] = {400: 0.087890625}
        micro = {"size": 9.102222222222222, "weight": 400}
        self.profile["type_roles"] = {"micro": micro}
        # The decimal product is 0.9999999999999999755859375, but binary64 gives 1.
        status, detail = profile_checks.stem_floor(self.profile)
        self.assertEqual(status, "FAIL")
        self.assertIn("micro", detail)
        micro["size"] = math.nextafter(micro["size"], math.inf)
        self.assertEqual(profile_checks.stem_floor(self.profile)[0], "PASS")

    def test_role_sizes_must_be_positive_finite_scalars(self):
        roles = self.profile["type_roles"]
        roles["label"] = {"size": 12, "weight": 400}
        for size in ([14, 14], [14, 16], True, "14", 0, -1, float("inf"), float("nan")):
            with self.subTest(size=size):
                roles["body"]["size"] = size
                for rule in ("type-body-size", "type-scale-step", "type-stem-floor", "type-zoom-floor"):
                    self.assertEqual(self.statuses(rule), {"UNKNOWN"}, rule)

    def test_zoom_detail_starts_at_equality_without_rounding_or_enforcing_step_advice(self):
        self.profile["zoom"] = {"slots": [14, 18, 19]}
        above = math.nextafter(14, math.inf)
        self.profile["type_roles"]["title"] = {"size": above, "weight": 600}
        self.assertEqual(profile_checks.zoom_floors(self.profile), {"label": 14, "body": 14, "title": 18})
        results = {rid: (status, detail) for status, rid, detail in profile_checks.check_profile(self.profile)}
        self.assertEqual(results["type-zoom-slots"][0], "FAIL")
        status, detail = results["type-zoom-floor"]
        self.assertEqual(status, "REVIEW")
        self.assertIn(f"title {above} → 18", detail)

    def test_unreachable_role_fails_instead_of_clamping_to_last_slot(self):
        self.profile["zoom"] = {"slots": [14, 18]}
        self.profile["type_roles"] = {"title": {"size": 19}, "label": {"size": 18}}
        self.assertEqual(profile_checks.zoom_floors(self.profile), {"title": None, "label": 18})
        self.assertEqual(self.statuses("type-zoom-floor"), {"FAIL"})
        self.assertEqual(self.statuses("type-zoom-slots"), {"PASS"})
        self.assertEqual(self.statuses("type-body-size"), {"UNKNOWN"})

    def test_invalid_zoom_scale_cannot_supply_ratios_or_role_thresholds(self):
        for slots in (None, "14,18", [], [14], [0, 14], [True, 14], [14, math.inf], [14, math.nan],
                      [14, "18"], [14, 18, 18], [14, 18, 16]):
            with self.subTest(slots=slots):
                self.profile["zoom"] = {"slots": slots}
                for rule in ("type-zoom-floor", "type-zoom-slots"):
                    self.assertEqual(self.statuses(rule), {"UNKNOWN"}, rule)

    def test_zero_radius_and_duration_but_not_zero_stroke(self):
        self.profile["shape"] = {"radius": {"square": 0}, "stroke": {"fine": 0.5}}
        self.profile["motion"] = {"duration_ms": {"still": 0}, "easing": {"jump": "step-end"}}
        self.assertEqual(self.statuses("shape-radius-stroke"), {"PASS"})
        self.assertEqual(self.statuses("time-motion"), {"PASS"})
        self.profile["shape"]["stroke"]["fine"] = 0
        self.assertEqual(self.statuses("shape-radius-stroke"), {"UNKNOWN"})

    def test_one_bad_token_invalidates_its_whole_scale_and_names_the_field(self):
        bad_numbers = (False, True, "1", -1, math.nan, math.inf, None, [])
        for section, field, tokens, invalid in (
            ("shape", "radius", profile_checks.shape_tokens, bad_numbers),
            ("shape", "stroke", profile_checks.shape_tokens, bad_numbers),
            ("motion", "duration_ms", profile_checks.motion_tokens, bad_numbers),
            ("motion", "easing", profile_checks.motion_tokens, ("", "ease; color: red", "var(--ease)", 1, ["linear"])),
        ):
            for value in invalid:
                with self.subTest(section=section, field=field, value=value):
                    self.profile[section][field]["bad"] = value
                    with self.assertRaisesRegex(profile_checks.UnknownInput, rf"{section}\.{field}\.bad"):
                        tokens(self.profile)
            del self.profile[section][field]["bad"]

    def test_token_sections_need_exact_fields_and_nonempty_named_maps(self):
        for section, rule in (("shape", "shape-radius-stroke"), ("motion", "time-motion")):
            scales = self.profile[section]
            self.profile[section] = dict(scales, extra={"other": 1})
            self.assertEqual(self.statuses(rule), {"UNKNOWN"})
            for field, values in scales.items():
                value = next(iter(values.values()))
                for invalid in ([], {}, {" ": value}, {1: value}):
                    with self.subTest(section=section, field=field, invalid=invalid):
                        self.profile[section] = {**scales, field: invalid}
                        self.assertEqual(self.statuses(rule), {"UNKNOWN"})

    def test_theme_roles_must_match_and_include_required_opaque_surfaces(self):
        light = self.profile["color"]["light"]
        light["surfaces"]["menu"] = "#FFFFFF"
        self.assertEqual(self.statuses("color-light-theme"), {"FAIL"})
        del light["surfaces"]["menu"]
        for colors in self.profile["color"].values():
            del colors["surfaces"]["selected"]
        for rule in ("color-light-theme", "color-contrast", "depth-figure-ground"):
            self.assertEqual(self.statuses(rule), {"UNKNOWN"})

    def test_missing_cue_or_translucent_surface_is_not_a_palette(self):
        light = self.profile["color"]["light"]
        focus = light.pop("focus")
        self.assertEqual(self.statuses("color-light-theme"), {"UNKNOWN"})
        self.assertIn("UNKNOWN", self.statuses("color-contrast"))
        light["focus"] = focus
        light["surfaces"]["card"] = "#FFFFFF80"
        self.assertEqual(self.statuses("depth-figure-ground"), {"UNKNOWN"})

    def test_figure_ground_needs_review_even_when_cues_pass_contrast(self):
        self.assertEqual(self.statuses("depth-figure-ground"), {"REVIEW"})
        dark = self.profile["color"]["dark"]
        dark["surfaces"] = dict.fromkeys(dark["surfaces"], "#000000")
        dark.update(ink="#FFFFFF", border="#666666", focus="#666666")
        self.assertEqual(self.statuses("depth-figure-ground"), {"REVIEW"})
        self.assertEqual(self.statuses("color-contrast"), {"PASS"})
        dark["focus"] = "#555555"
        self.assertIn("FAIL", self.statuses("color-contrast"))
        dark.update(focus="#666666", border="#555555")
        self.assertIn("FAIL", self.statuses("color-contrast"))
        self.assertEqual(self.statuses("depth-figure-ground"), {"REVIEW"})

    def test_contrast_counts_all_configured_pairs_not_just_the_weakest_pair(self):
        for theme in ("dark", "light"):
            colors = self.profile["color"][theme]
            colors["surfaces"] = dict.fromkeys(profile_checks.SURFACE_LEVELS, "#000000")
            colors.update(ink="#FFFFFF", border="#FFFFFF", focus="#FFFFFF")
        self.profile["color"]["light"]["surfaces"]["menu"] = "#FFFFFF"
        status, detail = profile_checks.theme_contrast(self.profile)
        self.assertEqual(status, "FAIL")
        self.assertIn("24 of 27", detail)
        self.assertIn("focus on light.menu", detail)

    def test_layers_must_be_complete_and_strictly_ordered(self):
        layers = ["grid", "groups", "guides", "edges", "nodes", "nodes_active", "decorations"]
        depth = self.profile["depth"]
        depth["z_order"] = layers
        self.assertEqual(self.statuses("depth-z-order"), {"PASS"})
        depth["z_order"] = [*layers[:4], "nodes_active", "nodes", "decorations"]
        self.assertEqual(self.statuses("depth-z-order"), {"FAIL"})
        for invalid in (layers[:-1], [*layers[:-1], "nodes"], [*layers[:-1], "other"],
                        [*layers[:-1], []], {name: i for i, name in enumerate(layers)}):
            with self.subTest(invalid=invalid):
                depth["z_order"] = invalid
                self.assertEqual(self.statuses("depth-z-order"), {"UNKNOWN"})

    def test_fractional_pitch_checks_every_spacing_token_and_card_part(self):
        self.profile["grid"]["unit"] = 0.8
        self.profile["display"]["scale_factors"] = [1.25]
        spacing = self.profile["spacing"] = dict(inner_pad=[1.6, 2.4], outer_gap=[4.8, 6.4], scale={"gap": 4.8})
        cards = self.profile["card"]["anatomy"] = {"banner": [0.8, 1.6]}
        self.assertEqual(self.statuses("space-grid"), {"PASS"})
        status, detail = profile_checks.card_height(self.profile)
        self.assertEqual(status, "PASS")
        self.assertIn("2.4 px", detail)
        spacing["scale"]["gap"] = math.nextafter(4.8, 0)
        cards["banner"] = [1.2, 1.2]  # Same total, but neither row lands on the grid.
        self.assertEqual(self.statuses("space-grid"), {"FAIL"})
        self.assertEqual(self.statuses("space-card-height"), {"FAIL"})

    def test_nearly_whole_device_step_is_not_a_whole_pixel(self):
        self.profile["grid"]["unit"] = 1.2
        self.profile["spacing"] = dict(inner_pad=[1.2, 1.2], outer_gap=[2.4, 2.4], scale={"gap": 2.4})
        self.profile["display"]["scale_factors"] = [2.5]
        self.assertEqual(self.statuses("space-grid"), {"PASS"})
        self.profile["display"]["scale_factors"].append(1.6666666666666667)
        self.assertEqual(self.statuses("space-grid"), {"FAIL"})

    def test_spacing_bounds_and_named_tokens_share_the_grid(self):
        self.profile["grid"]["unit"] = 4
        self.profile["display"]["scale_factors"] = [1, 1.25]
        spacing = self.profile["spacing"] = {"inner_pad": [8, 12], "outer_gap": [24, 24],
                                             "scale": {"small": 8, "large": 24}}
        self.assertEqual(self.statuses("space-grid"), {"PASS"})
        self.assertEqual(self.statuses("space-scale"), {"FAIL"})
        spacing["inner_pad"][1] = 10
        self.assertEqual(self.statuses("space-grid"), {"FAIL"})
        spacing["inner_pad"][1] = 8
        spacing["scale"]["extra"] = 10
        self.assertEqual(self.statuses("space-grid"), {"FAIL"})
        self.assertEqual(self.statuses("space-scale"), {"PASS"})
        spacing["scale"]["extra"] = True
        self.assertEqual(self.statuses("space-scale"), {"UNKNOWN"})

    def test_shortcuts_need_nonempty_distinct_bindings(self):
        for bindings in (None, {}, {"undo": " "}, {"undo": 1}, {"": "Ctrl+Z"}):
            self.profile["shortcuts"] = bindings
            self.assertEqual(self.statuses("state-platform-conventions"), {"UNKNOWN"})
        self.profile["shortcuts"] = {"undo": "Ctrl+Z", "redo": "ctrl + z"}
        self.assertEqual(self.statuses("state-platform-conventions"), {"FAIL"})
        self.profile["shortcuts"]["redo"] = "Ctrl+Y"
        self.assertEqual(self.statuses("state-platform-conventions"), {"REVIEW"})

    def test_minimap_threshold_must_be_a_positive_integer(self):
        self.profile["graph"] = {}
        self.assertEqual(self.statuses("state-reversible-canvas"), {"UNKNOWN"})
        for count in (True, 0, -1, 1.5, "6"):
            self.profile["graph"]["minimap_min_nodes"] = count
            self.assertEqual(self.statuses("state-reversible-canvas"), {"UNKNOWN"})
        self.profile["graph"]["minimap_min_nodes"] = 6
        self.assertEqual(self.statuses("state-reversible-canvas"), {"REVIEW"})

    def test_profile_can_tighten_but_not_lower_target_minima(self):
        for key, limit in (("pointer_min", LIMITS["pointer_px"]), ("touch_min", LIMITS["touch_px"])):
            for target, status in ((math.nextafter(limit, 0), "FAIL"), (limit, "PASS"), (limit + 1, "PASS")):
                with self.subTest(key=key, target=target):
                    self.profile["targets"][key] = target
                    self.assertEqual(self.statuses("state-target-size"), {status})

    def test_report_distinguishes_rounded_estimates_from_actionable_limits(self):
        self.profile["viewing"] = {"distance_cm": 55, "css_px_per_inch": 96}
        self.profile["fonts"]["sans"]["x_height"] = 0.5458984375
        self.profile["type_roles"]["body"]["size"] = 13.292
        status, detail = profile_checks.size_floor(self.profile)
        self.assertEqual(status, "FAIL")
        self.assertIn("≈ 13.292 px", detail)
        self.assertIn("≥ 0.2° / (degrees per CSS px × x_height)", detail)

        self.profile["display"]["refresh_hz"] = 60
        status, detail = profile_checks.frame_period(self.profile)
        self.assertEqual(status, "REVIEW")
        self.assertIn("≈ 16.7 ms", detail)
        self.assertIn("≤ 1000 / refresh_hz", detail)
        event = dict(kind="frame", ms=16.7)
        self.assertEqual(MEASURES["feedback"]({"events": [event]}, self.profile)[0], 0)

    def test_fractional_reading_floors_apply_to_profile_roles(self):
        # Floors are about 14.31 px for body text and 10.23 px for capitals.
        for offset, status in ((0, "FAIL"), (0.5, "PASS")):
            with self.subTest(offset=offset):
                body, caps = 14 + offset, 10 + offset
                self.profile["type_roles"]["body"]["size"] = body
                self.profile["type_roles"]["label"]["size"] = caps
                results = profile_checks.check_profile(self.profile)
                for rule in ("type-body-size", "type-caps-size"):
                    self.assertEqual({s for s, rid, _ in results if rid == rule}, {status})


class ExampleTests(unittest.TestCase):
    rule = {"id": "fare", "title": "Price every <trip> & stop", "rule": "Show fares.", "elements": ["type"], "level": "should",
            "metric": "Count visible fares / listed trips.", "principles": ["clarity"], "check": "review",
            "proofs": ["projection_exact"], "model": {"via": "projection", "claim": "Reported fares match the list.",
                                               "assumes": "The listed trips are known.", "open": "Check legibility."}}
    principles = {
        "clarity": {"name": "Clarity & <costs>", "definition": "Can people find <fares> & fees?",
                    "review": "Ask people to name the <fee>."},
        "review": {"name": "Review", "definition": "Does the total match?", "review": "Add up the fees."},
        "unused": {"name": "Other", "definition": "Does it fit?", "review": "Compare widths."},
    }
    domains = {"rail": "Rail", "shop": "Online shop", "studio": "Audio studio"}
    samples = {
        "rail": {"id": "fare", "title": "Show the price", "lead": "Compare two trips.",
                 "do": '<div class="sample"><b>Kyoto</b> ¥720</div>', "why": "The fare is visible.",
                 "avoid": '<div class="sample"><b>Kyoto</b></div>', "risk": "The fare is hidden."},
        "shop": {"id": "fare", "title": "Price the item", "lead": "Pick a gift under $25.",
                 "do": '<div class="sample ui">Dune mug <b>$24</b></div>', "why": "The mug fits the budget.",
                 "avoid": '<div class="sample ui">Dune mug</div>', "risk": "The shopper has to open the bag."},
        "studio": {"id": "fare", "title": "Quote the licence", "lead": "Choose a drum loop.",
                   "do": '<div class="sample ui">Breakbeat · Licence $5</div>', "why": "The loop costs $5.",
                   "avoid": '<div class="sample ui">Breakbeat · Use loop</div>', "risk": "It looks free."},
    }
    peak = {
        "key": "peak-2", "title": 'Show "peak" & <base> fares', "lead": "Compare <two> departures.",
        "do": '<div class="sample">08:00 · $12 / 10:00 · $8</div>', "why": "The time changes the price.",
        "avoid": '<div class="sample">08:00 / 10:00 · From $8</div>', "risk": "The first trip costs more.",
    }
    passholder = {
        "key": "passholder", "title": "Apply the pass", "lead": "Check the fare with a pass.",
        "do": '<div class="sample">Pass applied · $0</div>', "why": "No payment is due.",
        "avoid": '<div class="sample">Pass applied · $8</div>', "risk": "The regular fare looks payable.",
    }

    @classmethod
    def setUpClass(cls):
        cls.reference_profile = catalog.load(catalog.PROFILES / "default.yaml")

    challenges = {
        "Discovery & <exploration>": ("shop-discovery",),
        "Failure and recovery": ("rail", "shop", "studio"),
        "Handoff": ("rail-handoff", "shop-handoff", "studio-handoff"),
    }

    @staticmethod
    def journey(fare="fare", subject=""):
        def card(rule, title):
            return {"title": title, "sample": f'<div class="sample ui">{subject} · {title}</div>',
                    "why": "Compare <fees> & fares.", "rule": rule}

        return {"title": f"Review <costs> {subject}", "lead": "Choose a fare.",
                "steps": [card(fare, "Fare"), card("fees", "Fees"), card("total", "Total")],
                "risk": "The total must include fees.", "question": "Which price comes first?",
                "options": [card(fare, "Fare first"), card("fees", "Fees first")],
                "choice": "Lead with fares for repeat buyers.", "check": "Check <total> & reverse if missed."}

    @staticmethod
    def screen(domain):
        return {"id": "semantics", "title": "Read <status>", "lead": "Review fare & fees.",
                "sample": f'<div class="sample ui"><span class="ui-tag status">{domain} · Priced</span>'
                          '<span class="ui-action">Pay</span></div>',
                "why": "Priced isn’t a <button>.", "risk": "Two actions? <Pay> or <Priced>?",
                "check": "Ask what <Priced> does & record taps."}

    def pages(self, rules, *, highlights=None, others=None, journeys=None, screens=None, topics=None, evidence=(),
              check_sources=(), without_examples=(), dependencies=None):
        supporting = [dict(self.rule, id="fees", title="List each fee", rule="Show fees.", principles=["review"]),
                      dict(self.rule, id="total", title="Add fees to the total", rule="Include fees.", level="must",
                           principles=["clarity", "review"])]
        if topics is None:
            topics = {"semantics": ("Semantic consistency", (rules[0]["id"], "total"))}
        import views_html
        with (TemporaryDirectory() as folder, patch.object(build, "EXAMPLE_DOMAINS", self.domains),
              patch.object(views_html, "EXAMPLE_DOMAINS", self.domains),
              patch.object(build, "SCREEN_TOPICS", topics),
              patch.object(views_html, "SCREEN_TOPICS", topics),
              patch.object(build, "JOURNEY_CHALLENGES", self.challenges)):
            path = Path(folder)
            (path / "journeys").mkdir()
            (path / "screens").mkdir()
            for domain, sample in self.samples.items():
                if domain not in without_examples:
                    source = path if domain == "rail" else path / domain
                    source.mkdir(exist_ok=True)
                    prices = [dict(sample, id=r["id"]) for r in supporting]
                    prices.extend((others or {}).get(domain, ()))
                    for name, records in (("highlights", (highlights or {}).get(domain, [sample])), ("prices", prices)):
                        if records:
                            (source / f"{name}.yaml").write_text(yaml.safe_dump(records), encoding="utf-8")
                records = (screens or {}).get(domain, [self.screen(domain)])
                if records is not None:
                    (path / "screens" / f"{domain}.yaml").write_text(yaml.safe_dump(records), encoding="utf-8")
            stories = {name: self.journey(rules[0]["id"], name) for names in self.challenges.values() for name in names}
            stories.update(journeys or {})
            for name, journey in stories.items():
                if journey is not None:
                    (path / "journeys" / f"{name}.yaml").write_text(yaml.safe_dump(journey), encoding="utf-8")
            decisions = [{"id": "compare-fares", "priority": "task", "intent": "Compare fares & <fees>.",
                          "symptom": 'The "cheap" fare <grew> & grew.',
                          "remedy": "Put <fees> beside the fare.", "when": "style:utility",
                          "rules": [r["id"] for r in rules if profile_checks.adopted(r)]},
                         {"id": "review-total", "priority": "task", "intent": "Review the total.",
                          "symptom": "The total surprised me.",
                          "remedy": "Show the breakdown before payment.", "rules": [r["id"] for r in supporting]}]
            rules = [*rules, *supporting]
            checks = {"review": {"name": "Review & <try>", "definition": "Compare <fares> before & after.",
                                 "evidence": check_sources}}
            elements = {eid: {"name": eid.title()} for r in rules for eid in r["elements"]}
            return build.view_directories({r["id"]: r for r in rules}, elements, self.principles, decisions,
                                          {e["id"]: e for e in evidence}, checks, dependencies=dependencies,
                                          reference_profile=self.reference_profile, directory=path)

    def render(self, rules, **kwargs):
        return self.pages(rules, **kwargs)["examples.html"]

    def section(self, page, kind, anchor):
        start = f'<section class="{kind}" id="{anchor}"'
        self.assertEqual(page.count(f'id="{anchor}"'), 1, anchor)
        self.assertIn(start, page)
        return page.split(start, 1)[1].split("</section>", 1)[0]

    def test_rule_directory_leads_from_symptom_to_rule_to_its_first_real_example(self):
        shop = dict(self.samples["shop"], variants=[self.peak])
        pages = self.pages([self.rule, dict(self.rule, id="future", status="proposed")],
                           highlights={"rail": [], "shop": [shop]})
        page = pages["rules.html"]
        self.assertIn('id="open-index"', page)
        self.assertIn('src="rules-search.js"', page)
        self.assertNotIn('href="examples.html?find=rules"', page)
        self.assertNotIn('class="rule-filter', page)
        topic_nav = page.split('<nav class="jump-links" aria-label="Rule topics">', 1)[1].split("</nav>", 1)[0]
        self.assertIn('href="#priority-task"', topic_nav)
        topic = page.split('<section class="topic" id="priority-task"', 1)[1].split("</section>", 1)[0]
        # The fragments sit inside a closed disclosure: a link to one opens its goal without a script.
        compare, review = (goal.split("</details>", 1)[0] for goal in topic.split('<details class="goal">')[1:])
        symptom = "The &quot;cheap&quot; fare &lt;grew&gt; &amp; grew."
        self.assertIn(f"<summary>{symptom}</summary>", compare)
        self.assertIn(f'<ul class="site-rows" id="goal-compare-fares" tabindex="-1" aria-label="{symptom}">', compare)
        self.assertNotIn("Compare fares", page)
        self.assertIn('<li id="rule-fare" tabindex="-1" '
                      f'data-symptom="{symptom}"><a href="examples.html#shop-fare">'
                      'Price every &lt;trip&gt; &amp; stop</a> '
                      '<span class="row-meta site-note">Recommended · House rule · Style: utility</span></li>', compare)
        self.assertEqual(compare.count("<a "), 1)
        self.assertIn('id="goal-review-total"', review)
        self.assertLess(review.index('id="rule-fees"'), review.index('id="rule-total"'))
        self.assertIn('<a href="examples.html#total">Add fees to the total</a> '
                      '<span class="row-meta site-note">Required · House rule</span>', review)
        self.assertNotIn('id="rule-future"', page)
        self.assertNotIn("Show fares.", page)
        reader = pages["examples.html"]
        for anchor in ("shop-fare", "fees", "total"):
            self.section(reader, "lesson", anchor)
        # Rail has other lessons first in the document, but this rule opens in the shop.
        self.assertLess(reader.index('class="lesson" id="fees"'), reader.index('class="lesson" id="shop-fare"'))
        self.assertEqual(reader.count(" data-first>"), 1)
        self.assertIn(" data-first", self.section(reader, "lesson", "shop-fare").split(">", 1)[0])
        search_js = pages["rules-search.js"]
        self.assertTrue(search_js.startswith("window.DesignVerifySearchData = "))
        self.assertTrue(search_js.rstrip().endswith(";"))
        data = json.loads(search_js.removeprefix("window.DesignVerifySearchData = ").rstrip().removesuffix(";"))
        self.assertEqual(set(data), {"domains", "goals", "principles", "sources", "rules", "cases"})
        by_id = {item["id"]: item for item in data["rules"]}
        self.assertEqual(set(by_id), {"fare", "fees", "total"})
        self.assertEqual(by_id["fare"]["ex"][0][1], "shop-fare")
        self.assertEqual(by_id["total"]["ex"][0][1], "total")
        self.assertTrue(data["cases"])

    def test_each_case_opens_on_the_failing_step_then_lists_the_rest_in_order(self):
        journeys = {name: self.journey(subject=name) for name in self.domains}
        for domain, journey in journeys.items():
            for i, card in enumerate(journey["steps"]):
                card["sample"] = (f'<div class="sample ui"><svg viewBox="0 0 80 80"><use href="#studio-cover"/></svg>'
                                  f'{domain} step {i} &lt;late&gt;</div>')
        pages = self.pages([self.rule], journeys=journeys)
        cases, reader = pages["cases.html"], pages["examples.html"]
        self.assertEqual(set(pages), {"rules.html", "cases.html", "examples.html",
                                      "references.html", "lean.html", "constitution.html",
                                      "rules-index.json", "rules-search.js"})
        # Drawings bring their shared symbols, and the gradients behind them, exactly once.
        for shared in ('<symbol id="studio-cover"', '<linearGradient id="studio-dusk"'):
            self.assertEqual(cases.count(shared), 1)
        self.assertNotIn('id="shop-mug"', cases)
        for domain, product in self.domains.items():
            key = f"case-{domain}"
            attributes, content = self.section(cases, "case", key).split(">", 1)
            for value in ('tabindex="-1"', f'data-domain="{domain}"', f'aria-labelledby="title-{key}"'):
                self.assertIn(value, attributes)
            step, _, caption = views_html.PRODUCT_CASES[domain]
            title = escape(journeys[domain]["title"])
            prefix = "" if domain == "rail" else f"{domain}-"
            main = f"{prefix}journey"
            band, rest = content.split(f"<h3>More from {product}</h3>")
            self.assertIn(f'<h2 id="title-{key}">{title}</h2>', band)
            figure = band.split(f'<figure class="site-panel" id="{main}" tabindex="-1">', 1)[1].split("</figure>", 1)[0]
            expected_sample = re.sub(
                r'^<div class="sample([^"]*)"',
                r'<div class="sample\1" aria-hidden="true"',
                journeys[domain]["steps"][step]["sample"],
                count=1,
            )
            self.assertIn(expected_sample, figure)
            self.assertEqual(figure.count('class="sample'), 1)
            self.assertIn(caption, figure)
            self.assertIn(f'<a href="examples.html#{main}">All 3 steps: {title}</a>', figure)
            self.section(reader, "journey", main)
            self.assertIn(f'href="../examples/{domain}.html">Practise: {title}</a>', band)
            rows = rest.split("<li")[1:]
            for challenge, stems in self.challenges.items():
                for stem in stems:
                    if stem.partition("-")[0] != domain or stem == domain:
                        continue
                    anchor = main + stem.removeprefix(domain)
                    self.assertEqual(rows.pop(0).strip(),
                                     f'id="{anchor}" tabindex="-1"><a href="examples.html#{anchor}">Review &lt;costs&gt; {stem}</a>'
                                     f' <span class="row-meta site-note">{escape(challenge)}</span></li>')
                    self.section(reader, "journey", anchor)
            self.assertEqual(len(rows), 1)
            self.assertIn(f'<a href="examples.html#{prefix}screen-semantics">Browse 1 {product} screens</a>', rows[0])
            self.section(reader, "screen", prefix + "screen-semantics")
        self.assertNotIn('id="case-mapping"', cases)
        self.assertNotIn('Field mapping', cases)
        self.assertIn('Follow one of four failures', cases)
        self.assertIn('id="public-reports"', cases)
        self.assertIn('Detection', cases)
        self.assertIn('Proposed correction (advisory)', cases)
        for slug, _ in views_html.PUBLIC_SITE_REPORTS:
            self.assertIn(f'href="../web-example/{slug}/report.html"', cases)
        jump_nav = cases.split('<nav class="claims" aria-label="Cases">', 1)[1].split("</nav>", 1)[0]
        for domain, product in self.domains.items():
            self.assertIn(f'<li><a href="#case-{domain}">{escape(product)}</a></li>', jump_nav)
        self.assertIn('<li><a href="#public-reports">Public site reports</a></li>', jump_nav)
        self.assertIn('<footer><a href="../audit.html">Audit a design</a><a href="rules.html">Browse rules</a></footer>', cases)

    def test_public_reports_keep_partial_coverage_and_do_not_infer_a_clean_preview_from_a_delta(self):
        slug, _ = views_html.PUBLIC_SITE_REPORTS[0]
        original = {
            "counts": dict(FAIL=1, REVIEW=0, UNKNOWN=1, complete=False,
                           text_runs=3, text_unmeasured=1, text_skipped=2, targets=4, targets_unmeasured=1),
            "findings": [
                dict(status="FAIL", rule="color-contrast", scheme="light", where="p", ratio=3, limit=4.5,
                     observed="3:1", expected="at least 4.5:1"),
                dict(status="UNKNOWN", rule="color-contrast", observed="page scripts were not run", reason="scripts"),
            ],
            "autofix": {"delta": {"fail_after": 0}},
        }
        with TemporaryDirectory() as folder, patch.object(views_html, "ROOT", Path(folder)):
            site = Path(folder) / "web-example" / slug
            site.mkdir(parents=True)
            (site / "report.html").write_text("<title>Saved capture</title>", encoding="utf-8")

            def gallery():
                (site / "report.json").write_text(json.dumps(original), encoding="utf-8")
                return re.sub(r"<[^>]+>", "", views_html._public_site_reports_section())

            missing = gallery()
            self.assertIn("3/4", missing)  # Exclude skipped text, not the unmeasured run.
            self.assertIn("4/5", missing)
            self.assertNotIn("0 FAIL", missing)
            self.assertRegex(missing, r"(?i)unavailable|not recorded")
            self.assertNotIn("Compare screenshots", missing)

            original["autofix"]["screenshots_differ"] = True
            original["autofix"]["after_report"] = {
                "counts": dict(FAIL=0, REVIEW=0, UNKNOWN=1, complete=False,
                               text_runs=5, text_unmeasured=0, text_skipped=0, targets=6, targets_unmeasured=0),
                "findings": original["findings"][1:],
            }
            reading = dict(scheme="light", where="p", method="flat", ratio=5.5, limit=4.5)
            for other in (dict(reading, scheme="dark"), dict(reading, where="aside")):
                original["autofix"]["remeasured"] = [other]
                self.assertNotIn("Same example", gallery())
            original["autofix"]["remeasured"] = [reading]
            paired = gallery()
            self.assertIn("Same example (light): 5.50:1 in the preview; minimum 4.5:1.", paired)
            self.assertIn("Compare screenshots", paired)
            preview = paired.split("0 FAIL", 1)[1]
            self.assertIn("5/5", preview)
            self.assertIn("6/6", preview)
            self.assertIn("1 UNKNOWN", preview)
            self.assertNotRegex(preview, r"(?i)\b(resolved|passed|fixed)\b")

    def test_public_previews_match_their_embedded_screenshots(self):
        for slug, _ in views_html.PUBLIC_SITE_REPORTS:
            with self.subTest(site=slug):
                site = views_html.ROOT / "web-example" / slug
                report = json.loads((site / "report.json").read_text(encoding="utf-8"))
                html = (site / "report.html").read_text(encoding="utf-8")
                preview = report["autofix"]
                visuals = preview["capture"]["visuals"]
                schemes = {s for r in (report, preview["after_report"]) for s in r["samples"]["initial"]["text"]}
                self.assertEqual(visuals.keys(), schemes)
                self.assertEqual(preview["screenshot_mime"], "image/webp")
                self.assertEqual(visuals["light"]["before"]["size"], preview["screenshot_size"])
                self.assertEqual(visuals["light"]["after"]["size"], preview["after_screenshot_size"])

                images = {}
                for image in re.finditer(r'<img src="data:image/webp;base64,([^"]+)" alt="([^"]+)"', html):
                    encoded, label = image.groups()
                    scheme = "dark" if "dark" in label.lower() else "light"
                    side = "after" if label.lower().startswith(("after", "preview")) else "before"
                    self.assertNotIn((scheme, side), images, "A shared screenshot should appear only once")
                    raw = b64decode(encoded, validate=True)
                    self.assertEqual(raw[8:12], b"WEBP")
                    size = ci_report._image_dimensions(encoded, (0, 0))
                    self.assertGreater(min(size), 0)
                    images[scheme, side] = dict(size=list(size), sha256=sha256(raw).hexdigest())

                for scheme, pair in visuals.items():
                    before, after = pair["before"], pair["after"]
                    self.assertEqual(images.pop((scheme, "before")), before)
                    changed = before["sha256"] != after["sha256"]
                    if changed:
                        self.assertEqual(images.pop((scheme, "after")), after)
                    else:
                        self.assertEqual(before, after)
                        self.assertEqual(pair["different_pixels"], 0)
                    if scheme == "light":
                        self.assertIs(preview["screenshots_differ"], changed)
                        self.assertEqual('role="slider"' in html, changed)
                    overlap = math.prod(map(min, zip(before["size"], after["size"])))
                    self.assertEqual(pair["compared_pixels"], overlap)
                    count = pair["different_pixels"]
                    self.assertIs(type(count), int)
                    self.assertTrue(0 <= count <= overlap)
                    self.assertIn(f"{count:,} of {overlap:,} shared pixels differ", html)
                self.assertFalse(images)

    def test_public_previews_track_contrast_at_the_original_run_and_theme(self):
        def check_reading(row):
            self.assertIn(row["method"], ("flat", "pixel"))
            self.assertTrue(1 <= row["ratio"] <= 21)
            self.assertTrue(1 < row["limit"] <= 21)

        for slug, _ in views_html.PUBLIC_SITE_REPORTS:
            with self.subTest(site=slug):
                site = views_html.ROOT / "web-example" / slug
                report = json.loads((site / "report.json").read_text(encoding="utf-8"))
                html = (site / "report.html").read_text(encoding="utf-8")
                preview = report["autofix"]
                faults = {(r["scheme"], r["where"]): r for r in report["findings"]
                          if r["rule"] == "color-contrast" and r["status"] == "FAIL"
                          and ("ratio" in r or "min_ratio" in r)}
                final = {}
                for row in preview["remeasured"]:
                    key = row["scheme"], row["where"]
                    self.assertNotIn(key, final)
                    check_reading(row)
                    if key not in faults:  # Identical flat readings share the original light finding.
                        self.assertEqual(row["scheme"], "dark")
                        self.assertIn("ratio", faults["light", row["where"]])
                    final[key] = {k: row[k] for k in ("ratio", "limit", "method")}
                self.assertEqual(html.count("After ratio unavailable."), len(faults.keys() - final.keys()))

                capture = preview["capture"]
                samples = capture["contrast_samples"]
                self.assertCountEqual((s["scheme"] for s in samples), capture["visuals"])
                for sample in samples:
                    key = sample["scheme"], sample["where"]
                    before, after = sample["before"], sample["after"]
                    check_reading(before)
                    for fault in faults.values():
                        if fault["scheme"] == sample["scheme"]:
                            ratio = fault.get("ratio", fault.get("min_ratio"))
                            self.assertLessEqual(before["ratio"] * fault["limit"], ratio * before["limit"])
                    if after is None:
                        self.assertIn("Preview: unavailable", html)
                        self.assertNotIn(key, final)
                    else:
                        check_reading(after)
                    if before["ratio"] < before["limit"]:
                        fault = faults.get(key) or faults["light", sample["where"]]
                        self.assertEqual(before["ratio"], fault.get("ratio", fault.get("min_ratio")))
                        self.assertEqual(before["limit"], fault["limit"])
                        self.assertEqual(after, final.get(key))

    def test_public_previews_show_observed_keyboard_and_action_outcomes(self):
        for slug, _ in views_html.PUBLIC_SITE_REPORTS:
            site = views_html.ROOT / "web-example" / slug
            report = json.loads((site / "report.json").read_text(encoding="utf-8"))
            html = (site / "report.html").read_text(encoding="utf-8")
            for side in ("before", "after"):
                with self.subTest(site=slug, side=side):
                    behavior = report["autofix"]["capture"]["behavior"][side]
                    tab = behavior["tab"]
                    self.assertIsNotNone(tab, "Tab observation unavailable")
                    self.assertTrue(tab["steps"], tab["stop"])
                    label = "Before" if side == "before" else "Preview"
                    self.assertIn(f'{label}: {len(tab["steps"])} stops ({tab["stop"]})', html)
                    for step in tab["steps"]:
                        self.assertTrue(step["tag"])
                        self.assertRegex(step["path"], r"^[1-9]\d*(?:\.[1-9]\d*)*$")
                        self.assertIsInstance(step["in_view"], bool)
                        state = "box in view" if step["in_view"] else "box not visible in viewport"
                        self.assertIn(f'{step["tag"]} · {step["path"]}</code> · {state}', html)
                    if slug == "sqlite":
                        search = behavior["sqlite_search"]
                        self.assertIsNotNone(search, "Search observation unavailable")
                        for field in ("panel_visible", "field_visible", "focused"):
                            self.assertIs(search["before"][field], False, field)
                            self.assertIs(search["after"][field], True, field)
                        self.assertIn("panel visible, field visible, focused", html)
                    if slug == "ai-slop-demo":
                        action = behavior["anchor"]
                        self.assertIsNotNone(action, "Link activation unavailable")
                        self.assertTrue(action["fragment"].startswith("#"))
                        self.assertIsInstance(action["targeted"], bool)
                        self.assertIsInstance(action["in_view"], bool)

    def test_an_unknown_symbol_in_a_drawing_cannot_ship_blank(self):
        journey = self.journey(subject="rail")
        journey["steps"][0]["sample"] = '<div class="sample ui"><svg><use href="#gone"/></svg></div>'
        with self.assertRaisesRegex(ValueError, "missing shared symbol gone"):
            self.pages([self.rule], journeys={"rail": journey})

    def test_every_page_has_the_same_menu_and_marks_where_it_is(self):
        pages = self.pages([self.rule])
        menus = {
            "rules": ("rules", "page"),
            "cases": ("cases", "page"),
            "examples": ("rules", "location"),
            "constitution": ("constitution", "page"),
            "references": ("constitution", "location"),
            "lean": ("constitution", "location"),
        }
        for name, (current, kind) in menus.items():
            page = pages[f"{name}.html"]
            with self.subTest(page=name):
                nav = page.split('<nav class="site-links" aria-label="Main">', 1)[1].split("</nav>", 1)[0]
                links = re.findall(r'<a (?:class="([^"]+)" )?href="([^"]+)"(?: aria-current="(\w+)")?>([^<]+)</a>', nav)
                marks = {"rules": "", "cases": "", "constitution": "", current: kind}
                self.assertEqual(links, [
                    ("", "../audit.html", "", "Audit"), ("", "rules.html", marks["rules"], "Rules"),
                    ("", "cases.html", marks["cases"], "Cases"),
                    ("", "constitution.html", marks["constitution"], "Reference"),
                    ("site-source", "https://github.com/OpsiClear-Web/DesignVerify", "", "GitHub")])
                self.assertIn('href="../index.html"', page)
        for name in ("constitution", "references", "lean"):
            with self.subTest(subnav=name):
                page = pages[f"{name}.html"]
                sub = page.split('<nav class="sub-nav" aria-label="Reference sections">', 1)[1].split("</nav>", 1)[0]
                self.assertEqual(sub.count('aria-current="page"'), 1)
                self.assertIn(f'href="{name}.html" aria-current="page"', sub)
        for name in ("rules", "cases"):
            page = pages[f"{name}.html"]
            self.assertIn('href="#main">Skip to content</a>', page)
            self.assertIn('<main id="main" tabindex="-1">', page)
            # The content never waits for a script file.
            self.assertNotIn("<script src=", page.split("</main>", 1)[0])

    def test_practice_links_reach_a_page_that_names_the_same_task(self):
        examples = catalog.ROOT / "examples"
        self.assertEqual(views_html.PRODUCT_CASES.keys(), views_html.EXAMPLE_DOMAINS.keys())
        for domain, (step, *_) in views_html.PRODUCT_CASES.items():
            journey = catalog.load(catalog.ROOT / f"tools/illustrations/journeys/{domain}.yaml")
            self.assertIn(f"<h1>{journey['title']}</h1>", (examples / f"{domain}.html").read_text(encoding="utf-8"))
            # The Cases page outlines the one block that reports the failure.
            self.assertEqual(journey["steps"][step]["sample"].count("ui-bad"), 1)
        for target, _ in build._CONTINUATIONS.values():
            page = target.partition("#")[0]
            if page:
                self.assertTrue((examples / page).is_file(), page)

    def test_guide_uses_only_named_demo_tokens_even_with_css_in_an_extra_name(self):
        self.reference_profile = {"motion": {"duration_ms": {"quick": 12.5, "x:</style>": 0},
                                             "easing": {"enter": "linear", "exit": "step-end"}}}
        page = self.render([self.rule])
        self.assertIn("--motion-quick: 12.5ms;", page)
        self.assertIn("--motion-enter: linear;", page)
        self.assertIn("--motion-exit: step-end;", page)
        self.assertNotIn("x:</style>", page)

    def test_guide_rejects_missing_or_unsafe_reference_tokens_with_their_path(self):
        motion = self.reference_profile["motion"]
        for scale, tokens, name in (("duration_ms", {"still": 0}, "quick"),
                                    ("duration_ms", {"quick": math.inf}, "quick"),
                                    ("easing", {"exit": "ease"}, "enter"),
                                    ("easing", {"enter": "linear", "exit": "ease;</style>"}, "exit")):
            with self.subTest(scale=scale, tokens=tokens):
                self.reference_profile = {"motion": {**motion, scale: tokens}}
                with self.assertRaisesRegex(ValueError, rf"default\.yaml: (missing )?motion\.{scale}\.{name}"):
                    self.render([self.rule])

    def test_adopted_rules_need_a_real_example_somewhere_and_only_one_primary_per_product(self):
        extra = dict(self.rule, id="route")
        with self.assertRaisesRegex(ValueError, "missing an example.*route"):
            self.render([self.rule, extra])
        with self.assertRaisesRegex(ValueError, "shop.*fare.*duplicate"):
            self.render([self.rule], others={"shop": [self.samples["shop"]]})
        for rules in ([self.rule], [self.rule, dict(extra, status="proposed")]):
            with self.subTest(rules=rules), self.assertRaisesRegex(ValueError, "rail.*route.*unadopted"):
                self.render(rules, others={"rail": [dict(self.samples["rail"], id="route")]})

    def test_each_product_can_choose_its_own_chapter_opener_but_not_two(self):
        extra = dict(self.rule, id="route")
        route = dict(self.samples["studio"], id="route")
        page = self.render([self.rule, extra], highlights={"studio": [route]},
                           others={"studio": [self.samples["studio"]]})
        self.assertIn('data-domain="studio" href="#studio-route"', page)
        for first, second in (("fare", "fees"), ("studio-route", "studio-fare")):
            self.assertLess(page.index(f'class="lesson" id="{first}"'), page.index(f'class="lesson" id="{second}"'))
        with self.assertRaisesRegex(ValueError, "studio.*duplicate highlight"):
            self.render([self.rule, extra], highlights={"studio": [self.samples["studio"], route]})

    def test_static_product_navigation_offers_a_screen_if_there_are_no_local_examples(self):
        page = self.render([self.rule], without_examples=("rail", "studio"))
        self.assertRegex(page, r'<a id="screen-link"[^>]*href="#screen-semantics"')
        for domain, target in (("rail", "screen-semantics"), ("shop", "shop-fare"), ("studio", "studio-screen-semantics")):
            self.assertIn(f'data-domain="{domain}" href="#{target}"', page)
            self.section(page, "lesson" if domain == "shop" else "screen", target)
        self.assertNotIn('<section class="lesson" id="fare"', page)
        self.assertNotIn('<section class="lesson" id="studio-fare"', page)

    def test_new_reading_order_preserves_shared_bookmarks_and_prefixes_the_first_screen_once(self):
        self.domains = {"studio": self.domains["studio"], **self.domains}
        self.challenges = {**self.challenges, "Failure and recovery": ("studio", "rail", "shop")}
        pages = self.pages([self.rule], highlights={"shop": []})
        reader = pages["examples.html"]
        self.assertRegex(reader, r'<a id="screen-link"[^>]*href="#studio-screen-semantics"')
        self.assertIn('href="#studio-fare">View example<span>Quote the licence</span>', reader)
        self.assertIn('class="example-origin" id="shop-fare"', self.section(reader, "lesson", "fare"))
        shop = self.section(reader, "screen", "shop-screen-semantics")
        self.assertIn('href="#fare">Price every &lt;trip&gt; &amp; stop</a> Recommended · House rule · Style: utility · Rail example</p>', shop)
        cases = pages["cases.html"]
        self.assertLess(cases.index('id="studio-journey"'), cases.index('id="journey"'))

    def test_sparse_rule_preserves_old_fragments_and_links_to_the_first_real_product(self):
        anchors = {"rail": "fare", "shop": "shop-fare", "studio": "studio-fare"}
        for available in (("rail",), ("shop", "studio"), ("studio",)):
            with self.subTest(available=available):
                page = self.render([dict(self.rule, elements=["state"])],
                                   highlights={domain: [] for domain in anchors if domain not in available})
                default = anchors[available[0]]
                retained = self.section(page, "lesson", default)
                # The reader shows a tab only for a product with its own example.
                for domain in available:
                    self.assertIn(' data-kicker="Recommended · House rule · Style: utility" '
                                  f'data-products="{" ".join(available)}"',
                                  self.section(page, "lesson", anchors[domain]).split(">", 1)[0])
                row = page.split('data-goal="compare-fares"', 1)[1].split("</li>", 1)[0]
                self.assertIn(f'href="#{default}">View example<span>{self.samples[available[0]]["title"]}</span>', row)
                self.assertNotIn('class="variants"', retained)
                if len(available) == 1:
                    self.assertNotIn('class="other-products"', retained)
                for domain, anchor in anchors.items():
                    local = domain in available
                    target = anchor if local else default
                    if not local:
                        self.assertEqual(page.count(f'id="{anchor}"'), 1)
                        self.assertIn(f'<span class="example-origin" id="{anchor}"></span>', retained)
                        self.assertNotIn(f'class="lesson" id="{anchor}"', page)
                        self.assertNotIn(f'href="#{anchor}"', page)
                    links = retained.split('<nav class="applications"', 1)[1].split("</nav>", 1)[0]
                    prefix = "" if domain == "rail" else domain + "-"
                    for kind, name, count in (("screen", "screen-semantics", 1), ("journey", "journey", 2)):
                        source = self.section(page, kind, prefix + name)
                        label = "Price every &lt;trip&gt; &amp; stop</a> Recommended · House rule · Style: utility"
                        if not local:
                            label += f" · {self.domains[available[0]]} example"
                        self.assertEqual(source.count(f'href="#{target}">{label}</p>'), count)
                        owner = domain if local else available[0]
                        self.assertEqual(links.count(f'data-for="{owner}" href="#{prefix}{name}"'), 1)

    def test_single_rule_chapter_keeps_all_named_cases_together_and_one_index_row(self):
        shop = dict(self.samples["shop"], variants=[self.peak, self.passholder])
        page = self.render([dict(self.rule, elements=["state"])], highlights={"shop": [shop]})
        anchors = ("shop-fare", "shop-fare--peak-2", "shop-fare--passholder")
        sections = page.split('<section class="lesson" id="')[1:]
        ids = [section.split('"', 1)[0] for section in sections]
        start = ids.index("shop-fare")
        self.assertEqual(ids[start:start + len(anchors)], list(anchors))
        self.assertEqual(page.count('data-goal="compare-fares"'), 1)
        rail = self.section(page, "lesson", "fare")
        self.assertNotIn('class="variants"', rail)
        # The rule has one list of the places that show it. The reader leaves out what doesn't suit the example.
        self.assertEqual(page.count('href="#shop-fare--peak-2"'), 1 + len(anchors))
        products, wider = rail.split('<div class="other-products">', 1)[1].split("</div>", 1)
        for heading in ("Whole screens", "Journeys"):
            self.assertIn(f"<h3>{heading}</h3>", wider)
        for product, prefix in (("rail", ""), ("shop", "shop-"), ("studio", "studio-")):
            for name in ("screen-semantics", "journey"):
                self.assertEqual(wider.count(f'data-for="{product}" href="#{prefix}{name}"'), 1)
        for anchor in ("fare", "studio-fare"):
            self.assertEqual(products.count(f'href="#{anchor}"'), 1)
        for anchor, record in zip(anchors, (shop, self.peak, self.passholder)):
            self.assertIn(f'data-domain="shop" href="#{anchor}"', products)
            lesson = self.section(page, "lesson", anchor)
            for value in ('data-domain="shop"', 'data-rule="fare"', 'data-element="state"',
                          f'aria-labelledby="{anchor}-title"', f'id="{anchor}-title"', record["do"], record["avoid"],
                          record["why"], record["risk"], 'href="#basis-fare"'):
                self.assertIn(value, lesson)
            if "key" in record:
                self.assertIn(f'data-variant="{record["key"]}"', lesson)
            else:
                self.assertNotIn("data-variant=", lesson)
            nav = lesson.split('<nav class="variants"', 1)[1].split("</nav>", 1)[0]
            self.assertEqual(nav.count('aria-current="page"'), 1)
            self.assertRegex(nav, rf'<a (?=[^>]*href="#{anchor}")(?=[^>]*aria-current="page")')
            self.assertIn('aria-label="Examples for this rule"', nav)
            for sibling in anchors:
                self.assertEqual(nav.count(f'href="#{sibling}"'), 1)
            self.assertEqual(rail.count(f'href="#{anchor}"'), 1)
        peak = self.section(page, "lesson", "shop-fare--peak-2")
        escaped = "Show &quot;peak&quot; &amp; &lt;base&gt; fares"
        self.assertIn(f">{escaped}</h2>", peak)
        self.assertIn("Compare &lt;two&gt; departures.", peak)
        self.assertIn(f"Online shop · {escaped}", rail)
        self.assertNotIn(self.peak["title"], page)

    def test_variant_keys_fields_and_artwork_must_be_publishable(self):
        shop = self.samples["shop"]
        incomplete = {k: v for k, v in self.peak.items() if k != "risk"}
        unnamed = {k: v for k, v in self.peak.items() if k != "key"}
        bad_keys = ("", "Peak", "two trips", "café", "-early", "late-", "two--trips", "title", "fare-title", 7)
        for variants in (None, [], self.peak, [None], [incomplete], [unnamed], [dict(self.peak, id="fare")],
                         [dict(self.peak, variants=[self.passholder])], [dict(self.peak, lead=" ")],
                         [dict(self.peak, do='<div class="sample">Unclosed')],
                         [dict(self.peak, avoid=self.peak["do"] + "\n")],
                         *([dict(self.peak, key=key)] for key in bad_keys)):
            with self.subTest(variants=variants), self.assertRaisesRegex(ValueError, "shop.*fare.*variant"):
                self.render([self.rule], highlights={"shop": [dict(shop, variants=variants)]})

    def test_variants_cannot_reuse_keys_titles_anchors_or_comparisons(self):
        shop = self.samples["shop"]
        for variants, error in (([self.peak, dict(self.passholder, key=self.peak["key"])], "duplicate variant key"),
                                ([dict(self.peak, title=" PRICE   the item ")], "duplicate title"),
                                ([dict(self.peak, do=shop["avoid"], avoid=shop["do"] + "\n")], "duplicate Do and Avoid")):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, f"shop.*fare.*{error}"):
                self.render([self.rule], highlights={"shop": [dict(shop, variants=variants)]})
        primary = dict(shop, variants=[self.peak])
        duplicate = dict(self.passholder, do=self.peak["do"].replace("·", "\n ·"), avoid=self.peak["avoid"])
        for variant, error in ((duplicate, "duplicate Do and Avoid.*shop"),
                               (dict(self.passholder, title=self.peak["title"]), "duplicate title")):
            with self.subTest(error=error), self.assertRaisesRegex(ValueError, f"studio.*fare.*{error}"):
                studio = dict(self.samples["studio"], variants=[variant])
                self.render([self.rule], highlights={"shop": [primary], "studio": [studio]})
        collision = dict(self.rule, id="fare--peak-2")
        with self.assertRaisesRegex(ValueError, "duplicate anchor"):
            self.render([self.rule, collision], highlights={"shop": [primary]},
                        others={"shop": [dict(shop, id=collision["id"])]})

    def test_new_captions_and_reformatted_markup_cannot_hide_a_copied_pair(self):
        shop = self.samples["shop"]
        copy = dict(self.samples["studio"], do=shop["do"].replace("<b>", "\n  <b>"),
                    avoid=shop["avoid"] + "\n")
        with self.assertRaisesRegex(ValueError, "studio.*fare.*duplicate.*shop"):
            self.render([self.rule], highlights={"studio": [copy]})

    def test_incomplete_or_broken_comparisons_cannot_ship(self):
        sample = self.samples["shop"]
        incomplete = dict(sample)
        del incomplete["why"]
        for record in (incomplete, dict(sample, lead="  "), dict(sample, title={"en": "Price"}),
                       dict(sample, do='<div class="sample"></div>'),
                       dict(sample, do='<div class="sample"></div>' + sample["do"]),
                       dict(sample, avoid='<div class="sample"><b>Dune mug</div>'),
                       dict(sample, avoid=sample["do"] + "\n")):
            with self.subTest(record=record), self.assertRaisesRegex(ValueError, "shop.*fare"):
                self.render([self.rule], highlights={"shop": [record]})

    def test_screen_sets_must_be_complete_distinct_and_well_formed(self):
        screen = self.screen("shop")
        copy = self.screen("rail")["sample"].replace("<span", "\n  <span")
        for invalid in (None, [], screen, [screen, screen], [dict(screen, id="unknown")],
                        [dict(screen, sample=copy)], [dict(screen, check=" ")], [dict(screen, risk=False)],
                        [dict(screen, rules=["fare"])], [dict(screen, sample='<div class="sample ui">Broken')]):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, r"shop\.yaml"):
                self.render([self.rule], screens={"shop": invalid})
        topics = {"semantics": ("Semantic consistency", ("fare", "total")), "unity": ("Unity", ("fare", "fees"))}
        with self.assertRaisesRegex(ValueError, r"rail\.yaml.*missing.*unity"):
            self.render([self.rule], topics=topics)

    def test_screen_cues_must_apply_to_distinct_visible_elements_of_the_right_kind(self):
        screen = self.screen("rail")
        sample = screen["sample"]
        for markup in (sample.replace("ui-tag status", 'ui-tag" title="status'),
                       sample.replace("ui-tag status", "status"), sample.replace("ui-tag status", "ui-tag update"),
                       sample.replace("ui-tag status", "ui-tag status candidate"),
                       sample.replace("rail · Priced", " "), sample.replace("ui-action", "ui-secondary"),
                       sample.replace("ui-action", 'ui-action" id="pay'), sample.replace("ui-action", 'ui-action" hidden="hidden'),
                       sample.replace("ui-tag status", 'ui-tag" class="ui-tag status')):
            with self.subTest(markup=markup), self.assertRaisesRegex(ValueError, "semantics sample"):
                self.render([self.rule], screens={"rail": [dict(screen, sample=markup)]})

    def test_a_narrow_layout_cue_cannot_change_both_layouts(self):
        commands = '<span class="ui-action">Pay</span><span class="ui-secondary">Edit</span>'
        sample = (f'<div class="sample ui"><div class="compact-view"><div>Wide {commands}</div>'
                  f'<div>Narrow {commands}</div></div></div>')
        screen = dict(self.screen("rail"), id="variation", sample=sample)
        with self.assertRaisesRegex(ValueError, r"variation sample.*compact-view"):
            self.render([self.rule], screens={"rail": [screen]}, topics={"variation": ("Variation", ("fare", "total"))})

    def test_screen_rules_must_be_distinct_and_adopted_and_principles_must_resolve(self):
        retired = dict(self.rule, id="old", status="proposed")
        for rid in ("missing", "old", "fare"):
            topics = {"semantics": ("Semantic consistency", ("fare", rid))}
            with self.subTest(rid=rid), self.assertRaisesRegex(ValueError, r"rail\.yaml.*(unadopted|distinct)"):
                self.render([self.rule, retired], topics=topics)
        with self.assertRaisesRegex(ValueError, "fare.*unknown.*orphan"):
            self.render([dict(self.rule, principles=["orphan"])])

    def test_screens_share_one_drawing_and_trace_only_the_relevant_rules_and_questions(self):
        page = self.render([self.rule])
        for domain, prefix in (("rail", ""), ("shop", "shop-"), ("studio", "studio-")):
            anchor = prefix + "screen-semantics"
            section = page.split(f'<section class="screen" id="{anchor}"', 1)[1].split("</section>", 1)[0]
            for value in (f'data-domain="{domain}" data-screen="semantics"', f'aria-labelledby="{anchor}-title"',
                          '<span class="topic">Semantic consistency</span>', "Read &lt;status&gt;", "Review fare &amp; fees.",
                          "Priced isn’t a &lt;button&gt;.", "Two actions? &lt;Pay&gt; or &lt;Priced&gt;?",
                          "Ask what &lt;Priced&gt; does &amp; record taps.",
                          f'href="#{prefix}fare">Price every &lt;trip&gt; &amp; stop</a> Recommended · House rule · Style: utility</p>',
                          f'href="#{prefix}total">Add fees to the total</a> Required · House rule</p>',
                          "Clarity &amp; &lt;costs&gt;", "Can people find &lt;fares&gt; &amp; fees?", "Does the total match?"):
                self.assertIn(value, section)
            for side in ("do", "avoid"):
                figure = section.split(f'<figure class="{side}">', 1)[1].split("</figure>", 1)[0]
                self.assertIn(self.screen(domain)["sample"], figure)
            for pid in ("clarity", "review"):
                self.assertEqual(section.count(f'class="principle" href="references.html#principle-{pid}"'), 1)
            self.assertNotIn("principle-unused", section)

    def test_unlisted_missing_and_repeated_journeys_are_rejected(self):
        with self.assertRaisesRegex(ValueError, r"rail-discovery\.yaml.*unexpected"):
            self.render([self.rule], journeys={"rail-discovery": self.journey(subject="rail-discovery")})
        with self.assertRaisesRegex(ValueError, r"shop-discovery\.yaml"):
            self.render([self.rule], journeys={"shop-discovery": None})
        self.challenges = {**self.challenges, "Exploration": ("shop-discovery",)}
        with self.assertRaisesRegex(ValueError, r"shop-discovery\.yaml.*duplicate"):
            self.render([self.rule])

    def test_journey_titles_must_be_distinct_across_products_and_challenges(self):
        clash = dict(self.journey(subject="rail"), title="  REVIEW   <Costs> shop-discovery ")
        with self.assertRaisesRegex(ValueError, r"rail\.yaml.*duplicate journey title"):
            self.render([self.rule], journeys={"rail": clash})

    def test_each_journey_must_have_its_own_story_and_illustrations(self):
        original = self.journey(subject="shop")
        copied = dict(original, title="Renamed story")
        copied["steps"][0]["sample"] += "\n"
        for invalid in (None, copied, dict(self.journey(subject="new"), title=original["title"])):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, r"shop-handoff\.yaml"):
                self.render([self.rule], journeys={"shop-handoff": invalid})

    def test_journey_requires_complete_cards_and_distinct_illustrations(self):
        story = self.journey()
        first, second = story["options"]
        copy = first["sample"].replace("Fare first", "\n Fare   first ")
        for invalid in (None, [story], dict(story, check=" "), dict(story, extra="unexpected"),
                        dict(story, steps=story["steps"][:2]), dict(story, options=[first]),
                        dict(story, options=[first, dict(second, why=None)]),
                        dict(story, options=[first, dict(second, sample='<div class="sample ui">Unclosed')]),
                        dict(story, options=[first, dict(second, sample='<div class="sample ui"><button>Pay</button></div>')]),
                        dict(story, options=[first, dict(second, sample=copy)])):
            with self.subTest(invalid=invalid), self.assertRaisesRegex(ValueError, r"shop\.yaml"):
                self.render([self.rule], journeys={"shop": invalid})

    def test_journey_rules_must_be_live_distinct_and_negotiable_only_in_options(self):
        extra = dict(self.rule, id="route")
        others = {domain: [dict(sample, id="route")] for domain, sample in self.samples.items()}
        rules = [self.rule, extra, dict(self.rule, id="old", status="proposed")]
        for group, rid, error in (("steps", "unknown", "unadopted"), ("options", "old", "unadopted"),
                                  ("steps", "fare", "duplicate"), ("options", "fare", "duplicate"),
                                  ("steps", "route", "must"), ("options", "total", "should")):
            story = self.journey()
            story[group][-1]["rule"] = rid
            with self.subTest(group=group, rid=rid), self.assertRaisesRegex(ValueError, rf"studio\.yaml.*{group}.*{error}"):
                self.render(rules, others=others, journeys={"studio": story})

    def test_reader_shows_each_story_once_in_challenge_order_with_its_product(self):
        page = self.render([self.rule])
        expected = (
            ("Discovery &amp; &lt;exploration&gt;", (("shop-discovery", "shop-journey-discovery", "Online shop"),)),
            ("Failure and recovery", (("rail", "journey", "Rail"), ("shop", "shop-journey", "Online shop"),
                                      ("studio", "studio-journey", "Audio studio"))),
            ("Handoff", (("rail-handoff", "journey-handoff", "Rail"), ("shop-handoff", "shop-journey-handoff", "Online shop"),
                         ("studio-handoff", "studio-journey-handoff", "Audio studio"))),
        )
        sections = page.split('<section class="journey" id="')[1:]
        self.assertEqual(len(sections), 7)
        for label, entries in expected:
            for name, anchor, product in entries:
                story = sections.pop(0).split("</section>", 1)[0]
                self.assertTrue(story.startswith(f'{anchor}" data-domain="{name.partition("-")[0]}"'))
                products = " ".join(other.partition("-")[0] for other, *_ in entries)
                self.assertIn(f' data-kicker="Journeys" data-products="{products}"', story.split(">", 1)[0])
                self.assertIn(f'<h2 id="{anchor}-title" tabindex="-1">Review &lt;costs&gt; {name}</h2>', story)
                self.assertIn(f'Journeys · <span class="product">{product}</span> · <span class="topic">{label}</span>', story)

    def test_sentences_keep_ids_whole_and_numbers_with_their_units(self):
        for text, shown in (("Wait 400 ms, or 1.5 s.", "Wait 400\u00a0ms, or 1.5\u00a0s."),
                            ("Try 44 × 44 CSS px at 20 km/h.", "Try 44 × 44\u00a0CSS\u00a0px at 20\u00a0km/h."),
                            ("Platform 4 moves; track 8 stays.", "Platform 4 moves; track 8 stays."),
                            ("Copy JP-KYO-0742.", 'Copy <span class="code">JP-KYO-0742</span>.')):
            self.assertEqual(build._prose({"lead": text}, "lead"), shown)

    def test_journeys_escape_prose_and_link_to_their_own_lessons(self):
        journeys = {name: self.journey(subject=name) for names in self.challenges.values() for name in names}
        for journey in journeys.values():
            journey["steps"][0]["title"] = 'Fare "now" & <later>'
        page = self.render([self.rule], journeys=journeys)
        for name in journeys:
            domain, _, suffix = name.partition("-")
            prefix = "" if domain == "rail" else domain + "-"
            anchor = prefix + "journey" + ("-" + suffix if suffix else "")
            story = page.split(f'<section class="journey" id="{anchor}"', 1)[1].split("</section>", 1)[0]
            for value in ("Review &lt;costs&gt;", "Compare &lt;fees&gt; &amp; fares.",
                          "Check &lt;total&gt; &amp; reverse if missed.", f'<div class="sample ui">{name} · Fare first</div>'):
                self.assertIn(value, story)
            self.assertRegex(story, r'<summary aria-label="Related rule[^"]*Fare &quot;now&quot; &amp; &lt;later&gt;"')
            first = story.split('<details class="journey-source">', 1)[1].split("</details>", 1)[0]
            self.assertIn('href="references.html#principle-clarity">Clarity &amp; &lt;costs&gt;</a>', first)
            self.assertIn("Can people find &lt;fares&gt; &amp; fees?", first)
            self.assertNotIn("principle-review", first)
            for rid, title, level, count in (("total", "Add fees to the total", "Required", 1), ("fees", "List each fee", "Recommended", 2),
                                             ("fare", "Price every &lt;trip&gt; &amp; stop", "Recommended", 2)):
                self.assertEqual(story.count(f'href="#{prefix}{rid}">{title}</a> {level} · House rule'), count)

    def test_each_domain_has_its_own_comparison_but_the_rule_is_indexed_once(self):
        page = self.render([self.rule])
        self.assertEqual(page.count('data-goal="compare-fares"'), 1)
        row = page.split('data-goal="compare-fares"', 1)[1].split("</li>", 1)[0]
        self.assertLess(row.index("<p>Price every &lt;trip&gt; &amp; stop</p>"), row.index("<code>fare</code>"))
        self.assertIn('href="#fare">View example<span>Show the price</span>', row)
        for domain, sample in self.samples.items():
            anchor = "fare" if domain == "rail" else f"{domain}-fare"
            lesson = page.split(f'<section class="lesson" id="{anchor}"', 1)[1].split("</section>", 1)[0]
            for value in (f'data-domain="{domain}"', 'data-rule="fare"', f'aria-labelledby="{anchor}-title"',
                          f'id="{anchor}-title"', 'href="rules.html#rule-fare"', sample["title"], sample["do"], sample["avoid"]):
                self.assertIn(value, lesson)
            self.assertLess(lesson.index(sample["risk"]), lesson.index('class="references"'))

    def test_unmodelled_rules_keep_their_method_and_remedy_without_borrowing_a_proof(self):
        plain = {key: value for key, value in self.rule.items() if key not in ("model", "proofs")}
        page = self.render([plain])
        lesson = self.section(page, "lesson", "fare")
        for value in ("<summary>Fix, reasons and sources</summary>", "Compare fares &amp; &lt;fees&gt;.",
                      "Put &lt;fees&gt; beside the fare.", 'href="references.html#check-review"',
                      'href="references.html#principle-clarity"',
                      "Count visible fares / listed trips.", "House rule"):
            self.assertIn(value, lesson)
        self.assertNotIn('class="model"', lesson)
        self.assertNotIn("#lean-", lesson)
        fees = self.section(page, "lesson", "fees")
        self.assertIn("Model conclusion:", fees)
        self.assertIn("Computed by Python:", fees)
        self.assertIn('href="lean.html#lean-projection_exact"', fees)
        self.assertIn("Lean, a program that checks proofs, didn’t run in this build.", fees)
        self.assertNotIn("Proved in Lean", fees)
        self.assertNotIn("Supporting lemmas:", fees)

    def test_a_reader_near_its_size_limit_stops_the_build(self):
        self.assertEqual(build._light("ab", limit=2), "ab")
        with self.assertRaisesRegex(ValueError, r"examples\.html has 1,204 bytes, 204 more than it may have \(1,000\)"):
            build._light("é" * 602, limit=1000)

    def test_exact_policy_precedes_the_conditional_model_and_its_source_links(self):
        model = {"via": "release", "claim": "Missing <fare> & fee answers count as misses.", "assumes": "Known <fees>.",
                 "computed": "Compare <answers> & keys.", "open": "Check <legibility> & order."}
        rule = dict(self.rule, rule="Show <total> & fees.", model=model, proofs=["trial_accounting_exact", "trial_null_misses"])
        dependencies = {"trial_accounting_exact": ("partition_exact",), "trial_null_misses": (),
                        "partition_exact": (), "projection_exact": ()}
        pages = self.pages([rule], dependencies=dependencies)
        page, lean_page = pages["examples.html"], pages["lean.html"]
        positions = formal.theorem_lines()
        for name in (*rule["proofs"], "partition_exact"):
            self.assertEqual(lean_page.count(f'id="lean-{name}"'), 1)
            self.assertIn(f'data-location="DesignVerify.lean:{positions[name]}">theorem {name} ', lean_page)
        self.assertIn("0 &lt; minPeople ∧ minPeople ≤ minAttempts", lean_page)
        self.assertNotIn('href="../DesignVerify.lean', lean_page)
        refs_page = pages["references.html"]
        self.assertIn("Compare &lt;fares&gt; before &amp; after.", refs_page)
        self.assertIn("Ask people to name the &lt;fee&gt;.", refs_page)
        # Every example names the rule and its level. The rule, its test and what backs it up are in the page once, a link away.
        visible, details = self.section(page, "lesson", "fare").split('<details class="basis">')
        details = details.split("</details>")[0]
        self.assertEqual(page.count('id="basis-fare"'), 1)
        self.assertEqual(page.count(details), 1)
        for prefix in ("", "shop-", "studio-"):
            lesson = self.section(page, "lesson", f"{prefix}fare")
            if prefix:
                self.assertIn('<a class="basis-link" href="#basis-fare">The rule, its test and its sources</a>', lesson)
            self.assertIn('</h2><p class="rule-title">Price every &lt;trip&gt; &amp; stop</p><p class="site-lead">', lesson)
            self.assertIn('<p class="basis-meta site-kicker">Recommended · House rule · Style: utility</p>', lesson)
            self.assertIn('<div class="rule-details" id="basis-fare"><p class="rule-statement">Show &lt;total&gt; &amp; fees.</p>', visible)
            self.assertNotIn('<button class="rule"', visible)
            self.assertIn("Compare fares &amp; &lt;fees&gt;.", visible)
            self.assertIn('<p class="verification"><strong>How to test:</strong> <a href="references.html#check-review">Review &amp; &lt;try&gt;</a>: '
                          'Count visible fares / listed trips.</p>', visible)
            self.assertNotIn("Release proof:", details)
            for value in ("<summary>Fix, reasons and sources</summary>", '<button class="rule" type="button" data-rule="fare">',
                          'href="references.html#principle-clarity">Clarity &amp; &lt;costs&gt;</a>', "Put &lt;fees&gt; beside the fare."):
                self.assertIn(value, details)
            body = details.split('<div class="model">', 1)[1].split("</details>", 1)[0]
            for value in ("Model conclusion:", "Missing &lt;fare&gt; &amp; fee answers count as misses.",
                          "Assumptions:", "Known &lt;fees&gt;.", "Computed by Python:", "Compare &lt;answers&gt; &amp; keys.",
                          "Still to observe:", "Check &lt;legibility&gt; &amp; order.",
                          "Measured study:", "Proved in Lean, a program that checks proofs:", "does not verify the product"):
                self.assertIn(value, body)
            self.assertNotIn("didn’t run in this build", body)
            first, last = rule["proofs"]
            start = body.index(f'href="lean.html#lean-{first}">{first}</a>')
            end = body.index(f'href="lean.html#lean-{last}">{last}</a>')
            support = 'href="lean.html#lean-partition_exact">partition_exact</a>'
            self.assertIn("Supporting lemmas:", body[start:end])
            self.assertIn(support, body[start:end])
            self.assertNotIn(support, body[end:])
            self.assertNotIn("none in the public index", body)

    def test_lesson_index_and_journey_distinguish_local_extensions_from_pending_sources(self):
        study = dict(id="fare-study", kind="empirical", claim="People read <b>totals</b>.",
                     scope="Only <trains> & buses.", cite="See [Fare & <fee>](https://example.org/a?x=1&b=2), "
                     "[p. 3, Fig. 4](https://doi.org/10.1234/fare(2)#fig4): “Compare <prices>.”")
        pending = dict(id="other", kind="standard", claim='<img src="bad">', verify="Check <revision>.",
                       cite="[Bad](javascript:alert(1)); [Old](http://example.org); [Broken](https:///missing); "
                       '[Unsafe](https://example.org/a" onclick="bad)')
        rule = dict(self.rule, chosen=True, evidence=["other", "fare-study"], metric="Count <fare> & <fee>.")
        pages = self.pages([rule], evidence=[study, pending])
        page, refs = pages["examples.html"], pages["references.html"]
        label = "Study + Local choice + Unverified"
        self.assertNotIn('href="javascript:', refs)
        self.assertNotIn('<img src="bad">', refs)
        self.assertNotIn("<b>totals</b>", refs)
        self.assertEqual(refs.count('<a href="https://'), 2)
        self.assertEqual(refs.count('id="evidence-fare-study"'), 1)
        study = refs.split('id="evidence-fare-study"', 1)[1].split("</article>", 1)[0]
        for value in ("People read &lt;b&gt;totals&lt;/b&gt;.", "Only &lt;trains&gt; &amp; buses.",
                      'See <a href="https://example.org/a?x=1&amp;b=2" rel="noreferrer">Fare &amp; &lt;fee&gt;</a>, '
                      '<a href="https://doi.org/10.1234/fare(2)#fig4" rel="noreferrer">p. 3, Fig. 4</a>: '
                      '“Compare &lt;prices&gt;.”'):
            self.assertIn(value, study)
        pending = refs.split('id="evidence-other"', 1)[1].split("</article>", 1)[0]
        for value in ("Check &lt;revision&gt;.", "[Bad](javascript:alert(1)); [Old](http://example.org); [Broken](https:///missing)",
                      "[Unsafe](https://example.org/a&quot; onclick=&quot;bad)",
                      "&lt;img src=&quot;bad&quot;&gt;", "not counted as support"):
            self.assertIn(value, pending)
        index = page.split('<ul id="rule-list">', 1)[1].split("</ul>", 1)[0]
        self.assertIn(f'<strong>Recommended</strong> · Style: utility</span><span class="source-kind site-kicker">{label}</span>', index)
        lesson = self.section(page, "lesson", "fare")
        self.assertIn("Count &lt;fare&gt; &amp; &lt;fee&gt;.", lesson.split('<details class="basis">')[0])
        details = lesson.split('<details class="basis">', 1)[1].split("</details>", 1)[0]
        for value in (f'<span class="source-kind site-kicker">{label}</span>', "Study: observations from research.",
                      "a value or extension goes beyond", "Unverified: ",
                      'Rule sources:', 'href="references.html#evidence-fare-study">See Fare &amp; &lt;fee&gt;</a>',
                      'href="references.html#evidence-other">Bad</a> (verify)'):
            self.assertIn(value, details)

    def test_each_example_says_where_it_is_among_those_that_next_steps_through(self):
        shop = dict(self.samples["shop"], variants=[self.peak])
        page = self.render([self.rule], highlights={"shop": [shop]})
        index = page.split('<ul id="rule-list">', 1)[1].split("</ul>", 1)[0]
        rules = re.findall(r"<code>([^<]+)</code>", index)
        cases = {"fare": ("shop-fare", "shop-fare--peak-2")}
        order = [anchor for rid in rules for anchor in cases.get(rid, (f"shop-{rid}",))]
        for n, anchor in enumerate(order, 1):
            self.assertIn(f'data-place="Example {n} of {len(order)}"', self.section(page, "lesson", anchor).split(">", 1)[0])
        for kind, anchor, place in (("screen", "shop-screen-semantics", "1 of 1"), ("journey", "shop-journey-discovery", "1 of 3"),
                                    ("journey", "shop-journey", "2 of 3")):
            self.assertIn(f'data-place="{place}"', self.section(page, kind, anchor).split(">", 1)[0])

    def test_unusual_words_in_a_rule_are_explained_beside_it(self):
        page = self.render([dict(self.rule, rule="Keep size_px above 0.2 / x_height.", metric="Record the x_height.")])
        lesson = self.section(page, "lesson", "fare").split('<details class="basis">')[0]
        self.assertIn('<strong>size_px</strong>: the text’s font size in CSS px', lesson)
        self.assertEqual(lesson.count("<strong>x_height</strong>: "), 1)
        self.assertNotIn("x_height_sans", lesson)
        self.assertNotIn("<strong>UI</strong>", lesson)
        self.assertNotIn("<strong>profile</strong>", lesson)
        page = self.render([dict(self.rule, rule="Leave 24 CSS px & a gap.",
                                 model=dict(self.rule["model"], open="Check the profile’s 8 px step."))])
        lesson = self.section(page, "lesson", "fare")
        self.assertIn("Leave 24\u00a0CSS\u00a0px &amp; a gap.", lesson)
        self.assertIn("<strong>profile</strong>: ", lesson)

    def test_no_placeholder_or_unmarked_foreign_word_reaches_the_page(self):
        with self.assertRaisesRegex(ValueError, r"unfilled placeholder \{fare\}"):
            self.render([self.rule], highlights={"shop": [dict(self.samples["shop"], why="It costs {fare}.")]})
        plain, marked = '<div class="sample ui"><b>切符</b></div>', '<div class="sample ui"><b lang="ja">切符</b></div>'
        with self.assertRaisesRegex(ValueError, "foreign text without lang: 切符"):
            self.render([self.rule], highlights={"shop": [dict(self.samples["shop"], do=plain)]})
        with self.assertRaisesRegex(ValueError, "no drawing names the language of 切符"):
            self.render([self.rule], highlights={"shop": [dict(self.samples["shop"], why="It says 切符.")]})
        page = self.render([self.rule], highlights={"shop": [dict(self.samples["shop"], do=marked, why="It says 切符.")]})
        self.assertIn('It says <span lang="ja">切符</span>.', self.section(page, "lesson", "shop-fare"))

    def test_references_distinguish_derivations_from_design_principles(self):
        source = dict(kind="principle", claim="Angle varies with distance.", cite="Geometry")
        page = views_html._references_page({}, {"clarity": self.principles["clarity"]}, {"visual-angle": source})
        options = {label: key for key, label in re.findall(r'<option value="([^"]*)">([^<]+)</option>', page)}
        self.assertNotEqual(options["Principles"], options["Derivation"])
        for section, label, anchor in (("ref-principles", "Principles", "principle-clarity"),
                                       ("ref-sources", "Derivation", "evidence-visual-angle")):
            group = page.split(f'id="{section}"', 1)[1].split("</details>", 1)[0]
            self.assertEqual(re.findall(r'data-kind="([^"]+)"', group), [options[label]])
            self.assertIn(f'id="{anchor}"', group)

    def test_shared_check_and_diagnostic_sources_are_navigable_but_not_rule_support(self):
        self.principles = {**self.principles, "review": {
            "name": "Review", "definition": "Does the total match?",
            "measure": dict(name="Matching share", formula="Matches / all <fares>.", statistic="proportion",
                            input="layout", grade="heuristic", assumes="Known <fees>.", limits="Not a test of recall.",
                            threshold=1, threshold_basis="Local & exact.", evidence=["shared"]),
        }}
        source = dict(id="shared", kind="empirical", claim="A shared observation.", scope="One route.",
                      cite="[Study](https://example.org/fees)")
        pages = self.pages([dict(self.rule, principles=["review"])], evidence=[source], check_sources=["shared"])
        page, refs = pages["examples.html"], pages["references.html"]
        for key in ("check-review", "principle-review", "evidence-shared"):
            self.assertEqual(refs.count(f'id="{key}"'), 1)
        for key, label in (("check-review", "Check sources"), ("principle-review", "Diagnostic sources")):
            reference = refs.split(f'id="{key}"', 1)[1].split("</article>", 1)[0]
            self.assertIn(label, reference)
            self.assertIn('href="#evidence-shared">Study</a>', reference)
        for value in ("Matches / all &lt;fares&gt;.", "Known &lt;fees&gt;.", "Not a test of recall.",
                      "1. Local &amp; exact.", "A shared observation.", "One route.", 'href="https://example.org/fees"'):
            self.assertEqual(refs.count(value), 1)
        lesson = page.split('<section class="lesson" id="fare"', 1)[1].split("</section>", 1)[0]
        self.assertIn('<span class="source-kind site-kicker">House rule</span>', lesson)
        self.assertNotIn("evidence-shared", lesson)
        self.assertNotIn("Rule sources:", lesson)

    def test_required_house_rule_and_explicit_reasoning_do_not_inherit_sources(self):
        page = self.render([dict(self.rule, tag="principle", why="Total = fare + <fees>.")])
        fare = page.split('<section class="lesson" id="fare"', 1)[1].split("</section>", 1)[0]
        self.assertIn('<span class="source-kind site-kicker">Derivation</span>', fare)
        self.assertIn("Total = fare + &lt;fees&gt;.", fare)
        total = page.split('<section class="lesson" id="total"', 1)[1].split("</section>", 1)[0]
        self.assertIn('<p class="basis-meta site-kicker">Required · House rule · Universal</p>', total)
        self.assertIn('<span class="source-kind site-kicker">House rule</span>', total)
        self.assertIn("without a cited source or derivation", total)

    def test_reserved_characters_survive_as_text_and_only_samples_render_markup(self):
        rid = 'fare"&<>'
        rule = dict(self.rule, id=rid, rule='Use "A" & <B>.')
        highlights = {domain: [dict(sample, id=rid)] for domain, sample in self.samples.items()}
        sample = highlights["rail"][0]
        sample.update(title="Kyoto & Nara", lead="<Tokyo>", why="<Fare>", risk="<Price>")
        page = self.render([rule], highlights=highlights)
        for value in ('id="fare&quot;&amp;&lt;&gt;"', 'href="#fare&quot;&amp;&lt;&gt;"',
                      'id="shop-fare&quot;&amp;&lt;&gt;"', 'aria-labelledby="studio-fare&quot;&amp;&lt;&gt;-title"',
                      'data-rule="fare&quot;&amp;&lt;&gt;"',
                      '<option value="compare-fares" data-symptom="The &quot;cheap&quot; fare &lt;grew&gt; &amp; grew.">'
                      'Compare fares &amp; &lt;fees&gt;.</option>',
                      'data-goal="compare-fares"',
                      'Use &quot;A&quot; &amp; &lt;B&gt;.', "Kyoto &amp; Nara", "&lt;Tokyo&gt;",
                      "&lt;Fare&gt;", "&lt;Price&gt;", sample["do"], sample["avoid"]):
            self.assertIn(value, page)


class LookTests(unittest.TestCase):
    def test_every_look_leads_to_its_claim_own_rules_and_general_rules(self):
        from decisions import load_decisions, load_looks, owners

        (_, elements, principles, evidence, checks, rules), proof_lines, profile = catalog._catalog("default")
        decisions = load_decisions(catalog.GRAPH / "decisions.yaml", rules)
        looks = load_looks(catalog.GRAPH / "looks.yaml", decisions, evidence)
        pages = build.view_directories(rules, elements, principles, decisions, evidence, checks, looks=looks,
                                       reference_profile=profile, proof_lines=proof_lines)
        rulebook = build.view_rules(rules, elements, principles, owners(decisions), evidence, checks, proof_lines, looks=looks)
        page = pages["rules.html"]
        lessons = dict(re.findall(r'<section class="lesson" id="([^"]+)"[^>]* data-rule="([^"]+)"', pages["examples.html"]))
        # The intro offers each look once, and its link opens that look's audit without a script.
        claims = page.split('<div class="claims">', 1)[1].split("</div>", 1)[0]
        self.assertEqual(re.findall(r'<a href="#look-([^"]+)">([^<]+)</a>', claims),
                         [(look["id"], escape(look["name"])) for look in looks])
        for look in looks:
            with self.subTest(look=look["id"]):
                own = [rid for goal in decisions if goal.get("when") == f"look:{look['id']}" for rid in goal["rules"]]
                self.assertIn(look["claim"], own)
                expected = [look["claim"], *(rid for rid in own if rid != look["claim"]), *look["watch"]]
                target = f'id="look-{look["id"]}"'
                self.assertEqual(page.count(target), 1)
                before, after = page.split(target)
                self.assertGreater(before.rfind('<details class="look">'), before.rfind("</details>"))
                audit = after.split("</details>", 1)[0]
                rows = re.findall(r'<li><a href="examples\.html#([^"]+)">([^<]+)</a>', audit)
                self.assertEqual([lessons[anchor] for anchor, _ in rows], expected)
                self.assertEqual([title for _, title in rows], [escape(rules[rid]["title"]) for rid in expected])
                chapter = rulebook.split(f'<a {target}></a>', 1)[1].split("\n#", 1)[0]
                self.assertEqual(re.findall(r"\]\(rules\.md#rule-([^)]+)\)", chapter), expected)
                for rid in expected:
                    self.assertEqual(rulebook.count(f'<a id="rule-{rid}"></a>'), 1)
                for field in ("means", "beware"):
                    self.assertIn(escape(look[field]), audit)
                    self.assertIn(escape(look[field], quote=False), chapter)
        # A rule without an outside source says so wherever its level is shown. A derivation is our own reasoning.
        levels = [(lessons[anchor], level) for anchor, level in re.findall(
            r'<a href="examples\.html#([^"]+)">[^<]+</a> <span class="row-meta site-note">(Re[^<]+)</span>', page)]
        levels += re.findall(r'data-rule="([^"]+)"[^>]* data-kicker="(Re[^"]+)"', pages["examples.html"])
        self.assertEqual({rid for rid, _ in levels}, {rid for rid, r in rules.items() if profile_checks.adopted(r)})
        for rid, level in levels:
            outside = any(evidence[ref]["kind"] != "principle" for ref in rules[rid].get("evidence", ()))
            self.assertNotEqual("House rule" in level or "Derivation" in level, outside, (rid, level))


class GraphTests(unittest.TestCase):
    alignment = {
        "id": "alignment", "name": "Alignment", "definition": "Shared edges.",
        "review": "Compare peer label baselines.",
    }

    def test_only_explicit_unmeasured_principles_can_use_review(self):
        def errors(principle):
            return catalog.validate({}, {}, {principle["id"]: principle}, {}, {}, {}, {})

        unity = {"id": "unity", "name": "Unity", "definition": "Coherent views."}
        review = "Compare heading styles across views."
        self.assertEqual(errors(dict(unity, review=review)), [])
        for invalid in (unity, dict(unity, review=" "), dict(unity, review=review, measure=None),
                        dict(unity, id="proximity", review=review), dict(self.alignment, measure={}),
                        dict(self.alignment, uses=["alignment"])):
            with self.subTest(invalid=invalid):
                self.assertTrue(errors(invalid))

    def test_malformed_tagged_scalars_report_the_type_and_location(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "profile.yaml"
            for kind, value in (("bool", "maybe"), ("int", "''"), ("timestamp", "bad"), ("float", "oops")):
                with self.subTest(kind=kind):
                    path.write_text(f"targets:\n  pointer_min: !!{kind} {value}\n", encoding="utf-8")
                    with self.assertRaises(yaml.YAMLError) as error:
                        catalog.load(path)
                    self.assertIn(kind, str(error.exception))
                    self.assertIn("line 2", str(error.exception))

    def test_duplicate_nested_key_cannot_overwrite_a_limit(self):
        with TemporaryDirectory() as folder:
            path = Path(folder) / "profile.yaml"
            path.write_text("targets:\n  pointer_min: 16\n  pointer_min: 32\n", encoding="utf-8")
            with self.assertRaises(yaml.YAMLError):
                catalog.load(path)

    rule = {"id": "align", "title": "Line up <peer> labels", "rule": "Align labels.", "level": "should", "check": "review",
            "elements": ["type"], "principles": ["alignment"], "metric": "Record baseline offsets in CSS px."}
    elements = {"type": {"id": "type", "name": "Type", "definition": "Text."}}
    checks = {"review": {"id": "review", "name": "Review", "definition": "Compare edges."}}
    study = {"id": "scan", "kind": "empirical", "claim": "Readers compared 2 columns.",
             "scope": "Only paired columns.", "cite": "Reading study."}

    def rule_errors(self, rules, evidence=()):
        return catalog.validate(rules, self.elements, {"alignment": self.alignment},
                              {e["id"]: e for e in evidence}, self.checks, {}, formal.theorem_lines())

    def test_require_a_measurement_plan_on_adoption_and_reject_blank_proposals(self):
        rule = dict(self.rule)
        del rule["metric"]
        self.assertEqual(self.rule_errors({"align": dict(rule, status="proposed")}), [])
        for invalid in (rule, dict(rule, metric=None), dict(rule, metric=3),
                        dict(rule, status="proposed", metric="  ")):
            with self.subTest(rule=invalid):
                self.assertIn("metric", " ".join(self.rule_errors({"align": invalid})))

    def test_adopted_rules_need_a_distinct_title_and_proposals_may_wait(self):
        untitled = {key: value for key, value in self.rule.items() if key != "title"}
        proposal = dict(untitled, id="next", status="proposed")
        self.assertEqual(self.rule_errors({"align": self.rule, "next": proposal}), [])
        self.assertEqual(self.rule_errors({"next": dict(proposal, title="Line up captions")}), [])
        for invalid in (untitled, dict(self.rule, title=" "), dict(self.rule, title=3), dict(proposal, title=None)):
            with self.subTest(rule=invalid):
                self.assertIn("title", " ".join(self.rule_errors({invalid["id"]: invalid})))
        for status in ("adopted", "proposed"):
            with self.subTest(status=status):
                clash = dict(self.rule, id="next", status=status, title=" line up  <PEER> labels")
                self.assertIn("next: duplicate title from align",
                              self.rule_errors({"align": self.rule, "next": clash}))

    def test_studies_and_heuristics_need_scope_even_when_flagged(self):
        for kind in ("empirical", "heuristic"):
            source = dict(self.study, kind=kind, verify="Check edition.")
            del source["scope"]
            for invalid in (source, dict(source, scope=" "), dict(source, scope=False)):
                with self.subTest(source=invalid):
                    self.assertIn("scope", " ".join(self.rule_errors({}, [invalid])))
            self.assertEqual(self.rule_errors({}, [dict(source, scope="Paired columns only.")]), [])

    def test_proof_links_need_distinct_public_theorems_and_cannot_justify_a_number(self):
        rid = "space-proximity-ratio"
        model = dict(via="model", claim="The shorter gap stays shorter.",
                     assumes="Bounded endpoint errors and enough separation.", open="Inspect the actual gaps.")
        rule = dict(self.rule, id=rid,
                    proofs=["proximity_robust", "gutter_anisotropy_robust", "edge_center_conflict"], model=model)
        self.assertEqual(self.rule_errors({rid: rule}), [])
        local = dict(rule, rule="Align 2 labels.")
        self.assertIn("chosen: true", " ".join(self.rule_errors({rid: local})))
        for invalid in (None, [], "proximity_robust", [{}], ["proximity_robust"] * 2, ["share"], ["gap_sums"],
                        ["DesignVerify.proximity_robust"], ["proximity_robust\n"], ["share_bounds"]):
            with self.subTest(proofs=invalid):
                self.assertIn("proofs", " ".join(self.rule_errors({rid: dict(rule, proofs=invalid)})))
        abstract = dict(rule, model=dict(model, computed="Check the product gaps."))
        self.assertIn("computed", " ".join(self.rule_errors({rid: abstract})))

    def test_adopted_models_need_scope_and_the_specific_trace_theorem(self):
        rid = "type-flush-left"
        model = dict(via="range", claim="Offsets lie within bounds.", assumes="CSS px.", open="Confirm legibility.")
        plain = dict(self.rule, id=rid)
        rule = dict(plain, model=model, proofs=["sample_range_exact"])
        for status in ("adopted", "proposed"):
            with self.subTest(status=status):
                self.assertEqual(self.rule_errors({rid: dict(rule, status=status)}), [])
                for orphan, missing in (({"proofs": rule["proofs"]}, "model"), ({"model": model}, "proofs")):
                    errors = self.rule_errors({rid: dict(plain, status=status, **orphan)})
                    self.assertIn(missing, " ".join(errors))
                mismatch = dict(rule, status=status, proofs=["share_bounds"])
                self.assertIn("sample_range_exact", " ".join(self.rule_errors({rid: mismatch})))
        for invalid in (None, [], dict(model, via=[]), dict(model, via="ranges"), dict(model, via="trials"),
                        dict(model, claim=" "), dict(model, assumes=False), dict(model, result=True),
                        dict(model, open=""), {k: v for k, v in model.items() if k != "open"}, dict(model, computed=" ")):
            with self.subTest(model=invalid):
                self.assertIn("model", " ".join(self.rule_errors({rid: dict(rule, model=invalid)})))

    def test_authors_cannot_override_bindings_or_switch_to_another_valid_trace(self):
        from model_checks import bind_models

        rid = "type-flush-left"
        plain = dict(self.rule, id=rid)
        model = dict(via="range", claim="Offsets lie within bounds.", assumes="CSS px.", open="Check glyph positions.")
        raw = dict(plain, model=model)
        bind_models({rid: raw})
        self.assertEqual(raw["proofs"], ["sample_range_exact"])
        self.assertEqual(self.rule_errors({rid: raw}), [])
        # Even an otherwise correct binding cannot be injected as YAML.
        with self.assertRaisesRegex(ValueError, "proofs"):
            bind_models({rid: dict(plain, model=model, proofs=["sample_range_exact"])})
        for key, candidate in ((rid, plain), ("unreviewed", dict(raw, id="unreviewed")),
                               (rid, dict(raw, model=dict(model, via="projection"), proofs=["projection_exact"]))):
            with self.subTest(candidate=candidate):
                self.assertTrue(model_checks.validate_models({key: candidate}, formal.theorem_lines()))
                unbound = {k: v for k, v in candidate.items() if k != "proofs"}
                with self.assertRaises(ValueError):
                    bind_models({key: unbound})

    def test_catalogue_keeps_support_out_of_conclusions_and_timing_logic_out_of_the_range_lemma(self):
        *_, rules = catalog.catalog("default")
        rid = "state-target-size"
        targets = rules[rid]
        roots = targets["proofs"]
        self.assertCountEqual(roots, ["target_minimum_exact", "target_row_witness", "target_row_conflict"])
        lines = formal.theorem_lines()
        for proofs in ([*roots, "share_bounds"], [*roots, "feasible_size_conflict"],
                       [name for name in roots if name != "target_row_conflict"]):
            with self.subTest(proofs=proofs):
                errors = model_checks.validate_models({rid: dict(targets, proofs=proofs)}, lines)
                self.assertIn("proofs", " ".join(errors))

        limits = rules["time-limits"]
        self.assertEqual(limits["proofs"], ["sample_range_exact"])
        model = limits["model"]
        for key in ("extensions", "extend_s"):
            self.assertIn(f"{LIMITS[key]:g}", model["computed"])
            self.assertNotIn(f"{LIMITS[key]:g}", model["claim"])
        for field in ("claim", "assumes", "open", "computed"):
            with self.subTest(field=field):
                bad = dict(limits, model={**model, field: "Use {unknown_limit}."})
                errors = model_checks.validate_models({"time-limits": bad}, lines)
                self.assertIn("placeholder", " ".join(errors))
        missing = dict(limits, model={k: v for k, v in model.items() if k != "computed"})
        self.assertTrue(model_checks.validate_models({"time-limits": missing}, lines))

    goal = {"id": "scan-row", "priority": "clarity", "when": "platform:mobile", "rules": ["align"],
            "intent": "Read across a row", "remedy": "Use a shared baseline."}

    def test_conditional_model_stays_with_its_rule_not_unmodelled_neighbours(self):
        model = dict(via="range", claim="Offsets lie within bounds.", assumes="A | B cohorts.",
                     open="Observe <label> recognition.")
        rid = "type-flush-left"
        align = dict(self.rule, id=rid, model=model, proofs=["sample_range_exact"])
        future = dict(id="future", rule="Align captions.", status="proposed", elements=["type"],
                      principles=["alignment"], tag="principle", why="Equal offsets put captions on the same row.")
        rules = {rid: align, "gap": dict(self.rule, id="gap"), "future": future}
        goal = dict(self.goal, rules=[rid, "gap"])
        catalogue = build.view_rules(rules, self.elements, {"alignment": self.alignment},
                                     {rid: goal, "gap": goal}, {}, self.checks, formal.theorem_lines())
        modelled, rest = catalogue.split('id="rule-gap"')
        neighbour, proposal = rest.split('id="rule-future"')
        for value in ("Model conclusion:", model["claim"], "Assumptions:", model["assumes"], "Computed by Python:",
                      "Still to observe:", "Observe &lt;label&gt; recognition.", "Lean not checked in this build."):
            self.assertIn(value, modelled)
        self.assertNotIn("Supporting lemmas:", modelled)
        self.assertNotIn("Proved in Lean", modelled)
        location = formal.theorem_lines()["sample_range_exact"]
        self.assertIn(f"[sample_range_exact](../DesignVerify.lean#L{location})", modelled)
        self.assertNotIn("DesignVerify.lean", rest)
        self.assertIn("`gap` · Line up &lt;peer&gt; labels · should", neighbour)
        self.assertIn(self.rule["metric"], neighbour)
        self.assertIn(self.goal["intent"], neighbour)
        self.assertIn(self.goal["remedy"], neighbour)
        self.assertIn("`future` · Proposed", proposal)
        self.assertIn(future["why"], proposal)
        self.assertNotIn(self.goal["remedy"], proposal)
        self.assertNotIn("Universal", proposal)

    def test_markdown_distinguishes_a_principal_theorem_from_its_use_in_another_proof(self):
        rid = "shape-edge-direction"
        sound, reverse = "directed_route_sound", "directed_route_reversal"
        model = dict(via="graph", claim="Routes meet the endpoints and cannot be reversed.",
                     assumes="Disjoint endpoint boundaries.", computed="Check <turns> & endpoints.",
                     open="Observe arrow direction.")
        rule = dict(self.rule, id=rid, model=model, proofs=[sound, reverse])
        lines = formal.theorem_lines()
        catalogue = build.view_rules({rid: rule}, self.elements, {"alignment": self.alignment},
                                     {rid: dict(self.goal, rules=[rid])}, {}, self.checks, lines,
                                     dependencies={sound: (), reverse: (sound,)})
        before, after = catalogue.split(f"[{reverse}](../DesignVerify.lean#L{lines[reverse]})")
        link = f"[{sound}](../DesignVerify.lean#L{lines[sound]})"
        self.assertIn("Proved in Lean:", before)
        self.assertIn(link, before)
        self.assertIn("Supporting lemmas: none in the public index.", before)
        self.assertIn("Supporting lemmas:", after)
        self.assertIn(link, after)
        self.assertIn("Check &lt;turns&gt; &amp; endpoints.", before)
        self.assertIn(model["open"], catalogue)
        self.assertNotIn("Lean not checked", catalogue)

    def test_unconfirmed_goal_and_unverified_source_remain_open_in_explanation(self):
        from decisions import owners, select
        from rulebook import describe

        goal = dict(self.goal, when="style:editorial")
        selected = owners(select({}, [goal]))
        pending = dict(self.study, verify="Which edition?")
        evidence = {"scan": pending, "protocol": dict(self.study, id="protocol", kind="standard")}
        checks = {"review": dict(self.checks["review"], evidence=["protocol"])}
        entry = describe(dict(self.rule, evidence=["scan"]), selected["align"], evidence, checks)
        self.assertIn("Style: editorial", entry["applicability"])
        self.assertIn("conditional", entry["applicability"])
        self.assertIn("context.style", entry["applicability"])
        self.assertEqual(entry["basis"], "Unverified")
        self.assertEqual(entry["evidence"], [pending])
        self.assertIn(self.rule["metric"], entry["verification"])
        self.assertNotIn("model", entry)
        self.assertNotIn("proofs", entry)

    def test_all_grades_require_explicit_assumptions(self):
        measure = dict(name="coverage", formula="Covered / supplied.", input="layout", statistic="proportion",
                       limits="Not an interface verdict.", threshold=None, evidence=["scan"])
        for grade in ("grounded", "formal", "heuristic"):
            def errors(**extra):
                principle = dict(id="contrast", name="Contrast", definition="Distinct pairs.",
                                 measure=dict(measure, grade=grade, **extra))
                return catalog.validate({}, {}, {"contrast": principle}, {"scan": self.study}, {}, {}, {})

            with self.subTest(grade=grade):
                self.assertIn("assumes", " ".join(errors()))
                self.assertIn("assumes", " ".join(errors(assumes=" ")))
                self.assertEqual(errors(assumes="All applicable pairs are supplied."), [])

    def test_study_numbers_and_pending_standards_cannot_justify_policy_limits(self):
        guide = dict(self.study, id="guide", kind="heuristic")
        standard = dict(self.study, id="spec", kind="standard", claim="Use 2 columns.")
        for sources in ([self.study], [guide], [self.study, guide], [self.study, dict(standard, verify="Edition?")]):
            with self.subTest(sources=sources):
                rule = dict(self.rule, rule="Use 2 columns.", evidence=[s["id"] for s in sources])
                self.assertIn("chosen: true", " ".join(self.rule_errors({"align": rule}, sources)))
                self.assertEqual(self.rule_errors({"align": dict(rule, chosen=True)}, sources), [])
        rule = dict(self.rule, rule="Use 2 columns.", evidence=["spec"])
        self.assertEqual(self.rule_errors({"align": rule}, [standard]), [])
        rule = dict(self.rule, rule="Centre at width / 2.", tag="principle", why="The halves have equal widths.")
        self.assertEqual(self.rule_errors({"align": rule}), [])

    def test_unverified_sources_stay_visible_but_confer_no_basis(self):
        pending = {"scan": dict(self.study, verify="Check sample.")}
        rule = dict(self.rule, evidence=["scan"])
        self.assertEqual(rulebook.basis(rule, pending), "Unverified")
        self.assertEqual(rulebook.basis(dict(rule, chosen=True), pending), "Local choice + Unverified")
        self.assertEqual(rulebook.basis(dict(self.rule, chosen=True), {}), "House rule")

    def test_markdown_links_each_rule_and_source_once_even_when_shared_and_flagged(self):
        source = dict(self.study, id="scan.2", verify="Which edition?")
        evidence = {"scan": self.study, "scan.2": source}
        rules = {"align": dict(self.rule, evidence=list(evidence), chosen=True),
                 "next": dict(self.rule, id="next", evidence=["scan.2"], status="proposed")}
        principles = {"alignment": self.alignment}
        by_rule = {"align": self.goal}
        checks = {"review": dict(self.checks["review"], evidence=["scan.2"])}
        catalogue = build.view_rules(rules, self.elements, principles, by_rule, evidence, checks, {})
        register, unused = build.view_evidence(rules, evidence, checks, principles)
        self.assertEqual(unused, [])
        for rid in rules:
            self.assertEqual(catalogue.count(f'id="rule-{rid}"'), 1)
            self.assertIn(f"(rules.md#rule-{rid})", register)
        for eid in evidence:
            self.assertEqual(register.count(f'id="evidence-{eid}"'), 1)
            self.assertIn(f"(evidence.md#evidence-{eid})", catalogue)
        self.assertIn("(rules.md#check-review)", register)
        self.assertEqual(catalogue.count('id="check-review"'), 1)
        self.assertIn("(rules.md#check-review)", catalogue)
        self.assertIn("Check sources: [`scan.2`](evidence.md#evidence-scan.2) **verify**", catalogue)
        self.assertEqual(catalogue.count(self.checks["review"]["definition"]), 1)
        self.assertIn("(principles.md#principle-alignment)", catalogue)
        self.assertIn(self.rule["metric"], catalogue)
        profile = build.view_profile({"name": "test"}, [("REVIEW", "align", "Compare labels.")], rules, evidence, by_rule)
        self.assertIn("(rules.md#rule-align)", profile)
        for page in (catalogue, profile):
            self.assertIn("Study + Local choice + Unverified", page)
            self.assertIn("Platform: mobile", page)
            self.assertIn("evidence.md#evidence-scan.2", page)

    def test_large_catalog_requires_a_measurement_plan_through_the_last_rule(self):
        rules = {rid: dict(self.rule, id=rid, title=f"Align label {rid}") for rid in map(str, range(256))}
        self.assertEqual(self.rule_errors(rules), [])
        last = next(reversed(rules))
        del rules[last]["metric"]
        self.assertIn(f"{last}: metric", "\n".join(self.rule_errors(rules)))

    def test_invalid_status_and_dangling_references_block_adoption(self):
        def errors(candidate):
            return self.rule_errors({"align": candidate})

        rule = self.rule
        self.assertEqual(errors(rule), [])
        for status in ("adpoted", None, False):
            with self.subTest(status=status):
                invalid = dict(rule, status=status)
                self.assertFalse(profile_checks.adopted(invalid))
                self.assertTrue(errors(invalid))
        for field in ("elements", "principles", "evidence", "params", "check"):
            with self.subTest(field=field):
                self.assertTrue(errors({**rule, field: "orphan" if field == "check" else ["orphan"]}))
