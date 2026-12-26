"""Chrome CDP 4-channel UI logic tree & live transition extractor (provenance: observed)."""
from __future__ import annotations

import asyncio
from collections import deque
import hashlib
import json
import mimetypes
import os
from pathlib import Path
import re
import time
from urllib.parse import unquote, urlsplit

import axcheck
import chrome
import livecheck
import pagecheck


_MAX_NODES = 1500
_EXTRACT_SECONDS = 90
_MAX_EXPLORE_STATES = 25
_MAX_CANDIDATES_PER_STATE = 8
_EXPLORE_ROLES = frozenset({"button", "tab", "menuitem", "switch", "checkbox", "link"})
_DESTRUCTIVE_RE = re.compile(
    r"\b(delete|remove|destroy|drop|reset|clear\s+all|purge|revoke|unsubscribe|"
    r"cancel\s+account|pay|purchase|checkout|place\s+order|submit\s+order|send|transfer|logout|sign\s+out)\b",
    re.I,
)

_EXTRACT_TREE_JS = r"""(maxNodes) => {
  const LANDMARKS = new Set([
    "main", "navigation", "banner", "contentinfo", "complementary",
    "search", "form", "dialog", "alertdialog", "region", "list",
    "table", "tablist", "tabpanel", "group", "toolbar", "menu", "article",
  ]);
  const CONTROLS = new Set([
    "button", "link", "textbox", "searchbox", "combobox", "checkbox",
    "radio", "switch", "tab", "menuitem", "menuitemcheckbox",
    "menuitemradio", "slider", "spinbutton", "treeitem", "option",
  ]);
  const INPUT_ROLES = new Set([
    "textbox", "searchbox", "combobox", "checkbox",
    "radio", "switch", "spinbutton", "slider",
  ]);
  const SKIP_TAGS = new Set([
    "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "META", "LINK", "HEAD", "TITLE", "BR", "WBR",
  ]);
  const IMPLICIT_ROLE = {
    MAIN: "main", NAV: "navigation", HEADER: "banner", FOOTER: "contentinfo",
    ASIDE: "complementary", FORM: "form", DIALOG: "dialog", SECTION: "region", ARTICLE: "article",
    UL: "list", OL: "list", TABLE: "table", MENU: "menu", FIELDSET: "group",
    BUTTON: "button", SUMMARY: "button", TEXTAREA: "textbox", SELECT: "combobox",
    H1: "heading", H2: "heading", H3: "heading", H4: "heading", H5: "heading", H6: "heading",
    LABEL: "label", IMG: "img", FIGURE: "figure", HR: "separator", LI: "listitem",
    TD: "cell", TH: "cell", PROGRESS: "progressbar", OUTPUT: "status",
  };

  function implicitRole(el) {
    const explicit = (el.getAttribute("role") || "").trim().toLowerCase().split(/\s+/)[0];
    if (explicit) return explicit;
    const tag = (el.tagName || "").toUpperCase();
    if (tag === "A") return el.hasAttribute("href") ? "link" : "";
    if (tag === "INPUT") {
      const t = (el.getAttribute("type") || "text").toLowerCase();
      if (t === "hidden") return "";
      if (t === "button" || t === "submit" || t === "reset" || t === "image") return "button";
      if (t === "checkbox") return "checkbox";
      if (t === "radio") return "radio";
      if (t === "search") return "searchbox";
      if (t === "range") return "slider";
      if (t === "number") return "spinbutton";
      return "textbox";
    }
    return IMPLICIT_ROLE[tag] || "";
  }

  function directText(el) {
    let out = "";
    for (const ch of el.childNodes) {
      if (ch.nodeType === 3) out += ch.nodeValue;
    }
    return out.replace(/\s+/g, " ").trim();
  }

  function visibleTextOf(el) {
    if (el.namespaceURI === "http://www.w3.org/2000/svg" || typeof el.innerText !== "string") {
      const parts = [];
      const walk = n => {
        if (n.nodeType === 3) {
          const t = n.nodeValue.replace(/\s+/g, " ").trim();
          if (t) parts.push(t);
          return;
        }
        if (n.nodeType !== 1) return;
        const tn = (n.tagName || "").toUpperCase();
        if (tn === "TITLE" || tn === "DESC" || tn === "SCRIPT" || tn === "STYLE" || tn === "NOSCRIPT") return;
        for (const ch of n.childNodes) walk(ch);
      };
      walk(el);
      return parts.join(" ").slice(0, 240);
    }
    return el.innerText.replace(/\s+/g, " ").trim().slice(0, 240);
  }

  function isVisible(el, st) {
    if (!st) return false;
    if (st.display === "none" || st.visibility === "hidden" || st.visibility === "collapse") return false;
    if (parseFloat(st.opacity) === 0) return false;
    if (el.hidden || el.getAttribute("aria-hidden") === "true") return false;
    const closedDetails = el.closest && el.closest("details:not([open])");
    if (closedDetails && el !== closedDetails) {
      const sum = el.closest("summary");
      if (!sum || sum.parentElement !== closedDetails) return false;
    }
    if (typeof el.checkVisibility === "function" &&
        !el.checkVisibility({ contentVisibilityAuto: false, opacityProperty: true, visibilityProperty: true })) {
      return false;
    }
    const r = el.getBoundingClientRect();
    return r.width > 0 && r.height > 0;
  }

  function cssSelector(el) {
    if (el.id) return "#" + CSS.escape(el.id);
    const tag = el.tagName.toLowerCase();
    const cls = (typeof el.className === "string" ? el.className.trim().split(/\s+/)[0] : "");
    if (cls) return tag + "." + CSS.escape(cls);
    const p = el.parentElement;
    if (!p) return tag;
    const idx = Array.prototype.indexOf.call(p.children, el) + 1;
    return tag + ":nth-child(" + idx + ")";
  }

  function findById(rootScope, id) {
    if (!id) return null;
    if (rootScope && typeof rootScope.getElementById === "function") {
      const hit = rootScope.getElementById(id);
      if (hit) return hit;
    }
    return document.getElementById(id);
  }

  function idsText(el, attr) {
    const raw = (el.getAttribute(attr) || "").trim();
    if (!raw) return "";
    const rootScope = el.getRootNode();
    return raw.split(/\s+/)
      .map(id => findById(rootScope, id))
      .filter(Boolean)
      .map(n => (n.innerText || n.textContent || "").replace(/\s+/g, " ").trim())
      .filter(Boolean)
      .join(" ");
  }

  function labelTextFor(el) {
    if (el.id) {
      const rootScope = el.getRootNode();
      const esc = CSS.escape(el.id);
      const q = (rootScope && typeof rootScope.querySelector === "function")
        ? rootScope.querySelector('label[for="' + esc + '"]')
        : null;
      const lbl = q || document.querySelector('label[for="' + esc + '"]');
      if (lbl) return (lbl.innerText || lbl.textContent || "").replace(/\s+/g, " ").trim();
    }
    const wrap = el.closest && el.closest("label");
    if (wrap) return (wrap.innerText || wrap.textContent || "").replace(/\s+/g, " ").trim();
    return "";
  }

  function accessibleName(el, role, kind) {
    const ariaLbl = (el.getAttribute("aria-label") || "").trim();
    if (ariaLbl) return ariaLbl;
    const labelledBy = idsText(el, "aria-labelledby");
    if (labelledBy) return labelledBy;
    if (el.tagName === "IMG") return (el.getAttribute("alt") || "").trim();
    if (el.tagName === "INPUT") {
      const t = (el.getAttribute("type") || "text").toLowerCase();
      if (t === "submit" || t === "button" || t === "reset") {
        return (el.getAttribute("value") || el.getAttribute("title") || t).trim();
      }
      if (t === "image") return (el.getAttribute("alt") || el.getAttribute("title") || "").trim();
      return labelTextFor(el) || (el.getAttribute("title") || "").trim();
    }
    if (INPUT_ROLES.has(role)) {
      return labelTextFor(el) || (el.getAttribute("title") || "").trim();
    }
    if (kind === "UIControl" || role === "heading" || role === "label") {
      return visibleTextOf(el) || (el.getAttribute("title") || "").trim();
    }
    if (kind === "UIRegion") {
      return (el.getAttribute("title") || "").trim();
    }
    return "";
  }

  function isBoolState(val) {
    if (val === "true") return true;
    if (val === "false") return false;
    return null;
  }

  const vpW = Math.max(1, window.innerWidth || document.documentElement.clientWidth || 1280);
  const vpH = Math.max(1, window.innerHeight || document.documentElement.clientHeight || 800);
  const caveats = [];
  let truncated = false;
  let activeModalId = null;

  const nodes = [];
  const elToId = new Map();
  const focusables = [];
  const pendingEdges = [];
  let nextIdx = 0;

  function emitNode(el, parentId, isRoot) {
    if (nodes.length >= maxNodes) {
      truncated = true;
      return parentId;
    }
    const tag = (el.tagName || "").toUpperCase();
    if (SKIP_TAGS.has(tag)) return parentId;

    const st = window.getComputedStyle(el);
    const hasCanvas = tag === "CANVAS" || tag === "EMBED" || tag === "OBJECT";
    const rawRect = el.getBoundingClientRect();
    let effW = rawRect.width;
    let effH = rawRect.height;
    let vis = isVisible(el, st);
    // When JS is disabled, Chromium may collapse <canvas> to fallback content (0x0);
    // honour declared width/height attributes (or HTML default 300x150) when not CSS-hidden.
    if (tag === "CANVAS" && !vis && st.display !== "none" && st.visibility !== "hidden" && !el.hidden && el.getAttribute("aria-hidden") !== "true") {
      const aw = parseFloat(el.getAttribute("width"));
      const ah = parseFloat(el.getAttribute("height"));
      effW = Number.isFinite(aw) && aw > 0 ? aw : 300;
      effH = Number.isFinite(ah) && ah > 0 ? ah : 150;
      vis = true;
    }
    const rect = { x: rawRect.x, y: rawRect.y, left: rawRect.left, top: rawRect.top, width: effW, height: effH };
    const role = isRoot ? "document" : implicitRole(el);
    const area = Math.max(0, rect.width) * Math.max(0, rect.height);
    const isOpenDialog = (tag === "DIALOG" && el.open) || (role === "dialog" || role === "alertdialog");
    const isModal = el.getAttribute("aria-modal") === "true" || (tag === "DIALOG" && el.open && el.matches(":modal"));
    const rawCursorPtr = st.cursor === "pointer";
    const cursorPtr = rawCursorPtr && (!el.parentElement || window.getComputedStyle(el.parentElement).cursor !== "pointer");
    const hasOnclick = el.hasAttribute("onclick");
    const rawTab = el.getAttribute("tabindex");
    const tabIndex = rawTab !== null && /^-?\d+$/.test(rawTab.trim()) ? parseInt(rawTab.trim(), 10) : (el.tabIndex >= 0 ? el.tabIndex : null);
    const nativeCtrl = tag === "BUTTON" || tag === "SELECT" || tag === "TEXTAREA" || (tag === "A" && el.hasAttribute("href")) || (tag === "INPUT" && (el.getAttribute("type") || "text").toLowerCase() !== "hidden");
    const dText = directText(el);
    const isOverlay = !isRoot && vis && (st.position === "fixed" || st.position === "absolute") && area >= 0.25 * vpW * vpH && (parseInt(st.zIndex, 10) || 0) >= 1;

    let kind = null;
    if (isRoot) {
      kind = "UISurface";
    } else if (hasCanvas) {
      kind = "UISurface";
    } else if (CONTROLS.has(role) || nativeCtrl) {
      kind = "UIControl";
    } else if (LANDMARKS.has(role) || isOpenDialog || isOverlay) {
      kind = "UIRegion";
    } else if (role === "heading" || role === "label" || role === "img" || role === "status" || role === "progressbar" || role === "alert" || role === "figure" || role === "separator" || role === "listitem" || role === "cell" || role === "treegrid" || role === "grid" || !!el.getAttribute("aria-live")) {
      kind = "UIContent";
    } else if (dText.length > 0 || (vis && (cursorPtr || hasOnclick))) {
      kind = "UIContent";
    }

    let currentParent = parentId;
    if (kind !== null) {
      // Preserve visually-hidden (sr-only) structured mirror regions and live regions beside canvases.
      const isSrMirror = !vis && !el.hidden && el.getAttribute("aria-hidden") !== "true" &&
        st.display !== "none" && st.visibility !== "hidden" &&
        (role === "treegrid" || role === "grid" || role === "table" || role === "status" || role === "alert" || !!el.getAttribute("aria-live"));
      // Collapse invisible non-root non-modal wrapper noise, keep hidden controls/regions only if explicitly semantic.
      const keep = isRoot || vis || isSrMirror || (kind === "UIControl" && nativeCtrl) || isOpenDialog;
      if (keep) {
        const nid = "n" + (nextIdx++);
        const fpx = parseFloat(st.fontSize);
        const fwt = parseFloat(st.fontWeight);
        const disabled = !!el.disabled || el.getAttribute("aria-disabled") === "true";
        const looksLikeControl = kind === "UIControl"
          ? (rawCursorPtr || st.borderTopWidth !== "0px" || st.backgroundColor !== "rgba(0, 0, 0, 0)" || st.textDecorationLine.includes("underline"))
          : (cursorPtr || hasOnclick);
        let obscured = false;
        if (vis && kind === "UIControl" && rect.width >= 2 && rect.height >= 2) {
          const cx = rect.left + rect.width / 2;
          const cy = rect.top + rect.height / 2;
          if (cx >= 0 && cy >= 0 && cx <= vpW && cy <= vpH) {
            const topEl = (el.getRootNode() && typeof el.getRootNode().elementFromPoint === "function")
              ? el.getRootNode().elementFromPoint(cx, cy)
              : document.elementFromPoint(cx, cy);
            if (topEl && topEl !== el && !el.contains(topEl) && !topEl.contains(el)) {
              obscured = true;
            }
          }
        }
        const clipped = vis && (st.overflowX === "hidden" || st.overflowY === "hidden" || st.overflowX === "clip" || st.overflowY === "clip") &&
          (el.scrollWidth > el.clientWidth + 2 || el.scrollHeight > el.clientHeight + 2);
        const level = /^H([1-6])$/.test(tag)
          ? parseInt(tag[1], 10)
          : (el.getAttribute("aria-level") ? parseInt(el.getAttribute("aria-level"), 10) : null);
        const name = accessibleName(el, role, kind);
        const live = el.getAttribute("aria-live") || (role === "alert" ? "assertive" : (role === "status" ? "polite" : null));
        const actionHint = (tag === "BUTTON" || tag === "INPUT") && (el.getAttribute("type") || "").toLowerCase() === "submit" ? "submit" : null;
        const targetHref = (tag === "A" && el.hasAttribute("href")) ? ((el.getAttribute("href") || "").trim() || null) : null;
        const formActionAttr = (tag === "FORM" && el.hasAttribute("action"))
          ? ((el.getAttribute("action") || "").trim() || null)
          : (((tag === "BUTTON" || (tag === "INPUT" && (el.getAttribute("type") || "").toLowerCase() === "submit")) && el.hasAttribute("formaction"))
            ? ((el.getAttribute("formaction") || "").trim() || null)
            : null);
        const formMethod = formActionAttr
          ? ((el.getAttribute("formmethod") || el.getAttribute("method") || (el.form && el.form.getAttribute("method")) || "GET").trim().toUpperCase())
          : null;
        let apiTarget = null;
        for (const [hxAttr, hxMethod] of [["hx-get", "GET"], ["hx-post", "POST"], ["hx-put", "PUT"], ["hx-delete", "DELETE"], ["hx-patch", "PATCH"]]) {
          const val = (el.getAttribute(hxAttr) || "").trim();
          if (val) { apiTarget = { method: hxMethod, path: val }; break; }
        }
        if (!apiTarget) {
          const dataApi = (el.getAttribute("data-api") || el.getAttribute("data-endpoint") || "").trim();
          if (dataApi) {
            const m = (el.getAttribute("data-method") || "GET").trim().toUpperCase();
            apiTarget = { method: m, path: dataApi };
          }
        }
        const focusable = !disabled && vis && (nativeCtrl || (tabIndex !== null && tabIndex >= 0));
        const nodeRole = isRoot ? "document" : (hasCanvas ? (role === "img" ? "img" : "canvas") : (role || (kind === "UIContent" ? "text" : "region")));

        const record = {
          id: nid,
          kind,
          parent_id: isRoot ? null : parentId,
          order: nextIdx - 1,
          provenance: "observed",
          selector: cssSelector(el),
          semantics: {
            role: nodeRole,
            name,
            visible_text: (kind === "UIContent" && dText && el.children.length > 0 ? dText : visibleTextOf(el)).slice(0, 240),
            level: Number.isFinite(level) ? level : null,
            states: {
              disabled,
              expanded: isBoolState(el.getAttribute("aria-expanded")),
              checked: el.type === "checkbox" || el.type === "radio" ? !!el.checked : isBoolState(el.getAttribute("aria-checked")),
              selected: isBoolState(el.getAttribute("aria-selected")),
              invalid: el.getAttribute("aria-invalid") === "true" || (typeof el.matches === "function" && el.matches(":invalid")),
              required: !!el.required || el.getAttribute("aria-required") === "true",
              modal: isModal,
              busy: el.getAttribute("aria-busy") === "true",
              hidden: !vis,
              current: el.getAttribute("aria-current") || null,
            },
            live,
          },
          visual: {
            rect: [Math.round(rect.x * 100) / 100, Math.round(rect.y * 100) / 100, Math.max(0, Math.round(rect.width * 100) / 100), Math.max(0, Math.round(rect.height * 100) / 100)],
            visible: vis,
            obscured,
            clipped,
            font_px: Number.isFinite(fpx) ? Math.round(fpx * 100) / 100 : null,
            font_weight: Number.isFinite(fwt) ? fwt : null,
            pointer_affordance: kind === "UIControl" ? rawCursorPtr : cursorPtr,
            looks_like_control: looksLikeControl,
            is_overlay: isOverlay,
            opaque_canvas: hasCanvas,
          },
          affordance: {
            focusable,
            tab_index: tabIndex,
            keyboard_activatable: nativeCtrl || (focusable && (role === "button" || role === "link")),
            pointer_activatable: nativeCtrl || cursorPtr || hasOnclick,
            action_hint: actionHint,
            ...(targetHref ? { target_href: targetHref } : {}),
            ...(formActionAttr ? { form_action: formActionAttr, form_method: formMethod } : {}),
            ...(apiTarget ? { api_target: apiTarget } : {}),
          },
        };
        nodes.push(record);
        elToId.set(el, nid);
        if (isModal && vis && activeModalId === null) activeModalId = nid;
        if (focusable) {
          focusables.push({ nid, tabIndex: tabIndex && tabIndex > 0 ? tabIndex : 0, order: nextIdx - 1 });
        }
        // Queue semantic edge resolution after full traversal.
        if (tag === "LABEL") {
          const forId = el.getAttribute("for");
          if (forId) pendingEdges.push({ rel: "labels", src: el, dstId: forId, scope: el.getRootNode() });
          else if (el.control) pendingEdges.push({ rel: "labels", src: el, dstEl: el.control });
        }
        for (const attr of ["aria-labelledby", "aria-describedby", "aria-errormessage", "aria-controls"]) {
          const raw = (el.getAttribute(attr) || "").trim();
          if (!raw) continue;
          for (const ref of raw.split(/\s+/)) {
            if (attr === "aria-labelledby") pendingEdges.push({ rel: "labels", dst: el, srcId: ref, scope: el.getRootNode() });
            else if (attr === "aria-controls") pendingEdges.push({ rel: "controls", src: el, dstId: ref, scope: el.getRootNode() });
            else pendingEdges.push({ rel: "describes", dst: el, srcId: ref, scope: el.getRootNode() });
          }
        }
        if (actionHint === "submit" && el.form) {
          pendingEdges.push({ rel: "controls", src: el, dstEl: el.form });
        }
        currentParent = nid;
      }
    }

    // Walk open shadow DOM first, then light DOM children.
    if (el.shadowRoot) {
      for (const ch of el.shadowRoot.children) emitNode(ch, currentParent, false);
    }
    for (const ch of el.children) {
      emitNode(ch, currentParent, false);
    }
    return currentParent;
  }

  emitNode(document.documentElement, null, true);

  const edges = [];
  const edgeKeys = new Set();
  function addEdge(rel, src, dst) {
    if (!src || !dst || src === dst) return;
    const key = rel + "|" + src + "|" + dst;
    if (edgeKeys.has(key)) return;
    edgeKeys.add(key);
    edges.push({ rel, src, dst });
  }
  for (const pe of pendingEdges) {
    let sEl = pe.src || (pe.srcId ? findById(pe.scope, pe.srcId) : null);
    let dEl = pe.dst || pe.dstEl || (pe.dstId ? findById(pe.scope, pe.dstId) : null);
    if (sEl && dEl) addEdge(pe.rel, elToId.get(sEl), elToId.get(dEl));
  }

  focusables.sort((a, b) => {
    const aPos = a.tabIndex > 0 ? a.tabIndex : 1e9;
    const bPos = b.tabIndex > 0 ? b.tabIndex : 1e9;
    if (aPos !== bPos) return aPos - bPos;
    return a.order - b.order;
  });
  for (let i = 0; i + 1 < focusables.length; i++) {
    addEdge("focus_next", focusables[i].nid, focusables[i + 1].nid);
  }

  if (truncated) caveats.push("limit");
  const activeEl = document.activeElement;
  const activeNodeId = activeEl ? (elToId.get(activeEl) || null) : null;

  return {
    viewport: { w: vpW, h: vpH, scale: window.devicePixelRatio || 1.0 },
    route: location.pathname + location.search,
    title: document.title || "",
    active_modal_id: activeModalId,
    active_node_id: activeNodeId,
    caveats,
    root_id: nodes.length ? nodes[0].id : "n0",
    nodes,
    edges,
    dom_sig: nodes.map(n => n.kind + ":" + n.semantics.role + ":" + n.semantics.name).join("|"),
    aria_sig: nodes.map(n => n.semantics.role + ":" + JSON.stringify(n.semantics.states) + ":" + (n.semantics.live || "")).join("|"),
  };
}"""


