"""Principled internal ontology framework: single-source vocabularies, minimal TBox, generic ABox validation, and fixpoint closure."""
from __future__ import annotations

from collections import defaultdict, deque
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

from decisions import scope_label
from measure import load_yaml, nonblank


GRAPH = Path(__file__).resolve().parent.parent / "graph"
ONTOLOGY_PATH = GRAPH / "ontology.yaml"
_REQUIRED_ROLES = {"domain", "normative", "epistemic", "verification", "causal"}
_ALLOWED_PROPS = {"acyclic", "irreflexive", "functional", "asymmetric", "transitive", "symmetric"}
_VOCAB_KEYS = (
    "evidence_kinds", "tiers", "axioms", "proof_ceilings",
    "verification_calculi", "inference_calculi",
)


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


class TBox:
    """Minimal, enforced TBox closure over classes (subClassOf, disjointWith) and relations."""

    def __init__(self, classes, relations, property_chains=()):
        self.classes = {
            c["id"]: c for c in classes if isinstance(c, dict) and nonblank(c.get("id"))
        }
        self.relations = {
            r["id"]: r for r in relations if isinstance(r, dict) and nonblank(r.get("id"))
        }
        self.property_chains = list(property_chains or ())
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

        # Symmetric disjointness, inherited down subClassOf.
        for cid, spec in self.classes.items():
            for other in spec.get("disjointWith") or ():
                if other not in self.classes:
                    continue
                for sub_a in self._descendants[cid]:
                    for sub_b in self._descendants[other]:
                        self._disjoint_pairs.add((sub_a, sub_b))
                        self._disjoint_pairs.add((sub_b, sub_a))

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


def _load_inputs(catalog=None, decisions=None, looks=None):
    import build

    if catalog is None:
        bundle = build.load_bundle("default")
        return bundle["catalog"], (decisions if decisions is not None else bundle["decisions"]), (
            {lk["id"]: lk for lk in looks} if isinstance(looks, list) else (looks if looks is not None else bundle["looks"])
        )
    _, _, _, evidence, _, rules = catalog
    if decisions is None:
        from decisions import load_decisions

        decisions = load_decisions(build.GRAPH / "decisions.yaml", rules)
    if looks is None:
        from decisions import load_looks

        looks = load_looks(build.GRAPH / "looks.yaml", decisions, evidence)
    if isinstance(looks, list):
        looks = {lk["id"]: lk for lk in looks}
    return catalog, decisions, looks


