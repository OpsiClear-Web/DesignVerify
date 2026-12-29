"""Layer-0 pure ontology TBox engine, controlled vocabularies, closure, and rule classifiers."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from model_checks import _BINDINGS
from primitives import load_yaml, nonblank


GRAPH = Path(__file__).resolve().parent.parent / "graph"
ONTOLOGY_PATH = GRAPH / "ontology.yaml"
_REQUIRED_ROLES = {"domain", "normative", "epistemic", "verification", "causal"}
_ALLOWED_CLASS_KINDS = {"entity", "value_partition"}
_ALLOWED_PROPS = {"acyclic", "irreflexive", "functional", "asymmetric", "transitive", "symmetric"}
_VOCAB_KEYS = (
    "evidence_kinds", "tiers", "axioms", "proof_ceilings",
    "verification_calculi", "inference_calculi",
)
# Abstract theorems take no product input. Accounting routes check the supplied
# sample against a plan, not every possible product outcome.
_EXHAUSTIVE_VIAS = frozenset({"profile", "graph", "brief", "browser"})
GENERIC_TRACE_VIAS = frozenset({"projection", "range", "transition", "preserve", "order", "partition", "edit", "scale"})

# State and time usually need histories, but not every model about them does.
# These conclusions use snapshots, source/output pairs or finite signal bounds.
_DIRECT_STATE_TIME_PROOFS = frozenset({
    "anchored_overlay_clamps_in_viewport", "seen_together_exact", "hit_box_congruence_iff",
    "magnified_disjoint_if_far", "scroll_region_unreachable_without_focus", "reading_order_inversion_witness",
    "idref_resolution_exact", "dependency_precedes", "false_affordance_misleads_decoder",
    "search_exact", "clipboard_selection", "export_roundtrip", "citation_quote_substring_injective",
    "ratio_scale_invariant", "tenfold_slips_blocked_iff", "uncalibrated_precision_misleads",
    "uniform_gain_preserves_snr", "asymmetric_av_window_witness", "caption_cue_rate_exact",
    "muted_projection_collapses_audio_only",
})


@lru_cache(maxsize=4)
def load_vocabularies(path: Path = ONTOLOGY_PATH) -> dict:
    """Load canonical controlled vocabularies from graph/ontology.yaml (single source of truth)."""
    raw = load_yaml(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping")
    voc = raw.get("vocabularies")
    if not isinstance(voc, dict):
        raise ValueError(f"{path}: missing required 'vocabularies' mapping")

    tiers_raw = voc.get("tiers") or {}
    tiers = {}
    h_overrides = {}
    if isinstance(tiers_raw, dict):
        for key, entry in tiers_raw.items():
            if isinstance(entry, dict):
                tiers[key] = entry.get("label", "")
                if "override_when" in entry:
                    h_overrides[key] = entry["override_when"]
            else:
                tiers[key] = str(entry)

    def _str_map(name):
        section = voc.get(name) or {}
        return {str(k): str(v) for k, v in section.items()} if isinstance(section, dict) else {}

    evidence_kinds = _str_map("evidence_kinds")
    axioms = _str_map("axioms")
    proof_ceilings = _str_map("proof_ceilings")
    verification_calculi = _str_map("verification_calculi")
    inference_calculi = _str_map("inference_calculi")
    tier_order = {key: idx for idx, key in enumerate(tiers)}

    return {
        "EVIDENCE_KINDS": evidence_kinds,
        "TIERS": tiers,
        "TIER_ORDER": tier_order,
        "H_OVERRIDES": h_overrides,
        "AXIOMS": axioms,
        "PROOF_CEILINGS": proof_ceilings,
        "VERIFICATION_CALCULI": verification_calculi,
        "INFERENCE_CALCULI": inference_calculi,
    }


_DEFAULT_VOCABS = load_vocabularies()
EVIDENCE_KINDS = _DEFAULT_VOCABS["EVIDENCE_KINDS"]
TIERS = _DEFAULT_VOCABS["TIERS"]
TIER_ORDER = _DEFAULT_VOCABS["TIER_ORDER"]
H_OVERRIDES = _DEFAULT_VOCABS["H_OVERRIDES"]
AXIOMS = _DEFAULT_VOCABS["AXIOMS"]
PROOF_CEILINGS = _DEFAULT_VOCABS["PROOF_CEILINGS"]
VERIFICATION_CALCULI = _DEFAULT_VOCABS["VERIFICATION_CALCULI"]
INFERENCE_CALCULI = _DEFAULT_VOCABS["INFERENCE_CALCULI"]


def _model_via(rule):
    model = rule.get("model")
    return model.get("via") if isinstance(model, dict) else None


def proof_ceiling(rule):
    """Classify the evidence the invariant needs, independently of automation."""
    via = _model_via(rule)
    tier = rule.get("tier")
    if rule.get("check") == "user-test" or via in (None, "release"):
        return "D"
    if via in GENERIC_TRACE_VIAS:
        return "D" if tier == "tier0-normative" else "C"
    if tier not in ("tier0", "tier1"):
        return "B"
    elements = rule.get("elements", ())
    if via == "model" and ("state" in elements or "time" in elements):
        # Raw YAML has no derived proofs yet; use the same audited binding.
        proofs = rule.get("proofs") or _BINDINGS.get(rule.get("id"), ())
        if _DIRECT_STATE_TIME_PROOFS.isdisjoint(proofs):
            return "B"
    return "A"


def verification_calculus(rule):
    """Classify an adopted rule's Popperian verification calculus."""
    via = _model_via(rule)
    if (
        rule.get("check") == "user-test"
        or via == "release"
        or rule.get("id") in ("time-command-speed", "time-direct-manipulation")
    ):
        return "inductive_empirical"
    if rule.get("check") == "auto" and via in _EXHAUSTIVE_VIAS:
        return "deductive_exhaustive"
    return "deductive_falsifiable"


def support(refs, evidence):
    return {ev["kind"] for ref in refs if (ev := evidence.get(ref))
            and "verify" not in ev and nonblank(ev.get("kind")) and ev["kind"] in EVIDENCE_KINDS}


