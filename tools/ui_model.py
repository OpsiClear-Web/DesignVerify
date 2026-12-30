"""Framework-agnostic Target-UI & Journey ontology, IR validators, 12 deductive provers, and umlxx bridge."""
from __future__ import annotations

from collections import Counter, defaultdict, deque
from functools import lru_cache
from graphlib import CycleError, TopologicalSorter
import math
from pathlib import Path
import re
from statistics import median
from typing import Any

import yaml

import axcheck
import catalog
from intent import annotate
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
_CAPTURE_GAPS = {
    "limit": "the UI node limit was reached and additional nodes were omitted",
    "media": "content inside a visible frame or other media was not captured",
    "scripts": "page scripts were not run or did not finish loading",
    "unsettled": "rendered content or controls did not settle within the observation window",
    "styles": "a stylesheet was unavailable",
    "fonts": "fonts were unavailable or had not settled",
    "resources": "a page resource was blocked or unavailable",
    "shadow": "part of the shadow tree was not captured",
}
_TREE_GAPS = frozenset({"limit", "media", "scripts", "shadow", "styles", "unsettled"})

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
    "state-generative-consistency",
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
    return _vocabulary_errors(ui_ont) + _graph_errors(ui_ont.get("tbox") or {}, {}, ())


def _vocabulary_errors(ui_ont: dict) -> list[str]:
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
    return errors


def _graph_errors(tbox_spec: dict, members: dict, triples) -> list[str]:
    errors, _ = tbox_mod.validate_tbox_and_abox(
        tbox_spec.get("classes") or (),
        tbox_spec.get("relations") or (),
        tbox_spec.get("property_chains") or (),
        members,
        triples,
        allowed_roles=_ALLOWED_UI_ROLES,
        disjoint_groups=tbox_spec.get("disjoint_groups") or (),
        direct_members=members,
    )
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


def _children(nodes) -> dict[str, list[dict]]:
    children = defaultdict(list)
    for node in nodes:
        pid = node.get("parent_id")
        if nonblank(pid):
            children[pid].append(node)
    return children


def _subtree(children: dict[str, list[dict]], roots) -> set[str]:
    """Include each selected root and its descendants once, even for nested regions."""
    found = set(roots)
    pending = list(found)
    while pending:
        for node in children.get(pending.pop(), ()):
            nid = node["id"]
            if nid not in found:
                found.add(nid)
                pending.append(nid)
    return found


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
    caveats = snapshot.get("caveats", [])
    if not isinstance(caveats, list) or not all(nonblank(code) for code in caveats):
        errors.append("snapshot.caveats: expected a list of nonblank reason codes")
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
    nodes = {n["id"]: n for n in (snapshot.get("nodes") or ()) if isinstance(n, dict) and nonblank(n.get("id"))}
    return _resolve_touchpoint(locator, nodes, descendants)


def _resolve_touchpoint(locator, node_map, descendants=None) -> tuple[list[str], str]:
    if isinstance(locator, str):
        return ([locator], "node_id") if locator in node_map else ([], "node_id")
    if not isinstance(locator, dict):
        return ([], "invalid")

    role_want = _norm_text(locator.get("role"))
    name_want = _norm_text(locator.get("name"))
    region_want = _norm_text(locator.get("region"))

    pool = node_map.keys()
    if region_want:
        roots = []
        for nid, node in node_map.items():
            if node.get("kind") != "UIRegion":
                continue
            sem = node.get("semantics") or {}
            if _norm_text(sem.get("name")) == region_want or _norm_text(sem.get("role")) == region_want:
                roots.append(nid)
        if not roots:
            return [], "semantic"
        if descendants is None:
            pool = _subtree(_children(node_map.values()), roots)
        else:
            pool = set(roots)
            for nid in roots:
                pool.update(descendants.get(nid, ()))

    matches: list[str] = []
    for nid in pool:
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
    matches.sort()
    return matches, "semantic"


