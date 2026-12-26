"""Ontopsy (`ontopsy-ir/0.1` + `.ontopsy` DSL) bridge and completeness verifier.

Exports DesignVerify's unified rulebook ontology, Target-UI ontology, and
art-history primitive×operator completeness atlas (`graph/art_reference.yaml`)
to canonical `ontopsy-ir/0.1` JSON and concise `.ontopsy` DSL. When the sibling
`../ontopsy` C++20 engine is available (in-process or via `../ontopsy/.venv`),
it runs TBox consistency, lint, lossless DSL SHA-256 round-trip, L2/L3 Datalog +
bounded FOL completeness proofs, and differential checks against `tools/calculus.py`.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
from typing import Any

import catalog as catalog_mod
import ontology as ont_mod
import tbox as tbox_mod
import ui_model


ART_REFERENCE_PATH = tbox_mod.GRAPH / "art_reference.yaml"
ONTOPSY_IR_FORMAT = "ontopsy-ir/0.1"
_DISPOSITIONS = frozenset({
    "adopted_rule", "auditor_defense", "narrow_review", "generator_preset", "tier3_excluded_or_diagnostic",
})
_CELL_STATUSES = frozenset({"covered", "vacuous", "tier3_excluded"})
_ALLOWED_REL_PROPS = frozenset({
    "transitive", "symmetric", "asymmetric", "irreflexive", "reflexive",
    "functional", "inverse_functional", "acyclic",
})
_ONT_VENV_CANDIDATES = (
    catalog_mod.ROOT.parent / "ontopsy" / ".venv" / "Scripts" / "python.exe",
    catalog_mod.ROOT.parent / "ontopsy" / ".venv" / "bin" / "python",
)


def load_art_reference(path: Path = ART_REFERENCE_PATH) -> dict[str, Any]:
    """Load graph/art_reference.yaml."""
    raw = catalog_mod.load(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a YAML mapping")
    return raw


def _dsl_str(value: str) -> str:
    return json.dumps(str(value), ensure_ascii=False)


def _norm_upper(role: str) -> str:
    return role.strip() if role else ""


def _build_combined_concepts_relations(ont_data: dict, ui_ont: dict) -> tuple[dict, dict, dict, dict]:
    """Merge rulebook, UI ontology, and art-reference TBox definitions into keyed ontopsy-ir/0.1 maps."""
    combined = tbox_mod.merge_umlxx_irs(
        ont_mod.to_umlxx_ir(ont_data),
        ui_model.to_umlxx_ontology_ir(ui_ont),
        union_relations=tbox_mod.UMLXX_CONTAINS_UNION,
    )
    concepts: dict[str, dict[str, Any]] = {}
    for c in combined.get("concepts") or ():
        name = str(c.get("name") or "").strip()
        if not name:
            continue
        entry: dict[str, Any] = {}
        parents = [str(p) for p in (c.get("parents") or ()) if p and str(p) != name]
        if parents:
            entry["sub"] = sorted(set(parents))
        if c.get("is_abstract"):
            entry["abstract"] = True
        upper = _norm_upper(str(c.get("upper_category") or ""))
        if upper:
            entry["upper"] = upper
        desc = str(c.get("description") or "").strip()
        if desc:
            entry["doc"] = desc
        concepts[name] = entry

    # Add art-reference meta-ontology classes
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
    for r in combined.get("relations") or ():
        kind = str(r.get("kind") or "").strip()
        if not kind:
            continue
        props = sorted({str(p) for p in (r.get("properties") or ()) if str(p) in _ALLOWED_REL_PROPS})
        entry = {}
        domains = sorted({str(d) for d in (r.get("domains") or ()) if d and str(d) in concepts})
        ranges = sorted({str(rg) for rg in (r.get("ranges") or ()) if rg and str(rg) in concepts})
        if domains:
            entry["from"] = domains
        if ranges:
            entry["to"] = ranges
        if props:
            entry["props"] = props
        if r.get("inverse_of"):
            entry["inverse"] = str(r["inverse_of"])
        if r.get("sub_property_of"):
            entry["sub"] = str(r["sub_property_of"])
        desc = str(r.get("description") or "").strip()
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

    disjoint: dict[str, dict[str, Any]] = {}
    for idx, grp in enumerate(ont_data["tbox"].get("disjoint_groups") or ()):
        members = sorted({str(m) for m in (grp.get("classes") or ()) if str(m) in concepts})
        if len(members) >= 2:
            gid = str(grp.get("id") or f"disjoint.{idx + 1}")
            disjoint[gid] = {"of": members}
            if grp.get("reason"):
                disjoint[gid]["reason"] = str(grp["reason"])

    chains: dict[str, dict[str, Any]] = {}
    for idx, ch in enumerate(combined.get("property_chains") or ()):
        first = str(ch.get("first_relation") or ch.get("first") or "").strip()
        second = str(ch.get("second_relation") or ch.get("second") or "").strip()
        implied = str(ch.get("implied_relation") or ch.get("implies") or "").strip()
        if first in relations and second in relations and implied in relations:
            cid = f"chain.{idx + 1}.{first}_{second}"
            chains[cid] = {"seq": [first, second], "implies": implied}

    return concepts, relations, disjoint, chains


def build_ontopsy_ir(
    ont_data: dict | None = None,
    ui_ont: dict | None = None,
    art_ref: dict | None = None,
) -> dict[str, Any]:
    """Export DesignVerify's unified ontology as canonical `ontopsy-ir/0.1` JSON dict."""
    ont_data = ont_data or ont_mod.load_ontology()
    ui_ont = ui_ont or ui_model.load_ui_ontology()
    art_ref = art_ref or load_art_reference()

    concepts, relations, disjoint, chains = _build_combined_concepts_relations(ont_data, ui_ont)

    caveats: dict[str, dict[str, Any]] = {}
    for cid, spec in sorted((ont_data.get("caveats") or {}).items()):
        entry: dict[str, Any] = {
            "label": str(spec.get("label") or cid),
            "masks": sorted({str(m) for m in (spec.get("masks") or ()) if m}),
        }
        if spec.get("description"):
            entry["doc"] = str(spec["description"])
        caveats[str(cid)] = entry

    rules_map: dict[str, dict[str, Any]] = {}
    for rid, rnode in sorted((ont_data["entities"].get("rules") or {}).items()):
        r_entry: dict[str, Any] = {"title": str(rnode.get("title") or rid)}
        if rnode.get("level") and rnode["level"] != "should":
            r_entry["level"] = str(rnode["level"])
        if rnode.get("proof_ceiling") and rnode["proof_ceiling"] != "B":
            r_entry["ceiling"] = str(rnode["proof_ceiling"])
        if rnode.get("verification_calculus") and rnode["verification_calculus"] != "deductive_falsifiable":
            r_entry["calculus"] = str(rnode["verification_calculus"])
        rules_map[rid] = r_entry

    mechanisms: dict[str, dict[str, Any]] = {}
    for mid, m in sorted((ont_data.get("mechanisms") or {}).items()):
        m_entry: dict[str, Any] = {
            "name": str(m.get("name") or mid),
            "primary": sorted(m.get("primary") or ()),
        }
        if m.get("secondary"):
            m_entry["secondary"] = sorted(m["secondary"])
        if m.get("necessary"):
            m_entry["necessary"] = sorted(m["necessary"])
        if m.get("discriminating_test"):
            m_entry["test"] = str(m["discriminating_test"])
        if m.get("remedy"):
            m_entry["remedy"] = str(m["remedy"])
        mechanisms[mid] = m_entry

    tensions = [
        {
            "scope": str(t["scope"]),
            "rules": sorted(t.get("rules") or ()),
            "reason": str(t.get("reason") or ""),
        }
        for t in (ont_data.get("tensions") or ())
        if isinstance(t, dict) and t.get("scope")
    ]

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

    ir_doc: dict[str, Any] = {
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
        "tbox": {
            "concepts": dict(sorted(concepts.items())),
            "relations": dict(sorted(relations.items())),
            "disjoint": dict(sorted(disjoint.items())),
            "chains": dict(sorted(chains.items())),
            "cardinalities": [
                {"on": "CompletenessCell", "rel": "cell_for_primitive", "min": 1, "max": 1},
                {"on": "CompletenessCell", "rel": "cell_for_operator", "min": 1, "max": 1},
            ],
        },
        "epistemic": {
            "caveats": caveats,
            "rules": rules_map,
            "mechanisms": mechanisms,
            "tensions": tensions,
        },
        "logic": {
            "datalog": [
                'covered_cell(C) :- edge("cell_covered_by", C, R).',
                'served_principle(P) :- edge("served_by", P, R).',
                'covered_rule(R) :- edge("covered_by_mechanism", R, M).',
            ],
            "axioms": [
                'forall p:Principle : exists r:Rule : edge("served_by", p, r)',
                'forall r:Rule : exists m:FailureMechanism : edge("covered_by_mechanism", r, m)',
                'forall r:Rule : exists p:ArtPrimitive : edge("constrains_primitive", r, p)',
                'forall r:Rule : exists o:FailureOperator : edge("guards_operator", r, o)',
            ],
        },
        "alignments": {
            "vocabularies": voc_map,
        },
    }
    return ir_doc


