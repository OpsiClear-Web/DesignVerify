"""Layer-0 pure Lean literal, term, certificate, and theorem-index helpers."""
from __future__ import annotations

from fractions import Fraction
from pathlib import Path
import re

from primitives import number


ROOT = Path(__file__).resolve().parent.parent
_THEOREM = re.compile(r"^theorem[ \t]+([a-z][a-z0-9]*(?:_[a-z0-9]+)*)(?=[ \t:({\[]|$)")


def example(term, result=True):
    """Close a generated equality with the kernel, not a native evaluation axiom."""
    if isinstance(result, bool):
        result = "true" if result else "false"
    return f"example : {term} = {result} := by decide +kernel"


def theorem_lines(source=None):
    """Index the model's public naming convention for links, not proof checking."""
    if source is None:
        source = (ROOT / "DesignVerify.lean").read_text(encoding="utf-8")
    lines = {}
    for number_line, line in enumerate(source.splitlines(), 1):
        if match := _THEOREM.match(line):
            name = match[1]
            if name in lines:
                raise ValueError(f"Ambiguous model theorem {name} at lines {lines[name]} and {number_line}")
            lines[name] = number_line
    return lines


def _bool(value):
    return "true" if value else "false"


def _rational(value):
    # Use round-tripping decimals for profile numbers; never approximate a
    # denominator to fit the kernel input bound.
    if not isinstance(value, Fraction):
        value = Fraction(str(number(value, "formal input")))
    if max(value.numerator.bit_length(), value.denominator.bit_length()) > 128:
        raise ValueError("formal input exceeds 128-bit rational components")
    return value


def _rat(value):
    n, d = _rational(value).as_integer_ratio()
    return str(n) if d == 1 and n >= 0 else f"({n} / {d})"


def _term(name, *values):
    return name + " " + " ".join(map(_rat, values))


def id_term(check, *columns):
    """Intern both sides together. Only ordinal lists and pairs enter Lean."""
    ids = {}

    def code(value):
        return ids.setdefault(value, len(ids))

    def encode(column):
        if isinstance(column, dict):
            return [(code(k), code(v)) for k, v in column.items()]
        return list(map(code, column))

    return check + " " + " ".join(str(encode(column)) for column in columns)


def _examples(observations):
    """Check every observed result, emitting each distinct Lean input once."""
    seen = {}
    for term, result in observations:
        if term in seen:
            if seen[term] != result:
                raise ValueError(f"inconsistent Python results for {term}")
            continue
        seen[term] = result
        yield example(term, result)
