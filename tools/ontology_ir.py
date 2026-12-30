"""Pure-Python ontology IR exporter, completeness verifier, diff, and graph serializer.

Exports DesignVerify's unified rulebook and Target-UI ontology to canonical
`ontopsy-ir/0.1` JSON, `.ontopsy` DSL, DOT, and Mermaid. The art-history
completeness atlas is audited separately; only its schema is exported.

This module has zero dependency on external ontology or verification engines.
External engines (such as Ontopsy, KernelVerify, or umlxx, installed separately)
can consume the generated IR artifacts in `views/`.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path
from typing import Any

import catalog as catalog_mod
import ontology as ont_mod
import tbox as tbox_mod
import ui_bridge
import ui_model


ART_REFERENCE_PATH = tbox_mod.GRAPH / "art_reference.yaml"
ONTOPSY_IR_FORMAT = "ontopsy-ir/0.1"
COMPLETENESS_AXIOMS = {
    "principle-served": 'forall p:Principle : exists r:Rule : edge("serves", r, p)',
    "rule-manifested": 'forall r:Rule : exists m:FailureMechanism : edge("manifests_as", m, r)',
    "rule-primitive": 'forall r:Rule : exists p:ArtPrimitive : edge("constrains_primitive", r, p)',
    "rule-operator": 'forall r:Rule : exists o:FailureOperator : edge("guards_operator", r, o)',
}
_DISPOSITIONS = frozenset({
    "adopted_rule", "auditor_defense", "narrow_review", "generator_preset", "tier3_excluded_or_diagnostic",
})
_CELL_STATUSES = frozenset({"covered", "vacuous", "tier3_excluded"})
_GRAPH_FORMATS = frozenset({"dot", "mermaid"})


def load_art_reference(path: Path = ART_REFERENCE_PATH) -> dict[str, Any]:
    """Load graph/art_reference.yaml."""
    raw = catalog_mod.load(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    return raw


def _dsl_str(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _safe_id(value: str) -> str:
    return "".join(ch if ch.isalnum() or ch == "_" else "_" for ch in str(value))


def _canon_sha256(obj: Any) -> str:
    raw = json.dumps(obj, sort_keys=True, separators=(",", ":"), ensure_ascii=False, allow_nan=False).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def combined_ir(ont_data: dict, ui_ontology: dict | None = None) -> dict:
    """Overlay the Target-UI ontology on the rulebook in umlxx format."""
    return _merge_ui(ont_mod.to_umlxx_ir(ont_data), ui_ontology)


def _merge_ui(rulebook_ir: dict, ui_ontology: dict | None) -> dict:
    return tbox_mod.merge_umlxx_irs(
        rulebook_ir,
        ui_bridge.to_umlxx_ontology_ir(ui_ontology),
        union_relations=tbox_mod.UMLXX_CONTAINS_UNION,
    )


def _ontopsy_graph(combined: dict) -> tuple[dict, dict]:
    """Project the merged umlxx concepts and relations, including the atlas schema."""
    concepts: dict[str, dict[str, Any]] = {}
    for c in combined["concepts"]:
        name = c["name"].strip()
        entry: dict[str, Any] = {}
        parents = sorted(p for p in c["parents"] if p != name)
        if parents:
            entry["sub"] = parents
        if c["is_abstract"]:
            entry["abstract"] = True
        upper = c["upper_category"].strip()
        if upper:
            entry["upper"] = upper
        desc = c["description"].strip()
        if desc:
            entry["doc"] = desc
        concepts[name] = entry

    art_concepts = {
        "ArtPrimitive": "Irreducible visual, acoustic, typographic, temporal or control-loop primitive (0D-4D).",
        "FailureOperator": "Constitutional failure operator (O1-O8) crossed against art primitives.",
        "HistoricalLineage": "Art-history, perceptual-science, standards or HCI tradition mapped to honest dispositions.",
        "CompletenessCell": "One (ArtPrimitive, FailureOperator) cell in the completeness matrix.",
        "Tier3Exclusion": "Aesthetic myth, style dogma or ungraded diagnostic intentionally excluded from fault rules.",
    }
    for name, doc in art_concepts.items():
        concepts.setdefault(name, {"doc": doc})

    relations: dict[str, dict[str, Any]] = {}
    for r in combined["relations"]:
        kind = r["kind"].strip()
        entry = {}
        domains = sorted(d for d in r["domains"] if d in concepts)
        ranges = sorted(rg for rg in r["ranges"] if rg in concepts)
        if domains:
            entry["from"] = domains
        if ranges:
            entry["to"] = ranges
        # The merged UML flags already follow Ontopsy's bit order, not alphabetical order.
        if r["properties"]:
            entry["props"] = list(r["properties"])
        if r["inverse_of"]:
            entry["inverse"] = r["inverse_of"]
        if r["sub_property_of"]:
            entry["sub"] = r["sub_property_of"]
        desc = r["description"].strip()
        if desc:
            entry["doc"] = desc
        relations[kind] = entry

    art_relations = {
        "constrains_primitive": (["Rule"], ["ArtPrimitive"], "Rule constrains the referenced material primitive."),
        "guards_operator": (["Rule"], ["FailureOperator"], "Rule guards against the referenced failure operator."),
        "derived_from_lineage": (["Rule"], ["HistoricalLineage"], "Rule operationalizes a falsifiable kernel from this lineage."),
        "cell_for_primitive": (["CompletenessCell"], ["ArtPrimitive"], "Completeness matrix cell indexes this primitive."),
        "cell_for_operator": (["CompletenessCell"], ["FailureOperator"], "Completeness matrix cell indexes this operator."),
        "cell_covered_by": (["CompletenessCell"], ["Rule"], "Realizable cell is covered by these adopted rules."),
    }
    for rname, (dom, rng, doc) in art_relations.items():
        relations.setdefault(rname, {"from": dom, "to": rng, "doc": doc})

    return concepts, relations


def _ontopsy_tbox(combined: dict, ont_data: dict, ui_ont: dict) -> dict:
    """Keep the source disjoint group IDs and reasons, which umlxx reduces to pairs."""
    concepts, relations = _ontopsy_graph(combined)
    disjoint: dict[str, dict[str, Any]] = {}
    for source in (ont_data, ui_ont):
        for grp in source["tbox"].get("disjoint_groups") or ():
            gid = str(grp.get("id") or f"disjoint.{len(disjoint) + 1}")
            members = sorted(set(grp["classes"]))
            if gid in disjoint:
                raise ValueError(f"Duplicate disjoint group ID: {gid}")
            if len(members) < 2 or any(m not in concepts for m in members):
                raise ValueError(f"Invalid disjoint group {gid}: {members}")
            disjoint[gid] = {"of": members}
            if grp.get("reason"):
                disjoint[gid]["reason"] = str(grp["reason"])

    chains: dict[str, dict[str, Any]] = {}
    for idx, ch in enumerate(combined["property_chains"], 1):
        first = ch["first_relation"].strip()
        second = ch["second_relation"].strip()
        implied = ch["implied_relation"].strip()
        if first in relations and second in relations and implied in relations:
            cid = f"chain.{idx}.{first}_{second}"
            chains[cid] = {"seq": [first, second], "implies": implied}

    return {
        "concepts": dict(sorted(concepts.items())),
        "relations": dict(sorted(relations.items())),
        "disjoint": dict(sorted(disjoint.items())),
        "chains": dict(sorted(chains.items())),
        "cardinalities": [
            {"on": "CompletenessCell", "rel": "cell_for_operator", "min": 1, "max": 1},
            {"on": "CompletenessCell", "rel": "cell_for_primitive", "min": 1, "max": 1},
        ],
    }


def build_ontopsy_ir(ont_data: dict | None = None, ui_ont: dict | None = None) -> dict[str, Any]:
    """Export DesignVerify's unified ontology as canonical `ontopsy-ir/0.1` JSON dict."""
    return build_irs(ont_data or ont_mod.load_ontology(), ui_ont or ui_model.load_ui_ontology())[1]


