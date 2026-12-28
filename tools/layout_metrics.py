"""Layout observations for design --layout, not release checks or visual verdicts."""
import sys
from fractions import Fraction
from itertools import combinations
from math import comb, inf

import measure
import primitives
from verification.scopecheck import names, record, require


def _overlap(peer_id, boxes):
    intersections = excluded = 0
    for a, b in combinations(boxes, 2):
        if a.right <= b.left or b.right <= a.left or a.bottom <= b.top or b.bottom <= a.top:
            continue
        if a != b and (a.contains(b) or b.contains(a)):
            excluded += 1
        else:
            intersections += 1
    eligible = comb(len(boxes), 2) - excluded
    result = (f"{intersections}/{eligible} non-contained box pairs overlap" if eligible else
              "overlap unavailable (no non-contained box pairs)")
    return dict(rule="space-no-overlap", peer_id=peer_id, eligible_pairs=eligible, excluded_pairs=excluded,
                intersections=intersections if eligible else None, fraction=intersections / eligible if eligible else None,
                detail=f"{peer_id!r}: {result}; nested pairs excluded: {excluded}.")


def _peer_metrics(index, peer, by_id):
    where = f"peers[{index}]"
    if "id" not in peer or not peer.keys() <= {"id", "items", "align"}:
        raise ValueError(f"{where} requires id and items; only align is optional")
    names = peer.get("items")
    if not isinstance(names, list) or len(names) < 2:
        raise ValueError(f"{where}.items must list at least two distinct item IDs")
    align = peer.get("align")
    if "align" in peer and align not in ("left", "right", "top", "bottom", "center-x", "center-y"):
        raise ValueError(f"{where}.align must be left, right, top, bottom, center-x or center-y")

    boxes = {}
    low, high = inf, -inf
    for j, name in enumerate(names):
        if not isinstance(name, str) or name not in by_id or name in boxes:
            raise ValueError(f"{where}.items[{j}] must name a distinct existing item")
        box = boxes[name] = by_id[name]
        if max(box.right, box.bottom) > sys.float_info.max:
            raise ValueError(f"{where} item {name!r} bounds must be finite")
        if align:
            if align == "center-x":
                point = Fraction(box.left + box.right, 2)
            elif align == "center-y":
                point = Fraction(box.top + box.bottom, 2)
            else:
                point = getattr(box, align)
            low, high = min(low, point), max(high, point)

    peer_id = peer["id"]
    if align:
        spread = high - low
        if spread > sys.float_info.max:
            raise ValueError(f"{where} {align} spread must be finite")
        # Round only the displayed measurement, never a contact or containment test.
        spread = (spread.numerator if spread.denominator == 1 else
                  primitives.number(float(spread), f"{where} {align} spread", positive=True))
        yield dict(rule="space-alignment-axes", peer_id=peer_id, align=align, item_count=len(boxes), spread_px=spread,
                   detail=f"{peer_id!r}: {align} spread {spread} CSS px across {len(boxes)} boxes.")
    yield _overlap(peer_id, boxes.values())


def summarize(layout, target_px, findings) -> list[dict]:
    """Use inspect_items' validated input and findings; only declared same-layer peers are comparable."""
    items = layout.get("items", [])
    metrics = []
    if target_px is not None:
        count, smallest = 0, inf
        for item in items:
            if item.get("interactive"):
                count += 1
                smallest = min(smallest, item["w"], item["h"])
        if count:
            below = sum(f["rule"] == "state-target-size" and f["status"] == "below" for f in findings)
            metrics.append(dict(rule="state-target-size", target_px=target_px, below=below, interactive_count=count,
                                fraction=below / count, smallest_side_px=smallest,
                                detail=f"{below}/{count} interactive boxes below {target_px} CSS px on either side; "
                                       f"smallest side {smallest} CSS px."))

    peers = primitives.records(layout, "peers")
    if peers:
        by_id = {item["id"]: measure.Box.from_item(item) for item in items if "id" in item}
        for i, peer in enumerate(peers):
            metrics.extend(_peer_metrics(i, peer, by_id))
    return metrics


def _ablation_case(spec, case, observations):
    if observations is not None:
        from lean_emit import _bool, _rat, id_term as _term

    required = spec["tasks"][case]
    wanted = names(required, f"ablation.tasks[{case!r}]")
    missing, reasons = {}, []
    for arm in ("with", "without"):
        row = spec[arm][case]
        where = f"ablation.{arm}[{case!r}]"
        record(row, where, "", "available completed errors ms")
        require(type(row["completed"]) is bool, f"{where}.completed must be a boolean")
        require(type(row["errors"]) is int and row["errors"] >= 0, f"{where}.errors must be a nonnegative integer")
        primitives.milliseconds(row, "ms", where)
        available = row["available"]
        supplied = names(available, f"{where}.available") if available != [] else ()
        missing[arm] = [key for key in required if key not in supplied]
        if missing[arm]:
            reasons.append(f"{arm} missing {', '.join(map(repr, missing[arm]))}")
        if not row["completed"]:
            reasons.append(f"{arm} incomplete")
        if observations is not None:
            # Extra capabilities are allowed, but cannot stand in for a required one.
            matched = (key for key in available if key in wanted)
            observations.append((_term("projectionOK", required, [], matched), _bool(not missing[arm])))

    before, after = spec["with"][case], spec["without"][case]
    increased = []
    for key in ("errors", "ms"):
        baseline, candidate = primitives.exact(before[key]), primitives.exact(after[key])
        if candidate > baseline:
            increased.append(key)
            reasons.append(f"{key} increased from {before[key]} to {after[key]}")
        if observations is not None:
            term = f"sampleRangeOK 0 {_rat(baseline)} [{_rat(candidate)}]"
            observations.append((term, _bool(candidate <= baseline)))

    if missing["with"] or not before["completed"]:
        status = "inconclusive"
    elif missing["without"] or not after["completed"]:
        status = "loss"
    else:
        status = "tradeoff" if increased else "candidate"
    return {"required": required, "with": before, "without": after, "missing": missing,
            "increased": increased, "status": status}, "; ".join(reasons)


def ablation(spec, observations=None) -> dict:
    """Compare one declared removal case by case, without pooling costs or judging the design."""
    record(spec, "ablation", "removed", "tasks with without")
    tasks = spec["tasks"]
    require(isinstance(tasks, dict) and tasks and all(map(primitives.nonblank, tasks)),
            "ablation.tasks must be a nonempty object keyed by nonblank case IDs")
    for arm in ("with", "without"):
        require(isinstance(spec[arm], dict) and spec[arm].keys() == tasks.keys(),
                f"ablation.{arm} must cover exactly the planned case IDs")

    cases, exceptions = {}, []
    for case in tasks:
        cases[case], reason = _ablation_case(spec, case, observations)
        if reason:
            exceptions.append(f"{case!r}: {reason}")
    status = max((row["status"] for row in cases.values()), key=("candidate", "tradeoff", "loss", "inconclusive").index)
    conditions = "Assumes complete requirements and matched attempts differing only by this removal."
    detail = (f"Occam comparison without {spec['removed']!r}: {status}. {len(tasks) - len(exceptions)}/{len(tasks)} "
              f"cases completed with all requirements in both arms and no increase in errors or ms. {conditions}")
    if exceptions:
        detail += " " + ". ".join(exceptions) + "."
    return dict(rule="shape-single-divider", grade="heuristic", removed=spec["removed"], status=status,
                case_count=len(tasks), cases=cases, conditions=conditions, detail=detail)
