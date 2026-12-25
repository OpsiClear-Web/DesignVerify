"""Layer-0 pure ontology TBox engine, controlled vocabularies, closure, and rule classifiers."""
from __future__ import annotations

from collections import defaultdict
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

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
_EXHAUSTIVE_VIAS = frozenset({
    "profile", "graph", "brief", "model", "range", "order", "preserve",
    "projection", "transition", "edit", "scale", "partition", "browser",
})
GENERIC_TRACE_VIAS = frozenset({"projection", "range", "transition", "preserve", "order", "partition", "edit", "scale"})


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


def proof_ceiling(rule):
    """Map an adopted rule deterministically to its honest proof ceiling (A, B, C or D)."""
    model = rule.get("model")
    via = model.get("via") if isinstance(model, dict) else None
    if (
        rule.get("check") == "user-test"
        or via == "release"
        or model is None
        or (rule.get("tier") == "tier0-normative" and via in GENERIC_TRACE_VIAS)
    ):
        return "D"
    if via in GENERIC_TRACE_VIAS:
        return "C"
    if rule.get("tier") in ("tier0", "tier1") and via not in GENERIC_TRACE_VIAS and via != "release":
        return "A"
    return "B"


def verification_calculus(rule):
    """Classify an adopted rule's Popperian verification calculus."""
    model = rule.get("model")
    via = model.get("via") if isinstance(model, dict) else None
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
            cur = self.classes[cid].get("subClassOf")
            while cur and cur not in anc and cur in self.classes:
                anc.add(cur)
                cur = self.classes[cur].get("subClassOf")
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
