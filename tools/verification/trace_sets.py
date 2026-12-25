"""Compare approved and observed identities, not the provenance of either record."""
from primitives import nonblank

from .scopecheck import names, record, require


# These models compare complete, already eligible inventories. Other rules
# deliberately project a subset, e.g. a filtered selection or a safe draft.
KEEP_ALL = {"time-motion", "space-soft-keyboard", "state-no-focus-stealing"}
VISIBLE_ALL = {
    "type-spacing-override", "type-qualified-names", "type-error-wrap", "type-scripts",
    "color-not-alone", "color-forced-colors", "space-device-orientation",
    "shape-identity-cue", "depth-effects", "state-consistency", "state-label-in-name",
    "state-accelerators", "state-contextual-help", "state-input-normalization",
}


def _group(row, key):
    # Some groups can be empty, but repeated IDs must never disappear into a set.
    return set() if row[key] == [] else names(row[key], key)


def _term(check, *columns):
    """Intern both sides together. Only ordinal lists and pairs enter Lean."""
    ids = {}

    def code(value):
        return ids.setdefault(value, len(ids))

    def encode(column):
        if isinstance(column, dict):
            return [(code(k), code(v)) for k, v in column.items()]
        return list(map(code, column))

    return check + " " + " ".join(str(encode(column)) for column in columns)


def _projection(plan, observed):
    record(plan, "plan", "", "source hidden")
    record(observed, "observation", "", "visible")
    source = names(plan["source"], "source")
    hidden = _group(plan, "hidden")
    require(hidden <= source, "hidden must be a subset of source")
    passed = _group(observed, "visible") == source - hidden
    return _term("projectionOK", plan["source"], plan["hidden"], observed["visible"]), passed


def _order(plan, observed):
    record(plan, "plan", "", "before")
    record(observed, "observation", "", "after")
    before = names(plan["before"], "before")
    require(len(before) >= 2, "before needs at least two IDs")
    after = _group(observed, "after")
    shared = [x for x in plan["before"] if x in after]
    passed = len(shared) >= 2 and shared == [x for x in observed["after"] if x in before]
    return _term("sharedOrderOK", plan["before"], observed["after"]), passed


def help_pairs(plan, observed):
    """Compare each repeated mechanism with every other shared item, once per pair."""
    record(plan, "help plan", "", "before help")
    record(observed, "help observation", "", "after")
    help_ids = names(plan["help"], "help")
    require(help_ids < names(plan["before"], "before"),
            "before must include every help ID and other content")
    after = _group(observed, "after")
    require(help_ids <= after, "after must include every planned repeated help ID")
    before_pos = {k: i for i, k in enumerate(plan["before"]) if k in after}
    require(len(before_pos) > len(help_ids), "need shared content other than the help mechanisms")
    after_pos = {k: i for i, k in enumerate(observed["after"]) if k in before_pos}

    # The reference positions are stable anonymous IDs across all pairs in this sample.
    for mechanism in plan["help"]:
        i = before_pos[mechanism]
        for other, j in before_pos.items():
            if other in help_ids and j <= i:
                continue
            prior = [i, j] if i < j else [j, i]
            current = [i, j] if after_pos[mechanism] < after_pos[other] else [j, i]
            yield f"sharedOrderOK {prior} {current}", prior == current


def _partition(plan, observed):
    fields = "success skipped failed retry"
    record(plan, "plan", "", "affected")
    record(observed, "observation", "", fields)
    affected = names(plan["affected"], "affected")
    success, skipped, failed, retry = (_group(observed, key) for key in fields.split())
    passed = (len(affected) == len(success) + len(skipped) + len(failed)
              and affected == success | skipped | failed and retry <= failed)
    return _term("bulkPartitionOK", plan["affected"], *(observed[k] for k in fields.split())), passed


def _preserve(plan, observed):
    record(plan, "plan", "", "before keep omit")
    record(observed, "observation", "", "after")
    before, after = plan["before"], observed["after"]
    for label, entries in (("before", before), ("after", after)):
        require(isinstance(entries, dict) and all(nonblank(k) and nonblank(v) for k, v in entries.items()),
                f"{label} must map nonblank keys to nonblank values")
    keep, omit = _group(plan, "keep"), _group(plan, "omit")
    require(before and keep.isdisjoint(omit) and keep | omit == before.keys(),
            "keep and omit must partition the nonempty before map")
    passed = keep == after.keys() and all(before[k] == after[k] for k in keep)
    return _term("preservationOK", before, plan["keep"], plan["omit"], after), passed


CHECKS = {
    "projection": ("projection_exact", _projection),
    "order": ("shared_order_exact", _order),
    "partition": ("bulk_partition_exact", _partition),
    "preserve": ("preservation_exact", _preserve),
}