class TBox:
    """Minimal, enforced TBox closure over classes (subClassOf, disjointWith) and relations."""

    def __init__(self, classes, relations, property_chains=(), disjoint_groups=()):
        self.classes = {
            c["id"]: c for c in classes if isinstance(c, dict) and nonblank(c.get("id"))
        }
        self.relations = {
            r["id"]: r for r in relations if isinstance(r, dict) and nonblank(r.get("id"))
        }
        self.property_chains = list(property_chains or ())
        self.disjoint_groups = list(disjoint_groups or ())
        self._ancestors: dict[str, frozenset[str]] = {}
        self._descendants: dict[str, set[str]] = defaultdict(set)
        self._disjoint_pairs: set[tuple[str, str]] = set()

        for cid in self.classes:
            anc = {cid}
            stack = []
            spec = self.classes[cid]
            if spec.get("subClassOf"):
                stack.append(spec["subClassOf"])
            for p in spec.get("parents") or ():
                if p:
                    stack.append(p)
            while stack:
                cur = stack.pop()
                if not cur or cur in anc or cur not in self.classes:
                    continue
                anc.add(cur)
                pspec = self.classes[cur]
                if pspec.get("subClassOf"):
                    stack.append(pspec["subClassOf"])
                for p in pspec.get("parents") or ():
                    if p:
                        stack.append(p)
            self._ancestors[cid] = frozenset(anc)
            for parent in anc:
                self._descendants[parent].add(cid)

        def _mark_disjoint(a: str, b: str) -> None:
            for sub_a in self._descendants[a]:
                for sub_b in self._descendants[b]:
                    self._disjoint_pairs.add((sub_a, sub_b))
                    self._disjoint_pairs.add((sub_b, sub_a))

        # Symmetric disjointness, inherited down subClassOf.
        for cid, spec in self.classes.items():
            for other in spec.get("disjointWith") or ():
                if other not in self.classes or other == cid:
                    continue
                _mark_disjoint(cid, other)

        # OWL 2 AllDisjointClasses groups, also inherited down subClassOf.
        for group in self.disjoint_groups:
            if not isinstance(group, dict):
                continue
            members = [cid for cid in (group.get("classes") or ()) if cid in self.classes]
            for i, a in enumerate(members):
                for b in members[i + 1:]:
                    if a != b:
                        _mark_disjoint(a, b)

    def is_subkind(self, sub: str, sup: str) -> bool:
        """Reflexive and transitive subClassOf check."""
        anc = self._ancestors.get(sub)
        return sup in anc if anc is not None else False

    def are_disjoint(self, a: str, b: str) -> bool:
        """Symmetric, inherited disjointness check."""
        return (a, b) in self._disjoint_pairs

    def relation_allows(self, rel_id: str, src_cls: str, dst_cls: str) -> bool:
        """Subsumption-aware domain/range check for a relation."""
        rel = self.relations.get(rel_id)
        if rel is None:
            return False
        dom, rng = rel.get("domain"), rel.get("range")
        return bool(dom and rng and self.is_subkind(src_cls, dom) and self.is_subkind(dst_cls, rng))


def derive_closure(ontology, *, max_iterations: int = 32) -> dict:
    """Compute stratified fixpoint closure over asserted triples with explicit provenance."""
    asserted_list = [(s, p, o) for s, p, o in ontology.get("triples") or ()]
    asserted = set(asserted_list)
    by_pred: dict[str, set[tuple[str, str]]] = defaultdict(set)
    for s, p, o in asserted:
        by_pred[p].add((s, o))

    # Build effective binary composition rules from declared property_chains and transitive relations.
    chains = []
    seen_chain_ids = set()
    for ch in (ontology.get("tbox") or {}).get("property_chains") or ():
        if not isinstance(ch, dict):
            continue
        cid = ch.get("id")
        if nonblank(cid) and ch.get("first") and ch.get("second") and ch.get("implies"):
            chains.append((cid, ch["first"], ch["second"], ch["implies"], ch.get("reason", "")))
            seen_chain_ids.add(cid)
    for rel in (ontology.get("tbox") or {}).get("relations") or ():
        if isinstance(rel, dict) and "transitive" in (rel.get("properties") or ()):
            rid = rel["id"]
            auto_id = f"transitive:{rid}"
            if auto_id not in seen_chain_ids:
                chains.append((auto_id, rid, rid, rid, f"Transitive closure of {rid}."))

    derived_map: dict[tuple[str, str, str], dict] = {}
    iterations = 0
    truncated = False

    while iterations < max_iterations:
        iterations += 1
        new_facts: dict[tuple[str, str, str], dict] = {}
        for cid, first_p, second_p, out_p, reason in chains:
            first_edges = by_pred.get(first_p)
            second_edges = by_pred.get(second_p)
            if not first_edges or not second_edges:
                continue
            second_by_src: dict[str, list[str]] = defaultdict(list)
            for y, z in second_edges:
                second_by_src[y].append(z)
            for x, y in sorted(first_edges):
                for z in sorted(second_by_src.get(y, ())):
                    triple = (x, out_p, z)
                    if triple in asserted or triple in derived_map or triple in new_facts:
                        continue
                    new_facts[triple] = {
                        "fact": [out_p, x, z],
                        "rule": cid,
                        "stratum": iterations,
                        "premises": [[first_p, x, y], [second_p, y, z]],
                        "reason": reason,
                    }
        if not new_facts:
            break
        for (x, out_p, z), record in new_facts.items():
            derived_map[(x, out_p, z)] = record
            by_pred[out_p].add((x, z))
    else:
        truncated = True

    derived = sorted(derived_map.values(), key=lambda d: (d["stratum"], d["fact"][0], d["fact"][1], d["fact"][2]))
    return {
        "asserted_count": len(asserted),
        "derived_count": len(derived),
        "iterations": iterations,
        "truncated": truncated,
        "derived": derived,
    }


