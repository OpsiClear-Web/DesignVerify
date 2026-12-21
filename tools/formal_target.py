"""Closed checks of the target recommendation and one capped row, not a whole layout."""
import math

from policy import LIMITS, target_minimum


def _floors(targets):
    from formal_cases import _rat

    pointer, touch = LIMITS["pointer_px"], LIMITS["touch_px"]
    policy = f"({_rat(pointer)}, {_rat(touch)})"
    # A missing local setting adds no constraint beyond the corresponding policy.
    local = policy if targets is None else (
        f"({_rat(targets.get('pointer_min', pointer))}, {_rat(targets.get('touch_min', touch))})")
    return f"{policy} {local}"


def _option(value):
    from formal_cases import _rat

    return "none" if value is None else f"(some {_rat(value)})"


def minimum_case(targets, *, touch, minimum):
    from formal_cases import _bool, _rat

    return f"targetMinimum {_floors(targets)} {_bool(touch)}", _rat(minimum)


def cases(profile):
    """Check both effective minima and the exact fit boundary of the selected profile."""
    from formal_cases import _bool, _rat

    targets = profile.get("targets")
    for touch in (False, True):
        minimum = target_minimum(targets, touch=touch)
        yield minimum_case(targets, touch=touch, minimum=minimum)
        term = f"targetRow {_floors(targets)} {_bool(touch)}"
        for cap in (minimum, math.nextafter(minimum, 0)):
            yield f"{term} {_rat(cap)}", _option(minimum if minimum <= cap else None)


def row(context, advice):
    """Project the actual recommendation and conflict, without re-running selection."""
    minimum = advice["tokens"]["target_px"]
    cap = context.get("row_limit_px")
    if any(issue["status"] == "blocked" and "state-target-size" in issue["rules"] for issue in advice["conflicts"]):
        status = "blocked"
    elif minimum is None:
        status = "no-pointer"
    elif cap is None:
        status = "no-cap"
    else:
        status = "witness"
    return {"status": status, "touch": "touch" in context["input"], "minimum_px": minimum,
            "cap_px": cap, "witness_px": minimum if status == "witness" else None}


def brief_case(context, active, profile, result):
    from formal_cases import _bool

    enabled = "state-target-size" in active
    floors = _floors(profile.get("targets") if enabled else None)
    modes = " ".join(_bool(mode in context["input"]) for mode in ("mouse", "touch", "pen"))
    term = f"targetBrief {floors} {modes} {_option(context.get('row_limit_px'))}"
    expected = (f"({_bool(enabled)}, {_option(result['minimum_px'])}, "
                f"{_bool(result['status'] == 'blocked')}, {_option(result['witness_px'])})")
    return term, expected
