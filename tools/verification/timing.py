"""Fixed range projections for measured flash windows and warning-based extensions."""
from measure import array
from policy import LIMITS
from .scopecheck import record, require


def _flashing(plan, observed):
    from formal_cases import _rat, _rational

    record(plan, "flash plan", "", "start_s")
    record(observed, "flash window", "", "start_s end_s general red peak_union_sr")
    start = _rational(plan["start_s"])
    require(start >= 0 and _rational(observed["start_s"]) == start and _rational(observed["end_s"]) == start + 1,
            "expected the approved rolling one-second window from a nonnegative start_s")
    general, red = observed["general"], observed["red"]
    require(type(general) is int and general >= 0 and type(red) is int and red >= 0,
            "general and red must be nonnegative integer flash counts")
    peak = _rational(observed["peak_union_sr"])
    require(peak >= 0, "peak_union_sr must not be negative")

    count, area = LIMITS["flash_count"], _rational(LIMITS["flash_area_sr"])
    term = (f"(sampleRangeOK 0 {_rat(count)} [{_rat(general)}, {_rat(red)}] || "
            f"sampleRangeOK 0 {_rat(area)} [{_rat(peak)}])")
    return term, (general <= count and red <= count) or peak <= area


def _limits(plan, observed):
    from formal_cases import _bool, _rat, _rational

    record(plan, "extension plan", "simple_action")
    record(observed, "extension trial", "simple_action", "extensions")
    require(observed["simple_action"] == plan["simple_action"], "expected the approved simple_action")
    rows = array(observed, "extensions")
    needed, seconds = LIMITS["extensions"], _rational(LIMITS["extend_s"])
    floor = _rat(seconds)
    passed = len(rows) >= needed
    checks = []
    for i, row in enumerate(rows):
        require(isinstance(row, list) and len(row) == 4 and type(row[3]) is bool,
                f"extensions[{i}]: expected [expiry_s, usable_from_s, usable_until_s, extended boolean]")
        expiry, start, stop = _rational(row[0]), _rational(row[1]), _rational(row[2])
        require(0 <= start <= stop <= expiry,
                f"extensions[{i}]: usable interval must lie between warning (0) and expiry")
        # A later refusal cannot undo ten extensions, nor can later successes replace a shortfall.
        if i < needed:
            extended = row[3]
            passed &= extended and stop - start >= seconds
            checks.append(f"({_bool(extended)} && sampleRangeOK 0 ({_rat(stop)} - {_rat(start)}) [{floor}])")
    return f"(List.count true [{', '.join(checks)}] == {_rat(needed)})", passed


CHECKS = {"time-flashing": _flashing, "time-limits": _limits}