def validate_tbox_and_abox(
    classes,
    relations,
    property_chains,
    members,
    triples,
    *,
    allowed_roles=_REQUIRED_ROLES,
    disjoint_groups=(),
    direct_members=None,
):
    """Validate TBox classes, relations, property chains, disjoint groups, and ABox relation algebra."""
    errors = []
    class_map = {}
    for cls in classes:
        cid = cls.get("id") if isinstance(cls, dict) else None
        if not nonblank(cid):
            errors.append("tbox class missing id")
            continue
        if cid in class_map:
            errors.append(f"duplicate tbox class: {cid}")
        class_map[cid] = cls
        if not nonblank(cls.get("name")) or not nonblank(cls.get("definition")):
            errors.append(f"tbox class {cid}: requires nonblank name and definition")
        if cls.get("role") not in allowed_roles:
            errors.append(f"tbox class {cid}: invalid role {cls.get('role')!r}")
        if "kind" in cls and cls["kind"] is not None and cls["kind"] not in _ALLOWED_CLASS_KINDS:
            errors.append(f"tbox class {cid}: invalid kind {cls.get('kind')!r}")
        if "is_abstract" in cls and not isinstance(cls["is_abstract"], bool):
            errors.append(f"tbox class {cid}: is_abstract must be a boolean")

    class_ids = set(class_map)
    sub_graph = {}
    for cid, cls in class_map.items():
        parent = cls.get("subClassOf")
        sub_graph.setdefault(cid, set())
        if parent is not None:
            if parent not in class_ids:
                errors.append(f"tbox class {cid}: unknown subClassOf parent {parent!r}")
            else:
                sub_graph[cid].add(parent)
                c_kind = cls.get("kind")
                p_kind = class_map[parent].get("kind")
                if c_kind is not None and p_kind is not None and c_kind != p_kind:
                    errors.append(f"tbox class {cid}: kind {c_kind!r} conflicts with subClassOf parent {parent} ({p_kind!r})")
        for disj in cls.get("disjointWith") or ():
            if disj not in class_ids:
                errors.append(f"tbox class {cid}: unknown disjointWith class {disj!r}")
            elif disj == cid:
                errors.append(f"tbox class {cid}: cannot be disjointWith itself")
    try:
        TopologicalSorter(sub_graph).prepare()
    except CycleError as exc:
        errors.append(f"tbox subClassOf cycle detected: {exc.args[1]}")

    rel_map = {}
    rel_participating = set()
    for rel in relations:
        rid = rel.get("id") if isinstance(rel, dict) else None
        if not nonblank(rid):
            errors.append("tbox relation missing id")
            continue
        if rid in rel_map:
            errors.append(f"duplicate tbox relation: {rid}")
        rel_map[rid] = rel
        dom, rng = rel.get("domain"), rel.get("range")
        if dom not in class_ids:
            errors.append(f"tbox relation {rid}: unknown domain class {dom!r}")
        else:
            rel_participating.add(dom)
            if class_map[dom].get("kind") == "value_partition":
                errors.append(f"tbox relation {rid}: value_partition class {dom!r} cannot be a relation domain")
        if rng not in class_ids:
            errors.append(f"tbox relation {rid}: unknown range class {rng!r}")
        else:
            rel_participating.add(rng)
        if not nonblank(rel.get("definition")):
            errors.append(f"tbox relation {rid}: requires nonblank definition")
        for prop in rel.get("properties") or ():
            if prop not in _ALLOWED_PROPS:
                errors.append(f"tbox relation {rid}: unknown property {prop!r}")

    seen_groups = set()
    for group in disjoint_groups or ():
        if not isinstance(group, dict):
            errors.append("disjoint_group entry must be a mapping")
            continue
        gid = group.get("id")
        if not nonblank(gid):
            errors.append("disjoint_group missing id")
            continue
        if gid in seen_groups:
            errors.append(f"duplicate disjoint_group id: {gid}")
        seen_groups.add(gid)
        if not nonblank(group.get("reason")):
            errors.append(f"disjoint_group {gid}: requires nonblank reason")
        g_classes = group.get("classes")
        if not isinstance(g_classes, list) or len(g_classes) < 2:
            errors.append(f"disjoint_group {gid}: classes must be a list of at least 2 class IDs")
            continue
        if len(g_classes) != len(set(g_classes)):
            errors.append(f"disjoint_group {gid}: duplicate class ID in classes")
        for cid in g_classes:
            if cid not in class_ids:
                errors.append(f"disjoint_group {gid}: unknown class {cid!r}")

    tbox = TBox(classes, relations, property_chains, disjoint_groups=disjoint_groups)

    # Validate property_chains typing and composition.
    seen_chains = set()
    for ch in property_chains:
        if not isinstance(ch, dict):
            errors.append("property_chain entry must be a mapping")
            continue
        cid = ch.get("id")
        if not nonblank(cid):
            errors.append("property_chain missing id")
            continue
        if cid in seen_chains:
            errors.append(f"duplicate property_chain id: {cid}")
        seen_chains.add(cid)
        if not nonblank(ch.get("reason")):
            errors.append(f"property_chain {cid}: requires nonblank reason")
        first, second, implies = ch.get("first"), ch.get("second"), ch.get("implies")
        for label, rname in (("first", first), ("second", second), ("implies", implies)):
            if rname not in rel_map:
                errors.append(f"property_chain {cid}: unknown {label} relation {rname!r}")
        if first in rel_map and second in rel_map and implies in rel_map:
            r1, r2, r3 = rel_map[first], rel_map[second], rel_map[implies]
            join_ok = tbox.is_subkind(r1["range"], r2["domain"]) or tbox.is_subkind(r2["domain"], r1["range"])
            if not join_ok:
                errors.append(f"property_chain {cid}: {first}.range ({r1['range']}) does not compose with {second}.domain ({r2['domain']})")
            if not tbox.relation_allows(implies, r1["domain"], r2["range"]):
                errors.append(f"property_chain {cid}: {implies} ({r3['domain']} -> {r3['range']}) does not cover ({r1['domain']} -> {r2['range']})")

    # Enforce abstract classes have no direct (non-inherited) ABox members.
    if direct_members is not None:
        for cid, cls in class_map.items():
            if cls.get("is_abstract") is True and direct_members.get(cid):
                errors.append(f"abstract tbox class {cid!r} cannot have direct ABox members: {sorted(direct_members[cid])[:5]}")

    # Generic ABox disjointness enforcement (rolled up along subClassOf).
    rolled_members: dict[str, set[str]] = {cid: set(members.get(cid, ())) for cid in tbox.classes}
    for cid, ids in members.items():
        if cid in rolled_members:
            rolled_members[cid].update(ids)
        for anc in tbox._ancestors.get(cid, ()):
            rolled_members.setdefault(anc, set()).update(ids)

    checked_disj = set()
    for a, b in sorted(tbox._disjoint_pairs):
        pair = (a, b) if a <= b else (b, a)
        if pair in checked_disj:
            continue
        checked_disj.add(pair)
        overlap = sorted(rolled_members.get(a, set()) & rolled_members.get(b, set()))
        if overlap:
            errors.append(f"disjointWith violation between {a} and {b}: {overlap[:5]}")

    # Generic triple predicate, domain/range typing, and relation-algebra enforcement.
    by_pred: dict[str, list[tuple[str, str]]] = defaultdict(list)
    rel_ids = set(rel_map)
    for s, pred, o in triples:
        if pred not in rel_ids:
            errors.append(f"undeclared triple predicate {pred!r}")
            break
        rel = rel_map[pred]
        dom, rng = rel.get("domain"), rel.get("range")
        if dom in rolled_members and s not in rolled_members[dom]:
            errors.append(f"triple domain violation: ({s!r}, {pred!r}, {o!r}) subject not in {dom}")
        if rng in rolled_members and o not in rolled_members[rng]:
            errors.append(f"triple range violation: ({s!r}, {pred!r}, {o!r}) object not in {rng}")
        by_pred[pred].append((s, o))

    for rid, rel in rel_map.items():
        props = set(rel.get("properties") or ())
        edges = by_pred.get(rid, ())
        if not edges:
            continue
        edge_set = set(edges)
        if "functional" in props:
            seen_obj: dict[str, set[str]] = defaultdict(set)
            for s, o in edge_set:
                seen_obj[s].add(o)
            for s, objs in sorted(seen_obj.items()):
                if len(objs) > 1:
                    errors.append(f"functional relation violation on {rid}: {s!r} maps to {sorted(objs)}")
        if "irreflexive" in props:
            for s, o in sorted(edge_set):
                if s == o:
                    errors.append(f"irreflexive relation violation on {rid}: self-edge {s!r}")
        if "asymmetric" in props:
            for s, o in sorted(edge_set):
                if s != o and (o, s) in edge_set:
                    errors.append(f"asymmetric relation violation on {rid}: mutual edges {s!r} <-> {o!r}")
        if "symmetric" in props:
            for s, o in sorted(edge_set):
                if (o, s) not in edge_set:
                    errors.append(f"symmetric relation violation on {rid}: missing reverse edge {o!r} -> {s!r}")
        if "acyclic" in props:
            graph = defaultdict(set)
            for s, o in edge_set:
                graph[s].add(o)
            try:
                TopologicalSorter(graph).prepare()
            except CycleError as exc:
                errors.append(f"acyclic relation violation on {rid}: cycle {exc.args[1]}")

    # Zero dangling leaf classes (must participate directly or inherit from a participating parent).
    parents_used = {cls.get("subClassOf") for cls in class_map.values() if cls.get("subClassOf")}
    for cid in sorted(class_ids - parents_used):
        if not (tbox._ancestors.get(cid, frozenset()) & rel_participating):
            errors.append(f"dangling tbox leaf class {cid!r}: not used in any relation")

    return errors, tbox