def build_irs(ont_data: dict, ui_ont: dict) -> tuple[dict, dict[str, Any]]:
    """Build the umlxx overlay and Ontopsy export from the same loaded ontologies."""
    combined = combined_ir(ont_data, ui_ont)
    tbox = _ontopsy_tbox(combined, ont_data, ui_ont)

    caveats: dict[str, dict[str, Any]] = {}
    for cid, spec in sorted((ont_data.get("caveats") or {}).items()):
        entry: dict[str, Any] = {"label": str(spec.get("label") or cid)}
        masks = sorted({str(m) for m in (spec.get("masks") or ()) if m})
        if masks:
            entry["masks"] = masks
        if spec.get("description"):
            entry["doc"] = str(spec["description"])
        caveats[str(cid)] = entry

    prereq_rev = ont_data["prerequisites"]["reverse"]
    rules_map: dict[str, dict[str, Any]] = {}
    for rid, rnode in sorted((ont_data["entities"].get("rules") or {}).items()):
        r_entry: dict[str, Any] = {"title": str(rnode.get("title") or rid)}
        if rnode.get("level") and rnode["level"] != "should":
            r_entry["level"] = str(rnode["level"])
        if rnode.get("tier"):
            r_entry["tier"] = str(rnode["tier"])
        if rnode.get("axiom"):
            r_entry["axiom"] = str(rnode["axiom"])
        if rnode.get("proof_ceiling") and rnode["proof_ceiling"] != "B":
            r_entry["ceiling"] = str(rnode["proof_ceiling"])
        if rnode.get("verification_calculus") and rnode["verification_calculus"] != "deductive_falsifiable":
            r_entry["calculus"] = str(rnode["verification_calculus"])
        reqs = sorted(set(prereq_rev.get(rid) or ()))
        if reqs:
            r_entry["requires"] = reqs
        rules_map[rid] = r_entry

    mechanisms: dict[str, dict[str, Any]] = {}
    for mid, m in sorted((ont_data.get("mechanisms") or {}).items()):
        m_entry: dict[str, Any] = {"name": str(m.get("name") or mid)}
        for key in ("primary", "secondary", "necessary"):
            if m.get(key):
                m_entry[key] = sorted(set(m[key]))
        if m.get("discriminating_test"):
            m_entry["test"] = str(m["discriminating_test"])
        if m.get("remedy"):
            m_entry["remedy"] = str(m["remedy"])
        mechanisms[mid] = m_entry

    # Native snapshots require set-valued arrays to round-trip in canonical order.
    tension_keys = {
        (str(t["scope"]), tuple(sorted(set(t.get("rules") or ()))), str(t.get("reason") or ""))
        for t in (ont_data.get("tensions") or ())
        if isinstance(t, dict) and t.get("scope")
    }
    tensions = []
    for scope, rules, reason in sorted(tension_keys):
        tension = {"scope": scope, "rules": list(rules)}
        if reason:
            tension["reason"] = reason
        tensions.append(tension)

    voc_map: dict[str, list[dict[str, str]]] = {}
    raw_voc = ont_data.get("raw_vocabularies") or {}
    for vid, entries in sorted(raw_voc.items()):
        norm = []
        if isinstance(entries, dict):
            for k, v in sorted(entries.items()):
                if isinstance(v, dict):
                    item = {"key": str(k), "label": str(v.get("label") or k)}
                    if v.get("override_when"):
                        item["override_when"] = str(v["override_when"])
                    norm.append(item)
                else:
                    norm.append({"key": str(k), "label": str(v)})
        if norm:
            voc_map[str(vid)] = norm

    return combined, {
        "ir": ONTOPSY_IR_FORMAT,
        "meta": {
            "id": "designverify.unified",
            "title": "DesignVerify Unified Rulebook, Target-UI & Art-Reference Ontology",
            "version": catalog_mod.package_version(),
            "license": "AGPL-3.0-only",
            "base_iri": "https://opsiclear-web.github.io/DesignVerify/ontology#",
            "prefixes": {
                "dv": "https://opsiclear-web.github.io/DesignVerify/ontology#",
                "ontopsy": "https://ontopsy.org/ns#",
            },
        },
        "tbox": tbox,
        "epistemic": {
            "caveats": caveats,
            "rules": rules_map,
            "mechanisms": mechanisms,
            "tensions": tensions,
        },
        "logic": {
            "datalog": [
                'covered_cell(C) :- edge("cell_covered_by", C, R).',
                'covered_rule(R) :- edge("manifests_as", M, R).',
                'served_principle(P) :- edge("serves", R, P).',
            ],
            "axioms": sorted(COMPLETENESS_AXIOMS.values()),
        },
        "alignments": {
            "vocabularies": voc_map,
        },
    }


