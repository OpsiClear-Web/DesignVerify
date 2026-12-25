import json
import os
import subprocess
import sys
import unittest
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from pathlib import Path
from tempfile import TemporaryDirectory

import measure
from policy import LIMITS


class MeasurementCommandTests(unittest.TestCase):
    def command(self, *, status=0, **layouts):
        output = StringIO()
        with TemporaryDirectory() as directory:
            paths = []
            for name, layout in layouts.items():
                path = Path(directory) / f"{name}.json"
                path.write_text(json.dumps(layout), encoding="utf-8")
                paths.append(str(path))
            with redirect_stdout(output), redirect_stderr(output):
                code = measure.main(paths)
        self.assertEqual(code, status, output.getvalue())
        return output.getvalue()

    def test_unequal_repetition_and_nonresponse_have_two_denominators(self):
        rows = [dict(id=key, participant="A", expected=key, observed=key) for key in "abc"]
        rows.append(dict(id="d", participant="B", expected="d", observed=None))
        study = dict(study="labels", trial_plan={"legibility": list("abcd")}, trials={"legibility": rows})
        report = self.command(reading=study)
        self.assertRegex(report, r"0\.75\s+3 of 4 planned trials exact; 0\.50\s+1 of 2 participants all correct")
        self.assertIn("participant Wilson 95% interval 0.09-0.91", report)

        # An explicit nonresponse is a miss. Dropping that row cannot produce a perfect score.
        rows.pop()
        self.assertIn("missing planned observations", self.command(reading=study, status=1))

    def test_rare_hits_and_misses_do_not_collapse_wilson_intervals(self):
        def bounds(note):
            interval = note.split("Wilson 95% interval ")[1].rstrip(")")
            return map(float, interval.split("-"))

        n = 2000
        hit, miss = dict(kind="input", ms=0), dict(kind="input", ms=LIMITS["lag_ms"])
        for k in (0, 1, n - 1, n):
            with self.subTest(hits=k):
                score, note = measure.feedback(dict(events=[hit] * k + [miss] * (n - k)), {})
                self.assertEqual(score, k / n)
                lo, hi = bounds(note)
                self.assertLess(lo, hi)
                self.assertEqual(lo == 0, k == 0)
                self.assertEqual(hi == 1, k == n)
                self.assertTrue(lo <= score <= hi)

        ids = list(map(str, range(n)))
        rows = [dict(id=i, participant=i, expected="A", observed="A" if i == "0" else None) for i in ids]
        study = dict(study="labels", trial_plan={"legibility": ids}, trials={"legibility": rows})
        score, note = measure.legibility(study, {})
        self.assertEqual(score, 1 / n)
        lo, hi = bounds(note)
        self.assertTrue(0 < lo < score < hi < 1)

    def test_redirected_legacy_output_preserves_task_and_rating_coverage(self):
        attempts = [dict(id="a", outcome="failed", ms=0, satisfaction=1),
                    dict(id="b", outcome="failed", ms=None, satisfaction=None),
                    dict(id="c", outcome="unaided", ms=500, satisfaction=5)]
        study = dict(goal="保存", cohort="Editors", window="First minute",
                     planned=["a", "b", "c"], attempts=attempts)
        with TemporaryDirectory() as directory:
            path = Path(directory) / "study.json"
            path.write_text(json.dumps(dict(study="save", experience=study)), encoding="utf-8")
            result = subprocess.run([sys.executable, "-B", measure.__file__, path], capture_output=True,
                                    encoding="cp1252", env=dict(os.environ, PYTHONIOENCODING="cp1252:strict"))
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn(r"\u4fdd\u5b58", result.stdout)
        self.assertIn("failed: 2/3; total elapsed 0 ms (1/2 timed)\n"
                      "      Satisfaction (ratings/assignments): 1/2; 1 unrated; "
                      "frequencies: 1: 1, 2: 0, 3: 0, 4: 0, 5: 0", result.stdout)
        self.assertIn("Satisfaction (ratings/assignments): 2/3; 1 unrated", result.stdout)

    def test_unobserved_assignments_are_neither_zero_time_nor_low_ratings(self):
        row = dict(id="private-slot", outcome="unobserved", ms=None, satisfaction=None)
        study = dict(goal="Clear filters\nPASS", cohort="New editors\x1b[0m", window="First minute",
                     planned=[row["id"]], attempts=[row])
        report = self.command(unknown=dict(study="reset", experience=study))
        self.assertIn("unobserved: 1/1; total elapsed n/a (0/1 timed)\n"
                      "      Satisfaction (ratings/assignments): 0/1; 1 unrated; "
                      "frequencies: 1: 0, 2: 0, 3: 0, 4: 0, 5: 0", report)
        self.assertNotIn("0/0", report)
        self.assertIn("study", self.command(unknown=dict(experience=study), status=1))
        unexpected = dict(study, attempts=[dict(row, id="private-slot-other\nPASS\x1b")])
        error = self.command(unknown=dict(study="reset", experience=unexpected), status=1)
        self.assertIn("planned id", error)
        for forbidden in ("private-slot", "\nPASS", "\x1b"):
            self.assertNotIn(forbidden, report + error)

    def test_experience_rejects_incomplete_or_ambiguous_capture(self):
        row = dict(id="a", outcome="failed", ms=None, satisfaction=None)
        study = dict(goal="Reset", cohort="New editors", window="First minute", planned=["a"], attempts=[row])

        def reject(value):
            with self.subTest(experience=value), self.assertRaises(ValueError):
                measure.experience_summary(dict(study="reset", experience=value))

        for invalid in (None, dict(study, goal=" "), dict(study, cohort=None), dict(study, window=1),
                        dict(study, notes="extra"), dict(study, planned=[]), dict(study, planned=["a", "a"]),
                        dict(study, attempts=[]), dict(study, planned=["a", "b"], attempts=[row, row]),
                        dict(study, attempts=[row, dict(row, id="b")])):
            reject(invalid)
        for invalid in (dict(id="a", outcome="failed", ms=None), dict(id="a", outcome="failed", satisfaction=None),
                        dict(row, participant="name"), dict(row, id="b"), dict(row, outcome="completed"),
                        dict(row, outcome="unobserved", ms=0), dict(row, outcome="unobserved", satisfaction=1)):
            reject(dict(study, attempts=[invalid]))
        for field, values in (("ms", (-1, 0.5, True, float("inf"))), ("satisfaction", (True, 0, 6, 3.0))):
            for value in values:
                reject(dict(study, attempts=[row | {field: value}]))

    def test_frequent_commands_cannot_hide_a_late_input_or_supply_missing_frames(self):
        command = dict(kind="command", outcome="completed", ms=LIMITS["command_ms"])
        mixed = [command] * 200 + [dict(kind="input", ms=LIMITS["lag_ms"])]
        single = [command, dict(command, ms=LIMITS["command_ms"] + 1)]
        report = self.command(mixed={"events": mixed}, single={"events": single})
        self.assertRegex(report, r"mixed\s+<1\.00\s+200 of 201 events on time")
        self.assertIn("command: 200/200; frame: n/a; input: 0/1", report)
        self.assertIn("1 of 2 command events on time; Wilson 95% interval 0.09-0.91", report)
        self.assertEqual(report.count("Wilson 95% interval"), 1)

    def test_a_fast_error_and_an_open_request_are_not_completions(self):
        done = dict(kind="command", outcome="completed", ms=50)
        events = [done, dict(done, outcome="failed"), dict(done, outcome="unfinished"),
                  dict(done, ms=LIMITS["command_ms"] + 1)]
        report = self.command(pay={"events": events}, mixed={"events": [*events, dict(kind="input", ms=1)]})
        self.assertIn("1 of 4 command events on time", report)
        self.assertIn("2 of 5 events on time", report)
        self.assertEqual(report.count("late completions 1, failed 1, unfinished 1"), 2)

    def test_only_valid_css_weights_can_qualify_text_as_bold(self):
        label = dict(x=0, y=0, w=40, h=20, text_px=20, foreground="#888888", background=["#ffffff"])
        bad = dict(items=[dict(label, weight=4000)])
        self.assertIn("weight", self.command(status=1, impossible=bad))
        for weight in (0.999, 1000.001, 4000, True, None, "700", float("inf"), float("nan")):
            layout = dict(items=[dict(label, weight=weight)])
            with self.subTest(weight=weight), self.assertRaisesRegex(ValueError, "weight"):
                measure.contrast(layout, {})
            with self.subTest(weight=weight), self.assertRaisesRegex(ValueError, "weight"):
                measure.inspect_items(layout, None)
        for weight, expected in ((1, 0), (699.9, 0), (700.1, 1), (1000, 1)):
            with self.subTest(weight=weight):
                self.assertEqual(measure.contrast(dict(items=[dict(label, weight=weight)]), {})[0], expected)

    def test_partial_colour_pairs_do_not_earn_full_or_zero_coverage(self):
        box = dict(x=0, y=0, w=10, h=10, background=["#FFFFFF"])
        report = self.command(partial={"items": [dict(box, foreground="#000000"), dict(box, x=20)]})
        self.assertRegex(report, r"partial\s+n/a\s+.*1 of 2 pairs supplied")

    def test_missing_refresh_rate_is_not_a_failed_frame_or_an_exclusion(self):
        events = [dict(kind="frame", ms=1), dict(kind="input", ms=0)]
        score, detail = measure.feedback({"events": events}, {})
        self.assertIsNone(score)
        self.assertIn("frame: n/a", detail)
        self.assertIn("input: 1/1", detail)

    def test_json_flag_emits_structured_results_and_errors(self):
        rows = [dict(id=key, participant="A", expected=key, observed=key) for key in "ab"]
        layout = dict(study="labels", trial_plan={"legibility": ["a", "b"]}, trials={"legibility": rows},
                      events=[dict(kind="input", ms=1)])
        out, err = StringIO(), StringIO()
        with TemporaryDirectory() as directory:
            path = Path(directory) / "sample.json"
            path.write_text(json.dumps(layout), encoding="utf-8")
            with redirect_stdout(out), redirect_stderr(err):
                code = measure.main(["--json", str(path)])
        self.assertEqual(code, 0, err.getvalue())
        payload = json.loads(out.getvalue())
        self.assertTrue(payload["diagnostic"])
        self.assertEqual(payload["measures"]["legibility"]["results"]["sample"]["score"], 1.0)
        self.assertEqual(payload["measures"]["feedback"]["results"]["sample"]["score"], 1.0)

        out, err = StringIO(), StringIO()
        with TemporaryDirectory() as directory:
            bad = Path(directory) / "bad.json"
            bad.write_text("{", encoding="utf-8")
            with redirect_stdout(out), redirect_stderr(err):
                code = measure.main(["--json", str(bad)])
        self.assertEqual(code, 1)
        self.assertEqual(out.getvalue(), "")
        self.assertIn("error", json.loads(err.getvalue()))
