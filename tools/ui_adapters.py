"""Framework-agnostic adapters converting non-web UI trees into canonical ui-snapshot/1 JSON."""
from __future__ import annotations

import json
import re
from typing import Any
import xml.etree.ElementTree as ET


_SNAPSHOT_VERSION = "ui-snapshot/1"
_BOUNDS_RE = re.compile(r"\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]\s*\[\s*(-?\d+(?:\.\d+)?)\s*,\s*(-?\d+(?:\.\d+)?)\s*\]")
_XXE_RE = re.compile(r"<!\s*(?:DOCTYPE|ENTITY)\b", re.I)

_ANDROID_CONTROLS = frozenset({
    "button", "imagebutton", "edittext", "checkbox", "radiobutton",
    "switch", "switchcompat", "togglebutton", "seekbar", "tab",
    "autocompletetextview", "spinner", "chip", "floatingactionbutton",
    "checkedtextview", "radiogroup",
})
_ANDROID_REGIONS = frozenset({
    "recyclerview", "listview", "scrollview", "horizontalscrollview",
    "nestedscrollview", "toolbar", "actionbar", "drawerlayout",
    "dialog", "alertdialog", "tabwidget", "tablayout", "navigationview",
    "bottomnavigationview", "cardview", "appbarlayout", "constraintlayout",
    "linearlayout", "framelayout", "relativelayout", "viewgroup",
})
_ANDROID_CONTENT = frozenset({
    "textview", "imageview", "progressbar", "chronometer", "videoview",
})
_ANDROID_GENERIC_CONTAINERS = frozenset({
    "view", "linearlayout", "framelayout", "relativelayout", "constraintlayout", "viewgroup",
})
_ANDROID_ROLE_MAP = {
    "button": "button", "imagebutton": "button", "floatingactionbutton": "button",
    "edittext": "textbox", "autocompletetextview": "combobox", "spinner": "combobox",
    "checkbox": "checkbox", "checkedtextview": "checkbox", "chip": "button",
    "radiobutton": "radio", "switch": "switch", "switchcompat": "switch",
    "togglebutton": "switch", "seekbar": "slider", "tab": "tab",
    "recyclerview": "list", "listview": "list", "scrollview": "region",
    "horizontalscrollview": "region", "nestedscrollview": "region",
    "toolbar": "toolbar", "actionbar": "banner", "drawerlayout": "navigation",
    "navigationview": "navigation", "bottomnavigationview": "navigation",
    "dialog": "dialog", "alertdialog": "alertdialog",
    "tabwidget": "tablist", "tablayout": "tablist",
    "textview": "text", "imageview": "img", "progressbar": "progressbar",
}

_SWIFT_SURFACES = frozenset({"axwindow", "axapplication", "window", "application"})
_SWIFT_REGIONS = frozenset({
    "axgroup", "axscrollarea", "axsheet", "axdialog", "axlist", "axtable",
    "axtoolbar", "axtabgroup", "axnavigationbar", "axoutline", "axsplitgroup",
    "group", "scrollarea", "sheet", "dialog", "list", "table", "toolbar",
    "tabgroup", "navigationbar",
})
_SWIFT_CONTROLS = frozenset({
    "axbutton", "axlink", "axtextfield", "axtextarea", "axcheckbox",
    "axradiobutton", "axslider", "axswitch", "axtab", "axpopupbutton",
    "axmenuitem", "axcombobox", "axstepper",
    "button", "link", "textfield", "textarea", "checkbox", "radiobutton",
    "slider", "switch", "tab", "menuitem", "combobox",
})
_SWIFT_ROLE_MAP = {
    "axwindow": "window", "axapplication": "window", "window": "window",
    "axgroup": "group", "axscrollarea": "region", "axsheet": "dialog",
    "axdialog": "dialog", "axlist": "list", "axtable": "table",
    "axtoolbar": "toolbar", "axtabgroup": "tablist", "axnavigationbar": "navigation",
    "axoutline": "region", "axsplitgroup": "region",
    "axbutton": "button", "axlink": "link", "axtextfield": "textbox",
    "axtextarea": "textbox", "axcheckbox": "checkbox", "axradiobutton": "radio",
    "axslider": "slider", "axswitch": "switch", "axtab": "tab",
    "axpopupbutton": "combobox", "axmenuitem": "menuitem", "axcombobox": "combobox",
    "axstepper": "spinbutton",
    "axstatictext": "text", "axheading": "heading", "aximage": "img",
    "axprogressindicator": "progressbar",
}