_INSTALL_LIVE_OBSERVER_JS = r"""(() => {
  if (window.__dvLiveObserver) return;
  window.__dvLiveLog = [];
  const pushNode = el => {
    if (!el || el.nodeType !== 1) return;
    const role = (el.getAttribute("role") || "").toLowerCase();
    const live = (el.getAttribute("aria-live") || "").toLowerCase() || (role === "alert" ? "assertive" : (role === "status" || role === "log" ? "polite" : ""));
    if (!live) return;
    const text = (el.innerText || el.textContent || "").replace(/\s+/g, " ").trim().slice(0, 160);
    if (!text) return;
    const key = role + "|" + live + "|" + text;
    if (window.__dvLiveLog.some(item => (item.role + "|" + item.live + "|" + item.text) === key)) return;
    if (window.__dvLiveLog.length < 50) window.__dvLiveLog.push({ role, live, text });
  };
  const mo = new MutationObserver(mutations => {
    for (const m of mutations) {
      let target = m.target;
      if (target && target.nodeType === 3) target = target.parentElement;
      if (target && target.closest) {
        const region = target.closest('[aria-live], [role="status"], [role="alert"], [role="log"]');
        if (region) pushNode(region);
      }
      if (m.addedNodes) {
        for (const n of m.addedNodes) {
          if (n.nodeType !== 1) continue;
          if (n.matches && n.matches('[aria-live], [role="status"], [role="alert"], [role="log"]')) pushNode(n);
          if (n.querySelectorAll) {
            for (const sub of n.querySelectorAll('[aria-live], [role="status"], [role="alert"], [role="log"]')) pushNode(sub);
          }
        }
      }
    }
  });
  mo.observe(document.documentElement, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ["aria-live", "role", "hidden"] });
  window.__dvLiveObserver = mo;
})()"""