def build_ui_abox(
    ui_ont: dict,
    snapshots: list[dict],
    behavior: dict | None = None,
    intents: dict | None = None,
    findings: list[dict] | tuple[dict, ...] = (),
) -> dict:
    """Materialize typed ABox members and triples, validate against TBox, and derive fixpoint closure."""
    graph = _ui_graph(ui_ont, snapshots, behavior, intents)
    errors, closure = _finish_graph(graph, findings)
    return {
        "members": {k: sorted(v) for k, v in sorted(graph["members"].items())},
        "triples": list(graph["triples"]),
        "validation_errors": errors,
        "closure": closure,
    }


def _ui_graph(ui_ont, snapshots, behavior, intents) -> dict:
    members: dict[str, set[str]] = defaultdict(set)
    triples: dict[tuple[str, str, str], None] = {}

    def add_triple(s: str, p: str, o: str) -> None:
        triples[s, p, o] = None

    journeys = (intents or {}).get("journeys") or ()
    nodes_by_state = {}
    global_node_kind: dict[str, str] = {}

    for snap in snapshots:
        sid = snap["state_id"]
        members["UIState"].add(sid)
        nodes = snap.get("nodes") or ()
        node_map = {}
        if journeys:
            nodes_by_state[sid] = node_map
        for node in nodes:
            nid = node["id"]
            node_map[nid] = node
            scoped_id = f"{sid}::{nid}"
            kind = node["kind"]
            global_node_kind[scoped_id] = kind
            members[kind].add(scoped_id)
            add_triple(scoped_id, "present_in", sid)

        for node in nodes:
            pid = node.get("parent_id")
            if pid and pid in node_map:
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

        for j in journeys:
            jid = j["id"]
            members["UserJourney"].add(jid)
            add_triple(jid, "realizes_intent", j["realizes_intent"])
            entry = j.get("entry_state") or (behavior or {}).get("initial_state_id")
            search_states = [entry] if entry and entry in nodes_by_state else []
            search_states.extend(sid for sid in nodes_by_state if sid != entry)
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

                locator = st.get("node_id") or st.get("touchpoint")
                for sid in search_states:
                    matched, _ = _resolve_touchpoint(locator, nodes_by_state[sid])
                    if matched:
                        for mid in matched[:3]:
                            add_triple(st_id, "uses_touchpoint", f"{sid}::{mid}")
                        break

    return {"tbox": ui_ont["tbox"], "members": members, "triples": triples}


def _finish_graph(graph: dict, findings, closure=None) -> tuple[list[str], dict]:
    tbox, members, triples = graph["tbox"], graph["members"], graph["triples"]
    for f in findings:
        # A gap in the observation is not a violation by the UI entity.
        if f.get("status") == "UNKNOWN" or f.get("unless"):
            continue
        rid = f.get("rule")
        if not nonblank(rid):
            continue
        members["Rule"].add(rid)
        entity = f.get("entity_id")
        if entity and any(entity in s for cls, s in members.items() if cls != "Rule"):
            triples[entity, "violates_rule", rid] = None

    errors = _graph_errors(tbox, members, triples)
    # The bridge is terminal unless a custom TBox uses it in a chain or transitive rule.
    if closure is not None and len(triples) != closure["asserted_count"]:
        if any(isinstance(c, dict) and "violates_rule" in (c.get("first"), c.get("second"), c.get("implies"))
               for c in tbox.get("property_chains") or ()) or any(
            isinstance(r, dict) and r.get("id") == "violates_rule" and "transitive" in (r.get("properties") or ())
            for r in tbox.get("relations") or ()
        ):
            closure = None
        else:
            closure["asserted_count"] = len(triples)
    return errors, closure if closure is not None else tbox_mod.derive_closure(graph)


def _adopted_rule_ids() -> frozenset[str]:
    rules = catalog.load(catalog.GRAPH / "rules.yaml")
    return frozenset(r["id"] for r in rules if catalog.adopted(r))


def _inactive(states):
    """Platform-disabled or inert, not merely declared unavailable to assistive technology."""
    return states.get("disabled") is True or states.get("inert") is True


def _unavailable(states):
    """Neither actual nor declared unavailable controls are candidates for action evidence."""
    return _inactive(states) or states.get("aria_disabled") is True


