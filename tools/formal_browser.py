"""Closed Lean inputs from a replayed browser capture and its approved recipe."""
from operator import itemgetter

from formal_target import minimum_case
from lean_emit import _rat, _rational, _term


_BOX = ("x", "y", "w", "h")
_RELATIONS = ("labels", "labelledby", "describedby", "controls")
_box = itemgetter(*_BOX)


def _controls(recipe, report, approved, ids):
    # One symbol table for both streams. Zero means absent, not an empty string.
    symbols = {None: 0}

    def symbol(text):
        return symbols.setdefault(text, len(symbols))

    def rows(keys, elements):
        result = []
        for key in keys:
            row = elements[key]
            text = (symbol(row[k]) for k in ("role", "name", "description"))
            links = ([symbol(ref) for ref in row[k]] for k in _RELATIONS)
            fields = " ".join(map(str, (ids[key], *text, *links)))
            result.append(f"BrowserControl.mk {fields}")
        return "[" + ", ".join(result) + "]"

    planned = rows((key for key in ids if key in approved), recipe["elements"])
    observed = rows(report["controls"], report["elements"])
    return f"browserControls {planned} {observed}"


def cases(recipe, report, approved, targets, *, touch, minimum):
    """Only certify applicable rows. A static page need not have controls or Tab stops."""
    elements = report["elements"]
    for a, b in recipe["peers"]:
        yield _term("browserPeers", *_box(elements[a]["box"]), *_box(elements[b]["box"])), "true"
    if not approved:
        return

    ids = {key: i for i, key in enumerate(recipe["elements"])}
    yield _controls(recipe, report, approved, ids), "true"
    floor, required = minimum_case(targets, touch=touch, minimum=minimum)
    yield floor, required
    for key in report["controls"]:
        box = elements[key]["box"]
        yield f"decide (({required} : Rat) ≤ min {_rat(box['w'])} {_rat(box['h'])})", "true"

    if not recipe["focus"]:
        return
    planned = [ids[key] for key in recipe["focus"]]
    discovered = [ids[key] for key in report["focusable"]]
    reached = [ids[row["id"]] for row in report["focus"]]
    yield f"browserTabPlan {planned} {discovered} {reached}", "true"
    device = report["device"]
    scale = _rational(device["scale"])
    width, height = (_rational(device["viewport"][k]) / scale for k in ("w", "h"))
    for row in report["focus"]:
        before = elements[row["id"]]["box"]
        yield _term("browserFocus", width, height, *_box(before), *_box(row["box"]),
                    row["width"], row["offset"]), "true"
