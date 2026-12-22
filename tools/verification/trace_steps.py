"""Compare approved paths, code-point edits and numeric series to supplied observations."""
from itertools import pairwise

from measure import array, nonblank
from policy import LIMITS
from .scopecheck import record, require


# Only fixed count limits constrain the approved interval. Prose line length
# depends on the available space, unlike a default one-line pill. A flat design
# allows no drawn depth; a dense one sets a floor, not a ceiling.
COUNT_BOUNDS = {
    "type-card-tiers": (0, LIMITS["card_tiers"]),
    "type-measure": (0, None),
    "type-pill-labels": (1, 1),
    "color-accent-budget": (0, LIMITS["accent_limit"]),
    "shape-single-divider": (0, 1),
    "depth-flat-claim": (0, 0),
    "space-dense-claim": (LIMITS["dense_things"], None),
}
UNSIGNED_RANGES = {"type-tabular-numerals", "shape-radius-stroke"}


def _series(row, key):
    items = array(row, key)
    require(items, f"{key} must not be empty")
    return items


def _transition(plan, observed):
    record(plan, "transition plan", "", "start end edges events")
    record(observed, "transition observation", "", "steps")
    ids = {}

    def ordinal(name):
        require(nonblank(name), "state and event IDs must be nonblank strings")
        return ids.setdefault(name, len(ids))

    def triples(row, key):
        result = []
        for edge in _series(row, key):
            require(isinstance(edge, list) and len(edge) == 3, f"{key} requires [from, event, to] triples")
            result.append(tuple(map(ordinal, edge)))
        return result

    state, end = ordinal(plan["start"]), ordinal(plan["end"])
    edges = triples(plan, "edges")
    events = list(map(ordinal, _series(plan, "events")))
    steps = triples(observed, "steps")
    term = f"traceStepsOK {edges} {state} {end} {events} {steps}"
    if len(events) != len(steps):
        return term, False
    allowed = set(edges)
    for event, step in zip(events, steps):
        if step[0] != state or step[1] != event or step not in allowed:
            return term, False
        state = step[2]
    return term, state == end


def _edit(plan, observed):
    record(plan, "edit plan", "", "text boundaries start stop")
    record(observed, "edit observation", "", "result")
    text, result = plan["text"], observed["result"]
    require(isinstance(text, str) and isinstance(result, str), "text and result must be strings")
    bounds = _series(plan, "boundaries")
    require(all(type(i) is int for i in bounds) and bounds[0] == 0 and bounds[-1] == len(text)
            and all(a < b for a, b in pairwise(bounds)),
            "boundaries must increase strictly from zero to the code-point count")
    start, stop = plan["start"], plan["stop"]
    require(type(start) is int and type(stop) is int and (start, stop) in pairwise(bounds),
            "start and stop must be consecutive cluster boundaries")

    # Preserve code-point equality, including whitespace, without exporting the text.
    ids = {}

    def points(s):
        return [ids.setdefault(c, len(ids)) for c in s]

    term = f"clusterEditOK {points(text)} {bounds} {start} {stop} {points(result)}"
    return term, result == text[:start] + text[stop:]


def _rationals(row, key):
    from formal_cases import _rational
    return list(map(_rational, _series(row, key)))


def _list_term(values):
    from formal_cases import _rat
    return "[" + ", ".join(map(_rat, values)) + "]"


def _range(plan, observed, *, rule=None):
    from formal_cases import _rational, _term
    record(plan, "range plan", "", "min max")
    record(observed, "range observation", "", "values")
    lo, hi = _rational(plan["min"]), _rational(plan["max"])
    require(lo <= hi, "min must not exceed max")
    values = _rationals(observed, "values")
    if rule in COUNT_BOUNDS:
        minimum, maximum = COUNT_BOUNDS[rule]
        require(lo.denominator == hi.denominator == 1 and lo >= minimum and (maximum is None or hi <= maximum),
                "count bounds must be whole and within the rule's limits")
        require(all(x.denominator == 1 and x >= 0 for x in values), "counts must be nonnegative whole numbers")
    elif rule in UNSIGNED_RANGES:
        require(lo >= 0 and all(x >= 0 for x in values), "spreads and absolute deviations must be nonnegative")
    return f"{_term('sampleRangeOK', lo, hi)} {_list_term(values)}", all(lo <= x <= hi for x in values)


def _scale(plan, observed):
    from formal_cases import _rat, _rational
    record(plan, "scale plan", "", "source factor")
    record(observed, "scale observation", "", "marks")
    factor = _rational(plan["factor"])
    require(factor > 0, "factor must be positive")
    source, marks = _rationals(plan, "source"), _rationals(observed, "marks")
    term = f"scaleOK {_rat(factor)} {_list_term(source)} {_list_term(marks)}"
    return term, len(source) == len(marks) and all(x * factor == y for x, y in zip(source, marks))


CHECKS = {
    "transition": ("trace_steps_sound", _transition),
    "edit": ("cluster_edit_exact", _edit),
    "range": ("sample_range_exact", _range),
    "scale": ("scale_exact", _scale),
}