def _check_snapshots(snapshots: list[dict], emit) -> None:
    """Provers 1-5 & 10: cross-channel contradictions on every UISnapshot."""
    for snap in snapshots:
        sid = snap["state_id"]
        prov = snap["provenance"]
        gaps = frozenset(snap.get("caveats") or ())
        if snap.get("ax_summary") is not None and not axcheck.tree_available(snap["ax_summary"]):
            gaps = gaps.union((axcheck.AX_GAP["audit"],))
        for code in sorted(gaps):
            if code == axcheck.AX_GAP["audit"]:
                emit(**axcheck.AX_GAP, where=sid, entity_id=sid, state=sid, provenance=prov,
                     next_action="Recapture this state in Chrome with the accessibility tree enabled.")
                continue
            emit(
                rule="state-semantic-structure", audit="ui-capture-gap", where=sid, entity_id=sid,
                state=sid, provenance=prov, status="UNKNOWN", reason=code,
                observed=_CAPTURE_GAPS.get(code, f"UI capture gap: {code}"),
                expected="the UI tree and its rendering inputs are available for this state",
                next_action="Inspect the omitted content separately or capture this state again with the missing inputs.",
            )
        # Only weaken claims that depend on an omitted input. A contradiction
        # between two recorded labels, for instance, survives a truncated tree.
        tree_gaps = gaps & _TREE_GAPS
        rendering_gaps = gaps & {"styles", "scripts", "unsettled"}
        heading_gaps = gaps & {"limit", "styles", "scripts", "fonts", "unsettled"}
        label_gaps = gaps & {"limit", "scripts", "shadow", "unsettled"}
        name_gaps = gaps & {"scripts", "unsettled"}
        vp = snap.get("viewport") or {}
        vp_area = (vp["w"] * vp["h"]) if (_finite_num(vp.get("w")) and _finite_num(vp.get("h")) and vp["w"] > 0 and vp["h"] > 0) else None
        nodes = snap.get("nodes") or ()
        node_map = {n["id"]: n for n in nodes}
        children = None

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

        for node in nodes:
            nid = node["id"]
            kind = node["kind"]
            sem = node.get("semantics") or {}
            vis = node.get("visual") or {}
            states = sem.get("states") or {}
            role = (sem.get("role") or "").lower()
            name = (sem.get("name") or "").strip()
            vtext = (sem.get("visible_text") or "").strip()
            visible = vis.get("visible") is not False and states.get("hidden") is not True
            inactive = _inactive(states)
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
                if (kind in ("UIContent", "UIRegion") and (looks is True or ptr is True) and not is_form_label
                        and not has_ancestor(nid, lambda p: p.get("kind") == "UIControl")):
                    emit(
                        rule="shape-signifiers",
                        audit="fake-control",
                        unless=rendering_gaps,
                        where=entity_id,
                        entity_id=entity_id,
                        state=sid,
                        provenance=n_prov,
                        observed=f"{kind} (role={role or 'none'}) presents control/pointer affordance without interactive control semantics",
                        expected="interactive affordances appear on real UIControl elements with semantic role, name, and keyboard access",
                        next_action="Replace the clickable container with a semantic button/link or add proper role, tabindex, and keyboard activation.",
                    )
                if kind == "UIControl" and not inactive and looks is False and ptr is False:
                    declared = states.get("aria_disabled") is True
                    emit(
                        rule="shape-signifiers",
                        audit="missing-signifier",
                        status="REVIEW" if declared else None,
                        reason="aria-disabled" if declared else None,
                        unless=rendering_gaps,
                        where=entity_id,
                        entity_id=entity_id,
                        state=sid,
                        provenance=n_prov,
                        observed=f"visible UIControl (role={role or 'control'}, name={name or 'unnamed'!r}) lacks visual control/pointer affordance"
                                 + ("; aria-disabled, activation untested" if declared else ""),
                        expected="interactive controls expose a perceivable visual or cursor signifier",
                        next_action=(
                            "Verify keyboard and pointer activation. If active, correct the disabled state and show an action cue; "
                            "otherwise keep the unavailable state and keyboard focus distinct."
                            if declared else
                            "Style the control with a distinct interactive affordance (underline, border, button chrome, or pointer cursor)."
                        ),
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
                        unless=heading_gaps,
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
                if not inactive:
                    if not name:
                        emit(
                            rule="state-accessible-names",
                            audit="missing-accessible-name",
                            unless=name_gaps,
                            where=entity_id,
                            entity_id=entity_id,
                            state=sid,
                            provenance=n_prov,
                            observed=f"visible UIControl (role={role or 'control'}) has an empty accessible name",
                            expected="every visible control exposes a non-empty accessible name",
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
                            unless=label_gaps,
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
                        unless=rendering_gaps,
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
                    if name and (describes_in.get(nid) or (role == "img" and area is not None and area < 25_000)):
                        continue
                    if children is None:
                        children = _children(nodes)
                    pid_cur = node.get("parent_id") or ""
                    sibs = [s for s in children.get(pid_cur, ()) if s["id"] != nid]
                    has_structured_mirror = any(
                        ((s.get("semantics") or {}).get("role") or "").lower() in ("treegrid", "grid", "table", "list")
                        for s in sibs
                    )
                    if has_structured_mirror or any(
                        node_map[d]["kind"] in ("UIControl", "UIContent")
                        for d in _subtree(children, (nid,)) if d != nid
                    ):
                        continue
                    if name and any(
                        bool((s.get("semantics") or {}).get("live"))
                        or ((s.get("semantics") or {}).get("role") or "").lower() == "status"
                        for s in sibs
                    ):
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
                            unless=tree_gaps,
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
                unless=tree_gaps,
                where=sid,
                entity_id=sid,
                state=sid,
                provenance=prov,
                observed=f"snapshot has {len(visible_controls)} visible control(s) and zero landmark UIRegions",
                expected="pages with interactive controls organize content inside semantic landmarks (<main>, <nav>, <form>, <dialog>)",
                next_action="Wrap primary content in <main> and navigation/forms in matching landmark regions.",
            )

        # Prover 4b: Modal focus escape (matches EpistemicKernel.modal_focus_escape).
        modal_ids = []
        if focus_edges:
            active = snap.get("active_modal_id")
            if active:
                modal_ids.append(active)
            modal_ids.extend(
                n["id"] for n in nodes if n["id"] != active
                and (n.get("visual") or {}).get("visible") is not False
                and ((n.get("semantics") or {}).get("states") or {}).get("modal") is True
            )
        for mid in modal_ids:
            if children is None:
                children = _children(nodes)
            in_modal = _subtree(children, (mid,))
            for src, dst in focus_edges:
                if src in in_modal and dst not in in_modal:
                    emit(
                        rule="state-modal-focus",
                        audit="modal-focus-escape",
                        unless=tree_gaps,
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
            if _inactive(states):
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
                    unless=label_gaps,
                    where=f"{sid}::{parent or snap['root_id']}",
                    entity_id=f"{sid}::{group[0]['id']}",
                    state=sid,
                    provenance=prov,
                    observed=f"{len(group)} sibling {crole!r} controls share identical name {cname!r} without distinguishing descriptions",
                    expected="sibling controls acting on different records carry unique names or distinguishing descriptions",
                    next_action="Include the target record/item name in each control's accessible name or aria-describedby text.",
                )


def _announced(items):
    return isinstance(items, list) and any(
        isinstance(item, dict) and item.get("live") in _LIVE_VALUES and nonblank(item.get("text"))
        for item in items
    )


def _empty_self_loop(tr, snap):
    if tr["from_state"] != tr["to_state"] or tr.get("outcomes"):
        return False
    delta = tr.get("observed_delta") or {}
    if any(delta.get(key) is True for key in ("document_changed", "route_changed", "dom_changed", "aria_changed")):
        return False
    if _announced(delta.get("live_announcements")):
        return False
    # Clicking a dead button normally focuses it. Moving focus to another
    # observed destination (e.g. a search field) is a distinct effect.
    focus = delta.get("focus_after")
    return (focus in (None, snap["root_id"], tr.get("control_id"), delta.get("focus_before"))
            or not any(node["id"] == focus for node in snap["nodes"]))


def _check_behavior_and_intents(
    snap_by_state: dict[str, dict],
    first_snapshot: dict | None,
    behavior: dict | None,
    intents: dict | None,
    triples: dict,
    closure: dict | None,
    emit,
) -> dict:
    """Provers 6-9, 11-12: state-machine, intent reachability, dead-ends, guards, dead controls, focus recovery."""
    summary: dict[str, Any] = {
        "reachable_states": [],
        "reachable_outcomes": [],
        "unreachable_intents": [],
    }

    if not behavior and closure is None:
        return summary
    gaps = {
        sid: _TREE_GAPS.intersection(snap["caveats"])
        for sid, snap in snap_by_state.items() if snap.get("caveats")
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
                announced = _announced(live_ann)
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
                            unless=gaps.get(dst_s),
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
                            unless=gaps.get(dst_s),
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

            # Prover 12: A new document starts its own focus chain. A route
            # change alone (e.g. pushState) does not replace the document.
            prior_focus = delta.get("focus_at_activation") or delta.get("focus_before")
            if prior_focus is not None and delta.get("document_changed") is not True:
                fa = delta.get("focus_after")
                dst_root = (snap_by_state.get(dst_s) or {}).get("root_id")
                src_modal = (snap_by_state.get(src_s) or {}).get("active_modal_id")
                dst_modal = (snap_by_state.get(dst_s) or {}).get("active_modal_id")
                modal_closed = bool(src_modal and src_modal != dst_modal)
                at_root = (fa is None and delta.get("focus_at_root") is not False) or (dst_root and fa == dst_root)
                if at_root and (modal_closed or delta.get("dom_changed") is True):
                    emit(
                        rule="state-focus-recovery",
                        audit="focus-drop-on-transition",
                        unless=gaps.get(dst_s),
                        where=tid,
                        entity_id=tid,
                        state=dst_s,
                        provenance=t_prov,
                        observed=f"focus moved from {prior_focus!r} to {fa!r} after transition {tid}",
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
                        unless=gaps.get(sid),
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
                        unless=gaps.get(sid),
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
                ctrl_states = sem.get("states") or {}
                if vis.get("visible") is False or ctrl_states.get("hidden") is True or _unavailable(ctrl_states):
                    continue
                aff = ctrl.get("affordance") or {}
                role = (sem.get("role") or "").lower()
                if role == "link":
                    target_href = (aff.get("target_href") or "").strip()
                    route = (snap.get("route") or "").strip()
                    if ctrl_states.get("current") or _is_same_page_link(route, target_href):
                        continue
                cid = ctrl["id"]
                trs = by_ctrl.get((sid, cid), ())
                scoped = f"{sid}::{cid}"
                if trs:
                    if all(_empty_self_loop(t, snap) for t in trs):
                        emit(
                            rule="state-dead-controls",
                            audit="dead-control",
                            unless=gaps.get(sid),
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
                        unless=gaps.get(sid),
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
                paths = [reach_dist if entry == init_state else _bfs(entry)[0] for entry in entries]
                path_gaps = {code for path in paths for sid in path for code in gaps.get(sid, ())}
                for oid in item.get("target_outcomes") or ():
                    best_dist: int | None = None
                    for dmap in paths:
                        for tr in transitions:
                            if tr["from_state"] in dmap and oid in (tr.get("outcomes") or ()):
                                cand = dmap[tr["from_state"]] + 1
                                if best_dist is None or cand < best_dist:
                                    best_dist = cand
                    if best_dist is None:
                        if not path_gaps:
                            summary["unreachable_intents"].append({"intent": iid, "outcome": oid})
                        emit(
                            rule="state-navigation-shape",
                            audit="intent-unreachable",
                            unless=path_gaps,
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
                            unless=path_gaps,
                            where=iid,
                            entity_id=iid,
                            state=entries[0],
                            provenance=b_prov,
                            observed=f"shortest path to {oid!r} for intent {iid!r} takes {best_dist} steps (budget max_steps={max_steps})",
                            expected="declared user intents remain reachable within their step budget",
                            next_action="Surface a shorter direct path or adjust navigation depth for this intent.",
                        )

    # Prover 7b & 8b: Structural checks on declared UserJourneys & IntentJourneySpec.
    if closure is not None:
        # The touchpoint resolver searches all supplied snapshots, not just the entry.
        binding_gaps = frozenset().union(*gaps.values())
        intent_map = {it["id"]: it for it in intents["intentions"]}
        i_prov = intents["provenance"]
        bound_steps = {s for s, p, _ in triples if p == "uses_touchpoint"}
        achieved_by_journey: dict[str, set[str]] = defaultdict(set)
        for item in closure["derived"]:
            pred, s, o = item["fact"]
            if pred == "achieves_outcome":
                achieved_by_journey[s].add(o)
            elif pred == "uses_touchpoint":
                bound_steps.add(s)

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
            if first_snapshot is not None:
                for st in steps:
                    full_st = f"{jid}::{st['id']}"
                    if full_st not in bound_steps:
                        emit(
                            rule="state-navigation-shape",
                            audit="unresolved-touchpoint",
                            unless=binding_gaps,
                            where=full_st,
                            entity_id=full_st,
                            state=j.get("entry_state") or "unresolved",
                            provenance=first_snapshot["provenance"],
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
                        unless=binding_gaps,
                        where=jid,
                        entity_id=jid,
                        state=j.get("entry_state") or "declared",
                        provenance=i_prov,
                        observed=f"journey {jid!r} does not achieve target outcome(s): {', '.join(missing_out)}",
                        expected="a journey realizing an intent produces every target outcome required by that intent",
                        next_action="Ensure journey steps exercise transitions yielding all required target outcomes.",
                    )

    return summary


def _check_cross_view_consistency(snapshots: list[dict], emit) -> None:
    """Prover 12: Cross-view navigation label & shell consistency (state-generative-consistency)."""
    skip_nav_re = re.compile(r"\b(breadcrumb|pagination|pager|contents|on this page|toc|footer)\b", re.I)
    route_snaps: dict[str, dict] = {}
    for snap in snapshots:
        raw_key = str(snap.get("route") or snap.get("source") or snap.get("state_id") or "").strip()
        if not raw_key:
            continue
        norm_key = raw_key.split("#", 1)[0].split("?", 1)[0]
        route_snaps.setdefault(norm_key, snap)
    if len(route_snaps) < 2:
        return

    def _norm_href(raw: str) -> str:
        s = (raw or "").strip()
        if not s or s.startswith("#"):
            return ""
        s = s.split("#", 1)[0].split("?", 1)[0].rstrip("/")
        if not s:
            return ""
        if "://" in s:
            return s.lower()
        return s.rsplit("/", 1)[-1].lower() or s.lower()

    nav_pages: list[dict[str, Any]] = []
    for route_key, snap in route_snaps.items():
        nodes = snap.get("nodes") or ()
        children = None
        for node in nodes:
            if node.get("kind") != "UIRegion":
                continue
            sem = node.get("semantics") or {}
            vis = node.get("visual") or {}
            if (sem.get("role") or "").lower() != "navigation" or vis.get("visible") is False:
                continue
            nav_name = str(sem.get("name") or "")
            if nav_name and skip_nav_re.search(nav_name):
                continue
            if children is None:
                children = _children(nodes)
            desc_ids = _subtree(children, (node["id"],))
            items = []
            # Keep the actual link nodes in snapshot order, even when their IDs repeat on other pages.
            for link in nodes:
                if link["id"] not in desc_ids or link["kind"] != "UIControl":
                    continue
                lsem = link.get("semantics") or {}
                if (lsem.get("role") or "").lower() != "link" or (link.get("visual") or {}).get("visible") is False:
                    continue
                lbl = " ".join(str(lsem.get("name") or "").lower().split())
                if lbl:
                    href = (link.get("affordance") or {}).get("target_href")
                    items.append((lbl, _norm_href(str(href or "")), link))
            if len(items) >= 2:
                nav_pages.append({
                    "route": route_key,
                    "nav": node,
                    "items": items,
                    "labels": tuple(lbl for lbl, _, _ in items),
                })
                break

    if len(nav_pages) < 2:
        return

    def emit_drift(route: str, node: dict, observed: str, expected: str, next_action: str) -> None:
        snap = route_snaps[route]
        scoped = f"{snap['state_id']}::{node['id']}"
        emit(
            rule="state-generative-consistency",
            audit="cross-view-nav-drift",
            where=scoped,
            entity_id=scoped,
            state=snap["state_id"],
            provenance=node.get("provenance") or snap["provenance"],
            status="REVIEW",
            observed=observed,
            expected=expected,
            next_action=next_action,
        )

    # (a) A destination is not an ABox member. Attach the review to each participating link.
    href_links: dict[str, list[tuple[str, str, dict]]] = defaultdict(list)
    for pg in nav_pages:
        for lbl, href, link in pg["items"]:
            if href:
                href_links[href].append((pg["route"], lbl, link))
    for href, links in sorted(href_links.items()):
        if all(route == links[0][0] for route, _, _ in links):
            continue
        lbl_map: dict[str, set[str]] = defaultdict(set)
        for route, lbl, _ in links:
            lbl_map[lbl].add(route)
        if len(lbl_map) < 2:
            continue
        detail = "; ".join(f"{lbl!r} ({', '.join(sorted(routes)[:2])})" for lbl, routes in sorted(lbl_map.items()))
        observed = f"primary navigation link target {href!r} uses inconsistent labels across views: {detail}"
        for route, _, link in links:
            emit_drift(
                route, link, observed,
                expected="repeated navigation destinations keep consistent labels across generated views",
                next_action="Standardize the navigation label for this destination across all shared-shell pages.",
            )

    # (b) Review both sides of a shell discrepancy, citing the most common differing sibling.
    shells = Counter(pg["labels"] for pg in nav_pages).most_common()
    if len(shells) < 2:
        return
    shell_routes = {}
    for pg in nav_pages:
        shell_routes.setdefault(pg["labels"], pg["route"])
    for pg in nav_pages:
        labels = pg["labels"]
        label_set = set(labels)
        for other, _ in shells:
            if other == labels or len(label_set.intersection(other)) < 2:
                continue
            missing = sorted(set(other) - label_set)
            extra = sorted(label_set.difference(other))
            parts = []
            if missing:
                parts.append(f"missing {missing}")
            if extra:
                parts.append(f"extra {extra}")
            detail = ", ".join(parts) or f"reordered {list(labels)} vs {list(other)}"
            emit_drift(
                pg["route"], pg["nav"],
                observed=f"primary navigation on {pg['route']} differs from {shell_routes[other]}: {detail}",
                expected="primary navigation keeps consistent items and order across sibling views",
                next_action="Reuse a single shared navigation component/template across all sibling views.",
            )
            break


def require_valid_audit(report: dict) -> None:
    """Reject invalid UI audits before consumers discard everything but the findings."""
    validation = report.get("ontology_validation") or {}
    if validation.get("ok") is not True or (report.get("epistemic") or {}).get("authority") == "invalid":
        errors = validation.get("errors") or ["invalid UI audit"]
        raise ValueError("UI model validation failed: " + "; ".join(errors))


def _digest(value):
    return isinstance(value, str) and re.fullmatch("[0-9a-f]{64}", value) is not None


def _node_anchors(snapshots, failed=None, *, unnamed=None):
    """A unique locator selects a node, but only its full witness establishes continuity."""
    anchors = {}
    state_counts = Counter(snap["state_id"] for snap in snapshots)
    for snap in snapshots:
        if (snap["framework"] != "web-dom" or snap["provenance"] != "observed"
                or state_counts[snap["state_id"]] != 1 or "limit" in snap.get("caveats", ())):
            continue
        candidates = {}
        for node in snap["nodes"]:
            key = node.get("dom_locator")
            if not _digest(key):
                continue
            states = (node.get("semantics") or {}).get("states") or {}
            eligible = (
                node["kind"] in ("UIControl", "UIContent") and node.get("provenance", "observed") == "observed"
                and (node.get("visual") or {}).get("visible") is True and not node.get("ambiguous_id")
                and not states.get("hidden") and not _unavailable(states) and _digest(node.get("dom_identity"))
            )
            candidates[key] = node if eligible and key not in candidates else None
        for node in candidates.values():
            if node:
                entity = f"{snap['state_id']}::{node['id']}"
                if failed is None or entity in failed:
                    anchors[entity] = node["dom_identity"]
                    if unnamed is not None and _digest(node.get("dom_unnamed")):
                        unnamed[entity] = node["dom_unnamed"]
    return anchors


def _interaction_evidence(snapshots, behavior):
    """Keep observed actions even on controls with no failure of their own."""
    controls = {
        snap["state_id"]: snap["control_digest"] for snap in snapshots
        if snap["framework"] == "web-dom" and snap["provenance"] == "observed" and _digest(snap.get("control_digest"))
    }
    outcomes = {
        tr["id"]: value for tr in (behavior or {}).get("transitions", ())
        if _digest(value := (tr.get("observed_delta") or {}).get("outcome"))
    }
    evidence = {}
    if controls:
        evidence["controls"] = controls
    if outcomes:
        evidence["step_outcomes"] = outcomes
    return evidence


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

    if ir_errors:
        ui_ont_errors = validate_ui_ontology(ui_ont)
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

    findings: list[dict] = []
    seen_keys: set[tuple[str, ...]] = set()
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
        reason: str | None = None,
        unless=(),
    ) -> None:
        if rule not in adopted_rules:
            raise ValueError(f"Prover emitted unknown/unadopted rule ID: {rule!r}")
        # Axiom A1.1: inferred evidence cannot prove a fault, and missing
        # evidence stays UNKNOWN even when the supplied snapshot was inferred.
        is_inferred = provenance == "inferred"
        out_status = status or "FAIL"
        if out_status == "FAIL" and (is_inferred or unless):
            out_status = "REVIEW"
        if unless:
            observed = f"In the partial capture only: {observed}"
            next_action = "Check this observation with the missing inputs before treating it as a fault."
        key = (rule, audit, where, entity_id, state, out_status, reason or "", observed)
        if key in seen_keys:
            return
        seen_keys.add(key)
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
        if reason:
            row["reason"] = reason
        if unless:
            row["unless"] = sorted(unless)
        findings.append(row)

    _check_snapshots(snapshots, emit)
    _check_cross_view_consistency(snapshots, emit)
    graph = _ui_graph(ui_ont, snapshots, behavior, intents)
    closure = tbox_mod.derive_closure(graph) if intents and intents.get("journeys") else None
    reach = _check_behavior_and_intents(
        snap_by_state, snapshots[0] if snapshots else None, behavior, intents, graph["triples"], closure, emit,
    )
    annotate(findings)
    graph_errors, closure = _finish_graph(graph, findings, closure)
    all_ont_errors = _vocabulary_errors(ui_ont) + graph_errors

    fail_count = sum(1 for f in findings if f["status"] == "FAIL")
    review_count = sum(1 for f in findings if f["status"] == "REVIEW")
    unknown_count = sum(1 for f in findings if f["status"] == "UNKNOWN")
    any_observed = any(s["provenance"] == "observed" for s in snapshots)
    if any_observed and fail_count:
        failed = defaultdict(list)
        for row in findings:
            if row["status"] == "FAIL" and row["provenance"] == "observed":
                failed[row["entity_id"]].append(row)
        for entity, anchor in _node_anchors(snapshots, failed).items():
            for row in failed[entity]:
                row["anchor"] = anchor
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
        "closure": closure,
        "stats": {
            "snapshots": len(snapshots),
            "nodes": sum(len(s.get("nodes") or ()) for s in snapshots),
            "transitions": len((behavior or {}).get("transitions") or ()),
            "intents": len((intents or {}).get("intentions") or ()),
            "journeys": len((intents or {}).get("journeys") or ()),
            "asserted_triples": closure["asserted_count"],
            "derived_triples": closure["derived_count"],
            **_interaction_evidence(snapshots, behavior),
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