def load_ontology(catalog=None, decisions=None, looks=None, path: Path = ONTOLOGY_PATH):
    """Load and join the formal ontology with the validated rule graph."""
    import build
    from decisions import owners
    from rulebook import proof_ceiling, verification_calculus

    catalog, decisions, looks = _load_inputs(catalog, decisions, looks)
    _, elements, principles, evidence, checks, rules = catalog

    raw = load_yaml(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping")

    vocabs = load_vocabularies(path)
    adopted_rules = {rid: r for rid, r in rules.items() if build.adopted(r)}
    by_rule = owners(decisions)

    classes = raw.get("classes") or []
    relations = raw.get("relations") or []
    property_chains = raw.get("property_chains") or []
    caveats = raw.get("caveats") or {}
    prerequisites_raw = raw.get("prerequisites") or []
    tensions_raw = list(raw.get("tensions") or [])
    mechanisms_raw = raw.get("mechanisms") or []

    prereq_fwd = defaultdict(list)
    prereq_rev = defaultdict(list)
    prereq_reasons = {}
    for edge in prerequisites_raw:
        if not isinstance(edge, dict):
            continue
        src = edge.get("source")
        reason = edge.get("reason", "")
        for tgt in edge.get("targets") or ():
            prereq_fwd[src].append(tgt)
            prereq_rev[tgt].append(src)
            prereq_reasons[(src, tgt)] = reason

    tensions = [
        {
            "scope": item.get("scope"),
            "rules": list(item.get("rules") or ()),
            "reason": item.get("reason", ""),
            "source": "ontology",
        }
        for item in tensions_raw
        if isinstance(item, dict)
    ]
    for look_id, look in sorted(looks.items()):
        tensions.append({
            "scope": f"look:{look_id}",
            "rules": list(look.get("watch") or ()),
            "reason": f"Declared look {look['name']} commonly risks these rules.",
            "source": f"looks:{look_id}",
        })

    mechanisms = {
        mech["id"]: {
            "id": mech["id"],
            "name": mech.get("name", ""),
            "summary": mech.get("summary", ""),
            "elements": list(mech.get("elements") or ()),
            "axioms": list(mech.get("axioms") or ()),
            "primary": list(mech.get("primary") or ()),
            "secondary": list(mech.get("secondary") or ()),
            "necessary": list(mech.get("necessary") or ()),
            "shared_element_signal": bool(mech.get("shared_element_signal", False)),
            "discriminating_test": mech.get("discriminating_test", ""),
            "remedy": mech.get("remedy", ""),
        }
        for mech in mechanisms_raw
        if isinstance(mech, dict) and nonblank(mech.get("id"))
    }

    all_theorems = set()
    rule_nodes = {}
    for rid, rule in sorted(adopted_rules.items()):
        dec = by_rule[rid]
        when = dec.get("when")
        proofs = list(rule.get("proofs") or ())
        all_theorems.update(proofs)
        ev_refs = list(rule.get("evidence") or ())
        rule_nodes[rid] = {
            "id": rid,
            "title": rule["title"],
            "level": rule["level"],
            "tier": rule.get("tier", ""),
            "axiom": rule.get("axiom", ""),
            "proof_ceiling": proof_ceiling(rule),
            "verification_calculus": verification_calculus(rule),
            "check": rule["check"],
            "elements": list(rule.get("elements") or ()),
            "principles": list(rule.get("principles") or ()),
            "evidence_sources": ev_refs,
            "evidence_kinds": sorted({evidence[e]["kind"] for e in ev_refs if e in evidence}),
            "proofs": proofs,
            "decision": dec["id"],
            "scope": when or "universal",
            "scope_label": scope_label(when),
            "priority": dec["priority"],
            "has_model": "model" in rule,
        }

    triples = []
    for rid, node in rule_nodes.items():
        for el in node["elements"]:
            triples.append((rid, "constrains", el))
        for pr in node["principles"]:
            triples.append((rid, "serves", pr))
        triples.append((rid, "grounded_in", node["axiom"]))
        triples.append((rid, "stratified_at", node["tier"]))
        triples.append((rid, "bounded_by", node["proof_ceiling"]))
        triples.append((rid, "verified_via_calculus", node["verification_calculus"]))
        triples.append((rid, "verified_by", node["check"]))
        for ek in node["evidence_kinds"]:
            triples.append((rid, "supported_by", ek))
        for es in node["evidence_sources"]:
            triples.append((rid, "cited_by", es))
        for thm in node["proofs"]:
            triples.append((rid, "proved_by", thm))
        triples.append((rid, "owned_by", node["decision"]))
    for dec in decisions:
        triples.append((dec["id"], "scoped_to", dec.get("when") or "universal"))
    for look_id, look in sorted(looks.items()):
        triples.append((look_id, "claims", look["claim"]))
        for watched in look.get("watch") or ():
            triples.append((look_id, "risks", watched))
        if look.get("set_by"):
            triples.append((look["set_by"], "implies_scope", look_id))
    for mid, mech in sorted(mechanisms.items()):
        for rid in (*mech["primary"], *mech["secondary"]):
            triples.append((mid, "manifests_as", rid))
    for cav, spec in sorted(caveats.items()):
        for rid in (spec.get("masks") or () if isinstance(spec, dict) else ()):
            triples.append((cav, "masks", rid))
    for src, targets in sorted(prereq_fwd.items()):
        for tgt in targets:
            triples.append((src, "entails_prerequisite", tgt))
    for tension in tensions:
        for rid in tension["rules"]:
            triples.append((tension["scope"], "tensions_with", rid))

    tbox_engine = TBox(classes, relations, property_chains)
    covered_rules = {r for m in mechanisms.values() for r in (*m["primary"], *m["secondary"])}

    ontology = {
        "path": str(path),
        "tbox": {"classes": classes, "relations": relations, "property_chains": property_chains},
        "tbox_engine": tbox_engine,
        "vocabularies": vocabs,
        "raw_vocabularies": raw.get("vocabularies") or {},
        "entities": {
            "elements": elements,
            "principles": principles,
            "axioms": vocabs["AXIOMS"],
            "tiers": vocabs["TIERS"],
            "proof_ceilings": vocabs["PROOF_CEILINGS"],
            "verification_calculi": vocabs["VERIFICATION_CALCULI"],
            "inference_calculi": vocabs["INFERENCE_CALCULI"],
            "checks": checks,
            "evidence_kinds": vocabs["EVIDENCE_KINDS"],
            "evidence_sources": evidence,
            "lean_theorems": sorted(all_theorems),
            "rules": rule_nodes,
            "decisions": {d["id"]: d for d in decisions},
            "looks": looks,
        },
        "caveats": caveats,
        "prerequisites": {
            "raw": prerequisites_raw,
            "forward": dict(prereq_fwd),
            "reverse": dict(prereq_rev),
            "reasons": prereq_reasons,
        },
        "tensions": tensions,
        "mechanisms": mechanisms,
        "raw_mechanisms": mechanisms_raw,
        "triples": triples,
    }
    closure = derive_closure(ontology)
    ontology["closure"] = closure
    ontology["stats"] = {
        "classes": len(classes),
        "relations": len(relations),
        "property_chains": len(property_chains),
        "rules": len(adopted_rules),
        "evidence_sources": len(evidence),
        "lean_theorems": len(all_theorems),
        "decisions": len(decisions),
        "looks": len(looks),
        "caveats": len(caveats),
        "prerequisite_edges": sum(len(v) for v in prereq_fwd.values()),
        "tensions": len(tensions),
        "mechanisms": len(mechanisms),
        "mechanism_covered_rules": len(covered_rules & set(adopted_rules)),
        "triples": len(triples),
        "derived_triples": closure["derived_count"],
        "verification_calculi": {
            mode: sum(1 for n in rule_nodes.values() if n["verification_calculus"] == mode)
            for mode in vocabs["VERIFICATION_CALCULI"]
        },
        "proof_ceilings": {
            key: sum(1 for n in rule_nodes.values() if n["proof_ceiling"] == key)
            for key in vocabs["PROOF_CEILINGS"]
        },
    }
    return ontology


def _class_members(ontology, tbox: TBox) -> dict[str, set[str]]:
    """Build typed ABox membership sets rolled up along subClassOf."""
    ent = ontology["entities"]
    scopes = set()
    for dec in ent["decisions"].values():
        scopes.add(dec.get("when") or "universal")
    for look in ent["looks"].values():
        if look.get("set_by"):
            scopes.add(look["set_by"])
    for t in ontology["tensions"]:
        if nonblank(t.get("scope")):
            scopes.add(t["scope"])

    direct = {
        "Element": set(ent["elements"]),
        "Principle": set(ent["principles"]),
        "Scope": scopes,
        "Decision": set(ent["decisions"]),
        "Rule": set(ent["rules"]),
        "Look": set(ent["looks"]),
        "AxiomFamily": set(ent["axioms"]),
        "EpistemicTier": set(ent["tiers"]),
        "ProofCeiling": set(ent["proof_ceilings"]),
        "VerificationCalculus": set(ent["verification_calculi"]),
        "Caveat": set(ontology["caveats"]),
        "CheckMethod": set(ent["checks"]),
        "EvidenceKind": set(ent["evidence_kinds"]),
        "EvidenceSource": set(ent["evidence_sources"]),
        "LeanTheorem": set(ent["lean_theorems"]),
        "FailureMechanism": set(ontology["mechanisms"]),
    }
    members: dict[str, set[str]] = {cid: set() for cid in tbox.classes}
    for cid, ids in direct.items():
        if cid in members:
            members[cid].update(ids)
        for anc in tbox._ancestors.get(cid, ()):
            members.setdefault(anc, set()).update(ids)
    return members


def validate_tbox_and_abox(
    classes,
    relations,
    property_chains,
    members,
    triples,
    *,
    allowed_roles=_REQUIRED_ROLES,
):
    """Validate TBox classes, relations, property chains, disjointness, and ABox relation algebra."""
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
        if rng not in class_ids:
            errors.append(f"tbox relation {rid}: unknown range class {rng!r}")
        else:
            rel_participating.add(rng)
        if not nonblank(rel.get("definition")):
            errors.append(f"tbox relation {rid}: requires nonblank definition")
        for prop in rel.get("properties") or ():
            if prop not in _ALLOWED_PROPS:
                errors.append(f"tbox relation {rid}: unknown property {prop!r}")

    tbox = TBox(classes, relations, property_chains)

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


def validate_ontology(ontology):
    """Validate TBox typing, vocabularies, property chains, disjointness, relation algebra, mechanism coverage, and stratification."""
    errors = []
    tbox_classes = ontology["tbox"]["classes"]
    tbox_relations = ontology["tbox"]["relations"]
    property_chains = ontology["tbox"].get("property_chains") or []

    # 0. Controlled vocabularies validation.
    raw_voc = ontology.get("raw_vocabularies")
    if isinstance(raw_voc, dict) and raw_voc:
        for key in _VOCAB_KEYS:
            section = raw_voc.get(key)
            if not isinstance(section, dict) or not section:
                errors.append(f"vocabularies.{key}: must be a non-empty mapping")
                continue
            for vkey, val in section.items():
                if key == "tiers":
                    if not isinstance(val, dict) or not nonblank(val.get("label")):
                        errors.append(f"vocabularies.tiers.{vkey}: requires nonblank label")
                    if "override_when" in (val if isinstance(val, dict) else {}) and not nonblank(val["override_when"]):
                        errors.append(f"vocabularies.tiers.{vkey}: override_when must be nonblank")
                elif not nonblank(val):
                    errors.append(f"vocabularies.{key}.{vkey}: requires nonblank label")

    tbox_preview = TBox(tbox_classes, tbox_relations, property_chains)
    members = _class_members(ontology, tbox_preview)
    tbox_errors, _ = validate_tbox_and_abox(
        tbox_classes,
        tbox_relations,
        property_chains,
        members,
        ontology["triples"],
        allowed_roles=_REQUIRED_ROLES,
    )
    errors.extend(tbox_errors)

    adopted = set(ontology["entities"]["rules"])
    elements = set(ontology["entities"]["elements"])
    voc_axioms = ontology["entities"]["axioms"]
    voc_tiers = ontology["entities"]["tiers"]

    for cav, spec in ontology["caveats"].items():
        if not isinstance(spec, dict):
            errors.append(f"caveat {cav}: expected mapping")
            continue
        if not nonblank(spec.get("description")) or not nonblank(spec.get("unmask_action")):
            errors.append(f"caveat {cav}: requires nonblank description and unmask_action")
        for rid in spec.get("masks") or ():
            if rid not in adopted:
                errors.append(f"caveat {cav}: masked rule {rid!r} is not an adopted rule")

    prereq_graph = {}
    for edge in ontology["prerequisites"]["raw"]:
        if not isinstance(edge, dict):
            errors.append("prerequisite edge must be a mapping")
            continue
        src = edge.get("source")
        targets = edge.get("targets") or ()
        if src not in adopted:
            errors.append(f"prerequisite source {src!r} is not an adopted rule")
            continue
        if not nonblank(edge.get("reason")):
            errors.append(f"prerequisite {src}: requires nonblank reason")
        if not targets:
            errors.append(f"prerequisite {src}: requires non-empty targets")
        prereq_graph.setdefault(src, set())
        for tgt in targets:
            if tgt not in adopted:
                errors.append(f"prerequisite {src}: target {tgt!r} is not an adopted rule")
                continue
            if tgt == src:
                errors.append(f"prerequisite {src}: self-edge forbidden")
            prereq_graph[src].add(tgt)
    try:
        TopologicalSorter(prereq_graph).prepare()
    except CycleError as exc:
        errors.append(f"prerequisite cycle detected: {exc.args[1]}")

    for tension in ontology["tensions"]:
        if not nonblank(tension.get("scope")):
            errors.append("tension missing scope")
        if not nonblank(tension.get("reason")):
            errors.append(f"tension {tension.get('scope')!r}: requires nonblank reason")
        for rid in tension.get("rules") or ():
            if rid not in adopted:
                errors.append(f"tension {tension.get('scope')!r}: rule {rid!r} is not an adopted rule")

    seen_mechs = set()
    covered_rules = set()
    for mech in ontology["raw_mechanisms"]:
        if not isinstance(mech, dict):
            errors.append("mechanism entry must be a mapping")
            continue
        mid = mech.get("id")
        if not nonblank(mid):
            errors.append("mechanism missing id")
            continue
        if mid in seen_mechs:
            errors.append(f"duplicate mechanism id: {mid}")
        seen_mechs.add(mid)
        for field in ("name", "summary", "discriminating_test", "remedy"):
            if not nonblank(mech.get(field)):
                errors.append(f"mechanism {mid}: requires nonblank {field}")
        primary = list(mech.get("primary") or ())
        secondary = list(mech.get("secondary") or ())
        necessary = list(mech.get("necessary") or ())
        if not primary:
            errors.append(f"mechanism {mid}: primary rules must be non-empty")
        for label, group in (("primary", primary), ("secondary", secondary), ("necessary", necessary)):
            for rid in group:
                if rid not in adopted:
                    errors.append(f"mechanism {mid}: {label} rule {rid!r} is not an adopted rule")
                elif label in ("primary", "secondary"):
                    covered_rules.add(rid)
        if set(primary) & set(secondary):
            errors.append(f"mechanism {mid}: primary and secondary overlap: {sorted(set(primary) & set(secondary))}")
        if not set(necessary) <= set(primary):
            errors.append(f"mechanism {mid}: necessary must be a subset of primary: {sorted(set(necessary) - set(primary))}")
        for el in mech.get("elements") or ():
            if el not in elements:
                errors.append(f"mechanism {mid}: unknown element {el!r}")
        for ax in mech.get("axioms") or ():
            if ax not in voc_axioms:
                errors.append(f"mechanism {mid}: unknown axiom {ax!r}")

    uncovered = sorted(adopted - covered_rules)
    if uncovered:
        errors.append(f"adopted rules uncovered by any mechanism ({len(uncovered)}): {', '.join(uncovered[:10])}"
                      + ("..." if len(uncovered) > 10 else ""))

    for rid, node in ontology["entities"]["rules"].items():
        if node["tier"] not in voc_tiers:
            errors.append(f"{rid}: invalid tier {node['tier']!r}")
        if node["axiom"] not in voc_axioms:
            errors.append(f"{rid}: invalid axiom {node['axiom']!r}")
        if node["scope"].startswith("look:") != (node["tier"] == "H5"):
            errors.append(f"{rid}: look:* scope vs H5 tier mismatch ({node['scope']!r}, {node['tier']!r})")
        if node["tier"] == "tier0" and not node["has_model"]:
            errors.append(f"{rid}: tier0 rule must carry a Lean model")
        if node["axiom"] == "REVIEW" and node["tier"] in ("tier0", "tier0-normative", "tier1"):
            errors.append(f"{rid}: REVIEW axiom rule cannot sit in {node['tier']}")
        if not node["has_model"] and node["proof_ceiling"] != "D":
            errors.append(f"{rid}: unmodelled rule must have proof_ceiling 'D', got {node['proof_ceiling']!r}")
        if node["check"] == "user-test" and (node["proof_ceiling"] != "D" or node["verification_calculus"] != "inductive_empirical"):
            errors.append(f"{rid}: user-test rule must be ceiling 'D' and verification_calculus 'inductive_empirical'")

    return errors


def transitive_downstream(ontology, failed_rules):
    """Return {downstream_rule: [prerequisite_chain...]} for rules compromised by failed prerequisites."""
    fwd = ontology["prerequisites"]["forward"]
    failed = set(failed_rules)
    chains = defaultdict(list)
    for src in sorted(failed):
        queue = deque([[src]])
        seen = {src}
        while queue:
            path = queue.popleft()
            for nxt in fwd.get(path[-1], ()):
                if nxt in seen:
                    continue
                seen.add(nxt)
                new_path = [*path, nxt]
                if nxt not in failed:
                    chains[nxt].append(new_path)
                queue.append(new_path)
    return dict(sorted(chains.items()))


def rule_neighborhood(ontology, rid):
    """Return the full ontological neighborhood for one adopted rule ID."""
    node = ontology["entities"]["rules"].get(rid)
    if node is None:
        return None
    fwd = ontology["prerequisites"]["forward"]
    rev = ontology["prerequisites"]["reverse"]
    downstream = transitive_downstream(ontology, [rid])

    upstream = []
    seen = {rid}
    queue = deque(rev.get(rid, ()))
    while queue:
        cur = queue.popleft()
        if cur in seen:
            continue
        seen.add(cur)
        upstream.append(cur)
        queue.extend(rev.get(cur, ()))

    mechs = []
    for mid, mech in sorted(ontology["mechanisms"].items()):
        if rid in mech["primary"]:
            role = "necessary" if rid in mech["necessary"] else "primary"
        elif rid in mech["secondary"]:
            role = "secondary"
        else:
            continue
        mechs.append({"id": mid, "name": mech["name"], "role": role})

    masked_by = [
        {"caveat": cav, "description": spec["description"], "unmask_action": spec["unmask_action"]}
        for cav, spec in sorted(ontology["caveats"].items())
        if rid in (spec.get("masks") or ())
    ]
    tensions = [
        {"scope": t["scope"], "reason": t["reason"], "source": t["source"]}
        for t in ontology["tensions"]
        if rid in t["rules"]
    ]
    return dict(
        node,
        tier_label=TIERS.get(node["tier"], ""),
        axiom_label=AXIOMS.get(node["axiom"], ""),
        proof_ceiling_label=PROOF_CEILINGS.get(node["proof_ceiling"], ""),
        verification_calculus_label=VERIFICATION_CALCULI.get(node["verification_calculus"], ""),
        direct_prerequisites=list(rev.get(rid, ())),
        transitive_prerequisites=sorted(upstream),
        direct_downstream=list(fwd.get(rid, ())),
        transitive_downstream=downstream,
        mechanisms=mechs,
        masked_by=masked_by,
        tensions=tensions,
    )


def export_ontology(ontology):
    """Build deterministic JSON-serializable relational ontology artifact for views/ontology.json."""
    voc = ontology["vocabularies"]
    closure = ontology.get("closure") or derive_closure(ontology)
    rule_relations = {
        rid: {
            "tier": node["tier"],
            "axiom": node["axiom"],
            "proof_ceiling": node["proof_ceiling"],
            "verification_calculus": node["verification_calculus"],
            "decision": node["decision"],
            "scope": node["scope"],
            "elements": node["elements"],
            "principles": node["principles"],
            "proofs": node["proofs"],
        }
        for rid, node in ontology["entities"]["rules"].items()
    }
    return {
        "stats": ontology["stats"],
        "vocabularies": {
            "evidence_kinds": voc["EVIDENCE_KINDS"],
            "tiers": voc["TIERS"],
            "h_overrides": voc["H_OVERRIDES"],
            "axioms": voc["AXIOMS"],
            "proof_ceilings": voc["PROOF_CEILINGS"],
            "verification_calculi": voc["VERIFICATION_CALCULI"],
            "inference_calculi": voc["INFERENCE_CALCULI"],
        },
        "tbox": ontology["tbox"],
        "closure_summary": {
            "asserted_count": closure["asserted_count"],
            "derived_count": closure["derived_count"],
            "property_chains": len(ontology["tbox"].get("property_chains") or ()),
        },
        "caveats": {k: ontology["caveats"][k] for k in sorted(ontology["caveats"])},
        "prerequisites": ontology["prerequisites"]["raw"],
        "tensions": ontology["tensions"],
        "mechanisms": [ontology["mechanisms"][k] for k in sorted(ontology["mechanisms"])],
        "rule_relations": rule_relations,
    }
