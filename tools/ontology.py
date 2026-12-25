"""Principled internal ontology framework: joins TBox/vocabularies with the validated rule graph."""
from __future__ import annotations

from collections import defaultdict, deque
from graphlib import CycleError, TopologicalSorter
from pathlib import Path

import catalog as catalog_mod
from decisions import load_decisions, load_looks, owners, scope_label
from primitives import nonblank
from tbox import (
    AXIOMS, GRAPH, ONTOLOGY_PATH, PROOF_CEILINGS, TBox, TIERS, VERIFICATION_CALCULI,
    _REQUIRED_ROLES, _VOCAB_KEYS,
    derive_closure, export_umlxx_ir, load_vocabularies, proof_ceiling,
    validate_tbox_and_abox, verification_calculus,
)


def _load_inputs(catalog=None, decisions=None, looks=None):
    if catalog is None:
        bundle = catalog_mod.load_bundle("default")
        return bundle["catalog"], (decisions if decisions is not None else bundle["decisions"]), (
            {lk["id"]: lk for lk in looks} if isinstance(looks, list) else (looks if looks is not None else bundle["looks"])
        )
    _, _, _, evidence, _, rules = catalog
    if decisions is None:
        decisions = load_decisions(GRAPH / "decisions.yaml", rules)
    if looks is None:
        looks = load_looks(GRAPH / "looks.yaml", decisions, evidence)
    if isinstance(looks, list):
        looks = {lk["id"]: lk for lk in looks}
    return catalog, decisions, looks