def export_ontopsy_dsl(ir_doc: dict[str, Any]) -> str:
    """Serialize an `ontopsy-ir/0.1` dict deterministically to `.ontopsy` DSL."""
    meta = ir_doc.get("meta") or {}
    lines = [f"ontology <{meta.get('base_iri', 'https://ontopsy.org/ontology/')}>"]
    meta_parts = [f'{k}={_dsl_str(meta[k])}' for k in ("id", "title", "version", "license") if meta.get(k)]
    if meta_parts:
        lines.append("meta " + " ".join(meta_parts))
    for pfx, iri in sorted((meta.get("prefixes") or {}).items()):
        lines.append(f"prefix {pfx}: <{iri}>")

    tbox = ir_doc.get("tbox") or {}
    for name, c in sorted((tbox.get("concepts") or {}).items()):
        head = ("abstract " if c.get("abstract") else "") + f"concept {name}"
        if c.get("sub"):
            head += " <: " + ", ".join(c["sub"])
        if c.get("upper"):
            head += f' upper={_dsl_str(c["upper"])}'
        if c.get("doc"):
            head += " " + _dsl_str(c["doc"])
        lines.append(head)
    for name, r in sorted((tbox.get("relations") or {}).items()):
        dom = " | ".join(r.get("from") or ()) or "_"
        rng = " | ".join(r.get("to") or ()) or "_"
        line = f"relation {name} : {dom} -> {rng}"
        if r.get("props"):
            line += " " + ", ".join(r["props"])
        if r.get("inverse"):
            line += f' inverse={r["inverse"]}'
        if r.get("sub"):
            line += f' sub={r["sub"]}'
        if r.get("doc"):
            line += " " + _dsl_str(r["doc"])
        lines.append(line)
    for gid, d in sorted((tbox.get("disjoint") or {}).items()):
        line = f"disjoint {gid} : " + " | ".join(d["of"])
        if d.get("reason"):
            line += " " + _dsl_str(d["reason"])
        lines.append(line)
    for cid, ch in sorted((tbox.get("chains") or {}).items()):
        lines.append(f"chain {cid} : " + " o ".join(ch["seq"]) + " => " + ch["implies"])
    for card in sorted((tbox.get("cardinalities") or ()), key=lambda x: (x.get("on", ""), x.get("rel", ""))):
        mx = "*" if card.get("max") is None else str(card["max"])
        lines.append(f'card {_dsl_str(card["on"])}.{card["rel"]} out {card.get("min", 0)}..{mx}')

    align = ir_doc.get("alignments") or {}
    for vid, entries in sorted((align.get("vocabularies") or {}).items()):
        lines.append(f"vocab {vid} {{")
        for item in sorted(entries, key=lambda x: x["key"]):
            eline = f'  entry {item["key"]} {_dsl_str(item["label"])}'
            if item.get("override_when"):
                eline += f' override_when={_dsl_str(item["override_when"])}'
            lines.append(eline)
        lines.append("}")

    epi = ir_doc.get("epistemic") or {}
    for cid, cav in sorted((epi.get("caveats") or {}).items()):
        line = f'caveat {cid} label={_dsl_str(cav["label"])}'
        if cav.get("masks"):
            line += f' masks={json.dumps(sorted(cav["masks"]), ensure_ascii=False)}'
        if cav.get("doc"):
            line += f' doc={_dsl_str(cav["doc"])}'
        lines.append(line)
    for rid, r in sorted((epi.get("rules") or {}).items()):
        parts = [f'rule {rid} title={_dsl_str(r["title"])}']
        for k in ("level", "tier"):
            if r.get(k):
                parts.append(f'{k}={r[k]}')
        if r.get("axiom"):
            parts.append(f'axiom={_dsl_str(r["axiom"])}')
        for k in ("ceiling", "calculus"):
            if r.get(k):
                parts.append(f'{k}={r[k]}')
        if r.get("requires"):
            parts.append(f'requires={json.dumps(sorted(r["requires"]), ensure_ascii=False)}')
        lines.append(" ".join(parts))
    for mid, m in sorted((epi.get("mechanisms") or {}).items()):
        parts = [f'mechanism {mid} {_dsl_str(m["name"])}']
        for key in ("primary", "secondary", "necessary"):
            if m.get(key):
                parts.append(f'{key}={json.dumps(sorted(m[key]), ensure_ascii=False)}')
        if m.get("test"):
            parts.append(f'test={_dsl_str(m["test"])}')
        if m.get("remedy"):
            parts.append(f'remedy={_dsl_str(m["remedy"])}')
        lines.append(" ".join(parts))
    for t in sorted((epi.get("tensions") or ()), key=lambda x: x.get("scope", "")):
        rules = " | ".join(sorted(t.get("rules") or ())) or "_"
        line = f'tension {t["scope"]} : {rules}'
        if t.get("reason"):
            line += " " + _dsl_str(t["reason"])
        lines.append(line)

    logic = ir_doc.get("logic") or {}
    for dl in sorted(logic.get("datalog") or ()):
        lines.append(f"datalog {dl}")
    for ax in sorted(logic.get("axioms") or ()):
        lines.append(f"axiom {ax}")
    return "\n".join(lines) + "\n"