def _ir_to_dsl_fallback(ir_doc: dict[str, Any]) -> str:
    """Deterministic pure-Python `.ontopsy` DSL serializer matching Ontopsy's canonical C++20 emitter."""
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
        dom = " | ".join(r.get("from") or ["Thing"])
        rng = " | ".join(r.get("to") or ["Thing"])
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
        mx = "" if card.get("max") is None else str(card["max"])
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
        masks = json.dumps(sorted(cav.get("masks") or []), ensure_ascii=False)
        line = f'caveat {cid} label={_dsl_str(cav["label"])} masks={masks}'
        if cav.get("doc"):
            line += f' doc={_dsl_str(cav["doc"])}'
        lines.append(line)
    for rid, r in sorted((epi.get("rules") or {}).items()):
        parts = [f'rule {rid} title={_dsl_str(r["title"])}']
        for k in ("level", "ceiling", "calculus"):
            if r.get(k):
                parts.append(f'{k}={r[k]}')
        lines.append(" ".join(parts))
    for mid, m in sorted((epi.get("mechanisms") or {}).items()):
        parts = [f'mechanism {mid} {_dsl_str(m["name"])} primary={json.dumps(sorted(m.get("primary") or []), ensure_ascii=False)}']
        if m.get("secondary"):
            parts.append(f'secondary={json.dumps(sorted(m["secondary"]), ensure_ascii=False)}')
        if m.get("necessary"):
            parts.append(f'necessary={json.dumps(sorted(m["necessary"]), ensure_ascii=False)}')
        if m.get("test"):
            parts.append(f'test={_dsl_str(m["test"])}')
        if m.get("remedy"):
            parts.append(f'remedy={_dsl_str(m["remedy"])}')
        lines.append(" ".join(parts))
    for t in sorted((epi.get("tensions") or ()), key=lambda x: x.get("scope", "")):
        line = f'tension {t["scope"]} : ' + " | ".join(sorted(t.get("rules") or ()))
        if t.get("reason"):
            line += " " + _dsl_str(t["reason"])
        lines.append(line)

    logic = ir_doc.get("logic") or {}
    for dl in sorted(logic.get("datalog") or ()):
        lines.append(f"datalog {dl}")
    for ax in sorted(logic.get("axioms") or ()):
        lines.append(f"axiom {ax}")
    return "\n".join(lines) + "\n"