# ---------------------------------------------------------------------------
# Unified Ontology IR codec (wire-compatible with umlxx schema_version: 1)
# ---------------------------------------------------------------------------

UMLXX_IR_VERSION = 1
RELATION_PROP_ORDER = (
    "transitive",
    "symmetric",
    "asymmetric",
    "irreflexive",
    "acyclic",
    "functional",
    "inverse_functional",
)
RELATION_PROP_FLAGS = {name: 1 << idx for idx, name in enumerate(RELATION_PROP_ORDER)}


def _relation_props_and_mask(props_in, raw_mask=0) -> tuple[list[str], int]:
    mask = int(raw_mask) if isinstance(raw_mask, int) and not isinstance(raw_mask, bool) else 0
    for item in props_in or ():
        if item in RELATION_PROP_FLAGS:
            mask |= RELATION_PROP_FLAGS[item]
    ordered = [name for name in RELATION_PROP_ORDER if mask & RELATION_PROP_FLAGS[name]]
    return ordered, mask


def export_umlxx_ir(
    classes,
    relations,
    *,
    property_chains=(),
    disjoint_groups=(),
    caveats=(),
    rules=(),
    mechanisms=(),
    glossary=(),
    datalog_rules=(),
    axioms=(),
) -> dict:
    """Export a TBox and optional epistemic metadata as umlxx Unified Ontology IR (schema_version: 1)."""
    concepts = []
    for c in classes or ():
        if not isinstance(c, dict) or not nonblank(c.get("id")):
            continue
        parents = []
        if nonblank(c.get("subClassOf")):
            parents.append(c["subClassOf"])
        for p in c.get("parents") or ():
            if nonblank(p) and p not in parents:
                parents.append(p)
        concepts.append({
            "name": str(c["id"]),
            "parents": parents,
            "is_abstract": bool(c.get("is_abstract", False)),
            "upper_category": str(c.get("role") or c.get("upper_category") or ""),
            "description": str(c.get("definition") or c.get("description") or c.get("name") or ""),
            "attrs": list(c.get("attrs") or ()),
        })

    rel_out = []
    for r in relations or ():
        if not isinstance(r, dict) or not nonblank(r.get("id")):
            continue
        domains = []
        if nonblank(r.get("domain")):
            domains.append(r["domain"])
        for d in r.get("domains") or ():
            if nonblank(d) and d not in domains:
                domains.append(d)
        ranges = []
        if nonblank(r.get("range")):
            ranges.append(r["range"])
        for rg in r.get("ranges") or ():
            if nonblank(rg) and rg not in ranges:
                ranges.append(rg)
        ordered_props, bitmask = _relation_props_and_mask(r.get("properties"), r.get("property_flags", 0))
        rel_out.append({
            "kind": str(r["id"]),
            "domains": domains,
            "ranges": ranges,
            "properties": ordered_props,
            "property_flags": bitmask,
            "inverse_of": str(r.get("inverse_of") or ""),
            "sub_property_of": str(r.get("sub_property_of") or ""),
            "description": str(r.get("definition") or r.get("description") or ""),
            "attrs": list(r.get("attrs") or ()),
        })

    pair_set: set[tuple[str, str]] = set()
    for c in classes or ():
        if not isinstance(c, dict) or not nonblank(c.get("id")):
            continue
        cid = str(c["id"])
        for other in c.get("disjointWith") or ():
            if nonblank(other) and other != cid:
                a, b = (cid, str(other)) if cid < str(other) else (str(other), cid)
                pair_set.add((a, b))
    for group in disjoint_groups or ():
        if not isinstance(group, dict):
            continue
        members = sorted({str(m) for m in (group.get("classes") or ()) if nonblank(m)})
        for i, a in enumerate(members):
            for b in members[i + 1:]:
                pair_set.add((a, b))
    disjoint_pairs = [{"concept_a": a, "concept_b": b} for a, b in sorted(pair_set)]

    chains_out = []
    for ch in property_chains or ():
        if not isinstance(ch, dict):
            continue
        first = ch.get("first") or ch.get("first_relation")
        second = ch.get("second") or ch.get("second_relation")
        implies = ch.get("implies") or ch.get("implied_relation")
        if nonblank(first) and nonblank(second) and nonblank(implies):
            chains_out.append({
                "first_relation": str(first),
                "second_relation": str(second),
                "implied_relation": str(implies),
            })

    return {
        "schema_version": UMLXX_IR_VERSION,
        "concepts": concepts,
        "relations": rel_out,
        "disjoint_pairs": disjoint_pairs,
        "property_chains": chains_out,
        "caveats": list(caveats or ()),
        "rules": list(rules or ()),
        "mechanisms": list(mechanisms or ()),
        "glossary": list(glossary or ()),
        "datalog_rules": list(datalog_rules or ()),
        "axioms": list(axioms or ()),
        "vocabularies": {
            "epistemic_truth": ["pass", "unknown", "fail", "conflict"],
            "proof_ceilings": ["A", "B", "C", "D"],
            "verification_calculi": [
                "deductive_exhaustive",
                "deductive_falsifiable",
                "inductive_empirical",
            ],
        },
    }