def audit_completeness(ont_data: dict | None = None, art_ref: dict | None = None) -> dict[str, Any]:
    """Verify the 13 × 8 primitive × operator completeness atlas and lineage mappings in pure Python."""
    if ont_data is None:
        ont_data = ont_mod.load_ontology()
    if art_ref is None:
        art_ref = load_art_reference()

    errors: list[str] = []
    valid_rules = set(ont_data["entities"]["rules"])
    primitives = art_ref.get("primitives") or []
    operators = art_ref.get("operators") or []
    lineages = art_ref.get("lineages") or []
    matrix = art_ref.get("matrix") or []

    prim_ids = [p["id"] for p in primitives]
    op_ids = [o["id"] for o in operators]
    for name, domain in (
        ("rules", valid_rules), ("principles", ont_data["entities"]["principles"]),
        ("primitives", prim_ids), ("operators", op_ids), ("lineages", lineages),
    ):
        if not domain:
            errors.append(f"Empty completeness domain: {name}")
    if len(prim_ids) != len(set(prim_ids)):
        errors.append("Duplicate primitive IDs in art_reference.yaml")
    if len(op_ids) != len(set(op_ids)):
        errors.append("Duplicate operator IDs in art_reference.yaml")

    expected_cells = {(p, o) for p in prim_ids for o in op_ids}
    seen_cells: set[tuple[str, str]] = set()
    mapped_rules: set[str] = set()
    cells_covered = 0
    cells_vacuous = 0
    cells_tier3 = 0
    uncovered_cells: list[str] = []

    for cell in matrix:
        key = (cell.get("primitive"), cell.get("operator"))
        if key not in expected_cells:
            errors.append(f"Unexpected matrix cell: {key}")
            continue
        if key in seen_cells:
            errors.append(f"Duplicate matrix cell: {key}")
            continue
        seen_cells.add(key)
        st = cell.get("status")
        if st not in _CELL_STATUSES:
            errors.append(f"Invalid cell status {st!r} at {key}")
            uncovered_cells.append(f"{key[0]}:{key[1]}")
            continue
        if st == "covered":
            rlist = cell.get("rules") or []
            if not rlist:
                uncovered_cells.append(f"{key[0]}:{key[1]}")
                errors.append(f"Covered cell {key} has empty rules list")
            for rid in rlist:
                if rid not in valid_rules:
                    errors.append(f"Unknown rule {rid!r} in cell {key}")
                else:
                    mapped_rules.add(rid)
            cells_covered += 1
        elif st == "vacuous":
            cells_vacuous += 1
        else:
            cells_tier3 += 1

    for p, o in sorted(expected_cells - seen_cells):
        uncovered_cells.append(f"{p}:{o}")
        errors.append(f"Missing matrix cell: ({p}, {o})")

    unmapped_rules = sorted(valid_rules - mapped_rules)
    if unmapped_rules:
        errors.append(f"Adopted rules unmapped in art_reference matrix: {unmapped_rules}")

    served_principles = {pr for node in ont_data["entities"]["rules"].values() for pr in node["principles"]}
    unserved_principles = sorted(set(ont_data["entities"]["principles"]) - served_principles)
    if unserved_principles:
        errors.append(f"Principles with zero rules: {unserved_principles}")

    for lin in lineages:
        for c in lin.get("concepts") or ():
            disp = c.get("disposition")
            if disp not in _DISPOSITIONS:
                errors.append(f"Invalid disposition {disp!r} in lineage {lin.get('id')}")
            for rid in c.get("rules") or ():
                if rid not in valid_rules:
                    errors.append(f"Unknown rule {rid!r} in lineage {lin.get('id')}")

    return {
        "engine": "python",
        "ok": not errors,
        "ir_format": ONTOPSY_IR_FORMAT,
        "primitives_count": len(prim_ids),
        "operators_count": len(op_ids),
        "cells_total": len(expected_cells),
        "cells_covered": cells_covered,
        "cells_vacuous": cells_vacuous,
        "cells_tier3": cells_tier3,
        "uncovered_cells": sorted(uncovered_cells),
        "unmapped_rules": unmapped_rules,
        "unserved_principles": unserved_principles,
        "lineages_count": len(lineages),
        "errors": errors,
    }


