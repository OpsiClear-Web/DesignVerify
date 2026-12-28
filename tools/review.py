"""Plan a blind designer review or describe its manually locked scores offline."""
import argparse
import csv
import math
import re
import sys
from collections import Counter, defaultdict
from itertools import permutations
from pathlib import Path
from random import SystemRandom


GROUPS = ("guide", "no-guide")
CASES = ("A", "B", "C")
ORDERS = tuple(map("".join, permutations(CASES)))
KEY = ("code", "group", "order")
CRITERIA = ("diagnosis", "priority", "decision", "two_feasible_options", "rationale",
            "regression_check", "unsupported_intervention")
TIMING_FIELDS = ("code", "case", "seconds", "finished", "failure")
REVIEWER_FIELDS = ("code", "case", *CRITERIA)
SCORES = ("code", "case", "seconds", "finished", "failure", *CRITERIA)
YES_NO = ("yes", "no")
MISSING = ("unobserved",)


class InputError(Exception):
    """Only report fixed schema names, locations and instructions, never supplied data."""


class Parser(argparse.ArgumentParser):
    def error(self, message):
        raise InputError(self.format_usage().strip())


def _split_paths(study, timing_csv, reviewer_csv):
    if (timing_csv is None) != (reviewer_csv is None):
        raise InputError("--timing-csv and --reviewer-csv must be supplied together")
    if timing_csv is None:
        return None
    timing_path, reviewer_path = Path(timing_csv), Path(reviewer_csv)
    resolved_key = (study / "key.csv").resolve()
    resolved_timing, resolved_reviewer = timing_path.resolve(), reviewer_path.resolve()
    if resolved_timing == resolved_reviewer:
        raise InputError("--timing-csv and --reviewer-csv must be distinct files")
    if resolved_timing == resolved_key or resolved_reviewer == resolved_key:
        raise InputError("--timing-csv and --reviewer-csv must not overwrite key.csv")
    return timing_path, reviewer_path