def load_ontology(catalog=None, decisions=None, looks=None, path: Path = ONTOLOGY_PATH):
    """Load and join the formal ontology with the validated rule graph."""
    catalog, decisions, looks = _load_inputs(catalog, decisions, looks)
    _, elements, principles, evidence, checks, rules = catalog

    raw = catalog_mod.load(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping")

    vocabs = load_vocabularies(path)
    adopted_rules = {rid: r for rid, r in rules.items() if catalog_mod.adopted(r)}
    by_rule = owners(decisions)

    classes = raw.get("classes") or []
    relations = raw.get("relations") or []
    property_chains = raw.get("property_chains") or []
    disjoint_groups = raw.get("disjoint_groups") or []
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
            "axiom": rule.get("axiom"),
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
        if node["axiom"]:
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
            triples.append((f"caveat:{cav}", "masks", rid))
    for src, targets in sorted(prereq_fwd.items()):
        for tgt in targets:
            triples.append((src, "entails_prerequisite", tgt))
    for tension in tensions:
        for rid in tension["rules"]:
            triples.append((tension["scope"], "tensions_with", rid))

    tbox_engine = TBox(classes, relations, property_chains, disjoint_groups=disjoint_groups)
    covered_rules = {r for m in mechanisms.values() for r in (*m["primary"], *m["secondary"])}

    ontology = {
        "path": str(path),
        "tbox": {
            "classes": classes,
            "relations": relations,
            "property_chains": property_chains,
            "disjoint_groups": disjoint_groups,
        },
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
    members = _class_members(ontology, tbox_engine)
    ontology["stats"] = {
        "classes": len(classes),
        "relations": len(relations),
        "property_chains": len(property_chains),
        "disjoint_groups": len(disjoint_groups),
        "class_counts": {cid: len(members.get(cid, ())) for cid in tbox_engine.classes},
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
        "Caveat": {f"caveat:{cav}" for cav in ontology["caveats"]},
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


def validate_ontology(ontology):
    """Validate TBox typing, vocabularies, property chains, disjointness, relation algebra, mechanism coverage, and stratification."""
    errors = []
    tbox_classes = ontology["tbox"]["classes"]
    tbox_relations = ontology["tbox"]["relations"]
    property_chains = ontology["tbox"].get("property_chains") or []
    disjoint_groups = ontology["tbox"].get("disjoint_groups") or []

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

    tbox_preview = TBox(tbox_classes, tbox_relations, property_chains, disjoint_groups=disjoint_groups)
    members = _class_members(ontology, tbox_preview)
    tbox_errors, _ = validate_tbox_and_abox(
        tbox_classes,
        tbox_relations,
        property_chains,
        members,
        ontology["triples"],
        allowed_roles=_REQUIRED_ROLES,
        disjoint_groups=disjoint_groups,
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
        if node["axiom"] is not None and node["axiom"] not in voc_axioms:
            errors.append(f"{rid}: invalid axiom {node['axiom']!r}")
        if node["axiom"] is None and node["tier"] not in ("H3", "H4"):
            errors.append(f"{rid}: null axiom is permitted only in H3 or H4, not {node['tier']}")
        if node["scope"].startswith("look:") != (node["tier"] == "H5"):
            errors.append(f"{rid}: look:* scope vs H5 tier mismatch ({node['scope']!r}, {node['tier']!r})")
        if node["tier"] == "tier0" and not node["has_model"]:
            errors.append(f"{rid}: tier0 rule must carry a Lean model")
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
        axiom_label=(
            AXIOMS.get(node["axiom"], "")
            if node["axiom"]
            else "Ungrounded · Tier 2 hygiene or local review trigger"
        ),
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


def to_umlxx_ir(ontology) -> dict:
    """Export the DesignVerify rulebook ontology as umlxx Unified Ontology IR (schema_version: 1)."""
    tbox_data = ontology["tbox"]
    caveats_out = [
        {
            "id": cid,
            "description": str(spec.get("description") or "") if isinstance(spec, dict) else "",
            "masks": list(spec.get("masks") or ()) if isinstance(spec, dict) else [],
            "unmask_action": str(spec.get("unmask_action") or "") if isinstance(spec, dict) else "",
        }
        for cid, spec in sorted(ontology["caveats"].items())
    ]
    prereq_rev = ontology["prerequisites"]["reverse"]
    rules_out = [
        {
            "rule_id": rid,
            "category": node["elements"][0] if node["elements"] else "",
            "proof_ceiling": node["proof_ceiling"],
            "verification_calculus": node["verification_calculus"],
            "epistemic_tier": node["tier"],
            "prerequisites": sorted(prereq_rev.get(rid, ())),
            "summary": node["title"],
        }
        for rid, node in sorted(ontology["entities"]["rules"].items())
    ]
    mechs_out = [
        {
            "id": mid,
            "name": m["name"],
            "summary": m["summary"],
            "primary_rules": list(m["primary"]),
            "secondary_rules": list(m["secondary"]),
            "necessary_rules": list(m["necessary"]),
            "shared_fact_signal": bool(m["shared_element_signal"]),
            "discriminating_test": m["discriminating_test"],
            "remediation": m["remedy"],
        }
        for mid, m in sorted(ontology["mechanisms"].items())
    ]
    glossary_out = []
    for eid, el in sorted(ontology["entities"]["elements"].items()):
        glossary_out.append({
            "id": eid,
            "pref_label": str(el.get("name") or eid) if isinstance(el, dict) else str(el),
            "alt_labels": [],
            "hidden_labels": [],
            "broader": "",
            "domain": "element",
            "definition": str(el.get("summary") or el.get("definition") or "") if isinstance(el, dict) else "",
        })
    for pid, pr in sorted(ontology["entities"]["principles"].items()):
        glossary_out.append({
            "id": pid,
            "pref_label": str(pr.get("name") or pid) if isinstance(pr, dict) else str(pr),
            "alt_labels": [],
            "hidden_labels": [],
            "broader": "",
            "domain": "principle",
            "definition": str(pr.get("summary") or pr.get("definition") or "") if isinstance(pr, dict) else "",
        })
    return export_umlxx_ir(
        tbox_data["classes"],
        tbox_data["relations"],
        property_chains=tbox_data.get("property_chains") or (),
        disjoint_groups=tbox_data.get("disjoint_groups") or (),
        caveats=caveats_out,
        rules=rules_out,
        mechanisms=mechs_out,
        glossary=glossary_out,
    )
