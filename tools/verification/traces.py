"""Bind planned samples to their observations using only registered projection checks."""
from formal_release import _example
from measure import nonblank
from . import timing
from .scopecheck import require
from .trace_sets import CHECKS as _SETS, KEEP_ALL, VISIBLE_ALL, help_pairs
from .trace_steps import CHECKS as _STEPS, COUNT_BOUNDS, UNSIGNED_RANGES
from .trial import CHECKS as _TRIALS


CHECKS = _SETS | _STEPS | _TRIALS
THEOREMS = {via: proof for via, (proof, _) in CHECKS.items()}


def _comparisons(rid, via, plan, observed):
    """Bind the rule's prerequisites before using its general Lean predicate."""
    if rid in timing.CHECKS:
        require(via == "range", "safety timing traces require the range model")
        yield timing.CHECKS[rid](plan, observed)
    elif rid == "state-consistent-help":
        require(via == "order", "consistent help requires the order model")
        yield from help_pairs(plan, observed)
    elif rid in COUNT_BOUNDS or rid in UNSIGNED_RANGES:
        require(via == "range", "this quantity requires the range model")
        yield CHECKS[via][1](plan, observed, rule=rid)
    else:
        if rid in KEEP_ALL:
            require(via == "preserve" and plan.get("omit") == [],
                    "preserve every reference key; omit must be empty")
        if rid in VISIBLE_ALL:
            require(via == "projection" and plan.get("hidden") == [],
                    "project the entire eligible inventory; hidden must be empty")
        yield CHECKS[via][1](plan, observed)


def check(rid, via, plan, observed, certificates):
    """A shortfall is a checked negative result; malformed or missing rows are input errors."""
    if not nonblank(rid) or not nonblank(via) or via not in CHECKS:
        raise ValueError(f"{rid!r}: unsupported trace kind {via!r}")
    if not isinstance(plan, dict) or not plan or not all(map(nonblank, plan)):
        raise ValueError(f"{rid}: expected a nonempty trace plan keyed by nonblank sample IDs")
    if not isinstance(observed, dict) or observed.keys() != plan.keys():
        raise ValueError(f"{rid}: observed sample IDs must match the plan exactly")

    examples = [] if certificates is not None else None
    satisfied = True
    for sample, expected in plan.items():
        actual = observed[sample]
        try:
            if not isinstance(expected, dict) or not isinstance(actual, dict):
                raise ValueError("expected plan and observation objects")
            # Check every pair and sample, even after a miss. Commit examples only on valid input.
            for term, passed in _comparisons(rid, via, expected, actual):
                satisfied &= passed
                if examples is not None:
                    examples.append(_example(term, passed))
        except (ArithmeticError, LookupError, TypeError, ValueError) as exc:
            raise ValueError(f"{rid} sample {sample!r}: {exc}") from exc
    if examples is not None:
        certificates.extend(examples)
    return satisfied