def plan(study, size, *, timing_csv=None, reviewer_csv=None):
    if not 0 < size <= 2**47 or size % len(ORDERS):
        raise InputError("--per-group: expected a positive multiple of 6 within the anonymous code space")
    split = _split_paths(study, timing_csv, reviewer_csv)
    try:
        study.mkdir(mode=0o700)
    except (OSError, ValueError):
        raise InputError("STUDY: choose a new directory under an existing writable parent") from None

    rng = SystemRandom()
    schedule = []
    for group in GROUPS:
        orders = list(ORDERS) * (size // len(ORDERS))
        rng.shuffle(orders)
        schedule.extend((group, order) for order in orders)
    rng.shuffle(schedule)
    numbers = rng.sample(range(2**48), len(schedule))
    blind = []
    try:
        with (study / "key.csv").open("x", encoding="utf-8", newline="") as stream:
            writer = csv.writer(stream)
            writer.writerow(KEY)
            for number, (group, order) in zip(numbers, schedule):
                code = f"P{number:012x}"
                writer.writerow((code, group, order))
                blind.extend((code, case) for case in CASES)
        rng.shuffle(blind)
        if split is not None:
            timing_path, reviewer_path = split
            with timing_path.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(TIMING_FIELDS)
                blank = ("",) * (len(TIMING_FIELDS) - 2)
                writer.writerows(pair + blank for pair in blind)
            blind_reviewer = list(blind)
            rng.shuffle(blind_reviewer)
            with reviewer_path.open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(REVIEWER_FIELDS)
                blank = ("",) * (len(REVIEWER_FIELDS) - 2)
                writer.writerows(pair + blank for pair in blind_reviewer)
        else:
            with (study / "scores.csv").open("x", encoding="utf-8", newline="") as stream:
                writer = csv.writer(stream)
                writer.writerow(SCORES)
                blank = ("",) * (len(SCORES) - 2)
                writer.writerows(pair + blank for pair in blind)
    except OSError:
        raise InputError("STUDY: could not write output CSVs; discard this partial plan") from None
    if split is not None:
        print("Keep key.csv private. Use its row order for recruitment. Lock both CSVs before decoding.")
    else:
        print("Keep key.csv private. Use its row order for recruitment. Lock scores.csv before decoding.")


def rows(path, header):
    try:
        with path.open(encoding="utf-8-sig", newline="") as stream:
            reader = csv.reader(stream, strict=True)
            if next(reader, None) != list(header):
                raise InputError(f"{path.name}:1: expected {','.join(header)}")
            for values in reader:
                where = f"{path.name}:{reader.line_num}"
                if len(values) != len(header):
                    raise InputError(f"{where}: expected {len(header)} columns")
                yield where, dict(zip(header, values))
    except csv.Error:
        raise InputError(f"{path.name}:{reader.line_num}: malformed CSV") from None
    except (OSError, ValueError):
        raise InputError(f"{path.name}: expected a readable UTF-8 CSV") from None


def require(row, where, field, choices):
    if row[field] not in choices:
        raise InputError(f"{where}: {field} must be {' or '.join(choices)}")


def assignments(study):
    people = {}
    counts = Counter()
    for where, row in rows(study / "key.csv", KEY):
        code = row["code"]
        if not re.fullmatch(r"P[0-9a-f]{12}", code):
            raise InputError(f"{where}: expected P followed by 12 lowercase hex digits")
        if code in people:
            raise InputError(f"{where}: duplicate code")
        require(row, where, "group", GROUPS)
        require(row, where, "order", ORDERS)
        counts[row["group"], row["order"]] += 1
        people[code] = (row["group"], where, set(CASES))
    if len(counts) != len(GROUPS) * len(ORDERS) or len(set(counts.values())) != 1:
        raise InputError("key.csv: expected equal, nonzero counts of all six orders in both groups")
    return people


def elapsed(text, where):
    match = re.fullmatch(r"\+?([0-9]+(?:\.[0-9]*)?|\.[0-9]+)(?:[eE][+-]?[0-9]+)?", text)
    if match:
        value = float(text)
        # Don't turn an underflowing positive duration into an observed zero.
        if math.isfinite(value) and (value != 0 or not match[1].strip("0.")):
            return value
    raise InputError(f"{where}: seconds must be a finite non-negative number")


def timing(values):
    n = len(values)
    if not n:
        return "none (n=0)"
    values.sort()
    low, high = values[(n - 1) // 2], values[n // 2]
    # Even the midpoint of two large finite durations must stay finite.
    return f"{low + (high - low) / 2:g} (n={n})"


def ratio(counts):
    observed = counts["yes"] + counts["no"]
    return f"{counts['yes']}/{observed}" if observed else "none"


class Case:
    def __init__(self):
        self.counts = {field: Counter() for field in SCORES[3:]}
        self.times = {state: [] for state in YES_NO}

    def record(self, where, row, *, reviewer_where=None):
        require(row, where, "finished", YES_NO + MISSING)
        state = row["finished"]
        if state == "unobserved":
            if row["seconds"]:
                raise InputError(f"{where}: seconds must be blank for a missing attempt")
            require(row, where, "failure", MISSING)
        else:
            require(row, where, "failure", YES_NO)
            self.times[state].append(elapsed(row["seconds"], where))
        c_where = reviewer_where or where
        for field in CRITERIA:
            choices = YES_NO if state == "yes" else MISSING
            if state == "yes" and row["case"] == "C" and field == "two_feasible_options":
                choices += ("n/a",)
            require(row, c_where, field, choices)
        for field, counts in self.counts.items():
            counts[row[field]] += 1

    def summary(self):
        state = self.counts["finished"]
        result = {"assigned": state.total(), "finished": state["yes"], "unfinished": state["no"],
                  "missing": state["unobserved"], "process failures": ratio(self.counts["failure"]),
                  "finished seconds": timing(self.times["yes"]), "unfinished seconds": timing(self.times["no"])}
        for field in CRITERIA:
            counts = self.counts[field]
            result[field] = f"{ratio(counts)} | {counts['unobserved']} | {counts['n/a']}"
        return result


def _read_pairs(path, header, people):
    records = {}
    pending_by_code = {code: set(CASES) for code in people}
    for where, row in rows(path, header):
        code = row["code"]
        if code not in people:
            raise InputError(f"{where}: code not assigned in key.csv")
        require(row, where, "case", CASES)
        case = row["case"]
        if case not in pending_by_code[code]:
            raise InputError(f"{where}: duplicate code and case")
        pending_by_code[code].remove(case)
        records[code, case] = (where, row)
    for code, (_, key_where, _) in people.items():
        if pending_by_code[code]:
            raise InputError(f"{path.name}: missing case {min(pending_by_code[code])} for {key_where}; "
                             "record missing attempts explicitly")
    return records


def report(study, *, timing_csv=None, reviewer_csv=None):
    split = _split_paths(study, timing_csv, reviewer_csv)
    people = assignments(study)
    cells = defaultdict(Case)
    if split is not None:
        timing_path, reviewer_path = split
        timing_rows = _read_pairs(timing_path, TIMING_FIELDS, people)
        reviewer_rows = _read_pairs(reviewer_path, REVIEWER_FIELDS, people)
        for (code, case), (t_where, t_row) in timing_rows.items():
            r_where, r_row = reviewer_rows[code, case]
            group, _, _ = people[code]
            cells[group, case].record(t_where, t_row | r_row, reviewer_where=r_where)
    else:
        for where, row in rows(study / "scores.csv", SCORES):
            if row["code"] not in people:
                raise InputError(f"{where}: code not assigned in key.csv")
            group, _, pending = people[row["code"]]
            require(row, where, "case", CASES)
            case = row["case"]
            if case not in pending:
                raise InputError(f"{where}: duplicate code and case")
            pending.remove(case)
            cells[group, case].record(where, row)
        for _, where, pending in people.values():
            if pending:
                raise InputError(f"scores.csv: missing case {min(pending)} for {where}; record missing attempts explicitly")

    print("Descriptive only. Supplied scores are not verified or evidence of causation.")
    print("Process failures: yes/observed starts. Times: median seconds (n).")
    print("Criteria: yes/observed | unobserved | n/a. 'none' means no observations.")
    print("A/B diagnosis: faults detected. C unsupported_intervention: false positives.")
    for case in CASES:
        guide, control = (cells[group, case].summary() for group in GROUPS)
        print(f"\nCase {case}")
        print(f"  {'':26} {'guide':28} no-guide")
        for label, value in guide.items():
            print(f"  {label:26} {str(value):28} {control[label]}")


def main(argv=None):
    parser = Parser(prog="review.py", description=__doc__, allow_abbrev=False)
    commands = parser.add_subparsers(dest="command", required=True)
    create = commands.add_parser("plan", help="create private key.csv and blank scores.csv", allow_abbrev=False)
    create.add_argument("study", type=Path, metavar="STUDY", help="new private directory")
    create.add_argument("--per-group", required=True, type=int, help="positive multiple of 6")
    create.add_argument("--timing-csv", type=Path, help="separate facilitator timing CSV (use with --reviewer-csv)")
    create.add_argument("--reviewer-csv", type=Path, help="separate blind reviewer CSV (use with --timing-csv)")
    describe = commands.add_parser("report", help="compare manually locked scores", allow_abbrev=False)
    describe.add_argument("study", type=Path, metavar="STUDY")
    describe.add_argument("--timing-csv", type=Path, help="separate facilitator timing CSV (use with --reviewer-csv)")
    describe.add_argument("--reviewer-csv", type=Path, help="separate blind reviewer CSV (use with --timing-csv)")
    try:
        args = parser.parse_args(argv)
        if args.command == "plan":
            plan(args.study, args.per_group, timing_csv=args.timing_csv, reviewer_csv=args.reviewer_csv)
        else:
            report(args.study, timing_csv=args.timing_csv, reviewer_csv=args.reviewer_csv)
    except InputError as exc:
        print(f"Input error: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