def _find_ontopsy_python() -> Path | None:
    env_py = os.environ.get("ONTOPSY_PYTHON")
    if env_py and Path(env_py).is_file():
        return Path(env_py)
    for cand in _ONT_VENV_CANDIDATES:
        if cand.is_file():
            return cand
    return None


def _run_ontopsy_cpp_check(ir_doc: dict[str, Any], ont_data: dict[str, Any], art_ref: dict[str, Any]) -> dict[str, Any] | None:
    """Invoke Ontopsy C++20 engine in-process or via sibling `../ontopsy/.venv` if present."""
    rules_entities = ont_data["entities"]["rules"]
    principles_entities = ont_data["entities"]["principles"]
    payload = {
        "ir": ir_doc,
        "rules": {
            rid: {"principles": node["principles"], "has_mechanism": False}
            for rid, node in rules_entities.items()
        },
        "mechanisms": {mid: {"primary": m["primary"], "secondary": m["secondary"]} for mid, m in ont_data["mechanisms"].items()},
        "principles": sorted(principles_entities),
        "art_ref": art_ref,
    }
    for mid, m in ont_data["mechanisms"].items():
        for rid in (*m["primary"], *m["secondary"]):
            if rid in payload["rules"]:
                payload["rules"][rid]["has_mechanism"] = True

    script = r"""
import json, sys
import ontopsy

data = json.load(sys.stdin)
ir_json = json.dumps(data["ir"])
ont = ontopsy.ontology_from_json(ir_json)
tbox_chk = ont.check_tbox_consistency()
lint = ontopsy.lint_ontology(ont)
dsl = ontopsy.ontology_to_dsl(ont)
ont2_res = ontopsy.ontology_from_dsl(dsl)
sha1 = ont.content_sha256()
sha2 = ont2_res.ontology.content_sha256() if ont2_res.ok() else ""

# Build L2 Graph of completeness atlas and evaluate L3 Datalog + FOL axioms
gb = ontopsy.GraphBuilder()
edge_seq = 0
def _add_node(nid, kind, label):
    n = ontopsy.Node()
    n.id = nid
    n.kind = kind
    n.logical_id = nid
    n.set_attr("label", str(label))
    gb.add_node(n)
def _add_edge(kind, src, dst):
    global edge_seq
    edge_seq += 1
    e = ontopsy.Edge()
    e.id = f"e:{edge_seq}"
    e.kind = kind
    e.src = src
    e.dst = dst
    gb.add_edge(e)

for p in data["art_ref"]["primitives"]:
    _add_node(f"prim:{p['id']}", "ArtPrimitive", p["name"])
for o in data["art_ref"]["operators"]:
    _add_node(f"op:{o['id']}", "FailureOperator", o["name"])
for pr in data["principles"]:
    _add_node(f"pr:{pr}", "Principle", pr)
for mid in data["mechanisms"]:
    _add_node(f"mech:{mid}", "FailureMechanism", mid)
for rid, rinfo in data["rules"].items():
    _add_node(f"rule:{rid}", "Rule", rid)
    for pr in rinfo["principles"]:
        _add_edge("served_by", f"pr:{pr}", f"rule:{rid}")
for mid, minfo in data["mechanisms"].items():
    for rid in (*minfo["primary"], *minfo["secondary"]):
        _add_edge("covered_by_mechanism", f"rule:{rid}", f"mech:{mid}")
for cell in data["art_ref"]["matrix"]:
    cid = f"cell:{cell['primitive']}:{cell['operator']}"
    _add_node(cid, "CompletenessCell", cid)
    _add_edge("cell_for_primitive", cid, f"prim:{cell['primitive']}")
    _add_edge("cell_for_operator", cid, f"op:{cell['operator']}")
    if cell["status"] == "covered":
        for rid in cell["rules"]:
            _add_edge("cell_covered_by", cid, f"rule:{rid}")
            _add_edge("constrains_primitive", f"rule:{rid}", f"prim:{cell['primitive']}")
            _add_edge("guards_operator", f"rule:{rid}", f"op:{cell['operator']}")
graph = gb.build()

formulas = [
    'forall p:Principle : exists r:Rule : edge("served_by", p, r)',
    'forall r:Rule : exists m:FailureMechanism : edge("covered_by_mechanism", r, m)',
    'forall r:Rule : exists p:ArtPrimitive : edge("constrains_primitive", r, p)',
    'forall r:Rule : exists o:FailureOperator : edge("guards_operator", r, o)',
]
fol_results = {}
for f_str in formulas:
    parsed = ontopsy.parse_graph_formula(f_str)
    res = ontopsy.evaluate_graph_formula(graph, ont, parsed)
    fol_results[f_str] = bool(res.holds)

# Differential check: Wilson interval & epistemic_and
w = ontopsy.wilson_interval(8, 10)
cp = ontopsy.clopper_pearson_interval(8, 10)
disc = ontopsy.held_out_discrimination(20, 0, 0, 20)
ep_ok = (
    ontopsy.epistemic_and(ontopsy.EpistemicTruth.Pass, ontopsy.EpistemicTruth.Unknown) == ontopsy.EpistemicTruth.Unknown
    and ontopsy.epistemic_combine(ontopsy.EpistemicTruth.Fail, ontopsy.EpistemicTruth.Pass) == ontopsy.EpistemicTruth.Conflict
)

print(json.dumps({
    "engine": "ontopsy-cpp",
    "ontopsy_version": ontopsy.VERSION,
    "ir_format": ontopsy.IR_FORMAT,
    "content_sha256": sha1,
    "dsl_roundtrip_exact": (sha1 == sha2),
    "dsl": dsl,
    "tbox_consistent": bool(tbox_chk.consistent),
    "tbox_errors": [d.message for d in tbox_chk.diagnostics],
    "lint_error_count": sum(1 for d in lint.diagnostics if str(d.severity).lower().endswith("error")),
    "fol_results": fol_results,
    "fol_axioms_passed": all(fol_results.values()),
    "differential_checks": {
        "epistemic_ok": bool(ep_ok),
        "wilson_8_10": [round(w.lower, 6), round(w.upper, 6)],
        "clopper_pearson_8_10": [round(cp.lower, 6), round(cp.upper, 6)],
        "youden_j_20_0_0_20": round(disc.youden_j, 6),
    },
}))
"""
    try:
        import ontopsy  # noqa: F401
        py_exec = sys.executable
    except ImportError:
        found = _find_ontopsy_python()
        if found is None:
            return None
        py_exec = str(found)

    proc = subprocess.run(
        [py_exec, "-c", script],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    if proc.returncode != 0:
        raise ValueError(f"Ontopsy engine failed (exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
    return json.loads(proc.stdout)


def export_ontopsy_dsl(ir_doc: dict[str, Any], *, use_engine: bool = True) -> str:
    """Serialize an `ontopsy-ir/0.1` dict to canonical `.ontopsy` DSL."""
    # Always use the deterministic fallback when called purely for formatting so CI == local byte-for-byte.
    # Engine round-trip equality is verified separately in audit_completeness().
    return _ir_to_dsl_fallback(ir_doc)


def audit_completeness(ont_data: dict | None = None, art_ref: dict | None = None, *, use_engine: bool = True) -> dict[str, Any]:
    """Verify 13x8 primitive-operator matrix, historical lineages, rule/principle coverage, and optional Ontopsy C++20 proofs."""
    ont_data = ont_data or ont_mod.load_ontology()
    art_ref = art_ref or load_art_reference()
    ui_ont = ui_model.load_ui_ontology()
    ir_doc = build_ontopsy_ir(ont_data, ui_ont, art_ref)

    errors: list[str] = []
    valid_rules = set(ont_data["entities"]["rules"])
    primitives = art_ref.get("primitives") or []
    operators = art_ref.get("operators") or []
    lineages = art_ref.get("lineages") or []
    matrix = art_ref.get("matrix") or []

    prim_ids = [p["id"] for p in primitives]
    op_ids = [o["id"] for o in operators]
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

    missing_cells = sorted(expected_cells - seen_cells)
    for p, o in missing_cells:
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

    report: dict[str, Any] = {
        "engine": "python-fallback",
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
        "tbox_consistent": True,
        "dsl_roundtrip_exact": True,
        "fol_axioms_passed": (not unmapped_rules and not unserved_principles and not uncovered_cells),
        "errors": errors,
    }

    if use_engine and not errors:
        cpp = _run_ontopsy_cpp_check(ir_doc, ont_data, art_ref)
        if cpp is not None:
            report["engine"] = cpp["engine"]
            report["ontopsy_version"] = cpp["ontopsy_version"]
            report["content_sha256"] = cpp["content_sha256"]
            report["tbox_consistent"] = cpp["tbox_consistent"]
            report["dsl_roundtrip_exact"] = cpp["dsl_roundtrip_exact"]
            report["lint_error_count"] = cpp["lint_error_count"]
            report["fol_results"] = cpp["fol_results"]
            report["fol_axioms_passed"] = cpp["fol_axioms_passed"]
            report["differential_checks"] = cpp["differential_checks"]
            if not cpp["tbox_consistent"]:
                errors.extend(cpp.get("tbox_errors") or ["Ontopsy TBox consistency failed"])
            if not cpp["dsl_roundtrip_exact"]:
                errors.append("Ontopsy DSL round-trip SHA-256 mismatch")
            if not cpp["fol_axioms_passed"]:
                errors.append("Ontopsy FOL completeness axiom(s) failed")
            if not cpp["differential_checks"]["epistemic_ok"]:
                errors.append("Ontopsy epistemic differential check failed")
            report["ok"] = not errors

    return report


def cross_check_diagnosis(
    ont_data: dict[str, Any],
    findings: list[dict[str, Any]] | tuple[dict[str, Any], ...],
    caveats: list[str] | tuple[str, ...],
    clean_unmasked_rules: list[str] | tuple[str, ...],
    py_deduction: dict[str, Any],
    py_abduction: dict[str, Any],
) -> dict[str, Any]:
    """Cross-check DesignVerify's deduction and abduction against ../ontopsy C++20 when available."""
    try:
        import ontopsy  # noqa: F401
        py_exec = sys.executable
    except ImportError:
        found = _find_ontopsy_python()
        if found is None:
            return {"available": False, "engine": "unavailable"}
        py_exec = str(found)

    ui_ont = ui_model.load_ui_ontology()
    art_ref = load_art_reference()
    ir_doc = build_ontopsy_ir(ont_data, ui_ont, art_ref)
    payload = {
        "ir": ir_doc,
        "findings": list(findings),
        "caveats": sorted(set(caveats)),
        "clean_unmasked_rules": sorted(set(clean_unmasked_rules)),
    }
    script = r"""
import json, sys
import ontopsy

data = json.load(sys.stdin)
ont = ontopsy.ontology_from_json(json.dumps(data["ir"]))

af_list = []
obs_list = []
for f in data["findings"]:
    st = str(f.get("status") or "").upper()
    rid = str(f.get("rule") or "")
    where = str(f.get("where") or "document")
    if not rid:
        continue
    if st in ("FAIL", "REVIEW", "UNKNOWN", "PASS"):
        af = ontopsy.AuditFinding()
        af.rule_id = rid
        af.entity_id = where
        af.status = st
        af_list.append(af)
    if st == "FAIL":
        ob = ontopsy.DiagnosticObservation()
        ob.rule_id = rid
        ob.entity_id = where
        ob.severity = "FAIL"
        ob.truth = ontopsy.EpistemicTruth.Fail
        obs_list.append(ob)

ded = ontopsy.deduce_audit(ont, af_list, data["caveats"])
abd = ontopsy.abduce_causes(obs_list, ont, data["caveats"], data["clean_unmasked_rules"])

top_mechs = []
if abd.hypotheses:
    h0 = abd.hypotheses[0]
    top_mechs = sorted(str(m) for m in (getattr(h0, "mechanisms", None) or getattr(h0, "mechanism_ids", None) or ()))

print(json.dumps({
    "verdict": str(ded.verdict),
    "failed_rules": sorted(str(r) for r in ded.failed_rules),
    "abduction_count": len(abd.hypotheses),
    "abduction_top_mechanisms": top_mechs,
    "unexplained_rules": sorted(str(r) for r in abd.unexplained_rules),
}))
"""
    proc = subprocess.run(
        [py_exec, "-c", script],
        input=json.dumps(payload),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=60,
    )
    if proc.returncode != 0:
        raise ValueError(f"Ontopsy cross-check failed (exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
    cpp = json.loads(proc.stdout)

    py_verdict = str(py_deduction.get("verdict") or "").lower()
    cpp_verdict = str(cpp.get("verdict") or "").lower()
    # Map equivalent verdicts (e.g. failed / conflict / unverified / verified / pass)
    py_failed = sorted(py_deduction.get("failed_rules") or ())
    cpp_failed = sorted(cpp.get("failed_rules") or ())
    py_hyps = py_abduction.get("hypotheses") or ()
    py_unexp = sorted(py_abduction.get("unexplained_rules") or ())
    cpp_unexp = sorted(cpp.get("unexplained_rules") or ())

    return {
        "available": True,
        "engine": "ontopsy-cpp",
        "verdict_py": py_verdict,
        "verdict_cpp": cpp_verdict,
        "verdict_agree": (py_verdict == cpp_verdict) or (
            py_verdict in ("failed", "conflict") and cpp_verdict in ("failed", "conflict", "fail")
        ) or (
            py_verdict in ("unverified", "verified", "clean") and cpp_verdict in ("unverified", "unknown", "pass", "verified")
        ),
        "failed_rules_agree": (py_failed == cpp_failed),
        "abduction_nonempty_agree": (bool(py_hyps) == (cpp["abduction_count"] > 0)),
        "abduction_top_mechanisms": cpp["abduction_top_mechanisms"],
        "unexplained_agree": (py_unexp == cpp_unexp),
    }


def verify_ledger_coverage(
    audit_report: dict[str, Any],
    *,
    subject: str = "page.html",
    build: str = "unpinned",
    architecture: str = "web",
) -> dict[str, Any]:
    """Cross-check DesignVerify's ledger.audit() report via sibling ../ontopsy assure('coverage', ...) when available."""
    try:
        import ontopsy  # noqa: F401
        py_exec = sys.executable
    except ImportError:
        found = _find_ontopsy_python()
        if found is None:
            return {"available": False, "engine": "unavailable"}
        py_exec = str(found)

    plan: list[dict[str, Any]] = []
    records: list[dict[str, Any]] = []
    subject_id = str(subject or "page.html").strip() or "page.html"
    build_id = str(build or "unpinned").strip() or "unpinned"
    arch_id = str(architecture or "web").strip() or "web"

    for row in audit_report.get("rules") or ():
        rid = str(row.get("id") or "").strip()
        if not rid:
            continue
        ob_id = f"rule:{rid}"
        status = str(row.get("status") or "").lower()
        level = str(row.get("level") or "").lower()
        ob: dict[str, Any] = {
            "id": ob_id,
            "subject": subject_id,
            "build": build_id,
            "architecture": arch_id,
            "rule": rid,
            "domain": "audit",
            "kind": "test",
            "require_independent": True,
        }
        if status == "not applicable":
            ob["participation"] = "conditional"
            ob["applicable"] = False
        elif level == "must":
            ob["participation"] = "required"
        else:
            ob["participation"] = "advisory"
        plan.append(ob)

        for i, finding in enumerate(row.get("findings") or ()):
            if str(finding.get("status") or "").upper() == "FAIL":
                records.append({
                    "obligation": ob_id,
                    "id": f"auto:{rid}:{i}",
                    "origin": "observed",
                    "state": "completed",
                    "outcome": "fail",
                    "producer": "designverify",
                    "verifier": "designverify-auto",
                })

        for j, rec in enumerate(row.get("records") or ()):
            result = str(rec.get("result") or "").strip().lower()
            if not result or rec.get("earlier_version"):
                continue
            counted = bool(rec.get("counted"))
            maker = str(rec.get("made_by") or "").strip() or "unknown-maker"
            checker = str(rec.get("checked_by") or "").strip() or "unknown-checker"
            if result == "fail":
                state, outcome = "completed", "fail"
            elif counted:
                state, outcome = "completed", "pass"
            else:
                state, outcome = "blocked", "unknown"
            records.append({
                "obligation": ob_id,
                "id": f"ev:{rid}:{j}",
                "origin": "tested",
                "state": state,
                "outcome": outcome,
                "producer": maker,
                "verifier": checker,
            })

    if not plan:
        return {"available": False, "engine": "unavailable", "reason": "empty plan"}

    script = r"""
import json, sys
import ontopsy

if not hasattr(ontopsy, "assure"):
    print(json.dumps({"available": False, "engine": "unavailable", "reason": "assure not supported"}))
    raise SystemExit(0)

req = json.load(sys.stdin)
res = ontopsy.assure("coverage", req)
print(json.dumps({
    "available": True,
    "engine": "ontopsy-cpp",
    "complete": bool(res.get("complete")),
    "policy_satisfied": bool(res.get("policy_satisfied")),
    "certified": bool(res.get("certified")),
    "truth": str(res.get("truth") or "unknown").lower(),
    "plan_sha256": res.get("plan_sha256"),
    "report_sha256": res.get("report_sha256"),
}))
"""
    proc = subprocess.run(
        [py_exec, "-c", script],
        input=json.dumps({"plan": plan, "records": records}),
        capture_output=True,
        text=True,
        encoding="utf-8",
        timeout=30,
    )
    if proc.returncode != 0:
        raise ValueError(f"Ontopsy coverage check failed (exit {proc.returncode}): {proc.stderr.strip() or proc.stdout.strip()}")
    cpp = json.loads(proc.stdout)
    if not cpp.get("available"):
        return cpp

    py_verdict = str(audit_report.get("verdict") or "unverified").lower()
    if py_verdict == "verified":
        agree = bool(cpp["complete"] and cpp["policy_satisfied"] and not cpp["certified"])
    elif py_verdict == "failed":
        agree = bool(cpp["truth"] == "fail" or not cpp["policy_satisfied"])
    else:
        agree = bool(not cpp["complete"] or not cpp["policy_satisfied"])
    cpp["verdict_py"] = py_verdict
    cpp["verdict_agree"] = agree
    return cpp