def import_umlxx_ir(doc: dict) -> dict:
    """Import an umlxx Unified Ontology IR (schema_version: 1) dict into DesignVerify TBox shape."""
    if not isinstance(doc, dict):
        raise ValueError("umlxx ontology IR: expected an object")
    if doc.get("schema_version") != UMLXX_IR_VERSION:
        raise ValueError(
            f"umlxx ontology IR: expected schema_version {UMLXX_IR_VERSION}, got {doc.get('schema_version')!r}"
        )

    disjoint_by_cls: dict[str, set[str]] = defaultdict(set)
    disjoint_groups = []
    for idx, pair in enumerate(doc.get("disjoint_pairs") or ()):
        if not isinstance(pair, dict):
            continue
        a, b = pair.get("concept_a"), pair.get("concept_b")
        if nonblank(a) and nonblank(b) and a != b:
            disjoint_by_cls[a].add(b)
            disjoint_by_cls[b].add(a)
            disjoint_groups.append({
                "id": f"disjoint:{idx + 1}",
                "classes": sorted((str(a), str(b))),
                "reason": "Imported from umlxx disjoint_pairs.",
            })

    classes = []
    for c in doc.get("concepts") or ():
        if not isinstance(c, dict) or not nonblank(c.get("name")):
            continue
        cid = str(c["name"])
        parents = [str(p) for p in (c.get("parents") or ()) if nonblank(p)]
        classes.append({
            "id": cid,
            "name": cid,
            "role": str(c.get("upper_category") or ""),
            "kind": "entity",
            "is_abstract": bool(c.get("is_abstract", False)),
            "subClassOf": parents[0] if parents else None,
            "parents": parents,
            "disjointWith": sorted(disjoint_by_cls.get(cid, ())),
            "definition": str(c.get("description") or ""),
            "attrs": list(c.get("attrs") or ()),
        })

    relations = []
    for r in doc.get("relations") or ():
        if not isinstance(r, dict) or not nonblank(r.get("kind")):
            continue
        domains = [str(d) for d in (r.get("domains") or ()) if nonblank(d)]
        ranges = [str(rg) for rg in (r.get("ranges") or ()) if nonblank(rg)]
        ordered_props, _ = _relation_props_and_mask(r.get("properties"), r.get("property_flags", 0))
        relations.append({
            "id": str(r["kind"]),
            "domain": domains[0] if domains else None,
            "range": ranges[0] if ranges else None,
            "domains": domains,
            "ranges": ranges,
            "properties": ordered_props,
            "inverse_of": str(r.get("inverse_of") or ""),
            "sub_property_of": str(r.get("sub_property_of") or ""),
            "definition": str(r.get("description") or ""),
            "attrs": list(r.get("attrs") or ()),
        })

    property_chains = []
    for idx, ch in enumerate(doc.get("property_chains") or ()):
        if not isinstance(ch, dict):
            continue
        first, second, implies = ch.get("first_relation"), ch.get("second_relation"), ch.get("implied_relation")
        if nonblank(first) and nonblank(second) and nonblank(implies):
            property_chains.append({
                "id": f"chain:{idx + 1}",
                "first": str(first),
                "second": str(second),
                "implies": str(implies),
            })

    return {
        "schema_version": UMLXX_IR_VERSION,
        "classes": classes,
        "relations": relations,
        "disjoint_groups": disjoint_groups,
        "property_chains": property_chains,
        "caveats": list(doc.get("caveats") or ()),
        "rules": list(doc.get("rules") or ()),
        "mechanisms": list(doc.get("mechanisms") or ()),
        "glossary": list(doc.get("glossary") or ()),
        "datalog_rules": list(doc.get("datalog_rules") or ()),
        "axioms": list(doc.get("axioms") or ()),
    }


# ---------------------------------------------------------------------------
# Unified IR merging & pure-Python standards serializers (JSON-LD, Turtle, CLIF)
# ---------------------------------------------------------------------------

UMLXX_CONTAINS_UNION: dict[str, tuple[list[str], list[str]]] = {
    "contains": (
        ["Agent", "Artifact", "Behavior", "UINode"],
        ["Artifact", "Behavior", "UINode"],
    ),
}

_OWL_PROP_TYPES: dict[str, str] = {
    "transitive": "owl:TransitiveProperty",
    "symmetric": "owl:SymmetricProperty",
    "asymmetric": "owl:AsymmetricProperty",
    "irreflexive": "owl:IrreflexiveProperty",
    "functional": "owl:FunctionalProperty",
    "inverse_functional": "owl:InverseFunctionalProperty",
}


def _dedup_ordered(items) -> list:
    out = []
    seen = set()
    for item in items or ():
        if item not in seen:
            seen.add(item)
            out.append(item)
    return out


def _dedup_dicts(base_items, overlay_items, key_fields: tuple[str, ...]) -> list[dict]:
    out = []
    seen = set()
    for seq in (base_items or (), overlay_items or ()):
        for item in seq:
            if not isinstance(item, dict):
                continue
            key = None
            for kf in key_fields:
                if nonblank(item.get(kf)):
                    key = (kf, str(item[kf]))
                    break
            if key is None:
                key = ("json", str(sorted(item.items())))
            if key in seen:
                continue
            seen.add(key)
            out.append(dict(item))
    return out