_DRAIN_LIVE_OBSERVER_JS = r"""(() => {
  const items = Array.isArray(window.__dvLiveLog) ? window.__dvLiveLog.slice() : [];
  window.__dvLiveLog = [];
  return items;
})()"""


def _snapshot_from_raw(raw: dict, state_id: str, *, ax_summary: dict | None = None) -> tuple[dict, str, str, str | None]:
    dom_sig = raw.pop("dom_sig", "")
    aria_sig = raw.pop("aria_sig", "")
    active_node_id = raw.pop("active_node_id", None)
    canonical = {
        "schema_version": "ui-snapshot/1",
        "state_id": state_id,
        "framework": "web-dom",
        "provenance": "observed",
        "viewport": raw.get("viewport"),
        "route": raw.get("route", ""),
        "title": raw.get("title", ""),
        "active_modal_id": raw.get("active_modal_id"),
        "caveats": list(raw.get("caveats") or ()),
        "root_id": raw["root_id"],
        "nodes": raw["nodes"],
        "edges": raw["edges"],
    }
    if ax_summary is not None:
        canonical["ax_summary"] = ax_summary
    digest = hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    canonical["capture_digest"] = f"sha256:{digest}"
    return canonical, dom_sig, aria_sig, active_node_id


def _infer_flags(snap: dict, *, dirty: bool = False) -> dict:
    nodes = snap.get("nodes") or ()
    has_err = any(
        (n.get("visual") or {}).get("visible") is not False
        and (
            ((n.get("semantics") or {}).get("role") or "") == "alert"
            or (((n.get("semantics") or {}).get("states") or {}).get("invalid") is True)
        )
        for n in nodes
    )
    has_loading = any(
        (n.get("visual") or {}).get("visible") is not False
        and (
            ((n.get("semantics") or {}).get("role") or "") == "progressbar"
            or (((n.get("semantics") or {}).get("states") or {}).get("busy") is True)
        )
        for n in nodes
    )
    return {
        "dirty": dirty,
        "loading": has_loading,
        "empty": False,
        "error": has_err,
        "offline": False,
    }


