"""Framework-agnostic Target-UI & Journey ontology, IR validators, 12 deductive provers, and umlxx bridge."""
from __future__ import annotations

from collections import defaultdict, deque
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
import math
import os
from pathlib import Path
import re
from statistics import median
from typing import Any

import yaml

import catalog
from primitives import nonblank, parse_json
import tbox as tbox_mod


UI_ONTOLOGY_PATH = tbox_mod.GRAPH / "ui_ontology.yaml"
_ALLOWED_UI_ROLES = {"root", "tree", "behavior", "journey", "bridge"}
_SNAPSHOT_VERSION = "ui-snapshot/1"
_BEHAVIOR_VERSION = "ui-behavior/1"
_INTENTS_VERSION = "ui-intents/1"
_UMLXX_VERSION = "umlxx-bridge/1"
_NODE_KINDS = ("UISurface", "UIRegion", "UIControl", "UIContent")
_NODE_EDGES = frozenset({"labels", "describes", "controls", "focus_next"})
_LANDMARK_ROLES = frozenset({
    "main", "navigation", "banner", "contentinfo", "complementary",
    "search", "form", "dialog", "alertdialog", "region",
})
_INPUT_ROLES = frozenset({
    "textbox", "searchbox", "combobox", "checkbox",
    "radio", "switch", "spinbutton", "slider",
})
_DIALOG_ROLES = frozenset({"dialog", "alertdialog"})
_ERROR_SIGNAL_ROLES = frozenset({"alert", "status"})
_LOADING_SIGNAL_ROLES = frozenset({"status", "progressbar"})
_LIVE_VALUES = frozenset({"polite", "assertive"})
_WS_RE = re.compile(r"\s+")
_MAX_FILE_BYTES = 8 * 1024 * 1024

UI_MODEL_RULES = frozenset({
    "shape-signifiers",
    "state-accessible-names",
    "state-announcements",
    "state-component-states",
    "state-dead-controls",
    "state-duplicate-submission",
    "state-error-message",
    "state-focus-recovery",
    "state-forms",
    "state-label-in-name",
    "state-modal-focus",
    "state-navigation-shape",
    "state-nonvisual-graph",
    "state-operational-states",
    "state-record-identity",
    "state-semantic-structure",
    "state-undo-over-confirm",
    "state-unsaved-work",
})


def _norm_text(value: Any) -> str:
    if not isinstance(value, str):
        return ""
    return _WS_RE.sub(" ", value).strip().casefold()


def _is_same_page_link(route: str, href: str) -> bool:
    if not href or href == "#" or href.lower().startswith("javascript:"):
        return False
    if href.startswith("#"):
        return True
    clean_href = href.split("#", 1)[0].split("?", 1)[0].rstrip("/")
    clean_route = route.split("#", 1)[0].split("?", 1)[0].rstrip("/")
    if not clean_href or not clean_route:
        return False
    return clean_href.rsplit("/", 1)[-1] == clean_route.rsplit("/", 1)[-1]