def merge_umlxx_irs(
    base_ir: dict,
    overlay_ir: dict,
    *,
    union_relations: dict[str, tuple[list[str], list[str]]] | None = None,
) -> dict:
    """Merge two umlxx Unified Ontology IR (schema_version: 1) dicts without mutating inputs."""
    concepts_by_name: dict[str, dict] = {}
    concept_order: list[str] = []
    for src in (base_ir, overlay_ir):
        for c in src.get("concepts") or ():
            if not isinstance(c, dict) or not nonblank(c.get("name")):
                continue
            name = str(c["name"])
            if name not in concepts_by_name:
                concepts_by_name[name] = {
                    "name": name,
                    "parents": _dedup_ordered(str(p) for p in (c.get("parents") or ()) if nonblank(p)),
                    "is_abstract": bool(c.get("is_abstract", False)),
                    "upper_category": str(c.get("upper_category") or ""),
                    "description": str(c.get("description") or ""),
                    "attrs": _dedup_ordered(c.get("attrs") or ()),
                }
                concept_order.append(name)
            else:
                cur = concepts_by_name[name]
                cur["parents"] = _dedup_ordered([
                    *cur["parents"],
                    *(str(p) for p in (c.get("parents") or ()) if nonblank(p)),
                ])
                if not cur["upper_category"] and c.get("upper_category"):
                    cur["upper_category"] = str(c["upper_category"])
                if not cur["description"] and c.get("description"):
                    cur["description"] = str(c["description"])
                cur["attrs"] = _dedup_ordered([*cur["attrs"], *(c.get("attrs") or ())])

    rels_by_kind: dict[str, dict] = {}
    rel_order: list[str] = []
    for src in (base_ir, overlay_ir):
        for r in src.get("relations") or ():
            if not isinstance(r, dict) or not nonblank(r.get("kind")):
                continue
            kind = str(r["kind"])
            props, mask = _relation_props_and_mask(r.get("properties"), r.get("property_flags", 0))
            if kind not in rels_by_kind:
                rels_by_kind[kind] = {
                    "kind": kind,
                    "domains": _dedup_ordered(str(d) for d in (r.get("domains") or ()) if nonblank(d)),
                    "ranges": _dedup_ordered(str(rg) for rg in (r.get("ranges") or ()) if nonblank(rg)),
                    "properties": props,
                    "property_flags": mask,
                    "inverse_of": str(r.get("inverse_of") or ""),
                    "sub_property_of": str(r.get("sub_property_of") or ""),
                    "description": str(r.get("description") or ""),
                    "attrs": _dedup_ordered(r.get("attrs") or ()),
                }
                rel_order.append(kind)
            else:
                cur = rels_by_kind[kind]
                cur["domains"] = _dedup_ordered([
                    *cur["domains"],
                    *(str(d) for d in (r.get("domains") or ()) if nonblank(d)),
                ])
                cur["ranges"] = _dedup_ordered([
                    *cur["ranges"],
                    *(str(rg) for rg in (r.get("ranges") or ()) if nonblank(rg)),
                ])
                merged_props, merged_mask = _relation_props_and_mask(
                    [*cur["properties"], *props], cur["property_flags"] | mask
                )
                cur["properties"] = merged_props
                cur["property_flags"] = merged_mask
                if not cur["inverse_of"] and r.get("inverse_of"):
                    cur["inverse_of"] = str(r["inverse_of"])
                if not cur["sub_property_of"] and r.get("sub_property_of"):
                    cur["sub_property_of"] = str(r["sub_property_of"])
                if not cur["description"] and r.get("description"):
                    cur["description"] = str(r["description"])
                cur["attrs"] = _dedup_ordered([*cur["attrs"], *(r.get("attrs") or ())])

    if union_relations:
        for kind, (domains, ranges) in union_relations.items():
            if kind in rels_by_kind:
                cur = rels_by_kind[kind]
                cur["domains"] = _dedup_ordered([*domains, *cur["domains"]])
                cur["ranges"] = _dedup_ordered([*ranges, *cur["ranges"]])

    pair_set: set[tuple[str, str]] = set()
    for src in (base_ir, overlay_ir):
        for pair in src.get("disjoint_pairs") or ():
            if not isinstance(pair, dict):
                continue
            a, b = pair.get("concept_a"), pair.get("concept_b")
            if nonblank(a) and nonblank(b) and a != b:
                sa, sb = str(a), str(b)
                pair_set.add((sa, sb) if sa < sb else (sb, sa))
    disjoint_pairs = [{"concept_a": a, "concept_b": b} for a, b in sorted(pair_set)]

    chain_set: set[tuple[str, str, str]] = set()
    property_chains = []
    for src in (base_ir, overlay_ir):
        for ch in src.get("property_chains") or ():
            if not isinstance(ch, dict):
                continue
            first, second, implies = (
                ch.get("first_relation"), ch.get("second_relation"), ch.get("implied_relation")
            )
            if nonblank(first) and nonblank(second) and nonblank(implies):
                key = (str(first), str(second), str(implies))
                if key not in chain_set:
                    chain_set.add(key)
                    property_chains.append({
                        "first_relation": key[0],
                        "second_relation": key[1],
                        "implied_relation": key[2],
                    })

    voc = dict(base_ir.get("vocabularies") or {})
    for k, v in (overlay_ir.get("vocabularies") or {}).items():
        if k not in voc:
            voc[k] = list(v) if isinstance(v, list) else v

    return {
        "schema_version": UMLXX_IR_VERSION,
        "concepts": [concepts_by_name[n] for n in concept_order],
        "relations": [rels_by_kind[k] for k in rel_order],
        "disjoint_pairs": disjoint_pairs,
        "property_chains": property_chains,
        "caveats": _dedup_dicts(base_ir.get("caveats"), overlay_ir.get("caveats"), ("id", "name")),
        "rules": _dedup_dicts(base_ir.get("rules"), overlay_ir.get("rules"), ("id", "rule_id")),
        "mechanisms": _dedup_dicts(base_ir.get("mechanisms"), overlay_ir.get("mechanisms"), ("id", "name")),
        "glossary": _dedup_dicts(base_ir.get("glossary"), overlay_ir.get("glossary"), ("term", "id")),
        "datalog_rules": _dedup_dicts(base_ir.get("datalog_rules"), overlay_ir.get("datalog_rules"), ("id", "name")),
        "axioms": _dedup_dicts(base_ir.get("axioms"), overlay_ir.get("axioms"), ("id", "name")),
        "vocabularies": voc,
    }


def _ttl_escape(text: str) -> str:
    return (
        str(text)
        .replace("\\", "\\\\")
        .replace('"', '\\"')
        .replace("\r", "\\r")
        .replace("\n", "\\n")
        .replace("\t", "\\t")
    )


def _curie_local(raw: str) -> str:
    return "".join(ch if (ch.isalnum() or ch in ("_", "-", ".")) else "_" for ch in str(raw))


def _disjoint_map(ir: dict) -> dict[str, list[str]]:
    out: dict[str, set[str]] = defaultdict(set)
    for pair in ir.get("disjoint_pairs") or ():
        if not isinstance(pair, dict):
            continue
        a, b = pair.get("concept_a"), pair.get("concept_b")
        if nonblank(a) and nonblank(b) and a != b:
            out[str(a)].add(str(b))
    return {k: sorted(v) for k, v in out.items()}


def _chains_by_implied(ir: dict) -> dict[str, list[tuple[str, str]]]:
    out: dict[str, list[tuple[str, str]]] = defaultdict(list)
    for ch in ir.get("property_chains") or ():
        if not isinstance(ch, dict):
            continue
        first, second, implies = (
            ch.get("first_relation"), ch.get("second_relation"), ch.get("implied_relation")
        )
        if nonblank(first) and nonblank(second) and nonblank(implies):
            out[str(implies)].append((str(first), str(second)))
    return out


