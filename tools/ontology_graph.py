"""Canonical Ontopsy graph/0.1 for the asserted DesignVerify rulebook.

Rule IDs are unchanged. Other node IDs are Kind:<asserted ID>, so selectors
and caveats retain their own prefixes (Scope:look:glass, Caveat:caveat:styles).
The native encoder orders records by ID and object fields lexically.
"""
from __future__ import annotations

from operator import itemgetter
from urllib.parse import quote

from ontology import _class_members


def _nodes(ont_data: dict) -> tuple[dict, list]:
    entities = ont_data["entities"]
    fields = {
        "Caveat": (ont_data["caveats"], ("description", "unmask_action")),
        "CheckMethod": (entities["checks"], ("definition", "name")),
        "Decision": (entities["decisions"], ("intent", "priority", "remedy", "symptom")),
        "Element": (entities["elements"], ("definition", "name")),
        "EpistemicTier": (ont_data["raw_vocabularies"]["tiers"], ("label", "override_when")),
        "EvidenceSource": (entities["evidence_sources"], ("cite", "claim", "kind", "scope", "verify")),
        "FailureMechanism": (ont_data["mechanisms"], ("discriminating_test", "name", "remedy", "summary")),
        "Look": (entities["looks"], ("beware", "means", "name")),
        "Principle": (entities["principles"], ("definition", "name")),
        "Rule": (entities["rules"], ("level", "title")),
    }
    labels = {
        "AxiomFamily": entities["axioms"],
        "EvidenceKind": entities["evidence_kinds"],
        "ProofCeiling": entities["proof_ceilings"],
        "VerificationCalculus": entities["verification_calculi"],
    }
    nodes = {}
    evidences = []
    for kind, keys in _class_members(ont_data, ont_data["tbox_engine"]).items():
        for key in keys:
            node = {}
            if kind in fields:
                records, names = fields[kind]
                record = records[key.removeprefix("caveat:") if kind == "Caveat" else key]
                node["attrs"] = {name: record[name] for name in names if name in record}
            elif kind in labels:
                node["attrs"] = {"label": labels[kind][key]}
            if kind == "EvidenceSource":
                # What was observed is a declaration in the catalogue, not a product outcome.
                eid = f"evidence:{key}"
                evidences.append({
                    "authority": "hypothesis",
                    "id": eid,
                    "locator": {"file": "graph/evidence.yaml", "kind": "span"},
                    "origin": "declared",
                    "record_id": key,
                    "revision": "original",
                    "status": "observed",
                })
                node["evidence_ids"] = [eid]
            node["id"] = key if kind == "Rule" else f"{kind}:{key}"
            node["kind"] = kind
            nodes[kind, key] = node
    return nodes, evidences


def build_graph(ont_data: dict, ontology_sha256: str) -> dict:
    """Bind the loaded rulebook facts to the native ontology's semantic digest."""
    nodes, evidences = _nodes(ont_data)
    relations = ont_data["tbox_engine"].relations
    # Necessary rules are also primary; report the more specific role, as in rule_neighborhood.
    roles = {
        (mid, rid): role
        for mid, mechanism in ont_data["mechanisms"].items()
        for role in ("primary", "secondary", "necessary")
        for rid in mechanism[role]
    }
    edges = []
    for src, kind, dst in set(ont_data["triples"]):
        relation = relations[kind]
        target = nodes[relation["range"], dst]
        edge = {}
        if kind == "manifests_as":
            edge["attrs"] = {"role": roles[src, dst]}
        elif kind == "entails_prerequisite":
            edge["attrs"] = {"reason": ont_data["prerequisites"]["reasons"][src, dst]}
        edge["dst"] = target["id"]
        if kind == "cited_by":
            edge["evidence_ids"] = target["evidence_ids"]
        edge["id"] = f"{kind}/{quote(src, safe=':')}/{quote(dst, safe=':')}"
        edge["kind"] = kind
        edge["src"] = nodes[relation["domain"], src]["id"]
        edges.append(edge)

    by_id = itemgetter("id")
    edges.sort(key=by_id)
    evidences.sort(key=by_id)
    return {
        "edges": edges,
        "evidences": evidences,
        "graph_id": "designverify.rulebook",
        "nodes": sorted(nodes.values(), key=by_id),
        "ontology_sha256": ontology_sha256,
    }