def _rect_xywh(raw: Any) -> list[float] | None:
    if isinstance(raw, (list, tuple)) and len(raw) == 4:
        try:
            x, y, w, h = (float(v) for v in raw)
            return [round(x, 2), round(y, 2), max(0.0, round(w, 2)), max(0.0, round(h, 2))]
        except (TypeError, ValueError):
            return None
    if isinstance(raw, dict):
        try:
            if all(k in raw for k in ("left", "top", "right", "bottom")):
                l, t, r, b = float(raw["left"]), float(raw["top"]), float(raw["right"]), float(raw["bottom"])
                return [round(l, 2), round(t, 2), max(0.0, round(r - l, 2)), max(0.0, round(b - t, 2))]
            if all(k in raw for k in ("x", "y", "width", "height")):
                return [round(float(raw["x"]), 2), round(float(raw["y"]), 2),
                        max(0.0, round(float(raw["width"]), 2)), max(0.0, round(float(raw["height"]), 2))]
            if all(k in raw for k in ("x", "y", "w", "h")):
                return [round(float(raw["x"]), 2), round(float(raw["y"]), 2),
                        max(0.0, round(float(raw["w"]), 2)), max(0.0, round(float(raw["h"]), 2))]
        except (TypeError, ValueError):
            return None
    return None


def _clean_text(value: Any) -> str:
    return str(value).strip() if value is not None else ""