def ir_to_jsonld(
    ir: dict,
    *,
    base_iri: str = "https://opsiclear-web.github.io/DesignVerify/ontology#",
) -> dict:
    """Serialize a schema_version: 1 Unified Ontology IR dict to W3C JSON-LD."""
    ont_iri = base_iri.rstrip("#/")
    graph: list[dict] = [
        {
            "@id": ont_iri,
            "@type": "owl:Ontology",
            "rdfs:label": "DesignVerify Ontology",
            "dv:schemaVersion": ir.get("schema_version", UMLXX_IR_VERSION),
        }
    ]
    disj_map = _disjoint_map(ir)
    chains_map = _chains_by_implied(ir)

    for c in ir.get("concepts") or ():
        if not isinstance(c, dict) or not nonblank(c.get("name")):
            continue
        name = str(c["name"])
        node: dict = {
            "@id": f"dv:{_curie_local(name)}",
            "@type": "owl:Class",
            "dv:isAbstract": bool(c.get("is_abstract", False)),
        }
        if nonblank(c.get("upper_category")):
            node["dv:upperCategory"] = str(c["upper_category"])
        if c.get("parents"):
            node["rdfs:subClassOf"] = [{"@id": f"dv:{_curie_local(p)}"} for p in c["parents"] if nonblank(p)]
        if name in disj_map:
            node["owl:disjointWith"] = [{"@id": f"dv:{_curie_local(o)}"} for o in disj_map[name]]
        if nonblank(c.get("description")):
            node["rdfs:comment"] = str(c["description"])
        graph.append(node)

    for r in ir.get("relations") or ():
        if not isinstance(r, dict) or not nonblank(r.get("kind")):
            continue
        kind = str(r["kind"])
        props, _ = _relation_props_and_mask(r.get("properties"), r.get("property_flags", 0))
        types = ["owl:ObjectProperty", *(_OWL_PROP_TYPES[p] for p in props if p in _OWL_PROP_TYPES)]
        node = {
            "@id": f"dv:{_curie_local(kind)}",
            "@type": types,
        }
        if "acyclic" in props:
            node["dv:isAcyclic"] = True
        if r.get("domains"):
            node["rdfs:domain"] = [{"@id": f"dv:{_curie_local(d)}"} for d in r["domains"] if nonblank(d)]
        if r.get("ranges"):
            node["rdfs:range"] = [{"@id": f"dv:{_curie_local(rg)}"} for rg in r["ranges"] if nonblank(rg)]
        if nonblank(r.get("inverse_of")):
            node["owl:inverseOf"] = {"@id": f"dv:{_curie_local(r['inverse_of'])}"}
        if nonblank(r.get("sub_property_of")):
            node["rdfs:subPropertyOf"] = {"@id": f"dv:{_curie_local(r['sub_property_of'])}"}
        if kind in chains_map:
            node["owl:propertyChainAxiom"] = [
                {"@list": [{"@id": f"dv:{_curie_local(p1)}"}, {"@id": f"dv:{_curie_local(p2)}"}]}
                for p1, p2 in chains_map[kind]
            ]
        if nonblank(r.get("description")):
            node["rdfs:comment"] = str(r["description"])
        graph.append(node)

    for rule in ir.get("rules") or ():
        if not isinstance(rule, dict):
            continue
        rid = rule.get("id") or rule.get("rule_id")
        if not nonblank(rid):
            continue
        rnode: dict = {
            "@id": f"dv:rule_{_curie_local(rid)}",
            "@type": "dv:Rule",
            "dv:id": str(rid),
        }
        if nonblank(rule.get("title")):
            rnode["rdfs:label"] = str(rule["title"])
        if nonblank(rule.get("description") or rule.get("rule")):
            rnode["rdfs:comment"] = str(rule.get("description") or rule.get("rule"))
        graph.append(rnode)

    for mech in ir.get("mechanisms") or ():
        if not isinstance(mech, dict) or not nonblank(mech.get("id")):
            continue
        mnode: dict = {
            "@id": f"dv:mech_{_curie_local(mech['id'])}",
            "@type": "dv:FailureMechanism",
            "dv:id": str(mech["id"]),
        }
        if nonblank(mech.get("name")):
            mnode["rdfs:label"] = str(mech["name"])
        if nonblank(mech.get("summary") or mech.get("description")):
            mnode["rdfs:comment"] = str(mech.get("summary") or mech.get("description"))
        graph.append(mnode)

    for cav in ir.get("caveats") or ():
        if not isinstance(cav, dict) or not nonblank(cav.get("id")):
            continue
        cnode: dict = {
            "@id": f"dv:caveat_{_curie_local(cav['id'])}",
            "@type": "dv:ObservationCaveat",
            "dv:id": str(cav["id"]),
        }
        if nonblank(cav.get("label") or cav.get("name")):
            cnode["rdfs:label"] = str(cav.get("label") or cav.get("name"))
        if nonblank(cav.get("description") or cav.get("meaning")):
            cnode["rdfs:comment"] = str(cav.get("description") or cav.get("meaning"))
        graph.append(cnode)

    for term in ir.get("glossary") or ():
        if not isinstance(term, dict):
            continue
        label = term.get("term") or term.get("id")
        if not nonblank(label):
            continue
        gnode: dict = {
            "@id": f"dv:term_{_curie_local(label)}",
            "@type": "skos:Concept",
            "skos:prefLabel": str(label),
        }
        if nonblank(term.get("definition")):
            gnode["skos:definition"] = str(term["definition"])
        graph.append(gnode)

    return {
        "@context": {
            "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
            "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
            "owl": "http://www.w3.org/2002/07/owl#",
            "skos": "http://www.w3.org/2004/02/skos/core#",
            "dv": base_iri,
        },
        "@graph": graph,
    }


