"""Compare an explicitly selected composition, not perceived balance or behaviour."""
import sys
from collections import Counter, defaultdict
from fractions import Fraction
from itertools import combinations
from math import comb

import measure
import primitives
from verification.scopecheck import names, record, require
from verification.trace_sets import _group, _term


def _axis(items, viewport, position, size, observations):
    if observations is not None:
        from formal_cases import _rat, _rational

        # Bound the original components too, before cancellation at a midpoint.
        exact = _rational
        samples = []
    else:
        exact = primitives.exact
    extent = exact(viewport[size])
    reference = Fraction(extent, 2)
    total = 0
    for item in items:
        centre = exact(item[position]) + Fraction(exact(item[size]), 2)
        total += centre
        if observations is not None:
            samples.append(f"({_rat(centre)}, 1)")
    offset = (total / len(items) - reference) / extent
    if observations is not None:
        term = f"centroidDisplacement [{', '.join(samples)}] {_rat(reference)} {_rat(extent)}"
        observations.append((term, f"some {_rat(offset)}"))

    # Round only the JSON number; don't report an underflow as exactly centred.
    require(abs(offset) <= sys.float_info.max, f"composition {position} displacement must be finite")
    value = offset.numerator if offset.denominator == 1 else float(offset)
    require(value or not offset, f"composition {position} displacement is too small to represent")
    return value


def _palette(items):
    by_ink = defaultdict(lambda: defaultdict(list))
    insufficient = []
    for item in items:
        ink = item.get("foreground")
        if not ink or "background" not in item or len(ink) == 9 and ink[-2:].lower() != "ff":
            insufficient.append(item["id"])
            continue
        ground = None
        for layer in item["background"]:
            ground = measure.over(layer, ground)
        by_ink[ink[:7].upper()][ground].append(item["id"])

    comparable = context = 0
    groups = []
    for ink, grounds in by_ink.items():
        pairs = comb(sum(map(len, grounds.values())), 2)
        comparable += pairs
        if len(grounds) > 1:
            context += pairs - sum(comb(len(ids), 2) for ids in grounds.values())
            groups.append(dict(foreground=ink, grounds=[dict(rgb=list(rgb), items=ids) for rgb, ids in grounds.items()]))
    sampled = len(items) - len(insufficient)
    result = (f"{context}/{comparable} same-ink pairs on different grounds" if comparable else
              "comparison unavailable (no same-ink pairs)")
    if groups:
        first, second = groups[0]["grounds"][:2]
        result += f"; compare {first['items'][0]!r} with {second['items'][0]!r}"
    return dict(rule="color-palette", sampled_count=sampled, insufficient=insufficient, comparable_pairs=comparable,
                context_pairs=context if comparable else None, groups=groups,
                detail=f"{sampled}/{len(items)} solid ink and ground samples; {result}.")


def _hierarchy(items):
    ranked = Counter()
    samples = defaultdict(list)
    insufficient = []
    for item in items:
        rank = item.get("rank")
        if rank is not None:
            rank = primitives.exact(rank)
            ranked[rank] += 1
        if (rank is None or "text_px" not in item or "weight" not in item or
                (contrast := measure.item_contrast(item)) is None):
            insufficient.append(item["id"])
            continue
        samples[rank].append((item["id"], primitives.exact(item["text_px"]), primitives.exact(item["weight"]), contrast))

    eligible = comb(ranked.total(), 2) - sum(comb(count, 2) for count in ranked.values())
    comparable = 0
    conflicts = []
    for high, low in combinations(sorted(samples), 2):
        comparable += len(samples[high]) * len(samples[low])
        for primary, size, weight, contrast in samples[high]:
            for secondary, other_size, other_weight, other_contrast in samples[low]:
                if other_size >= size and other_weight >= weight and other_contrast >= contrast:
                    conflicts.append(dict(higher=primary, lower=secondary))
    result = (f"Lower priority matches or exceeds size, weight and contrast in {len(conflicts)}/{comparable} "
              "comparable pairs" if comparable else "No comparable text pairs with size, weight and contrast")
    if conflicts:
        result += f" (e.g. {conflicts[0]['lower']!r} vs {conflicts[0]['higher']!r})"
    return dict(rule="time-first-glance", eligible_pairs=eligible, comparable_pairs=comparable,
                insufficient=insufficient, conflicts=conflicts,
                detail=f"{result}; {eligible} distinct-rank pairs in all. Not a scan path.")