def _node_by_selector(snap: dict, selector: str | None) -> str | None:
    if not selector:
        return None
    for n in snap.get("nodes") or ():
        if n.get("selector") == selector:
            return n["id"]
    return None


def _candidate_controls(snap: dict, *, allow_destructive: bool = False) -> tuple[list[tuple[str, str]], list[str]]:
    """Collect visible, enabled interactive controls safe to probe during autonomous BFS exploration."""
    candidates: list[tuple[str, str]] = []
    skipped_destructive: list[str] = []
    seen_sels: set[str] = set()
    nodes = sorted(snap.get("nodes") or (), key=lambda n: n.get("order", 0))
    for node in nodes:
        if node.get("kind") != "UIControl":
            continue
        vis = node.get("visual") or {}
        if vis.get("visible") is False:
            continue
        sem = node.get("semantics") or {}
        states = sem.get("states") or {}
        if states.get("disabled") is True:
            continue
        role = (sem.get("role") or "").lower()
        if role not in _EXPLORE_ROLES:
            continue
        sel = node.get("selector")
        if not isinstance(sel, str) or not sel.strip() or sel in seen_sels:
            continue
        label_blob = " ".join(part for part in (sem.get("name"), sem.get("visible_text"), sel) if part)
        if not allow_destructive and _DESTRUCTIVE_RE.search(label_blob):
            skipped_destructive.append(sel)
            continue
        seen_sels.add(sel)
        candidates.append((node["id"], sel))
        if len(candidates) >= _MAX_CANDIDATES_PER_STATE:
            break
    return candidates, skipped_destructive


