"""Best-effort CDP Accessibility.getFullAXTree inspector for DesignVerify."""
from __future__ import annotations

_INTERACTIVE_ROLES = frozenset({
    "button", "link", "textbox", "combobox", "checkbox", "radio", "switch",
    "tab", "menuitem", "menuitemcheckbox", "menuitemradio", "slider",
    "spinbutton", "searchbox", "treeitem",
})
_LANDMARK_ROLES = frozenset({
    "banner", "complementary", "contentinfo", "form", "main",
    "navigation", "region", "search",
})
AX_GAP = dict(
    status="UNKNOWN", rule="state-accessible-names", audit="ax-unavailable",
    observed="Chrome's accessibility tree was unavailable or incomplete.",
    expected="A readable accessibility tree to check the names exposed to assistive technology.",
)


def _prop(node: dict, name: str):
    props = node.get("properties")
    if not isinstance(props, list):
        return None
    for item in props:
        if not isinstance(item, dict):
            continue
        if item.get("name") == name:
            val = item.get("value")
            return val.get("value") if isinstance(val, dict) else None
    return None


def summarize_ax_nodes(nodes: list[dict]) -> dict:
    """Summarize raw CDP AXNode records into counts and candidate unnamed/empty defects."""
    if not isinstance(nodes, list):
        nodes = []
    malformed = False
    total_nodes = 0
    interactive = 0
    landmarks = 0
    headings = 0
    unnamed_interactive: list[dict] = []
    empty_headings: list[dict] = []

    for node in nodes:
        if not isinstance(node, dict):
            malformed = True
            continue
        if node.get("ignored"):
            continue
        role_obj = node.get("role")
        name_obj = node.get("name")
        role = role_obj.get("value") if isinstance(role_obj, dict) else None
        name = name_obj.get("value") if isinstance(name_obj, dict) else ""
        if not isinstance(role, str) or not role.strip() or not isinstance(name, str) or (
            name_obj is not None and not isinstance(name_obj, dict)
        ):
            malformed = True
            continue
        total_nodes += 1
        role = role.strip().lower()
        name = name.strip()
        focusable = bool(_prop(node, "focusable"))
        disabled = bool(_prop(node, "disabled"))
        backend_id = node.get("backendDOMNodeId")
        ref = f"ax:{role}:{backend_id}" if backend_id is not None else f"ax:{role}"

        if role in _LANDMARK_ROLES:
            landmarks += 1
        if role == "heading":
            headings += 1
            if not name:
                empty_headings.append({"role": role, "where": ref, "backend_id": backend_id})
        if role in _INTERACTIVE_ROLES:
            interactive += 1
            if not name and focusable and not disabled:
                unnamed_interactive.append({"role": role, "where": ref, "backend_id": backend_id})

    return {
        "available": total_nodes > 0 and not malformed,
        "nodes": total_nodes,
        "interactive": interactive,
        "landmarks": landmarks,
        "headings": headings,
        "unnamed_interactive": unnamed_interactive,
        "empty_headings": empty_headings,
    }


async def inspect_ax_tree(send) -> dict:
    """Query Chrome's full accessibility tree via CDP without failing if unavailable."""
    try:
        result = await send("Accessibility.getFullAXTree")
    except Exception:
        result = None
    summary = summarize_ax_nodes(result.get("nodes") if isinstance(result, dict) else [])
    # Best-effort DOM tag/id enrichment for flagged backend nodes.
    for bucket in (summary["unnamed_interactive"], summary["empty_headings"]):
        for item in bucket[:15]:
            bid = item.get("backend_id")
            if bid is None:
                continue
            try:
                resp = await send("DOM.describeNode", {"backendNodeId": bid})
                desc = resp.get("node") if isinstance(resp, dict) else None
                if not isinstance(desc, dict):
                    continue
                tag = str(desc.get("localName") or "").lower()
                attrs = desc.get("attributes")
                if isinstance(attrs, list):
                    attr_map = {
                        str(attrs[i]): str(attrs[i + 1])
                        for i in range(0, len(attrs) - 1, 2)
                    }
                else:
                    attr_map = {}
                ident = f"#{attr_map['id']}" if attr_map.get("id") else ""
                if tag:
                    item["where"] = f"{tag}{ident} [ax:{item['role']}:{bid}]"
            except Exception:
                pass
    return summary


def tree_available(summary) -> bool:
    """Older captures could claim availability even with no usable nodes."""
    return (isinstance(summary, dict) and summary.get("available") is True
            and type(summary.get("nodes")) is int and summary["nodes"] > 0)


def merge_ax_findings(report: dict, ax_data: dict | None) -> None:
    """Record requested AX coverage and any additional observations, once per audit."""
    if ax_data is None:
        return
    available = tree_available(ax_data)
    report.setdefault("observations", {})["ax_tree"] = {
        "available": available,
        "nodes": ax_data.get("nodes", 0),
        "interactive": ax_data.get("interactive", 0),
        "landmarks": ax_data.get("landmarks", 0),
        "headings": ax_data.get("headings", 0),
        "unnamed_interactive": len(ax_data.get("unnamed_interactive") or ()),
        "empty_headings": len(ax_data.get("empty_headings") or ()),
    }
    findings = report.setdefault("findings", [])
    existing_audits = {f.get("audit") for f in findings}
    if not available and AX_GAP["audit"] not in existing_audits:
        findings.append(dict(AX_GAP, where="document",
                             next="Repeat the check with Chrome's accessibility tree enabled, or inspect names in DevTools."))
        counts = report.setdefault("counts", {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0})
        counts["UNKNOWN"] = counts.get("UNKNOWN", 0) + 1
        counts["complete"] = False

    # A malformed record does not erase observations from other, readable nodes.
    existing_name_rules = {
        f.get("rule") for f in findings
        if f.get("audit") in (
            "button-name", "input-button-name", "input-image-alt", "link-name",
            "aria-command-name", "aria-input-field-name", "aria-toggle-field-name",
            "label", "select-name", "placeholder-only",
        )
    }

    added = 0
    unnamed = ax_data.get("unnamed_interactive") or ()
    if unnamed and "state-accessible-names" not in existing_name_rules and "ax-unnamed-control" not in existing_audits:
        places = [item["where"] for item in unnamed[:20]]
        findings.append({
            "status": "REVIEW",
            "rule": "state-accessible-names",
            "audit": "ax-unnamed-control",
            "where": places[0],
            "places": places,
            "count": len(unnamed),
            "observed": f"Chrome accessibility tree reports {len(unnamed)} unnamed focusable control(s)",
            "expected": "every focusable interactive control exposes a non-empty accessible name",
            "next": "Inspect the element in Chrome's Accessibility pane (including shadow roots) and add visible text or aria-label.",
        })
        added += 1

    empty_h = ax_data.get("empty_headings") or ()
    if empty_h and "empty-heading" not in existing_audits and "ax-empty-heading" not in existing_audits:
        places = [item["where"] for item in empty_h[:20]]
        findings.append({
            "status": "REVIEW",
            "rule": "state-semantic-structure",
            "audit": "ax-empty-heading",
            "where": places[0],
            "places": places,
            "count": len(empty_h),
            "observed": f"Chrome accessibility tree reports {len(empty_h)} empty heading(s)",
            "expected": "every heading exposes meaningful text",
            "next": "Add heading text or remove the empty heading element.",
        })
        added += 1

    if added:
        counts = report.setdefault("counts", {"FAIL": 0, "REVIEW": 0, "UNKNOWN": 0})
        counts["REVIEW"] = counts.get("REVIEW", 0) + added
