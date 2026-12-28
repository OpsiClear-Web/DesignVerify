import csv
import re
import unittest
from collections import Counter, defaultdict
from contextlib import redirect_stderr, redirect_stdout
from io import StringIO
from itertools import permutations
from pathlib import Path
from tempfile import TemporaryDirectory

import review


CRITERIA = ("diagnosis", "priority", "decision", "two_feasible_options", "rationale",
            "regression_check", "unsupported_intervention")


class ReviewCommandTests(unittest.TestCase):
    def setUp(self):
        temp = TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.study = Path(temp.name) / "private-study"
        self.key = self.study / "key.csv"
        self.scores = self.study / "scores.csv"

    def command(self, action, *options, status=0):
        out, error = StringIO(), StringIO()
        with redirect_stdout(out), redirect_stderr(error):
            code = review.main([action, str(self.study), *options])
        self.assertEqual(code, status, error.getvalue())
        if status:
            self.assertEqual(out.getvalue(), "")
        text = error.getvalue() if status else out.getvalue()
        self.assertNotIn("private-study", text)
        return text

    def read(self, path):
        with path.open(encoding="utf-8", newline="") as stream:
            return list(csv.DictReader(stream))

    def save(self, path, rows):
        with path.open("w", encoding="utf-8", newline="") as stream:
            writer = csv.DictWriter(stream, fieldnames=rows[0])
            writer.writeheader()
            writer.writerows(rows)

    def attempts(self):
        self.command("plan", "--per-group", "6")
        people = {r["code"]: r["group"] for r in self.read(self.key)}
        rows = sorted(self.read(self.scores), key=lambda r: (r["case"], people[r["code"]]))
        self.cells = defaultdict(list)
        for row in rows:
            row.update(finished="unobserved", failure="unobserved", **dict.fromkeys(CRITERIA, "unobserved"))
            self.cells[people[row["code"]], row["case"]].append(row)
        return rows

    def test_complete_order_blocks_blank_blind_pairs_and_no_overwrite(self):
        text = self.command("plan", "--per-group", "12")
        people, rows = self.read(self.key), self.read(self.scores)
        self.assertEqual(tuple(people[0]), ("code", "group", "order"))
        self.assertEqual(tuple(rows[0]), ("code", "case", "seconds", "finished", "failure", *CRITERIA))
        self.assertEqual(Counter((r["group"], r["order"]) for r in people),
                         {(arm, "".join(order)): 2 for arm in ("guide", "no-guide") for order in permutations("ABC")})
        codes = {r["code"] for r in people}
        self.assertEqual(len(codes), 24)
        for code in codes:
            self.assertRegex(code, r"^P[0-9a-f]{12}$")
            self.assertNotIn(code, text)
        self.assertEqual(Counter((r["code"], r["case"]) for r in rows),
                         {(code, case): 1 for code in codes for case in "ABC"})
        self.assertTrue(all(value == "" for r in rows for value in list(r.values())[2:]))
        self.assertIn("finished", self.command("report", status=2))
        self.command("plan", "--per-group", "6", status=2)
        self.assertEqual(self.read(self.key), people)
        self.assertEqual(self.read(self.scores), rows)

    def test_rejects_incomplete_block_sizes_before_creating_any_files(self):
        for options in ((), ("--per-group", "0"), ("--per-group", "-6"), ("--per-group", "7"),
                        ("--per-group", "private-study")):
            with self.subTest(options=options):
                self.assertIn("--per-group", self.command("plan", *options, status=2))
                self.assertFalse(self.study.exists())

    def test_observed_denominators_do_not_mix_cases_arms_or_stopped_attempts(self):
        rows = self.attempts()
        # Sorted by case and arm, not by key order. Everything else remains explicitly missing.
        def finish(row, seconds, **marks):
            row.update(finished="yes", failure="no", seconds=seconds, **dict.fromkeys(CRITERIA, "no"))
            row.update(marks)

        guide_a, guide_c = self.cells["guide", "A"], self.cells["guide", "C"]
        finish(guide_a[0], "0", diagnosis="yes", failure="yes", decision="yes")
        finish(guide_a[1], "21", decision="yes", unsupported_intervention="yes")
        guide_a[2].update(finished="no", failure="yes", seconds="2.5")
        finish(self.cells["no-guide", "A"][0], "14", diagnosis="yes")
        finish(guide_c[0], "1", diagnosis="yes", two_feasible_options="n/a")
        finish(guide_c[1], "3", two_feasible_options="yes", unsupported_intervention="yes")
        finish(self.cells["no-guide", "C"][0], "4", two_feasible_options="n/a")
        self.save(self.scores, rows)
        text = self.command("report")
        self.assertNotIn("0/0", text)
        self.assertNotIn("PASS", text)
        self.assertFalse(any(row["code"] in text for row in rows))
        self.assertIn("false positives", text)

        def table(case):
            section = text.split(f"Case {case}\n")[1].split("\n\n")[0].splitlines()
            self.assertEqual(section[0].split(), ["guide", "no-guide"])
            return {label: (guide, control) for label, guide, control in
                    (re.split(r"  +", line.strip()) for line in section[1:])}

        a, b, c = map(table, "ABC")
        self.assertEqual(a["assigned"], ("6", "6"))
        self.assertEqual(a["finished"], ("2", "1"))
        self.assertEqual(a["unfinished"], ("1", "0"))
        self.assertEqual(a["missing"], ("3", "5"))
        self.assertEqual(a["process failures"], ("2/3", "0/1"))
        self.assertEqual(a["finished seconds"], ("10.5 (n=2)", "14 (n=1)"))
        self.assertEqual(a["unfinished seconds"], ("2.5 (n=1)", "none (n=0)"))
        self.assertEqual(a["diagnosis"], ("1/2 | 4 | 0", "1/1 | 5 | 0"))
        self.assertEqual(a["decision"], ("2/2 | 4 | 0", "0/1 | 5 | 0"))
        self.assertEqual(b["process failures"], ("none", "none"))
        for field in CRITERIA:
            self.assertEqual(b[field], ("none | 6 | 0", "none | 6 | 0"))
        self.assertEqual(c["two_feasible_options"], ("1/1 | 4 | 1", "none | 5 | 1"))
        self.assertEqual(c["unsupported_intervention"], ("1/2 | 4 | 0", "0/1 | 5 | 0"))

    def test_key_requires_unique_codes_and_balanced_valid_assignments(self):
        self.save(self.scores, self.attempts())
        key = self.read(self.key)
        opposite = "no-guide" if key[0]["group"] == "guide" else "guide"
        for change in ({"code": key[1]["code"]}, {"code": "private-study"}, {"group": opposite},
                       {"group": "private-study"}, {"order": "AAB"}):
            with self.subTest(change=change):
                self.save(self.key, [key[0] | change, *key[1:]])
                self.assertIn("key.csv", self.command("report", status=2))

    def test_rejects_missing_duplicate_or_unknown_pairs_and_malformed_csv(self):
        rows = self.attempts()
        for invalid, reason in ((rows[:-1], "missing"), (rows + rows[:1], "duplicate"),
                                ([rows[0] | {"case": "AB"}, *rows[1:]], "case"),
                                ([rows[0] | {"code": "private-study"}, *rows[1:]], "not assigned")):
            with self.subTest(reason=reason):
                self.save(self.scores, invalid)
                self.assertIn(reason, self.command("report", status=2))
        self.save(self.scores, rows)
        original = self.scores.read_bytes()
        for data in (original.replace(b"case,", b"code,"), original + b"short,row\n",
                     original + b'"private-study', original + b"\xff"):
            with self.subTest(size=len(data)):
                self.scores.write_bytes(data)
                self.assertIn("scores.csv", self.command("report", status=2))

    def test_rejects_contradictory_observations_without_echoing_values(self):
        rows = self.attempts()
        missing = rows[0]
        stopped = missing | dict(finished="no", seconds="1", failure="no")
        done = stopped | dict(finished="yes", **dict.fromkeys(CRITERIA, "yes"))
        for base, field, value in ((missing, "finished", "private-study"), (missing, "seconds", "0"),
                                   (missing, "failure", "no"), (missing, "decision", "no"),
                                   (stopped, "diagnosis", "yes"), (stopped, "failure", "unobserved"),
                                   (done, "two_feasible_options", "n/a"), (done, "priority", "unobserved"),
                                   (done, "failure", ""), (done, "rationale", ""),
                                   *((stopped, "seconds", v) for v in ("", "-1", "NaN", "inf", "1e309", "1e-999", "1_0"))):
            with self.subTest(field=field, value=value):
                self.save(self.scores, [base | {field: value}, *rows[1:]])
                self.assertIn(f"scores.csv:2: {field}", self.command("report", status=2))

    def test_split_timing_and_reviewer_csvs_stay_isolated_and_merge_on_report(self):
        parent = self.study.parent
        timing_dir, reviewer_dir = parent / "facilitator", parent / "blind"
        timing_dir.mkdir()
        reviewer_dir.mkdir()
        timing_csv = timing_dir / "timing.csv"
        reviewer_csv = reviewer_dir / "reviewer.csv"

        self.assertIn("together", self.command("plan", "--per-group", "6", "--timing-csv", str(timing_csv), status=2))
        self.assertIn("distinct", self.command("plan", "--per-group", "6", "--timing-csv", str(timing_csv),
                                               "--reviewer-csv", str(timing_csv), status=2))
        self.assertIn("key.csv", self.command("plan", "--per-group", "6", "--timing-csv", str(self.key),
                                              "--reviewer-csv", str(reviewer_csv), status=2))

        self.command("plan", "--per-group", "6", "--timing-csv", str(timing_csv), "--reviewer-csv", str(reviewer_csv))
        self.assertFalse(self.scores.exists())
        t_rows = self.read(timing_csv)
        r_rows = self.read(reviewer_csv)
        self.assertEqual(tuple(t_rows[0]), ("code", "case", "seconds", "finished", "failure"))
        self.assertEqual(tuple(r_rows[0]), ("code", "case", *CRITERIA))

        people = {r["code"]: r["group"] for r in self.read(self.key)}
        for row in t_rows:
            row.update(finished="unobserved", failure="unobserved", seconds="")
        for row in r_rows:
            row.update(dict.fromkeys(CRITERIA, "unobserved"))
        guide_a_code = next(code for code, group in people.items() if group == "guide")
        for row in t_rows:
            if row["code"] == guide_a_code and row["case"] == "A":
                row.update(finished="yes", failure="no", seconds="12.5")
        for row in r_rows:
            if row["code"] == guide_a_code and row["case"] == "A":
                row.update(dict.fromkeys(CRITERIA, "no"), diagnosis="yes")
        self.save(timing_csv, t_rows)
        self.save(reviewer_csv, r_rows)

        text = self.command("report", "--timing-csv", str(timing_csv), "--reviewer-csv", str(reviewer_csv))
        self.assertIn("12.5 (n=1)", text)
        self.assertIn("1/1 | 5 | 0", text)
        self.assertNotIn(guide_a_code, text)

        # Invalid criteria field cites reviewer CSV line rather than timing CSV.
        r_rows[0]["diagnosis"] = "bad"
        self.save(reviewer_csv, r_rows)
        err = self.command("report", "--timing-csv", str(timing_csv), "--reviewer-csv", str(reviewer_csv), status=2)
        self.assertIn("reviewer.csv:2: diagnosis", err)
