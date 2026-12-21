"""Approved trial accounting. Wilson precision is a separate Python check."""
from collections import defaultdict
from fractions import Fraction

import measure
from .scopecheck import record


_FIELDS = {"legibility": ("expected", "observed"), "predictability": ("observed", "expected")}


def _passes(plan, counts):
    from formal_cases import _rational

    hits, attempts, successes, people = counts
    return (Fraction(hits, attempts) >= _rational(plan["minimum"]) and
            Fraction(successes, people) >= _rational(plan["min_participant_success"]))


def score(plan, counts):
    """Each person contributes once to the all-correct score and its interval."""
    _, _, successes, people = counts
    if people < plan["min_participants"]:
        raise ValueError(f"{people} distinct participants below approved minimum")
    interval = list(measure.wilson(successes, people))
    if interval[1] - interval[0] > plan["max_interval_width"]:
        raise ValueError("participant interval exceeds max_interval_width")
    return interval, _passes(plan, counts)


def assignment_groups(assignments, arm):
    """Order people by first assigned ID, so rotating recruitment codes preserves the schedule."""
    assigned = defaultdict(list)
    for key in sorted(assignments):
        assigned[assignments[key][arm]].append(key)
    return assigned


def _accounting(plan, rows, arm, counts, series, passed):
    from formal_cases import _term

    # Number trials within these groups so both participant and flattened trial IDs strictly rise.
    assigned = assignment_groups(plan["assignments"], arm)
    people, ids, labels = {}, {}, {}

    def label(text):
        return labels.setdefault(text, len(labels))

    approved = []
    for person, keys in assigned.items():
        people[person] = len(people)
        trials = []
        for key in keys:
            ids[key] = len(ids)
            trials.append((ids[key], 1 if series is None else label(plan["truth"][key])))
        approved.append((people[person], trials))

    # Read the owner and truth independently from each observation. Only ordinals
    # and closed constructors enter Lean; a missing response stays in its group.
    observed = defaultdict(list)
    if series is not None:
        truth_field, reply_field = _FIELDS[series]
    for row in sorted(rows, key=lambda r: ids[r["id"]]):
        if series is None:
            truth, reply = 1, "some 1" if row["completed"] else "some 0"
        else:
            truth = label(row[truth_field])
            reply = "none" if row[reply_field] is None else f"some {label(row[reply_field])}"
        observed[people[row["participant"]]].append(f"(({ids[row['id']]}, {truth}), {reply})")
    groups = ", ".join(f"({p}, [{', '.join(group)}])" for p, group in observed.items())
    term = _term(f"trialAccounting {approved} [{groups}]", *counts, plan.get("min_attempts", len(ids)),
                 plan["min_participants"], plan["minimum"], plan["min_participant_success"])
    # Both verdicts must match a valid `some` result. A malformed `none` must
    # disagree even when the Python verdict was negative.
    return f"({term} == some true)" if passed else f"({term} != some false)"


def certify(plan, rows, arm, counts, certificates=None, *, series=None):
    """Bind validated mandatory evidence for the current release arm."""
    if certificates is not None:
        from formal_release import _example

        passed = _passes(plan, counts)
        certificates.append(_example(_accounting(plan, rows, arm, counts, series, passed), passed))


def evaluate(plan, observed):
    """Standalone projections use a single primary, attested outcome protocol."""
    from .observations import _attempts, _outcome

    _outcome("trials", {"trials": plan})
    if any(owners.keys() != {"primary"} for owners in plan["assignments"].values()):
        raise ValueError("standalone trials require primary-only assignments")
    record(observed, "trials", "", "context attempts")
    _, counts = _attempts(observed, plan, "primary")
    _, passed = score(plan, counts)
    return _accounting(plan, observed["attempts"], "primary", counts, None, passed), passed


CHECKS = {"trials": ("trial_accounting_exact", evaluate)}