def _finite_num(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def _valid_rect(rect: Any) -> bool:
    if not isinstance(rect, (list, tuple)) or len(rect) != 4:
        return False
    x, y, w, h = rect
    return all(_finite_num(v) for v in (x, y, w, h)) and w >= 0 and h >= 0


@lru_cache(maxsize=4)
def load_ui_ontology(path: Path = UI_ONTOLOGY_PATH) -> dict:
    """Load the Target-UI & Journey TBox and controlled vocabularies from graph/ui_ontology.yaml."""
    raw = catalog.load(path)
    if not isinstance(raw, dict):
        raise ValueError(f"{path}: expected a mapping")
    voc = raw.get("vocabularies") or {}
    if not isinstance(voc, dict):
        raise ValueError(f"{path}: missing required 'vocabularies' mapping")
    classes = list(raw.get("classes") or ())
    relations = list(raw.get("relations") or ())
    property_chains = list(raw.get("property_chains") or ())
    disjoint_groups = list(raw.get("disjoint_groups") or ())
    tbox = tbox_mod.TBox(classes, relations, property_chains, disjoint_groups=disjoint_groups)
    return {
        "path": str(path),
        "vocabularies": voc,
        "tbox": {
            "classes": classes,
            "relations": relations,
            "property_chains": property_chains,
            "disjoint_groups": disjoint_groups,
        },
        "tbox_engine": tbox,
        "stats": {
            "classes": len(classes),
            "relations": len(relations),
            "property_chains": len(property_chains),
            "disjoint_groups": len(disjoint_groups),
        },
    }


def validate_ui_ontology(ui_ont: dict | None = None) -> list[str]:
    """Validate graph/ui_ontology.yaml TBox typing, roles, property chains, and vocabularies."""
    if ui_ont is None:
        ui_ont = load_ui_ontology()
    errors: list[str] = []
    voc = ui_ont.get("vocabularies")
    required_voc = ("provenances", "safety_classes", "step_branch_kinds", "outcome_kinds", "action_kinds", "node_roles")
    if not isinstance(voc, dict):
        errors.append("vocabularies: must be a mapping")
    else:
        for key in required_voc:
            section = voc.get(key)
            if not isinstance(section, dict) or not section:
                errors.append(f"vocabularies.{key}: must be a non-empty mapping")
        node_roles = voc.get("node_roles")
        if isinstance(node_roles, dict):
            for kind in ("surface", "region", "control", "content"):
                roles = node_roles.get(kind)
                if not isinstance(roles, list) or not roles or not all(nonblank(r) for r in roles):
                    errors.append(f"vocabularies.node_roles.{kind}: must be a non-empty list of role names")

    tbox_spec = ui_ont.get("tbox") or {}
    tbox_errors, _ = tbox_mod.validate_tbox_and_abox(
        tbox_spec.get("classes") or (),
        tbox_spec.get("relations") or (),
        tbox_spec.get("property_chains") or (),
        {},
        (),
        allowed_roles=_ALLOWED_UI_ROLES,
        disjoint_groups=tbox_spec.get("disjoint_groups") or (),
    )
    errors.extend(tbox_errors)
    return errors


def schema_contract() -> dict:
    """Return the canonical JSON/YAML IR contract and Target-UI ontology summary."""
    ui_ont = load_ui_ontology()
    voc = ui_ont["vocabularies"]
    return {
        "schema_versions": {
            "snapshot": _SNAPSHOT_VERSION,
            "behavior": _BEHAVIOR_VERSION,
            "intents": _INTENTS_VERSION,
            "umlxx_bridge": _UMLXX_VERSION,
            "umlxx_ontology_ir": "umlxx-ontology/1",
        },
        "adapters": ["web-dom", "umlxx", "flutter", "android-xml", "swiftui", "figma"],
        "epistemic_rules": {
            "observed": "Measured from a live runtime; can emit verified FAIL witnesses.",
            "inferred": "Emitted statically or by an LLM/uncommon-framework adapter; NEVER certifies PASS (Axiom A1.1); uncorroborated flags emit REVIEW.",
            "declared": "Authored user intentions and journeys; checked deductively against snapshots and behavior.",
        },
        "ontology": {
            "stats": ui_ont["stats"],
            "classes": ui_ont["tbox"]["classes"],
            "relations": ui_ont["tbox"]["relations"],
            "property_chains": ui_ont["tbox"]["property_chains"],
            "disjoint_groups": ui_ont["tbox"].get("disjoint_groups") or [],
            "vocabularies": voc,
        },
        "snapshot_contract": {
            "required": ["schema_version", "state_id", "framework", "provenance", "root_id", "nodes"],
            "optional": ["capture_digest", "viewport", "route", "title", "active_modal_id", "caveats", "edges", "ax_summary"],
            "node_required": ["id", "kind"],
            "node_kinds": list(_NODE_KINDS),
            "node_channels": ["semantics", "visual", "affordance"],
            "edge_relations": sorted(_NODE_EDGES),
        },
        "behavior_contract": {
            "required": ["schema_version", "provenance", "initial_state_id", "states", "transitions"],
            "optional": ["outcomes", "probed_controls"],
            "state_flags": ["dirty", "loading", "empty", "error", "offline"],
            "transition_required": ["id", "from_state", "to_state"],
            "transition_optional": [
                "control_id", "action", "guard", "destructive", "irreversible",
                "confirmation_required", "inverse_of", "idempotent", "latency_ms",
                "outcomes", "observed_delta", "provenance",
            ],
        },
        "intents_contract": {
            "required": ["schema_version", "provenance", "intentions"],
            "optional": ["journeys"],
            "intention_required": ["id", "goal", "safety_class", "target_outcomes"],
            "intention_optional": ["actor", "preconditions", "max_steps"],
            "journey_required": ["id", "realizes_intent", "steps"],
            "journey_optional": ["entry_state"],
            "step_locator": "Either concrete node_id or semantic touchpoint {role, name?, region?}.",
        },
    }


def load_json_or_yaml(path: Path) -> dict:
    """Read a bounded JSON (unique keys, finite numbers) or YAML document."""
    try:
        raw = path.read_bytes()
    except OSError as exc:
        raise ValueError(f"Could not read {path}: {exc}") from None
    if len(raw) > _MAX_FILE_BYTES:
        raise ValueError(f"{path}: exceeds {_MAX_FILE_BYTES} bytes")
    suffix = path.suffix.lower()
    if suffix == ".json":
        doc = parse_json(raw)
    elif suffix in (".yaml", ".yml"):
        try:
            doc = yaml.safe_load(raw.decode("utf-8"))
        except (UnicodeDecodeError, yaml.YAMLError) as exc:
            raise ValueError(f"{path}: invalid YAML: {exc}") from None
    else:
        raise ValueError(f"{path}: expected .json, .yaml, or .yml")
    if not isinstance(doc, dict):
        raise ValueError(f"{path}: expected a top-level object")
    return doc


def _node_children_and_descendants(snapshot: dict) -> tuple[dict[str, list[str]], dict[str, set[str]]]:
    children: dict[str, list[str]] = defaultdict(list)
    ids = set()
    for node in snapshot.get("nodes") or ():
        if isinstance(node, dict) and nonblank(node.get("id")):
            ids.add(node["id"])
    for node in snapshot.get("nodes") or ():
        if not isinstance(node, dict) or not nonblank(node.get("id")):
            continue
        pid = node.get("parent_id")
        if nonblank(pid) and pid in ids:
            children[pid].append(node["id"])

    descendants: dict[str, set[str]] = {}

    def _collect(nid: str, active: set[str]) -> set[str]:
        if nid in descendants:
            return descendants[nid]
        if nid in active:
            return set()
        active.add(nid)
        out: set[str] = set()
        for ch in children.get(nid, ()):
            out.add(ch)
            out.update(_collect(ch, active))
        active.remove(nid)
        descendants[nid] = out
        return out

    for nid in ids:
        _collect(nid, set())
    return dict(children), descendants


def validate_snapshot(snapshot: dict) -> list[str]:
    """Validate a canonical ui-snapshot/1 document."""
    errors: list[str] = []
    if not isinstance(snapshot, dict):
        return ["snapshot: expected an object"]
    if snapshot.get("schema_version") != _SNAPSHOT_VERSION:
        errors.append(f"snapshot.schema_version: expected {_SNAPSHOT_VERSION!r}, got {snapshot.get('schema_version')!r}")
    for key in ("state_id", "framework", "root_id"):
        if not nonblank(snapshot.get(key)):
            errors.append(f"snapshot.{key}: required nonblank string")
    prov = snapshot.get("provenance")
    if prov not in ("observed", "inferred"):
        errors.append(f"snapshot.provenance: expected 'observed' or 'inferred', got {prov!r}")
    vp = snapshot.get("viewport")
    if vp is not None:
        if not isinstance(vp, dict) or not _finite_num(vp.get("w")) or not _finite_num(vp.get("h")) or vp["w"] <= 0 or vp["h"] <= 0:
            errors.append("snapshot.viewport: expected {w > 0, h > 0} finite numbers")
        if "scale" in vp and (not _finite_num(vp["scale"]) or vp["scale"] <= 0):
            errors.append("snapshot.viewport.scale: expected positive finite number")

    nodes = snapshot.get("nodes")
    if not isinstance(nodes, list) or not nodes:
        errors.append("snapshot.nodes: expected a non-empty list")
        return errors

    node_map: dict[str, dict] = {}
    parent_graph: dict[str, set[str]] = {}
    for idx, node in enumerate(nodes):
        if not isinstance(node, dict):
            errors.append(f"snapshot.nodes[{idx}]: expected an object")
            continue
        nid = node.get("id")
        if not nonblank(nid):
            errors.append(f"snapshot.nodes[{idx}]: missing nonblank id")
            continue
        if nid in node_map:
            errors.append(f"snapshot.nodes: duplicate id {nid!r}")
            continue
        node_map[nid] = node
        kind = node.get("kind")
        if kind not in _NODE_KINDS:
            errors.append(f"node {nid!r}: invalid kind {kind!r}")
        np = node.get("provenance")
        if np is not None and np not in ("observed", "inferred"):
            errors.append(f"node {nid!r}: invalid provenance {np!r}")
        vis = node.get("visual")
        if vis is not None:
            if not isinstance(vis, dict):
                errors.append(f"node {nid!r}: visual must be an object")
            else:
                rect = vis.get("rect")
                if rect is not None and not _valid_rect(rect):
                    errors.append(f"node {nid!r}: visual.rect must be 4 finite numbers [x, y, w >= 0, h >= 0]")
                for num_key in ("font_px", "font_weight"):
                    val = vis.get(num_key)
                    if val is not None and (not _finite_num(val) or val < 0):
                        errors.append(f"node {nid!r}: visual.{num_key} must be a non-negative finite number")
        sem = node.get("semantics")
        if sem is not None and not isinstance(sem, dict):
            errors.append(f"node {nid!r}: semantics must be an object")
        aff = node.get("affordance")
        if aff is not None and not isinstance(aff, dict):
            errors.append(f"node {nid!r}: affordance must be an object")

    root_id = snapshot.get("root_id")
    if nonblank(root_id) and root_id not in node_map:
        errors.append(f"snapshot.root_id {root_id!r} not found in nodes")

    for nid, node in node_map.items():
        pid = node.get("parent_id")
        parent_graph.setdefault(nid, set())
        if nid == root_id:
            if pid is not None:
                errors.append(f"root node {nid!r}: parent_id must be null")
            continue
        if pid is None:
            continue
        if not nonblank(pid) or pid not in node_map:
            errors.append(f"node {nid!r}: unknown parent_id {pid!r}")
        else:
            parent_graph[nid].add(pid)
    try:
        TopologicalSorter(parent_graph).prepare()
    except CycleError as exc:
        errors.append(f"snapshot contains cycle in parent_id: {exc.args[1]}")

    modal_id = snapshot.get("active_modal_id")
    if modal_id is not None and modal_id not in node_map:
        errors.append(f"snapshot.active_modal_id {modal_id!r} not found in nodes")

    edges = snapshot.get("edges")
    if edges is None:
        edges = []
    if not isinstance(edges, list):
        errors.append("snapshot.edges: expected a list")
    else:
        for idx, edge in enumerate(edges):
            if not isinstance(edge, dict):
                errors.append(f"snapshot.edges[{idx}]: expected an object")
                continue
            rel, src, dst = edge.get("rel"), edge.get("src"), edge.get("dst")
            if rel not in _NODE_EDGES:
                errors.append(f"snapshot.edges[{idx}]: invalid rel {rel!r}")
            if src not in node_map:
                errors.append(f"snapshot.edges[{idx}]: unknown src {src!r}")
            if dst not in node_map:
                errors.append(f"snapshot.edges[{idx}]: unknown dst {dst!r}")
            if src == dst and rel in _NODE_EDGES:
                errors.append(f"snapshot.edges[{idx}]: self-edge forbidden on {rel!r} ({src!r})")

    return errors


def validate_behavior(behavior: dict, snapshots_by_state: dict[str, dict] | None = None) -> list[str]:
    """Validate a canonical ui-behavior/1 state & transition graph."""
    errors: list[str] = []
    if not isinstance(behavior, dict):
        return ["behavior: expected an object"]
    ui_ont = load_ui_ontology()
    voc = ui_ont["vocabularies"]
    valid_outcomes = set(voc["outcome_kinds"])
    valid_actions = set(voc["action_kinds"])

    if behavior.get("schema_version") != _BEHAVIOR_VERSION:
        errors.append(f"behavior.schema_version: expected {_BEHAVIOR_VERSION!r}, got {behavior.get('schema_version')!r}")
    if behavior.get("provenance") not in ("observed", "inferred", "declared"):
        errors.append(f"behavior.provenance: invalid value {behavior.get('provenance')!r}")

    states = behavior.get("states")
    if not isinstance(states, dict) or not states:
        errors.append("behavior.states: expected a non-empty mapping")
        states = {}
    init = behavior.get("initial_state_id")
    if not nonblank(init) or init not in states:
        errors.append(f"behavior.initial_state_id {init!r} not in states")

    outcomes = behavior.get("outcomes") or {}
    if not isinstance(outcomes, dict):
        errors.append("behavior.outcomes: expected a mapping")
        outcomes = {}
    else:
        for oid, spec in outcomes.items():
            if not nonblank(oid) or not isinstance(spec, dict):
                errors.append(f"behavior.outcomes[{oid!r}]: expected object")
                continue
            if spec.get("kind") not in valid_outcomes:
                errors.append(f"behavior.outcomes[{oid!r}]: invalid kind {spec.get('kind')!r}")

    transitions = behavior.get("transitions")
    if not isinstance(transitions, list):
        errors.append("behavior.transitions: expected a list")
        return errors

    tr_map: dict[str, dict] = {}
    for idx, tr in enumerate(transitions):
        if not isinstance(tr, dict):
            errors.append(f"behavior.transitions[{idx}]: expected an object")
            continue
        tid = tr.get("id")
        if not nonblank(tid):
            errors.append(f"behavior.transitions[{idx}]: missing nonblank id")
            continue
        if tid in tr_map:
            errors.append(f"behavior.transitions: duplicate id {tid!r}")
            continue
        tr_map[tid] = tr
        for sk in ("from_state", "to_state"):
            sv = tr.get(sk)
            if sv not in states:
                errors.append(f"transition {tid!r}: unknown {sk} {sv!r}")
        action = tr.get("action")
        if action is not None and action not in valid_actions:
            errors.append(f"transition {tid!r}: invalid action {action!r}")
        lat = tr.get("latency_ms")
        if lat is not None and (not _finite_num(lat) or lat < 0):
            errors.append(f"transition {tid!r}: latency_ms must be a non-negative finite number")
        prov = tr.get("provenance")
        if prov is not None and prov not in ("observed", "inferred", "declared"):
            errors.append(f"transition {tid!r}: invalid provenance {prov!r}")
        for oid in tr.get("outcomes") or ():
            if outcomes and oid not in outcomes:
                errors.append(f"transition {tid!r}: unknown outcome {oid!r}")

    for tid, tr in tr_map.items():
        inv = tr.get("inverse_of")
        if inv is None:
            continue
        if inv == tid:
            errors.append(f"transition {tid!r}: inverse_of cannot reference itself")
        elif inv not in tr_map:
            errors.append(f"transition {tid!r}: unknown inverse_of {inv!r}")
        elif tr_map[inv].get("inverse_of") != tid:
            errors.append(f"transition {tid!r}: inverse_of symmetry violation with {inv!r}")

    if snapshots_by_state:
        for sid in states:
            if sid not in snapshots_by_state:
                continue  # Partial snapshot coverage is permitted.
    return errors


def validate_intents(spec: dict) -> list[str]:
    """Validate a canonical ui-intents/1 specification."""
    errors: list[str] = []
    if not isinstance(spec, dict):
        return ["intents: expected an object"]
    voc = load_ui_ontology()["vocabularies"]
    valid_safety = set(voc["safety_classes"])
    valid_branches = set(voc["step_branch_kinds"])

    if spec.get("schema_version") != _INTENTS_VERSION:
        errors.append(f"intents.schema_version: expected {_INTENTS_VERSION!r}, got {spec.get('schema_version')!r}")
    if spec.get("provenance") not in ("declared", "inferred"):
        errors.append(f"intents.provenance: invalid value {spec.get('provenance')!r}")

    intentions = spec.get("intentions")
    if not isinstance(intentions, list) or not intentions:
        errors.append("intents.intentions: expected a non-empty list")
        return errors

    intent_ids: set[str] = set()
    for idx, item in enumerate(intentions):
        if not isinstance(item, dict):
            errors.append(f"intents.intentions[{idx}]: expected an object")
            continue
        iid = item.get("id")
        if not nonblank(iid):
            errors.append(f"intents.intentions[{idx}]: missing nonblank id")
            continue
        if iid in intent_ids:
            errors.append(f"intents.intentions: duplicate id {iid!r}")
        intent_ids.add(iid)
        if not nonblank(item.get("goal")):
            errors.append(f"intent {iid!r}: requires nonblank goal")
        if item.get("safety_class") not in valid_safety:
            errors.append(f"intent {iid!r}: invalid safety_class {item.get('safety_class')!r}")
        tgts = item.get("target_outcomes")
        if not isinstance(tgts, list) or not tgts or not all(nonblank(x) for x in tgts):
            errors.append(f"intent {iid!r}: target_outcomes must be a non-empty list")
        max_steps = item.get("max_steps")
        if max_steps is not None and (not isinstance(max_steps, int) or isinstance(max_steps, bool) or max_steps <= 0):
            errors.append(f"intent {iid!r}: max_steps must be a positive integer")

    journeys = spec.get("journeys") or []
    if not isinstance(journeys, list):
        errors.append("intents.journeys: expected a list")
        return errors

    journey_ids: set[str] = set()
    for idx, j in enumerate(journeys):
        if not isinstance(j, dict):
            errors.append(f"intents.journeys[{idx}]: expected an object")
            continue
        jid = j.get("id")
        if not nonblank(jid):
            errors.append(f"intents.journeys[{idx}]: missing nonblank id")
            continue
        if jid in journey_ids:
            errors.append(f"intents.journeys: duplicate id {jid!r}")
        journey_ids.add(jid)
        if j.get("realizes_intent") not in intent_ids:
            errors.append(f"journey {jid!r}: unknown realizes_intent {j.get('realizes_intent')!r}")
        steps = j.get("steps")
        if not isinstance(steps, list) or not steps:
            errors.append(f"journey {jid!r}: steps must be a non-empty list")
            continue
        step_ids: set[str] = set()
        for sidx, st in enumerate(steps):
            if not isinstance(st, dict) or not nonblank(st.get("id")):
                errors.append(f"journey {jid!r} step[{sidx}]: missing nonblank id")
                continue
            if st["id"] in step_ids:
                errors.append(f"journey {jid!r}: duplicate step id {st['id']!r}")
            step_ids.add(st["id"])
            if not nonblank(st.get("node_id")) and not isinstance(st.get("touchpoint"), dict):
                errors.append(f"journey {jid!r} step {st['id']!r}: requires node_id or touchpoint locator")
        sub_graph: dict[str, set[str]] = {}
        for st in steps:
            if not isinstance(st, dict) or not nonblank(st.get("id")):
                continue
            sid = st["id"]
            sub_graph.setdefault(sid, set())
            parent = st.get("parent_step_id")
            if parent is not None:
                if parent not in step_ids:
                    errors.append(f"journey {jid!r} step {sid!r}: unknown parent_step_id {parent!r}")
                else:
                    sub_graph[sid].add(parent)
            for nxt in st.get("next") or ():
                if not isinstance(nxt, dict) or nxt.get("to") not in step_ids:
                    errors.append(f"journey {jid!r} step {sid!r}: invalid next target {nxt!r}")
                    continue
                if nxt.get("to") == sid:
                    errors.append(f"journey {jid!r} step {sid!r}: self-loop in journey_next forbidden")
                if nxt.get("kind") is not None and nxt["kind"] not in valid_branches:
                    errors.append(f"journey {jid!r} step {sid!r}: invalid branch kind {nxt['kind']!r}")
        try:
            TopologicalSorter(sub_graph).prepare()
        except CycleError as exc:
            errors.append(f"journey {jid!r}: cycle in parent_step_id: {exc.args[1]}")

    return errors


def resolve_touchpoint(
    locator: str | dict,
    snapshot: dict,
    descendants: dict[str, set[str]] | None = None,
) -> tuple[list[str], str]:
    """Resolve a concrete node_id or semantic {role, name?, region?} locator against a UISnapshot."""
    node_map = {n["id"]: n for n in (snapshot.get("nodes") or ()) if isinstance(n, dict) and nonblank(n.get("id"))}
    if isinstance(locator, str):
        return ([locator], "node_id") if locator in node_map else ([], "node_id")
    if not isinstance(locator, dict):
        return ([], "invalid")

    if descendants is None:
        _, descendants = _node_children_and_descendants(snapshot)

    role_want = _norm_text(locator.get("role"))
    name_want = _norm_text(locator.get("name"))
    region_want = _norm_text(locator.get("region"))

    pool = set(node_map)
    if region_want:
        region_pool: set[str] = set()
        for nid, node in node_map.items():
            if node.get("kind") != "UIRegion":
                continue
            sem = node.get("semantics") or {}
            if _norm_text(sem.get("name")) == region_want or _norm_text(sem.get("role")) == region_want:
                region_pool.add(nid)
                region_pool.update(descendants.get(nid, ()))
        pool = region_pool

    matches: list[str] = []
    for nid in sorted(pool):
        node = node_map[nid]
        sem = node.get("semantics") or {}
        if role_want and _norm_text(sem.get("role")) != role_want:
            continue
        if name_want:
            cand_name = _norm_text(sem.get("name"))
            cand_text = _norm_text(sem.get("visible_text"))
            if name_want != cand_name and name_want not in cand_name and name_want != cand_text:
                continue
        matches.append(nid)
    return matches, "semantic"


def build_ui_abox(
    ui_ont: dict,
    snapshots: list[dict],
    behavior: dict | None = None,
    intents: dict | None = None,
    findings: list[dict] | tuple[dict, ...] = (),
) -> dict:
    """Materialize typed ABox members and triples, validate against TBox, and derive fixpoint closure."""
    members: dict[str, set[str]] = defaultdict(set)
    triples: list[tuple[str, str, str]] = []
    seen_triples: set[tuple[str, str, str]] = set()

    def add_triple(s: str, p: str, o: str) -> None:
        key = (s, p, o)
        if key not in seen_triples:
            seen_triples.add(key)
            triples.append(key)

    snap_by_state: dict[str, dict] = {}
    desc_by_state: dict[str, dict[str, set[str]]] = {}
    global_node_kind: dict[str, str] = {}

    for snap in snapshots:
        sid = snap["state_id"]
        snap_by_state[sid] = snap
        _, desc = _node_children_and_descendants(snap)
        desc_by_state[sid] = desc
        members["UIState"].add(sid)

        node_ids = set()
        for node in snap.get("nodes") or ():
            nid = node["id"]
            scoped_id = f"{sid}::{nid}"
            node_ids.add(nid)
            kind = node["kind"]
            global_node_kind[scoped_id] = kind
            members[kind].add(scoped_id)
            add_triple(scoped_id, "present_in", sid)

        for node in snap.get("nodes") or ():
            pid = node.get("parent_id")
            if pid and pid in node_ids:
                add_triple(f"{sid}::{pid}", "contains", f"{sid}::{node['id']}")

        for edge in snap.get("edges") or ():
            src = f"{sid}::{edge['src']}"
            dst = f"{sid}::{edge['dst']}"
            if src in global_node_kind and dst in global_node_kind:
                add_triple(src, edge["rel"], dst)

    if behavior:
        for sid in behavior.get("states") or ():
            members["UIState"].add(sid)
        for oid in behavior.get("outcomes") or ():
            members["UIOutcome"].add(oid)
        for tr in behavior.get("transitions") or ():
            tid = tr["id"]
            members["UITransition"].add(tid)
            src_s = tr["from_state"]
            dst_s = tr["to_state"]
            add_triple(tid, "transitions_from", src_s)
            add_triple(tid, "transitions_to", dst_s)
            cid = tr.get("control_id")
            if cid and f"{src_s}::{cid}" in global_node_kind and global_node_kind[f"{src_s}::{cid}"] == "UIControl":
                add_triple(f"{src_s}::{cid}", "triggers", tid)
            if tr.get("inverse_of"):
                add_triple(tid, "inverse_of", tr["inverse_of"])
            for oid in tr.get("outcomes") or ():
                members["UIOutcome"].add(oid)
                add_triple(tid, "yields_outcome", oid)

    if intents:
        for item in intents.get("intentions") or ():
            iid = item["id"]
            members["UserIntent"].add(iid)
            for oid in item.get("target_outcomes") or ():
                members["UIOutcome"].add(oid)
                add_triple(iid, "requires_outcome", oid)

        for j in intents.get("journeys") or ():
            jid = j["id"]
            members["UserJourney"].add(jid)
            add_triple(jid, "realizes_intent", j["realizes_intent"])
            entry = j.get("entry_state") or (behavior or {}).get("initial_state_id")
            for st in j.get("steps") or ():
                st_id = f"{jid}::{st['id']}"
                members["JourneyStep"].add(st_id)
                add_triple(jid, "has_step", st_id)
                if st.get("parent_step_id"):
                    add_triple(f"{jid}::{st['parent_step_id']}", "sub_step", st_id)
                for nxt in st.get("next") or ():
                    add_triple(st_id, "journey_next", f"{jid}::{nxt['to']}")
                for oid in st.get("expected_outcomes") or ():
                    members["UIOutcome"].add(oid)
                    add_triple(st_id, "produces_outcome", oid)

                # Bind touchpoint to node(s) across entry state first, then all snapshots.
                search_snaps = []
                if entry and entry in snap_by_state:
                    search_snaps.append(snap_by_state[entry])
                search_snaps.extend(s for sid, s in snap_by_state.items() if sid != entry)
                locator = st.get("node_id") or st.get("touchpoint")
                for snap in search_snaps:
                    matched, _ = resolve_touchpoint(locator, snap, desc_by_state[snap["state_id"]])
                    if matched:
                        for mid in matched[:3]:
                            add_triple(st_id, "uses_touchpoint", f"{snap['state_id']}::{mid}")
                        break

    for f in findings:
        rid = f.get("rule")
        if not nonblank(rid):
            continue
        members["Rule"].add(rid)
        entity = f.get("entity_id")
        if entity and any(entity in s for cls, s in members.items() if cls != "Rule"):
            add_triple(entity, "violates_rule", rid)

    tbox_spec = ui_ont["tbox"]
    errors, _ = tbox_mod.validate_tbox_and_abox(
        tbox_spec["classes"],
        tbox_spec["relations"],
        tbox_spec["property_chains"],
        members,
        triples,
        allowed_roles=_ALLOWED_UI_ROLES,
        disjoint_groups=tbox_spec.get("disjoint_groups") or (),
        direct_members=members,
    )
    closure = tbox_mod.derive_closure({"tbox": tbox_spec, "triples": triples})
    return {
        "members": {k: sorted(v) for k, v in sorted(members.items())},
        "triples": triples,
        "validation_errors": errors,
        "closure": closure,
    }


def _adopted_rule_ids() -> frozenset[str]:
    rules = catalog.load(catalog.GRAPH / "rules.yaml")
    return frozenset(r["id"] for r in rules if catalog.adopted(r))


def _check_snapshots(snapshots: list[dict], emit) -> None:
    """Provers 1-5 & 10: cross-channel contradictions on every UISnapshot."""
    for snap in snapshots:
        sid = snap["state_id"]
        prov = snap["provenance"]
        vp = snap.get("viewport") or {}
        vp_area = (vp["w"] * vp["h"]) if (_finite_num(vp.get("w")) and _finite_num(vp.get("h")) and vp["w"] > 0 and vp["h"] > 0) else None
        nodes = snap.get("nodes") or ()
        node_map = {n["id"]: n for n in nodes}
        _, descendants = _node_children_and_descendants(snap)

        labels_in: dict[str, list[str]] = defaultdict(list)
        labels_out: dict[str, list[str]] = defaultdict(list)
        describes_in: dict[str, list[str]] = defaultdict(list)
        focus_edges: list[tuple[str, str]] = []
        for e in snap.get("edges") or ():
            if e["rel"] == "labels":
                labels_in[e["dst"]].append(e["src"])
                labels_out[e["src"]].append(e["dst"])
            elif e["rel"] == "describes":
                describes_in[e["dst"]].append(e["src"])
            elif e["rel"] == "focus_next":
                focus_edges.append((e["src"], e["dst"]))

        def has_ancestor(nid: str, pred) -> bool:
            seen: set[str] = {nid}
            cur = (node_map.get(nid) or {}).get("parent_id")
            while cur and cur not in seen:
                seen.add(cur)
                par = node_map.get(cur)
                if not par:
                    return False
                if pred(par):
                    return True
                cur = par.get("parent_id")
            return False

        # Compute median body text font size for heading dominance check.
        body_sizes = [
            float((n.get("visual") or {})["font_px"])
            for n in nodes
            if n["kind"] == "UIContent"
            and (n.get("visual") or {}).get("visible") is not False
            and (n.get("semantics") or {}).get("role") not in ("heading", "alert", "status", "figure")
            and not has_ancestor(n["id"], lambda p: (p.get("semantics") or {}).get("role") in ("heading", "figure"))
            and _finite_num((n.get("visual") or {}).get("font_px"))
            and (n.get("visual") or {}).get("font_px") > 0
            and len(((n.get("semantics") or {}).get("visible_text") or "").strip()) > 0
        ]
        median_px = median(body_sizes) if len(body_sizes) >= 2 else 16.0

        visible_controls = []
        has_landmark = False
        siblings_by_parent: dict[str, list[dict]] = defaultdict(list)
        for _n in nodes:
            _pid = _n.get("parent_id")
            if _pid:
                siblings_by_parent[_pid].append(_n)

        for node in nodes:
            nid = node["id"]
            kind = node["kind"]
            sem = node.get("semantics") or {}
            vis = node.get("visual") or {}
            aff = node.get("affordance") or {}
            states = sem.get("states") or {}
            role = (sem.get("role") or "").lower()
            name = (sem.get("name") or "").strip()
            vtext = (sem.get("visible_text") or "").strip()
            visible = vis.get("visible") is not False and states.get("hidden") is not True
            disabled = states.get("disabled") is True
            n_prov = node.get("provenance") or prov
            entity_id = f"{sid}::{nid}"

            if visible and kind == "UIRegion" and role in _LANDMARK_ROLES:
                has_landmark = True

            # Prover 1: Fake control or missing signifier (shape-signifiers).
            if visible:
                looks = vis.get("looks_like_control")
                ptr = vis.get("pointer_affordance")
                is_form_label = role == "label" and any(
                    node_map.get(dst, {}).get("kind") == "UIControl" for dst in labels_out.get(nid, ())
                )
                in_control = has_ancestor(nid, lambda p: p.get("kind") == "UIControl")
                if kind in ("UIContent", "UIRegion") and (looks is True or ptr is True) and not is_form_label and not in_control:
                    emit(
                        rule="shape-signifiers",
                        audit="fake-control",
                        where=entity_id,
                        entity_id=entity_id,
                        state=sid,
                        provenance=n_prov,
                        observed=f"{kind} (role={role or 'none'}) presents control/pointer affordance without interactive control semantics",
                        expected="interactive affordances appear on real UIControl elements with semantic role, name, and keyboard access",
                        next_action="Replace the clickable container with a semantic button/link or add proper role, tabindex, and keyboard activation.",
                    )
                if kind == "UIControl" and not disabled and looks is False and ptr is False:
                    emit(
                        rule="shape-signifiers",
                        audit="missing-signifier",
                        where=entity_id,
                        entity_id=entity_id,
                        state=sid,
                        provenance=n_prov,
                        observed=f"visible UIControl (role={role or 'control'}, name={name or 'unnamed'!r}) lacks visual control/pointer affordance",
                        expected="interactive controls expose a perceivable visual or cursor signifier",
                        next_action="Style the control with a distinct interactive affordance (underline, border, button chrome, or pointer cursor).",
                    )

            # Prover 2a: Visual heading styled as non-heading content (state-semantic-structure).
            if (
                visible
                and kind == "UIContent"
                and role != "heading"
                and not has_ancestor(nid, lambda p: (p.get("semantics") or {}).get("role") in ("heading", "figure"))
            ):
                fpx = vis.get("font_px")
                fwt = vis.get("font_weight")
                if (
                    _finite_num(fpx)
                    and fpx >= max(20.0, 1.35 * median_px)
                    and ((_finite_num(fwt) and fwt >= 600) or fpx >= 1.6 * median_px)
                    and 0 < len(vtext) <= 120
                ):
                    emit(
                        rule="state-semantic-structure",
                        audit="visual-heading-mismatch",
                        where=entity_id,
                        entity_id=entity_id,
                        state=sid,
                        provenance=n_prov,
                        observed=f"text styled at {fpx:g}px / weight {fwt if fwt is not None else 'unknown'} (body median {median_px:g}px) uses role={role or 'text'!r}",
                        expected="visually dominant section headings carry semantic heading role and level",
                        next_action="Use an HTML heading (<h1>-<h6>) or ARIA role='heading' with aria-level matching visual hierarchy.",
                    )

            # Prover 3: Accessible name, label-in-name, and form label (UIControl).
            if visible and kind == "UIControl":
                visible_controls.append(node)
                if not disabled:
                    if not name:
                        emit(
                            rule="state-accessible-names",
                            audit="missing-accessible-name",
                            where=entity_id,
                            entity_id=entity_id,
                            state=sid,
                            provenance=n_prov,
                            observed=f"enabled UIControl (role={role or 'control'}) has an empty accessible name",
                            expected="every enabled interactive control exposes a non-empty accessible name",
                            next_action="Add visible label text, an associated <label>, or an explicit aria-label describing the action.",
                        )
                    elif role not in ("combobox", "listbox") and vtext and _norm_text(vtext) not in _norm_text(name):
                        emit(
                            rule="state-label-in-name",
                            audit="label-name-mismatch",
                            where=entity_id,
                            entity_id=entity_id,
                            state=sid,
                            provenance=n_prov,
                            observed=f"visible label {vtext!r} is not contained in accessible name {name!r}",
                            expected="a control's accessible name contains its visible label text",
                            next_action="Align aria-label/aria-labelledby so it starts with or includes the visible text.",
                        )
                    if role in _INPUT_ROLES and not labels_in.get(nid) and not name:
                        emit(
                            rule="state-forms",
                            audit="unlabelled-input",
                            where=entity_id,
                            entity_id=entity_id,
                            state=sid,
                            provenance=n_prov,
                            observed=f"form control (role={role}) has no associated label edge or accessible name",
                            expected="every form input has a programmatic label association",
                            next_action="Bind a visible <label for=...> or aria-labelledby reference to the input.",
                        )

            # Prover 4a: Large non-dialog blocking overlay (state-modal-focus).
            if visible and kind != "UISurface" and nid != snap["root_id"]:
                rect = vis.get("rect")
                covers_vp = bool(vp_area and _valid_rect(rect) and (rect[2] * rect[3]) >= 0.25 * vp_area)
                is_active_modal = snap.get("active_modal_id") == nid
                if (is_active_modal or (vis.get("is_overlay") is True and covers_vp)) and (
                    role not in _DIALOG_ROLES or (is_active_modal and states.get("modal") is not True)
                ):
                    emit(
                        rule="state-modal-focus",
                        audit="overlay-dialog-mismatch",
                        where=entity_id,
                        entity_id=entity_id,
                        state=sid,
                        provenance=n_prov,
                        observed=f"overlay/modal node (role={role or 'none'}, modal={states.get('modal')!r}) lacks dialog/aria-modal semantics",
                        expected="blocking overlays expose role='dialog' or 'alertdialog' with modal=true",
                        next_action="Use <dialog>.showModal() or role='dialog' aria-modal='true' with a descriptive label and Escape close.",
                    )

            # Prover 5: Opaque unexposed canvas (state-nonvisual-graph).
            if visible and vis.get("opaque_canvas") is True:
                rect = vis.get("rect")
                area = (rect[2] * rect[3]) if _valid_rect(rect) else None
                large = True if area is None else area >= 10_000
                if large:
                    has_semantic_child = any(
                        node_map.get(d, {}).get("kind") in ("UIControl", "UIContent")
                        for d in descendants.get(nid, ())
                    )
                    has_described = bool(name and describes_in.get(nid))
                    pid_cur = node.get("parent_id") or ""
                    sibs = [s for s in siblings_by_parent.get(pid_cur, ()) if s["id"] != nid]
                    has_structured_mirror = any(
                        ((s.get("semantics") or {}).get("role") or "").lower() in ("treegrid", "grid", "table", "list")
                        for s in sibs
                    )
                    is_small_named_img = bool(role == "img" and name and area is not None and area < 25_000)
                    has_live_sibling = any(
                        bool((s.get("semantics") or {}).get("live"))
                        or ((s.get("semantics") or {}).get("role") or "").lower() == "status"
                        for s in sibs
                    )
                    if has_semantic_child or has_described or has_structured_mirror or is_small_named_img:
                        pass
                    elif name and has_live_sibling:
                        emit(
                            rule="state-nonvisual-graph",
                            audit="canvas-mirror-unverified",
                            where=entity_id,
                            entity_id=entity_id,
                            state=sid,
                            provenance=n_prov,
                            status="REVIEW",
                            observed=f"named canvas ({name!r}) has a sibling live/status region whose dynamic narration must be verified live",
                            expected="canvas/WASM/custom surfaces expose an equivalent semantic tree or verified live text alternative",
                            next_action="Verify that keyboard selection and updates announce meaningful descriptions in the sibling live region.",
                        )
                    else:
                        emit(
                            rule="state-nonvisual-graph",
                            audit="unexposed-canvas",
                            where=entity_id,
                            entity_id=entity_id,
                            state=sid,
                            provenance=n_prov,
                            observed=f"opaque canvas node (framework={snap['framework']}) exposes zero semantic UIControl or UIContent descendants",
                            expected="canvas/WASM/custom surfaces expose an equivalent semantic tree for keyboard and assistive users",
                            next_action="Enable accessibility tree semantics or emit mirrored accessible controls/descriptions inside the surface.",
                        )

        # Prover 2b: Landmarkless page with interactive controls (state-semantic-structure).
        if visible_controls and not has_landmark:
            emit(
                rule="state-semantic-structure",
                audit="landmark-orphan",
                where=sid,
                entity_id=sid,
                state=sid,
                provenance=prov,
                observed=f"snapshot has {len(visible_controls)} visible control(s) and zero landmark UIRegions",
                expected="pages with interactive controls organize content inside semantic landmarks (<main>, <nav>, <form>, <dialog>)",
                next_action="Wrap primary content in <main> and navigation/forms in matching landmark regions.",
            )

        # Prover 4b: Modal focus escape (matches EpistemicKernel.modal_focus_escape).
        modal_ids: list[str] = []
        if snap.get("active_modal_id") and snap["active_modal_id"] in node_map:
            modal_ids.append(snap["active_modal_id"])
        for n in nodes:
            if (
                n["id"] not in modal_ids
                and (n.get("visual") or {}).get("visible") is not False
                and ((n.get("semantics") or {}).get("states") or {}).get("modal") is True
            ):
                modal_ids.append(n["id"])
        for mid in modal_ids:
            in_modal = {mid} | descendants.get(mid, set())
            for src, dst in focus_edges:
                if src in in_modal and dst not in in_modal:
                    emit(
                        rule="state-modal-focus",
                        audit="modal-focus-escape",
                        where=f"{sid}::{src}",
                        entity_id=f"{sid}::{mid}",
                        state=sid,
                        provenance=prov,
                        observed=f"focus_next edge leaves active modal {mid} ({src} -> {dst})",
                        expected="keyboard focus stays contained inside an open modal dialog until dismissed",
                        next_action="Mark background content inert or trap Tab/Shift+Tab within the dialog boundaries.",
                    )

        # Prover 10: Ambiguous sibling controls (matches EpistemicKernel.ambiguous_control_not_injective).
        siblings: dict[tuple[str, str, str], list[dict]] = defaultdict(list)
        for ctrl in visible_controls:
            sem = ctrl.get("semantics") or {}
            states = sem.get("states") or {}
            if states.get("disabled") is True:
                continue
            cname = _norm_text(sem.get("name"))
            if not cname:
                continue
            crole = _norm_text(sem.get("role")) or "control"
            parent = ctrl.get("parent_id") or ""
            siblings[(parent, crole, cname)].append(ctrl)
        for (parent, crole, cname), group in sorted(siblings.items()):
            if len(group) < 2:
                continue
            if crole == "link":
                hrefs = [(ctrl.get("affordance") or {}).get("target_href") for ctrl in group]
                if all(isinstance(h, str) and h.strip() for h in hrefs) and len(set(hrefs)) == 1:
                    continue
            desc_texts = set()
            has_all_desc = True
            for ctrl in group:
                dids = describes_in.get(ctrl["id"], ())
                if not dids:
                    has_all_desc = False
                else:
                    txt = " ".join(
                        _norm_text((node_map.get(d, {}).get("semantics") or {}).get("visible_text") or (node_map.get(d, {}).get("semantics") or {}).get("name"))
                        for d in dids
                    ).strip()
                    if not txt:
                        has_all_desc = False
                    else:
                        desc_texts.add(txt)
            if not has_all_desc or len(desc_texts) < len(group):
                emit(
                    rule="state-record-identity",
                    audit="ambiguous-sibling-controls",
                    where=f"{sid}::{parent or snap['root_id']}",
                    entity_id=f"{sid}::{group[0]['id']}",
                    state=sid,
                    provenance=prov,
                    observed=f"{len(group)} sibling {crole!r} controls share identical name {cname!r} without distinguishing descriptions",
                    expected="sibling controls acting on different records carry unique names or distinguishing descriptions",
                    next_action="Include the target record/item name in each control's accessible name or aria-describedby text.",
                )


def _check_behavior_and_intents(
    snapshots: list[dict],
    behavior: dict | None,
    intents: dict | None,
    abox: dict,
    emit,
) -> dict:
    """Provers 6-9, 11-12: state-machine, intent reachability, dead-ends, guards, dead controls, focus recovery."""
    snap_by_state = {s["state_id"]: s for s in snapshots}
    summary: dict[str, Any] = {
        "reachable_states": [],
        "reachable_outcomes": [],
        "unreachable_intents": [],
    }

    if behavior:
        states = behavior.get("states") or {}
        transitions = behavior.get("transitions") or ()
        outcomes = behavior.get("outcomes") or {}
        init_state = behavior["initial_state_id"]
        b_prov = behavior.get("provenance", "inferred")

        out_edges: dict[str, list[dict]] = defaultdict(list)
        by_ctrl: dict[tuple[str, str], list[dict]] = defaultdict(list)
        goal_states: set[str] = set()
        for tr in transitions:
            out_edges[tr["from_state"]].append(tr)
            if tr.get("control_id"):
                by_ctrl[(tr["from_state"], tr["control_id"])].append(tr)
            for oid in tr.get("outcomes") or ():
                if (outcomes.get(oid) or {}).get("kind") == "goal":
                    goal_states.add(tr["to_state"])

        def _bfs(start: str) -> tuple[dict[str, int], set[str]]:
            dist = {start: 0}
            seen_out: set[str] = set()
            q = deque([start])
            while q:
                cur = q.popleft()
                for tr in out_edges.get(cur, ()):
                    seen_out.update(tr.get("outcomes") or ())
                    nxt = tr["to_state"]
                    if nxt not in dist:
                        dist[nxt] = dist[cur] + 1
                        q.append(nxt)
            return dist, seen_out

        reach_dist, reach_out = _bfs(init_state)
        summary["reachable_states"] = sorted(reach_dist)
        summary["reachable_outcomes"] = sorted(reach_out)

        for tr in transitions:
            tid = tr["id"]
            t_prov = tr.get("provenance") or b_prov
            src_s = tr["from_state"]
            dst_s = tr["to_state"]
            src_flags = (states.get(src_s) or {}).get("flags") or {}
            dst_flags = (states.get(dst_s) or {}).get("flags") or {}
            delta = tr.get("observed_delta") or {}

            # Prover 6: Visual-semantic state desync after DOM change.
            if delta.get("dom_changed") is True and dst_s in snap_by_state:
                dst_nodes = snap_by_state[dst_s].get("nodes") or ()
                live_ann = delta.get("live_announcements")
                announced = isinstance(live_ann, list) and len(live_ann) > 0
                if dst_flags.get("error") is True:
                    has_err_cue = announced or any(
                        (n.get("visual") or {}).get("visible") is not False
                        and (
                            ((n.get("semantics") or {}).get("role") or "").lower() in _ERROR_SIGNAL_ROLES
                            or ((n.get("semantics") or {}).get("live") or "").lower() in _LIVE_VALUES
                            or (((n.get("semantics") or {}).get("states") or {}).get("invalid") is True)
                        )
                        for n in dst_nodes
                    )
                    if not has_err_cue:
                        emit(
                            rule="state-announcements",
                            audit="state-desync-error",
                            where=tid,
                            entity_id=tid,
                            state=dst_s,
                            provenance=t_prov,
                            observed=f"transition {tid} enters error state {dst_s} without alert, live region, or aria-invalid signal",
                            expected="errors announced by a state change expose role='alert', aria-live, or invalid field semantics",
                            next_action="Render the error with role='alert' (or aria-live='assertive') and mark affected fields aria-invalid='true'.",
                        )
                    elif (
                        src_flags.get("error") is not True
                        and isinstance(live_ann, list)
                        and len(live_ann) == 0
                        and src_s in snap_by_state
                        and any(
                            ((n.get("semantics") or {}).get("live") or "").lower() in _LIVE_VALUES
                            for n in (snap_by_state[src_s].get("nodes") or ())
                        )
                    ):
                        emit(
                            rule="state-announcements",
                            audit="silent-error-transition",
                            where=tid,
                            entity_id=tid,
                            state=dst_s,
                            provenance=t_prov,
                            status="REVIEW",
                            observed=f"transition {tid} entered error state {dst_s} with zero mutations in existing aria-live region(s)",
                            expected="error messages trigger a dynamic announcement inside an alert or aria-live region",
                            next_action="Inject or update the error message text inside the live region when entering the error state.",
                        )
                if dst_flags.get("loading") is True:
                    has_busy_cue = announced or any(
                        (n.get("visual") or {}).get("visible") is not False
                        and (
                            ((n.get("semantics") or {}).get("role") or "").lower() in _LOADING_SIGNAL_ROLES
                            or ((n.get("semantics") or {}).get("live") or "").lower() in _LIVE_VALUES
                            or (((n.get("semantics") or {}).get("states") or {}).get("busy") is True)
                        )
                        for n in dst_nodes
                    )
                    if not has_busy_cue:
                        emit(
                            rule="state-component-states",
                            audit="state-desync-loading",
                            where=tid,
                            entity_id=tid,
                            state=dst_s,
                            provenance=t_prov,
                            observed=f"transition {tid} enters loading state {dst_s} without aria-busy, status, progressbar, or live region",
                            expected="loading states expose programmatic busy/status semantics",
                            next_action="Set aria-busy='true' on the updating region and expose a status or progressbar indicator.",
                        )

            # Prover 9: Destructive / irreversible / dirty-exit / non-idempotent submit safeguards.
            is_destr = tr.get("destructive") is True or tr.get("irreversible") is True
            if is_destr and not tr.get("inverse_of") and tr.get("confirmation_required") is not True:
                emit(
                    rule="state-undo-over-confirm",
                    audit="destructive-unguarded",
                    where=tid,
                    entity_id=tid,
                    state=src_s,
                    provenance=t_prov,
                    observed=f"destructive/irreversible transition {tid} lacks both inverse_of (undo) and confirmation_required",
                    expected="destructive or irreversible actions are reversible (undo) or require explicit confirmation",
                    next_action="Provide a reversible inverse/undo transition, or require confirmation before committing.",
                )
            if (
                src_flags.get("dirty") is True
                and dst_s != src_s
                and tr.get("action") != "submit"
                and not tr.get("inverse_of")
                and tr.get("confirmation_required") is not True
            ):
                emit(
                    rule="state-unsaved-work",
                    audit="dirty-exit-unguarded",
                    where=tid,
                    entity_id=tid,
                    state=src_s,
                    provenance=t_prov,
                    observed=f"transition {tid} exits dirty state {src_s} -> {dst_s} without save, undo, or confirmation",
                    expected="leaving a state with unsaved edits protects user work via draft preservation, undo, or warning",
                    next_action="Preserve unsaved drafts automatically or warn before discarding changes.",
                )
            if tr.get("action") == "submit" and tr.get("idempotent") is False:
                emit(
                    rule="state-duplicate-submission",
                    audit="non-idempotent-submit",
                    where=tid,
                    entity_id=tid,
                    state=src_s,
                    provenance=t_prov,
                    observed=f"submit transition {tid} is marked non-idempotent",
                    expected="submit actions prevent duplicate commits across retries or double clicks",
                    next_action="Add an idempotency key and disable/lock duplicate submits while pending.",
                )

            # Prover 12: Focus drop on transition (state-focus-recovery).
            if delta.get("focus_before") is not None:
                fa = delta.get("focus_after")
                dst_root = (snap_by_state.get(dst_s) or {}).get("root_id")
                src_modal = (snap_by_state.get(src_s) or {}).get("active_modal_id")
                dst_modal = (snap_by_state.get(dst_s) or {}).get("active_modal_id")
                modal_closed = bool(src_modal and src_modal != dst_modal)
                if (fa is None or (dst_root and fa == dst_root)) and (modal_closed or delta.get("dom_changed") is True):
                    emit(
                        rule="state-focus-recovery",
                        audit="focus-drop-on-transition",
                        where=tid,
                        entity_id=tid,
                        state=dst_s,
                        provenance=t_prov,
                        observed=f"focus moved from {delta['focus_before']!r} to {fa!r} after transition {tid}",
                        expected="focus returns to the trigger control, heading, or logical neighbor instead of dropping to document root",
                        next_action="Restore focus explicitly to the originating trigger or next logical element after closing/updating.",
                    )

        # Prover 8: Reachable error dead-end & non-goal dead-end states.
        if transitions:
            for sid in sorted(reach_dist):
                if out_edges.get(sid):
                    continue
                if (states.get(sid) or {}).get("unexpanded") is True:
                    continue
                flags = (states.get(sid) or {}).get("flags") or {}
                if flags.get("error") is True:
                    emit(
                        rule="state-error-message",
                        audit="error-dead-end",
                        where=sid,
                        entity_id=sid,
                        state=sid,
                        provenance=b_prov,
                        observed=f"reachable error state {sid} has zero outgoing recovery, cancel, or undo transitions",
                        expected="every error state offers a path to fix, retry, or cancel",
                        next_action="Add a recovery or cancel control leading out of the error state.",
                    )
                elif sid not in goal_states:
                    emit(
                        rule="state-operational-states",
                        audit="journey-dead-end",
                        where=sid,
                        entity_id=sid,
                        state=sid,
                        provenance=b_prov,
                        observed=f"reachable non-goal state {sid} has zero outgoing transitions",
                        expected="non-goal states provide a valid next step, back link, or recovery path",
                        next_action="Expose navigation or recovery transitions from this state.",
                    )

        # Prover 11: Dead no-op controls (state-dead-controls).
        probed = set(behavior.get("probed_controls") or ())
        for sid, snap in snap_by_state.items():
            for ctrl in snap.get("nodes") or ():
                if ctrl["kind"] != "UIControl":
                    continue
                sem = ctrl.get("semantics") or {}
                vis = ctrl.get("visual") or {}
                if vis.get("visible") is False or (sem.get("states") or {}).get("disabled") is True:
                    continue
                aff = ctrl.get("affordance") or {}
                role = (sem.get("role") or "").lower()
                if role == "link":
                    target_href = (aff.get("target_href") or "").strip()
                    route = (snap.get("route") or "").strip()
                    if (sem.get("states") or {}).get("current") or _is_same_page_link(route, target_href):
                        continue
                cid = ctrl["id"]
                trs = by_ctrl.get((sid, cid), ())
                scoped = f"{sid}::{cid}"
                if trs:
                    all_noop = all(
                        t["from_state"] == t["to_state"]
                        and not (t.get("outcomes") or ())
                        and (t.get("observed_delta") or {}).get("route_changed") is not True
                        and (t.get("observed_delta") or {}).get("dom_changed") is not True
                        and (t.get("observed_delta") or {}).get("aria_changed") is not True
                        for t in trs
                    )
                    if all_noop:
                        emit(
                            rule="state-dead-controls",
                            audit="dead-control",
                            where=scoped,
                            entity_id=scoped,
                            state=sid,
                            provenance=b_prov,
                            observed=f"enabled UIControl {cid} ({sem.get('name') or sem.get('role') or 'control'!r}) only produced empty no-op self-loops",
                            expected="enabled controls produce a state change, DOM/ARIA update, route change, or outcome",
                            next_action="Wire the control to its real handler or remove/disable it with an explanation.",
                        )
                elif cid in probed or scoped in probed:
                    emit(
                        rule="state-dead-controls",
                        audit="dead-control",
                        where=scoped,
                        entity_id=scoped,
                        state=sid,
                        provenance=b_prov,
                        observed=f"probed UIControl {cid} triggered zero observed transitions",
                        expected="enabled controls respond when activated",
                        next_action="Wire the control handler or remove/disable the dead control.",
                    )

        # Prover 7a: Intent reachability & max_steps budget over BehaviorGraph.
        if intents:
            journeys_by_intent: dict[str, list[dict]] = defaultdict(list)
            for j in intents.get("journeys") or ():
                journeys_by_intent[j["realizes_intent"]].append(j)

            for item in intents.get("intentions") or ():
                iid = item["id"]
                entries = [
                    j["entry_state"] for j in journeys_by_intent.get(iid, ())
                    if j.get("entry_state") in states
                ] or [init_state]
                max_steps = item.get("max_steps")
                for oid in item.get("target_outcomes") or ():
                    best_dist: int | None = None
                    for entry in entries:
                        dmap, _ = _bfs(entry)
                        for tr in transitions:
                            if tr["from_state"] in dmap and oid in (tr.get("outcomes") or ()):
                                cand = dmap[tr["from_state"]] + 1
                                if best_dist is None or cand < best_dist:
                                    best_dist = cand
                    if best_dist is None:
                        summary["unreachable_intents"].append({"intent": iid, "outcome": oid})
                        emit(
                            rule="state-navigation-shape",
                            audit="intent-unreachable",
                            where=iid,
                            entity_id=iid,
                            state=entries[0],
                            provenance=b_prov,
                            observed=f"target outcome {oid!r} for intent {iid!r} is unreachable from {entries}",
                            expected="every declared user intent has a reachable transition path yielding its target outcome",
                            next_action="Expose a discoverable navigation path and control that reaches the target outcome.",
                        )
                    elif max_steps is not None and best_dist > max_steps:
                        emit(
                            rule="state-navigation-shape",
                            audit="intent-exceeds-max-steps",
                            where=iid,
                            entity_id=iid,
                            state=entries[0],
                            provenance=b_prov,
                            observed=f"shortest path to {oid!r} for intent {iid!r} takes {best_dist} steps (budget max_steps={max_steps})",
                            expected="declared user intents remain reachable within their step budget",
                            next_action="Surface a shorter direct path or adjust navigation depth for this intent.",
                        )

    # Prover 7b & 8b: Structural checks on declared UserJourneys & IntentJourneySpec.
    if intents:
        intent_map = {it["id"]: it for it in intents.get("intentions") or ()}
        i_prov = intents.get("provenance", "declared")
        achieved_by_journey: dict[str, set[str]] = defaultdict(set)
        for s, p, o in abox["triples"]:
            if p == "achieves_outcome":
                achieved_by_journey[s].add(o)
        for item in abox["closure"]["derived"]:
            pred, s, o = item["fact"]
            if pred == "achieves_outcome":
                achieved_by_journey[s].add(o)

        for j in intents.get("journeys") or ():
            jid = j["id"]
            intent = intent_map[j["realizes_intent"]]
            steps = j.get("steps") or ()
            incoming_error: set[str] = set()
            outgoing: dict[str, list[dict]] = defaultdict(list)
            for st in steps:
                for nxt in st.get("next") or ():
                    outgoing[st["id"]].append(nxt)
                    if nxt.get("kind") == "error":
                        incoming_error.add(nxt["to"])
            for st_id in sorted(incoming_error):
                if not any(n.get("kind") in ("recovery", "cancel", "undo") for n in outgoing.get(st_id, ())):
                    emit(
                        rule="state-error-message",
                        audit="error-step-no-recovery",
                        where=f"{jid}::{st_id}",
                        entity_id=f"{jid}::{st_id}",
                        state=j.get("entry_state") or "declared",
                        provenance=i_prov,
                        observed=f"error branch step {st_id!r} in journey {jid!r} has no recovery, cancel, or undo edge",
                        expected="every error branch provides a recovery, cancel, or undo transition",
                        next_action="Add an explicit recovery, cancel, or undo branch leaving the error step.",
                    )

            # Check whether snapshots exist to verify touchpoint bindings.
            if snapshots:
                bound_steps = {
                    s for s, p, _ in abox["triples"] if p == "uses_touchpoint" and s.startswith(f"{jid}::")
                }
                for d in abox["closure"]["derived"]:
                    pred, s, _ = d["fact"]
                    if pred == "uses_touchpoint" and s.startswith(f"{jid}::"):
                        bound_steps.add(s)
                for st in steps:
                    full_st = f"{jid}::{st['id']}"
                    if full_st not in bound_steps:
                        emit(
                            rule="state-navigation-shape",
                            audit="unresolved-touchpoint",
                            where=full_st,
                            entity_id=full_st,
                            state=j.get("entry_state") or "unresolved",
                            provenance=snapshots[0]["provenance"],
                            observed=f"journey step {st['id']!r} touchpoint {st.get('node_id') or st.get('touchpoint')!r} matched zero nodes in provided snapshots",
                            expected="every step touchpoint resolves to a real node in the UI tree",
                            next_action="Ensure the required control/region exists with matching role and accessible name.",
                        )

            # Check TBox-derived achieves_outcome covers target_outcomes when outcomes are attached to steps/transitions.
            has_any_outcome = bool(achieved_by_journey.get(jid))
            if has_any_outcome:
                missing_out = [o for o in intent["target_outcomes"] if o not in achieved_by_journey[jid]]
                if missing_out:
                    emit(
                        rule="state-navigation-shape",
                        audit="journey-missing-target-outcome",
                        where=jid,
                        entity_id=jid,
                        state=j.get("entry_state") or "declared",
                        provenance=i_prov,
                        observed=f"journey {jid!r} does not achieve target outcome(s): {', '.join(missing_out)}",
                        expected="a journey realizing an intent produces every target outcome required by that intent",
                        next_action="Ensure journey steps exercise transitions yielding all required target outcomes.",
                    )

    return summary


def audit_ui_model(
    snapshots: list[dict],
    behavior: dict | None = None,
    intents: dict | None = None,
    *,
    ui_ont: dict | None = None,
    adopted_rules: frozenset[str] | None = None,
) -> dict:
    """Validate IR, build TBox/ABox closure, and execute all 12 deductive semantic & journey provers."""
    if ui_ont is None:
        ui_ont = load_ui_ontology()
    if adopted_rules is None:
        adopted_rules = _adopted_rule_ids()

    ir_errors: list[str] = []
    snap_by_state: dict[str, dict] = {}
    for idx, snap in enumerate(snapshots):
        errs = validate_snapshot(snap)
        ir_errors.extend(f"snapshots[{idx}]: {e}" for e in errs)
        if not errs:
            snap_by_state[snap["state_id"]] = snap
    if behavior is not None:
        ir_errors.extend(validate_behavior(behavior, snap_by_state))
    if intents is not None:
        ir_errors.extend(validate_intents(intents))

    ui_ont_errors = validate_ui_ontology(ui_ont)
    if ir_errors:
        return {
            "schema_version": "ui-audit/1",
            "epistemic": {"authority": "invalid", "can_certify_pass": False, "provenances": []},
            "ontology_validation": {"ok": False, "errors": [*ui_ont_errors, *ir_errors]},
            "closure": {"asserted_count": 0, "derived_count": 0, "iterations": 0, "truncated": False, "derived": []},
            "stats": {"snapshots": len(snapshots), "nodes": 0, "transitions": 0, "intents": 0, "journeys": 0},
            "counts": {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 1, "complete": False},
            "findings": [],
            "obligations": [],
            "reachability": {"reachable_states": [], "reachable_outcomes": [], "unreachable_intents": []},
            "scope": "Invalid UI model input; no semantic checks executed.",
        }

    # Pre-build ABox for step touchpoint resolution and closure.
    abox = build_ui_abox(ui_ont, snapshots, behavior=behavior, intents=intents)

    findings: list[dict] = []
    seen_keys: set[tuple[str, str, str, str]] = set()
    provenances = sorted({
        *(s["provenance"] for s in snapshots),
        *(([behavior["provenance"]] if behavior else [])),
        *(([intents["provenance"]] if intents else [])),
    })

    def emit(
        *,
        rule: str,
        audit: str,
        where: str,
        entity_id: str,
        state: str,
        provenance: str,
        observed: str,
        expected: str,
        next_action: str,
        status: str | None = None,
    ) -> None:
        if rule not in adopted_rules:
            raise ValueError(f"Prover emitted unknown/unadopted rule ID: {rule!r}")
        key = (rule, audit, where, entity_id, state)
        if key in seen_keys:
            return
        seen_keys.add(key)
        # Axiom A1.1: inferred snapshots cannot emit corroborated FAIL or certify PASS.
        is_inferred = provenance == "inferred"
        out_status = "REVIEW" if is_inferred else (status or "FAIL")
        row: dict[str, Any] = {
            "status": out_status,
            "rule": rule,
            "audit": audit,
            "where": where,
            "entity_id": entity_id,
            "state": state,
            "provenance": provenance,
            "observed": observed,
            "expected": expected,
            "next": next_action,
        }
        if is_inferred:
            row["inferred"] = True
        findings.append(row)

    _check_snapshots(snapshots, emit)
    reach = _check_behavior_and_intents(snapshots, behavior, intents, abox, emit)

    # Rebuild ABox with violates_rule bridge triples attached to findings.
    abox_final = build_ui_abox(ui_ont, snapshots, behavior=behavior, intents=intents, findings=findings)
    all_ont_errors = [*ui_ont_errors, *abox_final["validation_errors"]]

    fail_count = sum(1 for f in findings if f["status"] == "FAIL")
    review_count = sum(1 for f in findings if f["status"] == "REVIEW")
    unknown_count = sum(1 for f in findings if f["status"] == "UNKNOWN")
    any_observed = any(s["provenance"] == "observed" for s in snapshots)
    authority = "observed_partial" if any_observed else "advisory"
    if all_ont_errors:
        unknown_count += 1

    obligations = [
        {
            "id": f"obl:{i}",
            "rule": f["rule"],
            "entity_id": f["entity_id"],
            "status": "OPEN",
            "reason": f["observed"],
            "authority": "verified_fault" if f["status"] == "FAIL" else "advisory_review",
        }
        for i, f in enumerate(findings, 1)
    ]

    return {
        "schema_version": "ui-audit/1",
        "epistemic": {
            "authority": authority,
            "can_certify_pass": False,
            "provenances": provenances,
            "axiom": "A1.1: inferred snapshots never certify PASS; observed checks find faults only within sampled coverage.",
        },
        "ontology_validation": {"ok": not all_ont_errors, "errors": all_ont_errors},
        "closure": abox_final["closure"],
        "stats": {
            "snapshots": len(snapshots),
            "nodes": sum(len(s.get("nodes") or ()) for s in snapshots),
            "transitions": len((behavior or {}).get("transitions") or ()),
            "intents": len((intents or {}).get("intentions") or ()),
            "journeys": len((intents or {}).get("journeys") or ()),
            "asserted_triples": abox_final["closure"]["asserted_count"],
            "derived_triples": abox_final["closure"]["derived_count"],
        },
        "counts": {
            "FAIL": fail_count,
            "REVIEW": review_count,
            "UNKNOWN": unknown_count,
            "complete": unknown_count == 0 and not all_ont_errors,
            "text_runs": sum(1 for s in snapshots for n in s.get("nodes") or () if n["kind"] == "UIContent"),
            "targets": sum(1 for s in snapshots for n in s.get("nodes") or () if n["kind"] == "UIControl"),
        },
        "findings": findings,
        "obligations": obligations,
        "reachability": reach,
        "scope": (
            f"Framework-agnostic UI logic tree & journey audit ({len(snapshots)} snapshot(s), "
            f"{len((behavior or {}).get('transitions') or ())} transition(s), "
            f"{len((intents or {}).get('journeys') or ())} journey(s); authority={authority}). "
            "Finds measurable semantic and structural faults; not compliance certification."
        ),
    }


# ---------------------------------------------------------------------------
# Wire-compatible ../umlxx bridge
# ---------------------------------------------------------------------------

def from_umlxx(doc: dict) -> tuple[list[dict], dict | None, dict | None]:
    """Convert a ../umlxx JSON graph ({nodes, edges}) into canonical UI IR documents."""
    if not isinstance(doc, dict):
        raise ValueError("umlxx document: expected an object")
    raw_nodes = doc.get("nodes") or ()
    raw_edges = doc.get("edges") or ()
    if not isinstance(raw_nodes, list) or not isinstance(raw_edges, list):
        raise ValueError("umlxx document: 'nodes' and 'edges' must be lists")

    default_prov = doc.get("provenance") if doc.get("provenance") in ("observed", "inferred") else "inferred"
    ui_nodes: list[dict] = []
    states: dict[str, dict] = {}
    outcomes: dict[str, dict] = {}
    journeys_raw: dict[str, dict] = {}
    steps_raw: dict[str, dict] = {}
    node_kind_by_id: dict[str, str] = {}

    for item in raw_nodes:
        if not isinstance(item, dict) or not nonblank(item.get("id")):
            continue
        nid = item["id"]
        kind = str(item.get("kind") or "")
        attrs = item.get("attrs") if isinstance(item.get("attrs"), dict) else {}
        label = str(item.get("title") or item.get("name") or attrs.get("title") or attrs.get("name") or nid)
        node_kind_by_id[nid] = kind

        if kind == "Control":
            ui_nodes.append({
                "id": nid,
                "kind": "UIControl",
                "parent_id": "umlxx:root",
                "order": len(ui_nodes),
                "semantics": {"role": str(attrs.get("role") or "button"), "name": label, "visible_text": label, "states": {}},
                "visual": {"visible": True},
                "affordance": {"focusable": True, "keyboard_activatable": True, "pointer_activatable": True},
            })
        elif kind in ("Form", "Boundary", "Touchpoint"):
            ui_nodes.append({
                "id": nid,
                "kind": "UIRegion",
                "parent_id": "umlxx:root",
                "order": len(ui_nodes),
                "semantics": {"role": "form" if kind == "Form" else str(attrs.get("role") or "region"), "name": label, "states": {}},
                "visual": {"visible": True},
                "affordance": {},
            })
        elif kind == "State":
            flags = attrs.get("flags") if isinstance(attrs.get("flags"), dict) else {}
            states[nid] = {"flags": flags}
        elif kind in ("Outcome", "OutcomeAndObligation"):
            okind = attrs.get("outcome_kind") or "goal"
            if okind not in ("goal", "error", "recovery", "side_effect"):
                okind = "goal"
            outcomes[nid] = {"kind": okind, "description": label}
        elif kind == "UserJourney":
            journeys_raw[nid] = {"id": nid, "title": label, "attrs": attrs, "steps": []}
        elif kind == "JourneyStep":
            steps_raw[nid] = {"id": nid, "title": label, "attrs": attrs, "next": [], "expected_outcomes": []}

    ui_edges: list[dict] = []
    transitions: list[dict] = []
    for idx, edge in enumerate(raw_edges):
        if not isinstance(edge, dict):
            continue
        ekind = edge.get("kind")
        src, dst = edge.get("src"), edge.get("dst")
        attrs = edge.get("attrs") if isinstance(edge.get("attrs"), dict) else {}
        if not (nonblank(ekind) and nonblank(src) and nonblank(dst)):
            continue
        if ekind == "submits" and node_kind_by_id.get(src) == "Control" and node_kind_by_id.get(dst) in ("Form", "Boundary", "Touchpoint"):
            ui_edges.append({"rel": "controls", "src": src, "dst": dst})
        elif ekind == "hasStep" and src in journeys_raw and dst in steps_raw:
            journeys_raw[src]["steps"].append(dst)
        elif ekind == "subStep" and src in steps_raw and dst in steps_raw:
            steps_raw[dst]["parent_step_id"] = src
        elif ekind == "journeyNext" and src in steps_raw and dst in steps_raw:
            nxt: dict[str, Any] = {"to": dst, "kind": attrs.get("kind") if attrs.get("kind") in ("happy", "error", "recovery", "cancel", "undo") else "happy"}
            if nonblank(attrs.get("condition")):
                nxt["condition"] = attrs["condition"]
            steps_raw[src]["next"].append(nxt)
        elif ekind == "usesTouchpoint" and src in steps_raw:
            steps_raw[src]["node_id"] = dst
        elif ekind == "producesOutcome" and src in steps_raw and dst in outcomes:
            steps_raw[src]["expected_outcomes"].append(dst)
        elif ekind == "transitionsTo" and src in states and dst in states:
            tr: dict[str, Any] = {
                "id": str(attrs.get("id") or f"umlxx:tr:{idx}"),
                "from_state": src,
                "to_state": dst,
                "action": attrs.get("action") if attrs.get("action") in ("click", "key", "submit", "input", "escape", "back", "system") else "click",
                "outcomes": list(attrs.get("outcomes") or ()),
                "provenance": default_prov,
            }
            if nonblank(attrs.get("control_id")):
                tr["control_id"] = attrs["control_id"]
            if "destructive" in attrs:
                tr["destructive"] = bool(attrs["destructive"])
            if "irreversible" in attrs:
                tr["irreversible"] = bool(attrs["irreversible"])
            if "confirmation_required" in attrs:
                tr["confirmation_required"] = bool(attrs["confirmation_required"])
            if nonblank(attrs.get("inverse_of")):
                tr["inverse_of"] = attrs["inverse_of"]
            transitions.append(tr)

    snapshots: list[dict] = []
    if ui_nodes:
        root = {
            "id": "umlxx:root",
            "kind": "UISurface",
            "parent_id": None,
            "order": 0,
            "semantics": {"role": "document", "name": str(doc.get("title") or "umlxx model"), "states": {}},
            "visual": {"visible": True},
            "affordance": {},
        }
        snapshots.append({
            "schema_version": _SNAPSHOT_VERSION,
            "state_id": next(iter(states), "state:umlxx-initial"),
            "framework": "umlxx",
            "provenance": default_prov,
            "root_id": "umlxx:root",
            "nodes": [root, *ui_nodes],
            "edges": ui_edges,
        })

    behavior: dict | None = None
    if states:
        behavior = {
            "schema_version": _BEHAVIOR_VERSION,
            "provenance": default_prov,
            "initial_state_id": next(iter(states)),
            "states": states,
            "outcomes": outcomes,
            "transitions": transitions,
        }

    intents: dict | None = None
    if journeys_raw:
        intent_list: list[dict] = []
        journey_list: list[dict] = []
        for jid, jspec in journeys_raw.items():
            attrs = jspec["attrs"]
            goal = str(attrs.get("goal") or jspec["title"])
            safety = attrs.get("safety_class") if attrs.get("safety_class") in ("benign", "state_changing", "destructive", "irreversible") else "state_changing"
            step_objs = []
            collected_outcomes: list[str] = []
            for st_id in jspec["steps"]:
                st = steps_raw[st_id]
                collected_outcomes.extend(st["expected_outcomes"])
                obj: dict[str, Any] = {"id": st_id}
                if st.get("parent_step_id"):
                    obj["parent_step_id"] = st["parent_step_id"]
                if st.get("node_id"):
                    obj["node_id"] = st["node_id"]
                else:
                    obj["touchpoint"] = {"role": "button", "name": st["title"]}
                if st["expected_outcomes"]:
                    obj["expected_outcomes"] = st["expected_outcomes"]
                if st["next"]:
                    obj["next"] = st["next"]
                step_objs.append(obj)
            if not step_objs:
                continue
            target_outs = list(dict.fromkeys(collected_outcomes)) or ([next(iter(outcomes))] if outcomes else ["out:complete"])
            iid = f"intent:{jid}"
            intent_list.append({
                "id": iid,
                "actor": str(attrs.get("persona") or "user"),
                "goal": goal,
                "safety_class": safety,
                "target_outcomes": target_outs,
            })
            journey_list.append({
                "id": jid,
                "realizes_intent": iid,
                "entry_state": next(iter(states), "state:umlxx-initial"),
                "steps": step_objs,
            })
        if intent_list:
            intents = {
                "schema_version": _INTENTS_VERSION,
                "provenance": "declared",
                "intentions": intent_list,
                "journeys": journey_list,
            }

    return snapshots, behavior, intents


def to_umlxx(
    snapshots: list[dict],
    behavior: dict | None = None,
    intents: dict | None = None,
    *,
    code_links: dict | None = None,
) -> dict:
    """Export canonical UI IR documents into wire-compatible ../umlxx JSON ({nodes, edges})."""
    nodes: list[dict] = []
    edges: list[dict] = []
    seen_nodes: set[str] = set()

    def add_node(nid: str, kind: str, title: str, attrs: dict | None = None) -> None:
        if nid in seen_nodes:
            return
        seen_nodes.add(nid)
        entry: dict[str, Any] = {"id": nid, "kind": kind, "title": title}
        if attrs:
            entry["attrs"] = attrs
        nodes.append(entry)

    for snap in snapshots:
        for node in snap.get("nodes") or ():
            sem = node.get("semantics") or {}
            role = (sem.get("role") or "").lower()
            title = sem.get("name") or sem.get("visible_text") or node["id"]
            if node["kind"] == "UIControl":
                add_node(node["id"], "Control", title, {"role": role or "button"})
            elif node["kind"] == "UIRegion":
                add_node(node["id"], "Form" if role == "form" else "Touchpoint", title, {"role": role or "region"})
        for e in snap.get("edges") or ():
            if e["rel"] == "controls" and e["src"] in seen_nodes and e["dst"] in seen_nodes:
                edges.append({"kind": "submits", "src": e["src"], "dst": e["dst"]})

    if behavior:
        for sid, spec in (behavior.get("states") or {}).items():
            add_node(sid, "State", sid, {"flags": (spec or {}).get("flags") or {}})
        for oid, spec in (behavior.get("outcomes") or {}).items():
            add_node(oid, "Outcome", (spec or {}).get("description") or oid, {"outcome_kind": (spec or {}).get("kind", "goal")})
        for tr in behavior.get("transitions") or ():
            attrs: dict[str, Any] = {"id": tr["id"], "action": tr.get("action", "click")}
            for k in ("control_id", "destructive", "irreversible", "confirmation_required", "inverse_of", "outcomes"):
                if tr.get(k) is not None:
                    attrs[k] = tr[k]
            edges.append({"kind": "transitionsTo", "src": tr["from_state"], "dst": tr["to_state"], "attrs": attrs})

    if intents:
        intent_map = {it["id"]: it for it in intents.get("intentions") or ()}
        for j in intents.get("journeys") or ():
            intent = intent_map.get(j["realizes_intent"], {})
            add_node(j["id"], "UserJourney", intent.get("goal") or j["id"], {
                "goal": intent.get("goal", ""),
                "persona": intent.get("actor", "user"),
                "safety_class": intent.get("safety_class", "state_changing"),
            })
            for st in j.get("steps") or ():
                st_title = st.get("node_id") or (st.get("touchpoint") or {}).get("name") or st["id"]
                add_node(st["id"], "JourneyStep", str(st_title))
                edges.append({"kind": "hasStep", "src": j["id"], "dst": st["id"]})
                if st.get("parent_step_id"):
                    edges.append({"kind": "subStep", "src": st["parent_step_id"], "dst": st["id"]})
                if st.get("node_id"):
                    edges.append({"kind": "usesTouchpoint", "src": st["id"], "dst": st["node_id"]})
                for oid in st.get("expected_outcomes") or ():
                    edges.append({"kind": "producesOutcome", "src": st["id"], "dst": oid})
                for nxt in st.get("next") or ():
                    nattrs: dict[str, Any] = {"kind": nxt.get("kind", "happy")}
                    if nxt.get("condition"):
                        nattrs["condition"] = nxt["condition"]
                    edges.append({"kind": "journeyNext", "src": st["id"], "dst": nxt["to"], "attrs": nattrs})

    if code_links:
        for en in code_links.get("extra_umlxx_nodes") or ():
            add_node(en["id"], en["kind"], en["title"], en.get("attrs"))
        for ee in code_links.get("extra_umlxx_edges") or ():
            if ee["src"] in seen_nodes and ee["dst"] in seen_nodes:
                edges.append(dict(ee))

    return {"schema_version": _UMLXX_VERSION, "nodes": nodes, "edges": edges}


# ---------------------------------------------------------------------------
# Cross-layer UI <-> backend route traceability (`--link-code` & `callsApi`)
# ---------------------------------------------------------------------------

_ROUTE_SKIP_DIRS = frozenset({".venv", "venv", "node_modules", ".git", "dist", "build", "__pycache__"})
_ROUTE_SUFFIXES = frozenset({".py", ".ts", ".tsx", ".js", ".mjs"})
_PY_ROUTE_RE = re.compile(
    r"""@(?:[A-Za-z_]\w*)\.(get|post|put|delete|patch|route)\(\s*["']([^"']+)["']""",
    re.I,
)
_DJANGO_PATH_RE = re.compile(r"""\bpath\(\s*["']([^"']+)["']\s*,\s*([A-Za-z0-9_.]+)""")
_JS_ROUTE_RE = re.compile(
    r"""\b(?:app|router)\.(get|post|put|delete|patch)\(\s*["']([^"']+)["']""",
    re.I,
)
_DEF_RE = re.compile(r"""^\s*(?:async\s+)?def\s+([A-Za-z_]\w*)\s*\(""")
_DESTR_PATH_RE = re.compile(r"\b(delete|remove|destroy|revoke|cancel|purge|pay|transfer)\b", re.I)


def _normalize_route_path(raw: str) -> str:
    clean = str(raw or "").split("#", 1)[0].split("?", 1)[0].strip()
    if not clean:
        return ""
    if not clean.startswith("/"):
        clean = "/" + clean
    parts = []
    for seg in clean.split("/"):
        if not seg:
            continue
        if (
            (seg.startswith("{") and seg.endswith("}"))
            or (seg.startswith("<") and seg.endswith(">"))
            or seg.startswith(":")
        ):
            parts.append("*")
        else:
            parts.append(seg)
    return "/" + "/".join(parts)


def _route_matches(ui_norm: str, backend_norm: str) -> bool:
    u_segs = [s for s in ui_norm.split("/") if s]
    b_segs = [s for s in backend_norm.split("/") if s]
    if len(u_segs) != len(b_segs):
        return False
    return all(u == b or b == "*" or u == "*" for u, b in zip(u_segs, b_segs))


def _discover_backend_routes(repo_root: Path, *, umlxx_batch: dict | None = None) -> list[dict]:
    routes: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def add_route(method: str, path: str, rel_file: str, line: int, handler: str) -> None:
        m = method.upper()
        norm = _normalize_route_path(path)
        if not norm:
            return
        key = (m, norm)
        if key in seen:
            return
        seen.add(key)
        routes.append({
            "id": f"api:{m}:{norm}",
            "method": m,
            "path": path if path.startswith("/") else "/" + path,
            "norm_path": norm,
            "file": rel_file,
            "line": line,
            "handler": handler,
        })

    if isinstance(umlxx_batch, dict):
        for n in umlxx_batch.get("nodes") or ():
            if not isinstance(n, dict) or n.get("kind") not in ("ApiEndpoint", "Route", "Handler"):
                continue
            attrs = n.get("attrs") if isinstance(n.get("attrs"), dict) else {}
            rpath = attrs.get("path") or attrs.get("route") or n.get("title") or ""
            if isinstance(rpath, str) and "/" in rpath:
                add_route(str(attrs.get("method") or "ANY"), rpath, str(attrs.get("file") or ""), int(attrs.get("line") or 0), str(n.get("title") or n.get("id") or ""))
        return routes

    scanned = 0
    for cur_root, dirs, files in os.walk(repo_root):
        dirs[:] = sorted(d for d in dirs if d not in _ROUTE_SKIP_DIRS and not d.startswith("."))
        for fname in sorted(files):
            if scanned >= 500:
                break
            fpath = Path(cur_root) / fname
            if fpath.suffix.lower() not in _ROUTE_SUFFIXES:
                continue
            try:
                if fpath.is_symlink() or fpath.stat().st_size > 512 * 1024:
                    continue
                text = fpath.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            scanned += 1
            rel = fpath.relative_to(repo_root).as_posix()
            lines = text.splitlines()
            for idx, line in enumerate(lines, 1):
                if fpath.suffix.lower() == ".py":
                    m = _PY_ROUTE_RE.search(line)
                    if m:
                        meth, rpath = m.group(1).upper(), m.group(2)
                        if meth == "ROUTE":
                            meth = "ANY"
                        handler = ""
                        for nxt in lines[idx:idx + 6]:
                            dm = _DEF_RE.match(nxt)
                            if dm:
                                handler = dm.group(1)
                                break
                        add_route(meth, rpath, rel, idx, handler)
                        continue
                    dm = _DJANGO_PATH_RE.search(line)
                    if dm:
                        add_route("ANY", dm.group(1), rel, idx, dm.group(2))
                else:
                    jm = _JS_ROUTE_RE.search(line)
                    if jm:
                        add_route(jm.group(1).upper(), jm.group(2), rel, idx, "")
    return routes


def link_ui_to_code(
    snapshots: list[dict],
    behavior: dict | None,
    repo_root: str | Path,
    *,
    umlxx_batch: dict | None = None,
) -> dict:
    """Link declarative UI form/API actions to backend routes in repo_root and emit traceability findings."""
    root_path = Path(repo_root).resolve()
    if not root_path.is_dir():
        raise ValueError(f"--link-code directory not found: {repo_root}")

    backend_routes = _discover_backend_routes(root_path, umlxx_batch=umlxx_batch)
    matched_links: list[dict] = []
    unmatched_ui_targets: list[dict] = []
    unguarded_destructive_links: list[dict] = []
    findings: list[dict] = []
    matched_backend_ids: set[str] = set()
    extra_nodes: list[dict] = []
    extra_edges: list[dict] = []
    seen_api_nodes: set[str] = set()

    guarded_controls: set[str] = set()
    for tr in (behavior or {}).get("transitions") or ():
        if tr.get("control_id") and (tr.get("confirmation_required") is True or tr.get("inverse_of")):
            guarded_controls.add(tr["control_id"])

    for snap in snapshots:
        sid = snap["state_id"]
        has_modal = bool(snap.get("active_modal_id"))
        for node in snap.get("nodes") or ():
            aff = node.get("affordance") or {}
            calls: list[tuple[str, str]] = []
            if nonblank(aff.get("form_action")):
                calls.append((str(aff.get("form_method") or "GET").upper(), str(aff["form_action"])))
            api_t = aff.get("api_target")
            if isinstance(api_t, dict) and nonblank(api_t.get("path")):
                calls.append((str(api_t.get("method") or "GET").upper(), str(api_t["path"])))
            if not calls:
                continue

            sem = node.get("semantics") or {}
            label_blob = " ".join(str(x) for x in (sem.get("name"), sem.get("visible_text")) if x)
            is_guarded = (
                node["id"] in guarded_controls
                or has_modal
                or bool(re.search(r"\b(confirm|undo)\b", label_blob, re.I))
            )

            for method, raw_path in calls:
                clean = raw_path.strip()
                if not clean or clean.startswith("#") or re.match(r"^(?:https?:|mailto:|javascript:|//)", clean, re.I):
                    continue
                ui_norm = _normalize_route_path(clean)
                if not ui_norm:
                    continue
                hit = next(
                    (
                        r for r in backend_routes
                        if (r["method"] in (method, "ANY") or method == "ANY")
                        and _route_matches(ui_norm, r["norm_path"])
                    ),
                    None,
                )
                entity_id = f"{sid}::{node['id']}"
                if hit is not None:
                    matched_backend_ids.add(hit["id"])
                    matched_links.append({
                        "ui_node_id": node["id"],
                        "state_id": sid,
                        "method": method,
                        "ui_path": clean,
                        "backend_id": hit["id"],
                        "backend_path": hit["path"],
                        "backend_file": hit["file"],
                        "backend_line": hit["line"],
                        "handler": hit["handler"],
                    })
                    if hit["id"] not in seen_api_nodes:
                        seen_api_nodes.add(hit["id"])
                        extra_nodes.append({
                            "id": hit["id"],
                            "kind": "ApiEndpoint",
                            "title": f"{hit['method']} {hit['path']}",
                            "attrs": {
                                "method": hit["method"],
                                "path": hit["path"],
                                "file": hit["file"],
                                "line": hit["line"],
                                "handler": hit["handler"],
                            },
                        })
                    extra_edges.append({
                        "kind": "callsApi",
                        "src": node["id"],
                        "dst": hit["id"],
                        "attrs": {"method": method, "path": clean},
                    })
                else:
                    unmatched_ui_targets.append({
                        "ui_node_id": node["id"],
                        "state_id": sid,
                        "method": method,
                        "ui_path": clean,
                    })
                    findings.append({
                        "status": "REVIEW",
                        "rule": "state-dead-controls",
                        "audit": "unmatched-backend-route",
                        "where": entity_id,
                        "entity_id": entity_id,
                        "state": sid,
                        "provenance": snap.get("provenance", "observed"),
                        "observed": f"UI action targets {method} {clean!r}, which matched no backend route in {root_path.name}",
                        "expected": "declarative form actions and API controls resolve to a live backend route",
                        "next": "Verify the route path/method or confirm it is handled dynamically by a gateway or client router.",
                    })

                is_destructive = method == "DELETE" or bool(_DESTR_PATH_RE.search(ui_norm))
                if is_destructive and not is_guarded:
                    unguarded_destructive_links.append({
                        "ui_node_id": node["id"],
                        "state_id": sid,
                        "method": method,
                        "ui_path": clean,
                    })
                    findings.append({
                        "status": "REVIEW",
                        "rule": "state-undo-over-confirm",
                        "audit": "unguarded-destructive-endpoint",
                        "where": entity_id,
                        "entity_id": entity_id,
                        "state": sid,
                        "provenance": snap.get("provenance", "observed"),
                        "observed": f"destructive action {method} {clean!r} has no detected confirmation dialog or undo cue",
                        "expected": "destructive or irreversible endpoints are paired with undo or explicit confirmation",
                        "next": "Confirm the action offers undo or opens a confirmation dialog stating what will change.",
                    })

    orphaned_backend_routes = [
        {"id": r["id"], "method": r["method"], "path": r["path"], "file": r["file"], "line": r["line"], "handler": r["handler"]}
        for r in backend_routes
        if r["id"] not in matched_backend_ids
    ]
    return {
        "repo_root": str(root_path),
        "backend_routes_discovered": len(backend_routes),
        "matched_links": matched_links,
        "unmatched_ui_targets": unmatched_ui_targets,
        "unguarded_destructive_links": unguarded_destructive_links,
        "orphaned_backend_routes": orphaned_backend_routes,
        "findings": findings,
        "extra_umlxx_nodes": extra_nodes,
        "extra_umlxx_edges": extra_edges,
    }


def attach_code_traceability(report: dict, code_links: dict | None) -> dict:
    """Attach code traceability metadata and merge any route findings into a UI audit report."""
    if code_links is None:
        return report
    report["code_traceability"] = {
        k: code_links[k]
        for k in (
            "repo_root", "backend_routes_discovered", "matched_links",
            "unmatched_ui_targets", "unguarded_destructive_links", "orphaned_backend_routes",
        )
    }
    if code_links["findings"]:
        report["findings"].extend(code_links["findings"])
        report["counts"]["REVIEW"] += sum(1 for f in code_links["findings"] if f["status"] == "REVIEW")
        report["counts"]["FAIL"] += sum(1 for f in code_links["findings"] if f["status"] == "FAIL")
    return report


def to_umlxx_ontology_ir(ui_ont: dict | None = None) -> dict:
    """Export the Target-UI & Journey TBox as umlxx Unified Ontology IR (schema_version: 1)."""
    ont = ui_ont or load_ui_ontology()
    return tbox_mod.export_umlxx_ir(
        ont["tbox"]["classes"],
        ont["tbox"]["relations"],
        property_chains=ont["tbox"]["property_chains"],
        disjoint_groups=ont["tbox"].get("disjoint_groups") or (),
    )