def _bool_attr(value: Any, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() in ("true", "1", "yes")
    return default


def _snap(
    *,
    state_id: str,
    framework: str,
    provenance: str,
    root_id: str,
    nodes: list[dict],
    edges: list[dict] = (),
    active_modal_id: str | None = None,
    title: str = "",
) -> dict:
    return {
        "schema_version": _SNAPSHOT_VERSION,
        "state_id": state_id,
        "framework": framework,
        "provenance": provenance,
        "title": title,
        "active_modal_id": active_modal_id,
        "caveats": [],
        "root_id": root_id,
        "nodes": nodes,
        "edges": list(edges),
    }


def from_flutter_semantics(
    doc: dict,
    *,
    state_id: str = "state:flutter",
    provenance: str = "observed",
) -> dict:
    """Convert a Flutter Semantics tree JSON dict into canonical ui-snapshot/1."""
    if not isinstance(doc, dict):
        raise ValueError("flutter semantics: expected a JSON object")
    if provenance not in ("observed", "inferred"):
        raise ValueError(f"flutter semantics: invalid provenance {provenance!r}")

    nodes: list[dict] = []
    active_modal_id: str | None = None

    def walk(raw: dict, parent_id: str | None, is_root: bool) -> None:
        nonlocal active_modal_id
        idx = len(nodes)
        nid = _clean_text(raw.get("id")) or f"fl-{idx}"
        if any(n["id"] == nid for n in nodes):
            nid = f"fl-{idx}-{nid}"
        flags_raw = raw.get("flags") or ()
        flags = {str(f) for f in (flags_raw.keys() if isinstance(flags_raw, dict) else flags_raw)
                 if (flags_raw[f] if isinstance(flags_raw, dict) else True)}
        actions_raw = raw.get("actions") or ()
        actions = {str(a) for a in (actions_raw.keys() if isinstance(actions_raw, dict) else actions_raw)
                   if (actions_raw[a] if isinstance(actions_raw, dict) else True)}
        label = _clean_text(raw.get("label"))
        hint = _clean_text(raw.get("hint"))
        value = _clean_text(raw.get("value"))
        children = [c for c in (raw.get("children") or ()) if isinstance(c, dict)]
        is_hidden = "isHidden" in flags
        is_disabled = "isEnabled" in flags and not (flags_raw.get("isEnabled") if isinstance(flags_raw, dict) else True)
        is_disabled = is_disabled or "isDisabled" in flags
        is_button = "isButton" in flags
        is_link = "isLink" in flags
        is_field = "isTextField" in flags
        is_toggle = "isToggled" in flags
        is_checked = "isChecked" in flags
        is_slider = "isSlider" in flags
        is_header = "isHeader" in flags
        is_image = "isImage" in flags
        is_dialog = "isDialog" in flags or "namesRoute" in flags and "scopesRoute" in flags
        has_scroll = "hasImplicitScrolling" in flags
        can_tap = "tap" in actions
        has_semantic_ctrl = is_button or is_link or is_field or is_toggle or is_checked or is_slider

        if is_root:
            kind, role = "UISurface", "screen"
        elif has_semantic_ctrl:
            kind = "UIControl"
            role = (
                "button" if is_button else
                "link" if is_link else
                "textbox" if is_field else
                "switch" if is_toggle else
                "checkbox" if is_checked else
                "slider"
            )
        elif is_dialog or "scopesRoute" in flags or has_scroll or (children and not label and not value):
            kind = "UIRegion"
            role = "dialog" if is_dialog else ("main" if parent_id == nodes[0]["id"] else "region")
        else:
            kind = "UIContent"
            role = "heading" if is_header else ("img" if is_image else "text")

        vis_text = label or value or hint
        rect = _rect_xywh(raw.get("rect"))
        if is_dialog and not is_hidden and active_modal_id is None:
            active_modal_id = nid
        nodes.append({
            "id": nid,
            "kind": kind,
            "parent_id": parent_id,
            "order": idx,
            "provenance": provenance,
            "semantics": {
                "role": role,
                "name": label or hint or value,
                "visible_text": vis_text,
                "states": {
                    "disabled": is_disabled,
                    "hidden": is_hidden,
                    "modal": is_dialog,
                    "checked": True if is_checked else None,
                },
            },
            "visual": {
                "rect": rect,
                "visible": not is_hidden,
                "looks_like_control": True if (has_semantic_ctrl or can_tap) else False,
                "pointer_affordance": True if can_tap else False,
            },
            "affordance": {
                "focusable": bool(has_semantic_ctrl or can_tap or "isFocusable" in flags),
                "keyboard_activatable": bool(has_semantic_ctrl),
                "pointer_activatable": bool(can_tap),
            },
        })
        for ch in children:
            walk(ch, nid, False)

    walk(doc, None, True)
    return _snap(
        state_id=state_id,
        framework="flutter",
        provenance=provenance,
        root_id=nodes[0]["id"],
        nodes=nodes,
        active_modal_id=active_modal_id,
        title=_clean_text(doc.get("label")),
    )


def from_android_xml(
    xml_text: str,
    *,
    state_id: str = "state:android",
    provenance: str = "observed",
) -> dict:
    """Convert an Android UIAutomator hierarchy XML string into canonical ui-snapshot/1."""
    if not isinstance(xml_text, str) or not xml_text.strip():
        raise ValueError("android xml: expected non-empty XML text")
    if provenance not in ("observed", "inferred"):
        raise ValueError(f"android xml: invalid provenance {provenance!r}")
    if _XXE_RE.search(xml_text):
        raise ValueError("android xml: DOCTYPE and ENTITY declarations are rejected")
    try:
        root_el = ET.fromstring(xml_text)
    except ET.ParseError as exc:
        raise ValueError(f"android xml: malformed XML: {exc}") from None

    nodes: list[dict] = []
    active_modal_id: str | None = None

    def parse_bounds(raw: str) -> list[float] | None:
        m = _BOUNDS_RE.search(raw or "")
        if not m:
            return None
        x1, y1, x2, y2 = (float(v) for v in m.groups())
        return [round(x1, 2), round(y1, 2), max(0.0, round(x2 - x1, 2)), max(0.0, round(y2 - y1, 2))]

    def walk(el: ET.Element, parent_id: str | None, is_root: bool) -> None:
        nonlocal active_modal_id
        tag = el.tag.split("}")[-1].lower()
        if tag == "hierarchy":
            root_idx = len(nodes)
            rid = "android:root"
            nodes.append({
                "id": rid,
                "kind": "UISurface",
                "parent_id": None,
                "order": root_idx,
                "provenance": provenance,
                "semantics": {"role": "screen", "name": _clean_text(el.attrib.get("rotation")), "states": {}},
                "visual": {"visible": True},
                "affordance": {},
            })
            for ch in list(el):
                walk(ch, rid, False)
            return

        idx = len(nodes)
        cls_full = _clean_text(el.attrib.get("class"))
        cls_short = cls_full.rsplit(".", 1)[-1].lower()
        res_id = _clean_text(el.attrib.get("resource-id"))
        nid = res_id or f"and-{idx}"
        if any(n["id"] == nid for n in nodes):
            nid = f"{nid}-{idx}"
        text = _clean_text(el.attrib.get("text"))
        desc = _clean_text(el.attrib.get("content-desc"))
        clickable = _bool_attr(el.attrib.get("clickable"))
        focusable = _bool_attr(el.attrib.get("focusable"))
        enabled = _bool_attr(el.attrib.get("enabled"), default=True)
        checked = _bool_attr(el.attrib.get("checked")) if "checked" in el.attrib else None
        selected = _bool_attr(el.attrib.get("selected")) if "selected" in el.attrib else None
        is_generic = cls_short in _ANDROID_GENERIC_CONTAINERS or not cls_short

        if is_root:
            kind, role = "UISurface", "screen"
        elif cls_short in _ANDROID_CONTROLS:
            kind = "UIControl"
            role = _ANDROID_ROLE_MAP.get(cls_short, "button")
        elif cls_short in _ANDROID_REGIONS or (is_generic and list(el)):
            kind = "UIRegion"
            role = _ANDROID_ROLE_MAP.get(cls_short, "region")
        elif cls_short in _ANDROID_CONTENT:
            kind = "UIContent"
            role = _ANDROID_ROLE_MAP.get(cls_short, "text")
        else:
            kind = "UIContent" if not list(el) else "UIRegion"
            role = "text" if kind == "UIContent" else "region"

        # Clickable generic containers (LinearLayout/FrameLayout/View with clickable=true)
        # intentionally remain UIRegion/UIContent with pointer_affordance=True so Prover 1 flags them.
        is_dialog = role in ("dialog", "alertdialog")
        if is_dialog and active_modal_id is None:
            active_modal_id = nid
        nodes.append({
            "id": nid,
            "kind": kind,
            "parent_id": parent_id,
            "order": idx,
            "provenance": provenance,
            "semantics": {
                "role": role,
                "name": desc or text,
                "visible_text": text,
                "states": {
                    "disabled": not enabled,
                    "hidden": False,
                    "modal": is_dialog,
                    "checked": checked,
                    "selected": selected,
                },
            },
            "visual": {
                "rect": parse_bounds(el.attrib.get("bounds", "")),
                "visible": True,
                "looks_like_control": bool(clickable or kind == "UIControl"),
                "pointer_affordance": bool(clickable),
            },
            "affordance": {
                "focusable": bool(focusable),
                "keyboard_activatable": bool(kind == "UIControl" and enabled),
                "pointer_activatable": bool(clickable and enabled),
            },
        })
        for ch in list(el):
            walk(ch, nid, False)

    walk(root_el, None, root_el.tag.split("}")[-1].lower() != "hierarchy")
    return _snap(
        state_id=state_id,
        framework="android",
        provenance=provenance,
        root_id=nodes[0]["id"],
        nodes=nodes,
        active_modal_id=active_modal_id,
    )


def from_swiftui_ax(
    doc: dict,
    *,
    state_id: str = "state:swiftui",
    provenance: str = "observed",
) -> dict:
    """Convert an iOS/macOS SwiftUI accessibility tree JSON dict into canonical ui-snapshot/1."""
    if not isinstance(doc, dict):
        raise ValueError("swiftui ax: expected a JSON object")
    if provenance not in ("observed", "inferred"):
        raise ValueError(f"swiftui ax: invalid provenance {provenance!r}")

    nodes: list[dict] = []
    active_modal_id: str | None = None

    def walk(raw: dict, parent_id: str | None, is_root: bool) -> None:
        nonlocal active_modal_id
        idx = len(nodes)
        nid = _clean_text(raw.get("id") or raw.get("identifier")) or f"sw-{idx}"
        if any(n["id"] == nid for n in nodes):
            nid = f"sw-{idx}-{nid}"
        raw_role = _clean_text(raw.get("role") or raw.get("AXRole")).lower()
        name = _clean_text(raw.get("title") or raw.get("label") or raw.get("AXTitle") or raw.get("AXDescription"))
        value = _clean_text(raw.get("value") or raw.get("AXValue"))
        enabled = _bool_attr(raw.get("enabled", raw.get("AXEnabled", True)), default=True)
        is_modal = _bool_attr(raw.get("modal", raw.get("AXModal", False)))
        is_hidden = _bool_attr(raw.get("hidden", False))

        if is_root or raw_role in _SWIFT_SURFACES:
            kind = "UISurface"
            role = _SWIFT_ROLE_MAP.get(raw_role, "window")
        elif raw_role in _SWIFT_CONTROLS:
            kind = "UIControl"
            role = _SWIFT_ROLE_MAP.get(raw_role, "button")
        elif raw_role in _SWIFT_REGIONS:
            kind = "UIRegion"
            role = _SWIFT_ROLE_MAP.get(raw_role, "region")
        else:
            kind = "UIContent"
            role = _SWIFT_ROLE_MAP.get(raw_role, "text")

        if (is_modal or role == "dialog") and not is_hidden and active_modal_id is None:
            active_modal_id = nid
        nodes.append({
            "id": nid,
            "kind": kind,
            "parent_id": parent_id,
            "order": idx,
            "provenance": provenance,
            "semantics": {
                "role": role,
                "name": name,
                "visible_text": name or value,
                "states": {
                    "disabled": not enabled,
                    "hidden": is_hidden,
                    "modal": is_modal,
                },
            },
            "visual": {
                "rect": _rect_xywh(raw.get("frame") or raw.get("rect")),
                "visible": not is_hidden,
                "looks_like_control": bool(kind == "UIControl"),
                "pointer_affordance": bool(kind == "UIControl" and enabled),
            },
            "affordance": {
                "focusable": bool(kind == "UIControl" and enabled),
                "keyboard_activatable": bool(kind == "UIControl" and enabled),
                "pointer_activatable": bool(kind == "UIControl" and enabled),
            },
        })
        for ch in raw.get("children") or raw.get("AXChildren") or ():
            if isinstance(ch, dict):
                walk(ch, nid, False)

    walk(doc, None, True)
    return _snap(
        state_id=state_id,
        framework="swiftui",
        provenance=provenance,
        root_id=nodes[0]["id"],
        nodes=nodes,
        active_modal_id=active_modal_id,
        title=_clean_text(doc.get("title") or doc.get("AXTitle")),
    )


def from_figma_json(
    doc: dict,
    *,
    state_id: str = "state:figma",
) -> dict:
    """Convert a Figma REST API document/frame JSON into canonical ui-snapshot/1.

    Always sets provenance='inferred' (Axiom A1.1: static design files never certify PASS).
    """
    if not isinstance(doc, dict):
        raise ValueError("figma json: expected a JSON object")
    root_node = doc.get("document") if isinstance(doc.get("document"), dict) else doc

    nodes: list[dict] = []

    def walk(raw: dict, parent_id: str | None, is_root: bool) -> None:
        idx = len(nodes)
        nid = _clean_text(raw.get("id")) or f"fig-{idx}"
        if any(n["id"] == nid for n in nodes):
            nid = f"fig-{idx}-{nid}"
        ftype = _clean_text(raw.get("type")).upper()
        name = _clean_text(raw.get("name"))
        chars = _clean_text(raw.get("characters"))
        visible = raw.get("visible", True) is not False
        interactions = raw.get("interactions") or ()
        has_interaction = isinstance(interactions, list) and len(interactions) > 0
        style = raw.get("style") if isinstance(raw.get("style"), dict) else {}

        if is_root or ftype in ("DOCUMENT", "CANVAS"):
            kind, role = "UISurface", "screen"
        elif ftype in ("FRAME", "COMPONENT", "INSTANCE", "GROUP", "SECTION"):
            if has_interaction and re.search(r"button|btn|cta|link|submit", name, re.I):
                kind, role = "UIControl", "button"
            else:
                kind = "UIRegion"
                role = "main" if (parent_id and nodes[0]["id"] == parent_id) else "region"
        elif ftype == "TEXT":
            kind = "UIContent"
            font_sz = style.get("fontSize")
            font_wt = style.get("fontWeight")
            role = "heading" if (isinstance(font_sz, (int, float)) and font_sz >= 22 and (font_wt or 400) >= 600) else "text"
        else:
            kind = "UIContent"
            role = "img" if ftype in ("RECTANGLE", "VECTOR", "ELLIPSE", "IMAGE") else "text"

        rect = _rect_xywh(raw.get("absoluteBoundingBox") or raw.get("rect"))
        nodes.append({
            "id": nid,
            "kind": kind,
            "parent_id": parent_id,
            "order": idx,
            "provenance": "inferred",
            "semantics": {
                "role": role,
                "name": name or chars,
                "visible_text": chars or (name if kind == "UIControl" else ""),
                "states": {"hidden": not visible, "disabled": False},
            },
            "visual": {
                "rect": rect,
                "visible": visible,
                "font_px": float(style["fontSize"]) if isinstance(style.get("fontSize"), (int, float)) else None,
                "font_weight": float(style["fontWeight"]) if isinstance(style.get("fontWeight"), (int, float)) else None,
                "looks_like_control": bool(kind == "UIControl" or has_interaction),
                "pointer_affordance": bool(has_interaction),
            },
            "affordance": {
                "focusable": False,
                "pointer_activatable": bool(has_interaction),
            },
        })
        for ch in raw.get("children") or ():
            if isinstance(ch, dict):
                walk(ch, nid, False)

    walk(root_node, None, True)
    return _snap(
        state_id=state_id,
        framework="figma",
        provenance="inferred",
        root_id=nodes[0]["id"],
        nodes=nodes,
        title=_clean_text(root_node.get("name")),
    )


def adapt_ui(
    raw: dict | str,
    *,
    adapter: str = "auto",
    provenance: str | None = None,
    state_id: str | None = None,
) -> dict:
    """Convert raw Flutter, Android XML, SwiftUI AX, or Figma UI trees into ui-snapshot/1."""
    if adapter not in ("auto", "flutter", "android-xml", "swiftui", "figma"):
        raise ValueError(f"Unknown UI adapter {adapter!r}; expected auto, flutter, android-xml, swiftui, or figma.")

    if isinstance(raw, str):
        stripped = raw.strip()
        if adapter in ("auto", "android-xml") and stripped.startswith("<"):
            return from_android_xml(
                stripped,
                state_id=state_id or "state:android",
                provenance=provenance or "observed",
            )
        try:
            doc = json.loads(stripped)
        except json.JSONDecodeError as exc:
            raise ValueError(f"adapt_ui: expected XML or JSON text: {exc}") from None
    elif isinstance(raw, dict):
        doc = raw
    else:
        raise ValueError("adapt_ui: expected a JSON dict or XML string")

    if adapter == "auto":
        if doc.get("schema_version") == _SNAPSHOT_VERSION:
            return doc
        if "document" in doc or str(doc.get("type") or "").upper() in ("DOCUMENT", "CANVAS", "FRAME"):
            adapter = "figma"
        elif "AXRole" in doc or str(doc.get("role") or "").startswith("AX"):
            adapter = "swiftui"
        elif "flags" in doc or "actions" in doc or ("children" in doc and "rect" in doc and "type" not in doc):
            adapter = "flutter"
        else:
            raise ValueError("adapt_ui: could not detect format; pass --adapter flutter|android-xml|swiftui|figma.")

    if adapter == "flutter":
        return from_flutter_semantics(doc, state_id=state_id or "state:flutter", provenance=provenance or "observed")
    if adapter == "swiftui":
        return from_swiftui_ax(doc, state_id=state_id or "state:swiftui", provenance=provenance or "observed")
    if adapter == "figma":
        return from_figma_json(doc, state_id=state_id or "state:figma")
    raise ValueError(f"adapt_ui: adapter {adapter!r} requires XML text.")