def _differences(by_item):
    if not by_item:
        return "0"
    item, actions = next(iter(by_item.items()))
    return f"{sum(map(len, by_item.values()))} (e.g. {item!r}: {actions[0]!r})"


def _cues(items, cues, observations):
    if observations is not None:
        from formal_cases import _bool

    missing, unsupported = {}, {}
    forms, roles = defaultdict(dict), defaultdict(dict)
    offer_count = signal_count = 0
    for item in items:
        name = item["id"]
        cue = cues[name]
        where = f"composition.cues[{name!r}]"
        record(cue, where, "form role", "offers signals")
        try:
            offers, signals = _group(cue, "offers"), _group(cue, "signals")
        except ValueError as exc:
            raise ValueError(f"{where}.{exc}") from exc
        require(item.get("interactive") is bool(offers),
                f"{where}: item must declare interactive true exactly when offers is nonempty")
        offer_count += len(offers)
        signal_count += len(signals)
        if absent := offers - signals:
            missing[name] = sorted(absent)
        if extra := signals - offers:
            unsupported[name] = sorted(extra)
        if observations is not None and (offers or signals):
            # Equality is symmetric; projectionOK requires a nonempty source.
            source, visible = cue["offers"], cue["signals"]
            if not source:
                source, visible = visible, source
            observations.append((_term("projectionOK", source, [], visible), _bool(offers == signals)))

        form, role = cue["form"], cue["role"]
        forms[form].setdefault(role, []).append(name)
        roles[role].setdefault(form, []).append(name)

    shared = {form: group for form, group in forms.items() if len(group) > 1}
    varied = {role: group for role, group in roles.items() if len(group) > 1}
    yield dict(rule="shape-signifiers", offer_count=offer_count, signal_count=signal_count,
               missing=missing, unsupported=unsupported,
               detail=f"{offer_count} declared offers, {signal_count} signals. Unsignalled: {_differences(missing)}; "
                      f"unsupported: {_differences(unsupported)}.")
    yield dict(rule="shape-identity-cue", form_count=len(forms), role_count=len(roles),
               shared_forms=shared, varied_roles=varied,
               detail=f"{len(shared)}/{len(forms)} forms span roles; {len(varied)}/{len(roles)} roles use multiple "
                      "forms. Check which distinctions are intentional.")


def inspect(layout, observations=None) -> list[dict]:
    """Use measure.validate_layout's geometry and colours; no implicit cohort or cue inference."""
    if "composition" not in layout:
        return []
    spec = layout["composition"]
    require(isinstance(spec, dict) and spec.keys() in ({"items"}, {"items", "cues"}),
            "composition requires items; only cues is optional")
    require("viewport" in layout, "composition requires a positive viewport")
    ids = names(spec["items"], "composition.items")
    by_id = {it["id"]: it for it in layout.get("items", ()) if it.get("id") in ids}
    require(len(ids) >= 2 and by_id.keys() == ids, "composition.items must name at least two distinct existing items")
    items = [by_id[name] for name in spec["items"]]

    # Publish no partial parity evidence if a later sample is malformed.
    pending = [] if observations is not None else None
    x = _axis(items, layout["viewport"], "x", "w", pending)
    y = _axis(items, layout["viewport"], "y", "h", pending)
    balance = dict(rule="space-balance", displacement_x=x, displacement_y=y,
                   detail=f"{len(items)} equally weighted box centres: offset {x} viewport widths, {y} heights "
                          "from centre. Not perceived balance.")
    metrics = [balance, _palette(items), _hierarchy(items)]
    if "cues" in spec:
        cues = spec["cues"]
        require(isinstance(cues, dict) and cues.keys() == ids, "composition.cues must cover exactly composition.items")
        metrics.extend(_cues(items, cues, pending))
    for row in metrics:
        row.update(grade="heuristic", item_count=len(items))
    if observations is not None:
        observations.extend(pending)
    return metrics