def _state_sig(snap: dict, dom_sig: str, aria_sig: str) -> tuple[str, str, str, str | None]:
    return (snap.get("route", ""), dom_sig, aria_sig, snap.get("active_modal_id"))


async def _extract_async(
    target: str,
    *,
    root: str | None = None,
    live: bool = False,
    steps: list[dict] = (),
    explore: bool = False,
    max_states: int = 8,
    allow_destructive: bool = False,
    browser=None,
) -> tuple[list[dict], dict | None]:
    from playwright.async_api import Error, async_playwright

    if live:
        url, folder, base = livecheck._open_live(target, root=root)
    else:
        url, read = pagecheck._open(target, root=root)
        folder, base = None, None

    playwright = context = None
    owns_browser = browser is None
    try:
        if owns_browser:
            playwright = await async_playwright().start()
            try:
                offline = (folder is not None) if live else url.startswith(pagecheck._HOST)
                browser = await chrome.launch(playwright, offline=offline)
            except Error:
                raise ValueError("Google Chrome didn't start, so nothing was extracted.") from None
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            java_script_enabled=bool(live),
            accept_downloads=False,
            service_workers="block",
        )
        if live:
            if folder is not None:
                async def serve_local(route):
                    req_url = route.request.url
                    if not req_url.startswith(base):
                        await route.abort()
                        return
                    rel = unquote(urlsplit(req_url).path[len(urlsplit(base).path):], errors="strict")
                    if "\\" in rel or ":" in rel or any(not p or p.endswith((".", " ")) for p in rel.split("/")):
                        await route.abort()
                        return
                    try:
                        file = pagecheck.local_path(folder / rel, livecheck._LIVE_SUFFIXES)
                        data = file.read_bytes()
                        ctype = livecheck._MIME_MAP.get(file.suffix.lower()) or mimetypes.guess_type(file.name)[0] or "application/octet-stream"
                        await route.fulfill(body=data, content_type=ctype)
                    except (OSError, ValueError):
                        await route.abort()
                await context.route("**/*", serve_local)
            else:
                origin = f"{urlsplit(url).scheme}://{urlsplit(url).netloc}"
                async def serve_remote(route):
                    if livecheck._same_origin(route.request.url, origin):
                        await route.continue_()
                    else:
                        await route.abort()
                await context.route("**/*", serve_remote)
        else:
            async def serve_static(route):
                req_url = route.request.url
                rtype = route.request.resource_type
                if rtype == "document" and req_url == url:
                    try:
                        data = read(url, "text/html", pagecheck.HTML_LIMIT)
                        await route.fulfill(body=data, content_type="text/html; charset=utf-8")
                    except (OSError, ValueError):
                        await route.abort()
                    return
                if rtype in pagecheck._LIMITS:
                    _, mime, limit = pagecheck._LIMITS[rtype]
                    try:
                        data = read(req_url, mime, limit)
                        await route.fulfill(body=data, content_type=mime)
                    except (OSError, ValueError):
                        await route.abort()
                    return
                if rtype == "image":
                    await route.fulfill(body=pagecheck._NO_PICTURE, content_type="image/svg+xml")
                    return
                await route.abort()
            await context.route("**/*", serve_static)

        page = await context.new_page()
        send = (await context.new_cdp_session(page)).send
        await page.goto(url, wait_until="load" if not live else "domcontentloaded", timeout=30_000)
        if live:
            await page.wait_for_timeout(150)

        async def capture(state_id: str) -> tuple[dict, str, str, str | None]:
            raw = await page.evaluate(_EXTRACT_TREE_JS, _MAX_NODES)
            ax_data = await axcheck.inspect_ax_tree(send)
            return _snapshot_from_raw(raw, state_id, ax_summary=ax_data)

        init_snap, prev_dom, prev_aria, prev_focus = await capture("state:initial")
        snapshots = [init_snap]
        if not live:
            return snapshots, None

        await page.evaluate(_INSTALL_LIVE_OBSERVER_JS)
        states: dict[str, dict] = {"state:initial": {"flags": _infer_flags(init_snap, dirty=False)}}
        transitions: list[dict] = []
        prev_sid = "state:initial"
        prev_route = init_snap.get("route", "")
        prev_snap = init_snap
        dirty = False

        for idx, step in enumerate(steps, 1):
            t0 = time.monotonic()
            ctrl_sel = step.get("click") or step.get("fill")
            ctrl_id = _node_by_selector(prev_snap, ctrl_sel)
            focus_before = prev_focus
            await page.evaluate(_DRAIN_LIVE_OBSERVER_JS)
            if "click" in step:
                action = "click"
                await page.locator(step["click"]).first.click(timeout=10_000)
            elif "fill" in step:
                action = "input"
                dirty = True
                await page.locator(step["fill"]).first.fill(step["value"], timeout=10_000)
            elif "press" in step:
                action = "escape" if str(step["press"]).lower() == "escape" else "key"
                await page.keyboard.press(step["press"])
            else:
                action = "system"
            wait_ms = int(step.get("wait_ms", 120))
            if wait_ms > 0:
                await page.wait_for_timeout(wait_ms)
            announced = await page.evaluate(_DRAIN_LIVE_OBSERVER_JS)
            latency_ms = round((time.monotonic() - t0) * 1000, 1)

            sid = f"state:{step['name']}"
            if sid in states:
                sid = f"state:{step['name']}-{idx}"
            snap, dom_sig, aria_sig, focus_after = await capture(sid)
            snapshots.append(snap)
            states[sid] = {"flags": _infer_flags(snap, dirty=dirty)}
            cur_route = snap.get("route", "")
            transitions.append({
                "id": f"tr:{idx}:{step['name']}",
                "from_state": prev_sid,
                "to_state": sid,
                "control_id": ctrl_id,
                "action": action,
                "latency_ms": latency_ms,
                "outcomes": [],
                "observed_delta": {
                    "route_changed": cur_route != prev_route,
                    "dom_changed": dom_sig != prev_dom,
                    "aria_changed": aria_sig != prev_aria,
                    "focus_before": focus_before,
                    "focus_after": focus_after,
                    "live_announcements": announced,
                },
                "provenance": "observed",
            })
            prev_sid, prev_route, prev_dom, prev_aria, prev_focus, prev_snap = (
                sid, cur_route, dom_sig, aria_sig, focus_after, snap,
            )

        behavior = {
            "schema_version": "ui-behavior/1",
            "provenance": "observed",
            "initial_state_id": "state:initial",
            "states": states,
            "outcomes": {},
            "transitions": transitions,
        }

        if explore:
            async def run_steps_replay() -> None:
                for step in steps:
                    if "click" in step:
                        await page.locator(step["click"]).first.click(timeout=10_000)
                    elif "fill" in step:
                        await page.locator(step["fill"]).first.fill(step["value"], timeout=10_000)
                    elif "press" in step:
                        await page.keyboard.press(step["press"])
                    wait_ms = int(step.get("wait_ms", 120))
                    if wait_ms > 0:
                        await page.wait_for_timeout(wait_ms)

            cur_sig = _state_sig(prev_snap, prev_dom, prev_aria)
            sig_to_sid: dict[tuple[str, str, str, str | None], str] = {cur_sig: prev_sid}
            snap_by_sid: dict[str, dict] = {s["state_id"]: s for s in snapshots}
            meta_by_sid: dict[str, tuple[str, str, str | None]] = {
                prev_sid: (prev_dom, prev_aria, prev_focus),
            }
            replay_of: dict[str, list[str]] = {prev_sid: []}
            queue: deque[str] = deque([prev_sid])
            expanded_states: set[str] = set()
            probed_controls: set[str] = set()
            skipped_destructive_all: list[str] = []
            seen_skipped: set[str] = set()
            cur_sid = prev_sid

            async def ensure_state(want_sid: str) -> bool:
                nonlocal cur_sid, cur_sig
                if cur_sid == want_sid:
                    return True
                try:
                    await page.goto(url, wait_until="load" if not live else "domcontentloaded", timeout=30_000)
                    await page.wait_for_timeout(120)
                    await page.evaluate(_INSTALL_LIVE_OBSERVER_JS)
                    await run_steps_replay()
                    for rsel in replay_of[want_sid]:
                        await page.locator(rsel).first.click(timeout=3_000)
                        await page.wait_for_timeout(120)
                    cur_sid = want_sid
                    rdom, raria, _ = meta_by_sid[want_sid]
                    cur_sig = _state_sig(snap_by_sid[want_sid], rdom, raria)
                    return True
                except Exception:
                    return False

            while queue and len(states) < max_states:
                src_sid = queue.popleft()
                src_snap = snap_by_sid[src_sid]
                candidates, skipped = _candidate_controls(src_snap, allow_destructive=allow_destructive)
                for ssel in skipped:
                    if ssel not in seen_skipped:
                        seen_skipped.add(ssel)
                        skipped_destructive_all.append(ssel)
                completed = True
                for ctrl_id, sel in candidates:
                    if len(states) >= max_states:
                        completed = False
                        break
                    if not await ensure_state(src_sid):
                        completed = False
                        break
                    src_dom, src_aria, src_focus = meta_by_sid[src_sid]
                    src_route = src_snap.get("route", "")
                    t0 = time.monotonic()
                    await page.evaluate(_DRAIN_LIVE_OBSERVER_JS)
                    try:
                        await page.locator(sel).first.click(timeout=3_000)
                        await page.wait_for_timeout(120)
                    except Exception:
                        continue
                    announced = await page.evaluate(_DRAIN_LIVE_OBSERVER_JS)
                    latency_ms = round((time.monotonic() - t0) * 1000, 1)
                    probed_controls.add(f"{src_sid}::{ctrl_id}")

                    next_sid_cand = f"state:explore-{len(states)}"
                    post_snap, post_dom, post_aria, post_focus = await capture(next_sid_cand)
                    post_sig = _state_sig(post_snap, post_dom, post_aria)
                    if post_sig in sig_to_sid:
                        dst_sid = sig_to_sid[post_sig]
                    else:
                        dst_sid = next_sid_cand
                        post_snap["state_id"] = dst_sid
                        sig_to_sid[post_sig] = dst_sid
                        snap_by_sid[dst_sid] = post_snap
                        meta_by_sid[dst_sid] = (post_dom, post_aria, post_focus)
                        snapshots.append(post_snap)
                        states[dst_sid] = {"flags": _infer_flags(post_snap, dirty=dirty)}
                        replay_of[dst_sid] = [*replay_of[src_sid], sel]
                        if len(states) < max_states:
                            queue.append(dst_sid)

                    cur_sid = dst_sid
                    cur_sig = post_sig
                    transitions.append({
                        "id": f"tr:explore:{len(transitions) + 1}",
                        "from_state": src_sid,
                        "to_state": dst_sid,
                        "control_id": ctrl_id,
                        "action": "click",
                        "latency_ms": latency_ms,
                        "outcomes": [],
                        "observed_delta": {
                            "route_changed": post_snap.get("route", "") != src_route,
                            "dom_changed": post_dom != src_dom,
                            "aria_changed": post_aria != src_aria,
                            "focus_before": src_focus,
                            "focus_after": post_focus,
                            "live_announcements": announced,
                        },
                        "provenance": "observed",
                    })
                if completed:
                    expanded_states.add(src_sid)

            for sid in states:
                if sid not in expanded_states:
                    states[sid]["unexpanded"] = True

            if probed_controls:
                behavior["probed_controls"] = sorted(probed_controls)
            if skipped_destructive_all:
                behavior["skipped_destructive"] = skipped_destructive_all

        return snapshots, behavior
    except Error:
        raise ValueError("Chrome stopped before the UI tree extraction finished.") from None
    finally:
        if context is not None:
            try:
                await asyncio.wait_for(context.close(), timeout=10)
            except Exception:
                pass
        if owns_browser:
            if browser is not None:
                try:
                    await asyncio.wait_for(browser.close(), timeout=15)
                except Exception:
                    pass
            if playwright is not None:
                try:
                    await asyncio.wait_for(playwright.stop(), timeout=15)
                except Exception:
                    pass