def ir_to_turtle(
    ir: dict,
    *,
    base_iri: str = "https://opsiclear-web.github.io/DesignVerify/ontology#",
) -> str:
    """Serialize a schema_version: 1 Unified Ontology IR dict to W3C Turtle (.ttl)."""
    ont_iri = base_iri.rstrip("#/")
    lines = [
        "@prefix rdf: <http://www.w3.org/1999/02/22-rdf-syntax-ns#> .",
        "@prefix rdfs: <http://www.w3.org/2000/01/rdf-schema#> .",
        "@prefix owl: <http://www.w3.org/2002/07/owl#> .",
        "@prefix skos: <http://www.w3.org/2004/02/skos/core#> .",
        f"@prefix dv: <{base_iri}> .",
        "",
        f"<{ont_iri}> a owl:Ontology ;",
        '  rdfs:label "DesignVerify Ontology" .',
        "",
    ]
    disj_map = _disjoint_map(ir)
    chains_map = _chains_by_implied(ir)

    for c in ir.get("concepts") or ():
        if not isinstance(c, dict) or not nonblank(c.get("name")):
            continue
        name = str(c["name"])
        preds = [f"dv:{_curie_local(name)} a owl:Class"]
        if nonblank(c.get("upper_category")):
            preds.append(f'  dv:upperCategory "{_ttl_escape(c["upper_category"])}"')
        for p in c.get("parents") or ():
            if nonblank(p):
                preds.append(f"  rdfs:subClassOf dv:{_curie_local(p)}")
        for o in disj_map.get(name, ()):
            preds.append(f"  owl:disjointWith dv:{_curie_local(o)}")
        if nonblank(c.get("description")):
            preds.append(f'  rdfs:comment "{_ttl_escape(c["description"])}"')
        lines.append(" ;\n".join(preds) + " .")

    for r in ir.get("relations") or ():
        if not isinstance(r, dict) or not nonblank(r.get("kind")):
            continue
        kind = str(r["kind"])
        props, _ = _relation_props_and_mask(r.get("properties"), r.get("property_flags", 0))
        types = ["owl:ObjectProperty", *(_OWL_PROP_TYPES[p] for p in props if p in _OWL_PROP_TYPES)]
        preds = [f"dv:{_curie_local(kind)} a {', '.join(types)}"]
        if "acyclic" in props:
            preds.append("  dv:isAcyclic true")
        for d in r.get("domains") or ():
            if nonblank(d):
                preds.append(f"  rdfs:domain dv:{_curie_local(d)}")
        for rg in r.get("ranges") or ():
            if nonblank(rg):
                preds.append(f"  rdfs:range dv:{_curie_local(rg)}")
        if nonblank(r.get("inverse_of")):
            preds.append(f"  owl:inverseOf dv:{_curie_local(r['inverse_of'])}")
        if nonblank(r.get("sub_property_of")):
            preds.append(f"  rdfs:subPropertyOf dv:{_curie_local(r['sub_property_of'])}")
        for p1, p2 in chains_map.get(kind, ()):
            preds.append(f"  owl:propertyChainAxiom ( dv:{_curie_local(p1)} dv:{_curie_local(p2)} )")
        if nonblank(r.get("description")):
            preds.append(f'  rdfs:comment "{_ttl_escape(r["description"])}"')
        lines.append(" ;\n".join(preds) + " .")

    for rule in ir.get("rules") or ():
        if not isinstance(rule, dict):
            continue
        rid = rule.get("id") or rule.get("rule_id")
        if not nonblank(rid):
            continue
        preds = [f"dv:rule_{_curie_local(rid)} a dv:Rule", f'  dv:id "{_ttl_escape(rid)}"']
        if nonblank(rule.get("title")):
            preds.append(f'  rdfs:label "{_ttl_escape(rule["title"])}"')
        if nonblank(rule.get("description") or rule.get("rule")):
            preds.append(f'  rdfs:comment "{_ttl_escape(rule.get("description") or rule.get("rule"))}"')
        lines.append(" ;\n".join(preds) + " .")

    for mech in ir.get("mechanisms") or ():
        if not isinstance(mech, dict) or not nonblank(mech.get("id")):
            continue
        preds = [f"dv:mech_{_curie_local(mech['id'])} a dv:FailureMechanism", f'  dv:id "{_ttl_escape(mech["id"])}"']
        if nonblank(mech.get("name")):
            preds.append(f'  rdfs:label "{_ttl_escape(mech["name"])}"')
        if nonblank(mech.get("summary") or mech.get("description")):
            preds.append(f'  rdfs:comment "{_ttl_escape(mech.get("summary") or mech.get("description"))}"')
        lines.append(" ;\n".join(preds) + " .")

    for cav in ir.get("caveats") or ():
        if not isinstance(cav, dict) or not nonblank(cav.get("id")):
            continue
        preds = [f"dv:caveat_{_curie_local(cav['id'])} a dv:ObservationCaveat", f'  dv:id "{_ttl_escape(cav["id"])}"']
        if nonblank(cav.get("label") or cav.get("name")):
            preds.append(f'  rdfs:label "{_ttl_escape(cav.get("label") or cav.get("name"))}"')
        if nonblank(cav.get("description") or cav.get("meaning")):
            preds.append(f'  rdfs:comment "{_ttl_escape(cav.get("description") or cav.get("meaning"))}"')
        lines.append(" ;\n".join(preds) + " .")

    for term in ir.get("glossary") or ():
        if not isinstance(term, dict):
            continue
        label = term.get("term") or term.get("id")
        if not nonblank(label):
            continue
        preds = [f"dv:term_{_curie_local(label)} a skos:Concept", f'  skos:prefLabel "{_ttl_escape(label)}"']
        if nonblank(term.get("definition")):
            preds.append(f'  skos:definition "{_ttl_escape(term["definition"])}"')
        lines.append(" ;\n".join(preds) + " .")

    return "\n".join(lines) + "\n"


def _clif_sym(name: str) -> str:
    return "".join(ch if (ch.isalnum() or ch in ("_", "-")) else "_" for ch in str(name))


def ir_to_clif(ir: dict) -> str:
    """Serialize a schema_version: 1 Unified Ontology IR dict to ISO/IEC 24707 CLIF."""
    lines = ["(cl-text designverify-ontology"]

    for c in ir.get("concepts") or ():
        if not isinstance(c, dict) or not nonblank(c.get("name")):
            continue
        cname = _clif_sym(c["name"])
        for p in c.get("parents") or ():
            if nonblank(p):
                lines.append(f"  (forall (x) (if ({cname} x) ({_clif_sym(p)} x)))")

    for pair in ir.get("disjoint_pairs") or ():
        if not isinstance(pair, dict):
            continue
        a, b = pair.get("concept_a"), pair.get("concept_b")
        if nonblank(a) and nonblank(b) and a != b:
            lines.append(f"  (forall (x) (not (and ({_clif_sym(a)} x) ({_clif_sym(b)} x))))")

    for r in ir.get("relations") or ():
        if not isinstance(r, dict) or not nonblank(r.get("kind")):
            continue
        rk = _clif_sym(r["kind"])
        for d in r.get("domains") or ():
            if nonblank(d):
                lines.append(f"  (forall (x y) (if ({rk} x y) ({_clif_sym(d)} x)))")
        for rg in r.get("ranges") or ():
            if nonblank(rg):
                lines.append(f"  (forall (x y) (if ({rk} x y) ({_clif_sym(rg)} y)))")
        props, _ = _relation_props_and_mask(r.get("properties"), r.get("property_flags", 0))
        if "transitive" in props:
            lines.append(f"  (forall (x y z) (if (and ({rk} x y) ({rk} y z)) ({rk} x z)))")
        if "symmetric" in props:
            lines.append(f"  (forall (x y) (if ({rk} x y) ({rk} y x)))")
        if "asymmetric" in props:
            lines.append(f"  (forall (x y) (if ({rk} x y) (not ({rk} y x))))")
        if "irreflexive" in props:
            lines.append(f"  (forall (x) (not ({rk} x x)))")
        if "functional" in props:
            lines.append(f"  (forall (x y z) (if (and ({rk} x y) ({rk} x z)) (= y z)))")
        if "inverse_functional" in props:
            lines.append(f"  (forall (x y z) (if (and ({rk} x z) ({rk} y z)) (= x y)))")

    for ch in ir.get("property_chains") or ():
        if not isinstance(ch, dict):
            continue
        first, second, implies = (
            ch.get("first_relation"), ch.get("second_relation"), ch.get("implied_relation")
        )
        if nonblank(first) and nonblank(second) and nonblank(implies):
            lines.append(
                f"  (forall (x y z) (if (and ({_clif_sym(first)} x y) ({_clif_sym(second)} y z)) "
                f"({_clif_sym(implies)} x z)))"
            )

    lines.append(")")
    return "\n".join(lines) + "\n"


def format_ontology_ir(ir_doc: dict, fmt: str | None) -> dict:
    """Serialize a Unified Ontology IR dict according to the requested export format."""
    if not fmt or fmt in ("umlxx-ir", "umlxx-overlay"):
        return ir_doc
    if fmt == "jsonld":
        return ir_to_jsonld(ir_doc)
    if fmt == "turtle":
        return {"format": "turtle", "text": ir_to_turtle(ir_doc)}
    if fmt == "clif":
        return {"format": "clif", "text": ir_to_clif(ir_doc)}
    raise ValueError(f"Unsupported ontology format: {fmt!r}")