def diff_ontology_ir(
    old_source: str | Path | dict[str, Any],
    new_ont_data: dict[str, Any] | None = None,
) -> dict[str, Any]:
    """Compute a semantic diff and Constitution A1.3 invalidated rules against a prior JSON IR snapshot."""
    if isinstance(old_source, dict):
        old_ir = old_source
    else:
        path = Path(old_source)
        if not path.is_file():
            raise ValueError(f"Ontology diff source not found: {path}")
        if path.suffix.lower() != ".json":
            raise ValueError(f"{path}: expected a .json ontology IR snapshot")
        parsed = json.loads(path.read_text(encoding="utf-8"))
        if not isinstance(parsed, dict):
            raise ValueError(f"{path}: expected a JSON object")
        old_ir = parsed

    new_ir = build_ontopsy_ir(new_ont_data)

    breaking: list[dict[str, str]] = []
    non_breaking: list[dict[str, str]] = []
    invalidated: set[str] = set()

    old_rules = (old_ir.get("epistemic") or {}).get("rules") or {}
    new_rules = (new_ir.get("epistemic") or {}).get("rules") or {}
    for rid in sorted(set(old_rules) - set(new_rules)):
        breaking.append({"kind": "rule_removed", "id": rid})
        invalidated.add(rid)
    for rid in sorted(set(new_rules) - set(old_rules)):
        non_breaking.append({"kind": "rule_added", "id": rid})
    for rid in sorted(set(old_rules) & set(new_rules)):
        if old_rules[rid] != new_rules[rid]:
            old_lvl = (old_rules[rid] or {}).get("level", "should")
            new_lvl = (new_rules[rid] or {}).get("level", "should")
            if old_lvl != new_lvl or old_rules[rid].get("requires") != new_rules[rid].get("requires"):
                breaking.append({"kind": "rule_changed", "id": rid})
                invalidated.add(rid)
            else:
                non_breaking.append({"kind": "rule_updated", "id": rid})

    for section, key_prefix in (("concepts", "concept"), ("relations", "relation")):
        old_items = (old_ir.get("tbox") or {}).get(section) or {}
        new_items = (new_ir.get("tbox") or {}).get(section) or {}
        for item_id in sorted(set(old_items) - set(new_items)):
            breaking.append({"kind": f"{key_prefix}_removed", "id": item_id})
        for item_id in sorted(set(new_items) - set(old_items)):
            non_breaking.append({"kind": f"{key_prefix}_added", "id": item_id})

    old_mechs = (old_ir.get("epistemic") or {}).get("mechanisms") or {}
    new_mechs = (new_ir.get("epistemic") or {}).get("mechanisms") or {}
    for mid in sorted(set(old_mechs) - set(new_mechs)):
        breaking.append({"kind": "mechanism_removed", "id": mid})
    for mid in sorted(set(new_mechs) - set(old_mechs)):
        non_breaking.append({"kind": "mechanism_added", "id": mid})

    return {
        "engine": "python",
        "old_sha256": _canon_sha256(old_ir),
        "new_sha256": _canon_sha256(new_ir),
        "breaking_changes": breaking,
        "non_breaking_changes": non_breaking,
        "invalidated_rule_ids": sorted(invalidated),
        "has_breaking_changes": bool(breaking),
    }