def extract_ui(
    target: str,
    *,
    root: str | None = None,
    live: bool = False,
    steps_path: str | Path | None = None,
    explore: bool = False,
    max_states: int = 8,
    allow_destructive: bool = False,
) -> tuple[list[dict], dict | None]:
    """Extract observed 4-channel UISnapshot(s) and optional BehaviorGraph via Chrome CDP."""
    if steps_path and not live:
        raise ValueError("steps_path requires live=True")
    if explore and not live:
        raise ValueError("explore requires live=True")
    if not isinstance(max_states, int) or isinstance(max_states, bool) or not (1 <= max_states <= _MAX_EXPLORE_STATES):
        raise ValueError(f"max_states must be an integer between 1 and {_MAX_EXPLORE_STATES}")
    steps = livecheck.load_steps(steps_path) if steps_path else []
    chrome.wait_for_turn()
    try:
        return asyncio.run(asyncio.wait_for(
            _extract_async(
                os.fspath(target),
                root=root and os.fspath(root),
                live=live,
                steps=steps,
                explore=explore,
                max_states=max_states,
                allow_destructive=allow_destructive,
            ),
            timeout=_EXTRACT_SECONDS,
        ))
    except (TimeoutError, asyncio.TimeoutError):
        raise ValueError(f"UI extraction exceeded {_EXTRACT_SECONDS} seconds and was stopped.") from None


