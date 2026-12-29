"""Wire-compatible umlxx interchange IR bridge and backend route code-traceability for ui_model."""
from __future__ import annotations

import os
from pathlib import Path
import re
from typing import Any

from intent import annotate
from primitives import nonblank
import tbox as tbox_mod
import ui_model


# ---------------------------------------------------------------------------
# Wire-compatible umlxx interchange IR bridge
# ---------------------------------------------------------------------------

def from_umlxx(doc: dict) -> tuple[list[dict], dict | None, dict | None]:
    """Convert a umlxx interchange IR JSON graph ({nodes, edges}) into canonical UI IR documents."""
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
            "schema_version": ui_model._SNAPSHOT_VERSION,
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
            "schema_version": ui_model._BEHAVIOR_VERSION,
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
                "schema_version": ui_model._INTENTS_VERSION,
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
    """Export canonical UI IR documents into wire-compatible umlxx interchange IR JSON ({nodes, edges})."""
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

    return {"schema_version": ui_model._UMLXX_VERSION, "nodes": nodes, "edges": edges}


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

    annotate(findings)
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
    ont = ui_ont or ui_model.load_ui_ontology()
    return tbox_mod.export_umlxx_ir(
        ont["tbox"]["classes"],
        ont["tbox"]["relations"],
        property_chains=ont["tbox"]["property_chains"],
        disjoint_groups=ont["tbox"].get("disjoint_groups") or (),
    )