def export_ontology_graph(
    fmt: str,
    ont_data: dict[str, Any] | None = None,
    *,
    ui_only: bool = False,
) -> dict[str, Any]:
    """Export unified or Target-UI ontology TBox as Graphviz DOT or Mermaid in pure Python."""
    fmt_norm = str(fmt or "").strip().lower()
    if fmt_norm not in _GRAPH_FORMATS:
        raise ValueError(f"Unsupported graph format {fmt!r}; expected one of {sorted(_GRAPH_FORMATS)}.")
    scope = "ui" if ui_only else "unified"
    ui_ont = ui_model.load_ui_ontology()
    if ui_only:
        concepts = {
            c["id"]: {"sub": [c["subClassOf"]] if c.get("subClassOf") else []}
            for c in ui_ont["tbox"]["classes"]
        }
        relations = {
            r["id"]: {
                "from": [r["domain"]] if r.get("domain") else [],
                "to": [r["range"]] if r.get("range") else [],
            }
            for r in ui_ont["tbox"]["relations"]
        }
    else:
        tbox = (ont_data or ont_mod.load_ontology())["tbox"]
        rulebook = tbox_mod.export_umlxx_ir(tbox["classes"], tbox["relations"])
        concepts, relations = _ontopsy_graph(_merge_ui(rulebook, ui_ont))

    dot = fmt_norm == "dot"
    lines = ["digraph Ontology {", "  rankdir=LR;"] if dot else ["graph LR"]

    def edge(src: str, dst: str, label: str) -> None:
        if dot:
            lines.append(f'  "{src}" -> "{dst}" [label="{label}"];')
        else:
            lines.append(f"  {_safe_id(src)} -->|{label}| {_safe_id(dst)}")

    for name, concept in sorted(concepts.items()):
        lines.append(f'  "{name}";' if dot else f'  {_safe_id(name)}["{name}"]')
        for parent in concept.get("sub", ()):
            edge(name, parent, "subClassOf")
    for rname, relation in sorted(relations.items()):
        for dom in relation.get("from", ()):
            for rng in relation.get("to", ()):
                edge(dom, rng, rname)
    if dot:
        lines.append("}")
    text = "\n".join(lines) + "\n"

    return {"engine": "python", "format": fmt_norm, "scope": scope, "text": text}