def _resolve_local_href(raw_href: str, src_rel_posix: str, known_pages: set[str]) -> str | None:
    if not isinstance(raw_href, str):
        return None
    href = raw_href.strip()
    if not href or href.startswith("#"):
        return None
    if re.match(r"^(?:[a-z][a-z0-9+.-]*:|//)", href, re.I):
        return None
    path_part = href.split("#", 1)[0].split("?", 1)[0]
    if not path_part:
        return None
    import posixpath

    if path_part.startswith("/"):
        norm = posixpath.normpath(path_part.lstrip("/"))
    else:
        base_dir = posixpath.dirname(src_rel_posix)
        norm = posixpath.normpath(posixpath.join(base_dir, path_part) if base_dir else path_part)
    if norm in known_pages:
        return norm
    if f"{norm}/index.html" in known_pages:
        return f"{norm}/index.html"
    return None


def extract_ui_directory(
    directory: str | Path,
    *,
    root: str | None = None,
    live: bool = False,
    max_pages: int = 25,
) -> tuple[list[dict], dict]:
    """Crawl a local directory of HTML pages on one shared Chrome browser and synthesize cross-page transitions."""
    import stat

    if not isinstance(max_pages, int) or isinstance(max_pages, bool) or not (1 <= max_pages <= 100):
        raise ValueError("max_pages must be an integer between 1 and 100")
    raw = os.path.abspath(os.fspath(directory))
    if raw.startswith("\\\\") or raw.startswith("//"):
        raise ValueError("Use a local directory without network shares.")
    dir_path = Path(raw)
    if not dir_path.is_dir():
        raise ValueError(f"Directory not found: {directory}")
    for candidate in (dir_path, *dir_path.parents):
        try:
            info = os.lstat(candidate)
        except OSError:
            raise ValueError("Could not access directory.") from None
        if stat.S_ISLNK(info.st_mode) or getattr(info, "st_file_attributes", 0) & stat.FILE_ATTRIBUTE_REPARSE_POINT:
            raise ValueError("Use a local directory without links or junctions.")

    html_files: list[Path] = []
    for p in sorted(dir_path.rglob("*")):
        if len(html_files) >= max_pages:
            break
        if p.is_symlink() or not p.is_file():
            continue
        if p.suffix.lower() in (".html", ".htm"):
            html_files.append(p)
    if not html_files:
        raise ValueError(f"No .html or .htm files found under {directory}")

    # Prefer index.html as the initial state if present.
    html_files.sort(key=lambda p: (0 if p.relative_to(dir_path).as_posix() == "index.html" else 1, p.relative_to(dir_path).as_posix()))
    rel_map = {p: p.relative_to(dir_path).as_posix() for p in html_files}
    known_pages = set(rel_map.values())
    effective_root = os.path.abspath(root) if root is not None else str(dir_path)

    async def _crawl_async() -> tuple[list[dict], dict]:
        from playwright.async_api import async_playwright

        playwright = browser = None
        snapshots: list[dict] = []
        states: dict[str, dict] = {}
        try:
            playwright = await async_playwright().start()
            browser = await chrome.launch(playwright, offline=True)
            for p in html_files:
                rel = rel_map[p]
                sid = f"page:{rel}"
                snaps, _ = await _extract_async(
                    str(p),
                    root=effective_root,
                    live=live,
                    browser=browser,
                )
                snap = snaps[0]
                snap["state_id"] = sid
                snapshots.append(snap)
                states[sid] = {
                    "flags": _infer_flags(snap, dirty=False),
                    "unexpanded": True,
                    "path": rel,
                }
        finally:
            if browser is not None:
                try:
                    await asyncio.wait_for(browser.close(), timeout=15)
                except Exception:
                    pass
            if playwright is not None:
                try:
                    await asyncio.wait_for(playwright.stop(), timeout=15)
                except Exception:
                    pass

        transitions: list[dict] = []
        seen_nav: set[tuple[str, str, str]] = set()
        for snap in snapshots:
            src_sid = snap["state_id"]
            src_rel = src_sid.removeprefix("page:")
            for node in snap.get("nodes") or ():
                if node.get("kind") != "UIControl":
                    continue
                href = (node.get("affordance") or {}).get("target_href")
                dst_rel = _resolve_local_href(href, src_rel, known_pages) if href else None
                if not dst_rel or dst_rel == src_rel:
                    continue
                dst_sid = f"page:{dst_rel}"
                key = (src_sid, dst_sid, node["id"])
                if key in seen_nav:
                    continue
                seen_nav.add(key)
                transitions.append({
                    "id": f"tr:nav:{len(transitions) + 1}",
                    "from_state": src_sid,
                    "to_state": dst_sid,
                    "control_id": node["id"],
                    "action": "click",
                    "outcomes": [],
                    "observed_delta": {
                        "route_changed": True,
                        "dom_changed": True,
                        "aria_changed": True,
                    },
                    "provenance": "observed",
                })

        behavior = {
            "schema_version": "ui-behavior/1",
            "provenance": "observed",
            "initial_state_id": snapshots[0]["state_id"],
            "states": states,
            "outcomes": {},
            "transitions": transitions,
        }
        return snapshots, behavior

    chrome.wait_for_turn()
    return asyncio.run(_crawl_async())
