"""Chrome CDP 4-channel UI logic tree & live transition extractor (provenance: observed)."""
from __future__ import annotations

import asyncio
from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import time

import axcheck
import chrome
import live_probes
import livecheck
import pagecheck
import ui_model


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

_EXTRACT_TREE_JS = r"""async ({maxNodes, live, explore}) => {
  """ + live_probes._SEL_OF_JS + r"""
  const witness = (""" + pagecheck._REPAIR_WITNESS_JS + r""")();
  const evidence = [];
  const dom = live ? [] : null, aria = live ? [] : null;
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
    "SCRIPT", "STYLE", "NOSCRIPT", "TEMPLATE", "META", "LINK", "HEAD", "TITLE", "BR", "WBR", "IFRAME", "FRAME",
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

  function visibleTextOf(el, limit = 240) {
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
      return parts.join(" ").slice(0, limit);
    }
    return el.innerText.replace(/\s+/g, " ").trim().slice(0, limit);
  }

  function isVisible(el, st, checkAria = true) {
    if (!st) return false;
    if (st.display === "none" || st.visibility === "hidden" || st.visibility === "collapse") return false;
    if (parseFloat(st.opacity) === 0) return false;
    if (el.hidden || (checkAria && el.getAttribute("aria-hidden") === "true")) return false;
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

  const ambiguous = new Map();
  function cssSelector(el, control) {
    if (el.id) return "#" + CSS.escape(el.id);
    const tag = el.tagName.toLowerCase();
    const cls = (typeof el.className === "string" ? el.className.trim().split(/\s+/)[0] : "");
    const p = el.parentElement;
    if (!p) return tag;
    const short = cls ? tag + "." + CSS.escape(cls)
      : tag + ":nth-child(" + (Array.prototype.indexOf.call(p.children, el) + 1) + ")";
    if (!explore || !control || el.getRootNode() !== document) return short;
    // A short selector can match a different control or even a hidden sibling.
    // Preserve its tag/class guard, but give each probe one strict target.
    if (!ambiguous.has(short)) ambiguous.set(short, document.querySelectorAll(short).length > 1);
    return ambiguous.get(short) ? `${selOf(el)}:is(${short})` : short;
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
  const caveats = new Set();
  // Check the head and the portion beyond the node cap too. As in samplePage.scriptType,
  // data blocks such as JSON-LD are not omitted executable scripts.
  const scriptType = /^(?:module|(?:application|text)\/(?:x-)?(?:java|ecma)script|text\/(?:javascript1\.[0-5]|jscript|livescript))?$/i;
  const seenIds = new Set(), duplicateSelectors = new Set();
  function recordGaps(root) {
    // Count IDs even on hidden or unmodelled elements and beyond the tree cap.
    for (const el of root.querySelectorAll("[id]")) {
      const id = el.getAttribute("id");
      if (!id.trim() || seenIds.has(id)) duplicateSelectors.add("#" + CSS.escape(id));
      seenIds.add(id);
    }
    for (const el of root.querySelectorAll("script, link[rel~=stylesheet i]:not([disabled]), iframe, frame")) {
      if (el.localName === "script") {
        if (!live && scriptType.test((el.getAttribute("type") || "").trim())) caveats.add("scripts");
      } else if (el.localName === "link") {
        if (!el.sheet) caveats.add("styles");
      } else if (isVisible(el, getComputedStyle(el), false)) {
        // aria-hidden cannot conceal a painted frame. Never enter the subdocument.
        caveats.add("media");
      }
    }
  }
  recordGaps(document);
  let truncated = false;
  let activeModalId = null;

  const nodes = [];
  const elToId = new Map();
  const focusables = [];
  const pendingEdges = [];
  let slotStates;
  let nextIdx = 0;

  function emitNode(el, parentId, isRoot, parentInert = false, parentAriaDisabled = false) {
    const tag = (el.tagName || "").toUpperCase();
    if (SKIP_TAGS.has(tag)) return;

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
    const nativeModal = tag === "DIALOG" && el.open && el.matches(":modal");
    const isModal = el.getAttribute("aria-modal") === "true" || nativeModal;
    // Keep inherited evidence even across unmodelled wrappers and open shadow hosts.
    // A dialog opened with showModal escapes inherited inertness, not its own.
    const slot = slotStates?.get(el.assignedSlot);
    const inert = el.inert === true || ((slot?.inert ?? parentInert) && !nativeModal);
    const ariaDisabled = (slot?.ariaDisabled ?? parentAriaDisabled) || el.matches("[aria-disabled=true i]");
    // Shadow children are visited before the light children assigned to their slots.
    if (tag === "SLOT") (slotStates ??= new WeakMap()).set(el, {inert, ariaDisabled});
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
        // Exactly maxNodes plus non-emitting wrappers is still a complete tree.
        if (nodes.length >= maxNodes) {
          truncated = true;
          return;
        }
        const nid = "n" + (nextIdx++);
        const fpx = parseFloat(st.fontSize);
        const fwt = parseFloat(st.fontWeight);
        // :disabled includes fieldset inheritance and its first-legend exception.
        const disabled = el.matches(":disabled");
        const inactive = disabled || inert;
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
        // ARIA does not block focus. It also cannot tell us whether handlers block activation.
        const focusable = !inactive && vis && (nativeCtrl || tabIndex !== null);
        const tabStop = focusable && tabIndex !== null && tabIndex >= 0;
        const nodeRole = isRoot ? "document" : (hasCanvas ? (role === "img" ? "img" : "canvas") : (role || (kind === "UIContent" ? "text" : "region")));

        const record = {
          id: nid,
          kind,
          parent_id: isRoot ? null : parentId,
          order: nextIdx - 1,
          provenance: "observed",
          selector: cssSelector(el, kind === "UIControl"),
          semantics: {
            role: nodeRole,
            name,
            visible_text: (kind === "UIContent" && dText && el.children.length > 0 ? dText : visibleTextOf(el)).slice(0, 240),
            level: Number.isFinite(level) ? level : null,
            states: {
              disabled,
              inert,
              aria_disabled: ariaDisabled,
              expanded: isBoolState(el.getAttribute("aria-expanded")),
              pressed: el.getAttribute("aria-pressed") === "mixed" ? "mixed" : isBoolState(el.getAttribute("aria-pressed")),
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
            keyboard_activatable: inactive ? false : ariaDisabled ? null : nativeCtrl || (tabStop && (role === "button" || role === "link")),
            pointer_activatable: inactive ? false : ariaDisabled ? null : nativeCtrl || cursorPtr || hasOnclick,
            action_hint: actionHint,
            ...(targetHref ? { target_href: targetHref } : {}),
            ...(formActionAttr ? { form_action: formActionAttr, form_method: formMethod } : {}),
            ...(apiTarget ? { api_target: apiTarget } : {}),
          },
        };
        // Compare full text runs, not the clipped preview or repair-only identities.
        dom?.push([kind, nodeRole, name, vis ? dText : ""]);
        aria?.push([nodeRole, record.semantics.states, live]);
        // Live link comparisons need destination equality, not fragment contents.
        // Preserve a literal "#" so placeholder links remain distinguishable.
        if (dom && targetHref) {
          const hash = targetHref.indexOf("#");
          if (hash >= 0 && hash + 1 < targetHref.length) {
            evidence.push(witness.digest(targetHref.slice(hash)).then(value => {
              record.affordance.target_href = targetHref.slice(0, hash) + "#sha256:" + value;
            }));
          }
        }
        if (vis && !inactive && !ariaDisabled && (kind === "UIControl" || kind === "UIContent")) {
          const site = witness.identify(el, kind === "UIControl");
          if (site) {
            evidence.push(witness.digest(site.identity).then(value => record.dom_identity = value));
            if (site.key) evidence.push(witness.digest(site.key).then(value => record.dom_locator = value));
            if (site.unnamed) evidence.push(witness.digest(site.unnamed).then(value => record.dom_unnamed = value));
          }
        }
        nodes.push(record);
        elToId.set(el, nid);
        if (isModal && vis && activeModalId === null) activeModalId = nid;
        if (tabStop) {
          focusables.push({ nid, tabIndex, order: nextIdx - 1 });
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
      recordGaps(el.shadowRoot);
      for (const ch of el.shadowRoot.children) {
        emitNode(ch, currentParent, false, inert, ariaDisabled);
        if (truncated) return;
      }
    }
    for (const ch of el.children) {
      emitNode(ch, currentParent, false, inert, ariaDisabled);
      if (truncated) return;
    }
  }

  emitNode(document.documentElement, null, true);
  for (const node of nodes) {
    if (duplicateSelectors.has(node.selector)) node.ambiguous_id = true;
  }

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

  if (truncated) caveats.add("limit");
  const fonts = Object.getOwnPropertyDescriptor(Document.prototype, "fonts").get.call(document);
  if (fonts.status !== "loaded" || Array.from(fonts).some(font => font.status === "error")) caveats.add("fonts");
  let activeEl = document.activeElement;
  while (activeEl?.shadowRoot?.activeElement) activeEl = activeEl.shadowRoot.activeElement;
  const activeNodeId = activeEl && activeEl !== document.body ? (elToId.get(activeEl) || null) : null;
  const route = location.pathname + location.search;
  // Location.hash is empty both without a fragment and for a bare "#".
  const fragment = live && location.hash;
  const [domSig, ariaSig, fragmentSig] = await Promise.all([
    live ? witness.digest(JSON.stringify(dom)) : "",
    live ? witness.digest(JSON.stringify(aria)) : "",
    fragment ? witness.digest(fragment) : "",
    Promise.all(evidence),
  ]);

  return {
    viewport: { w: vpW, h: vpH, scale: window.devicePixelRatio || 1.0 },
    route,
    fragment_sig: fragmentSig,
    title: document.title || "",
    active_modal_id: activeModalId,
    active_node_id: activeNodeId,
    caveats: [...caveats],
    root_id: nodes.length ? nodes[0].id : "n0",
    nodes,
    edges,
    dom_sig: domSig,
    aria_sig: ariaSig,
  };
}"""


_INSTALL_LIVE_OBSERVER_JS = r"""(() => {
  if (window !== window.top || window.__dvLiveObserver) return;
  window.__dvLiveLog = [];
  const pushNode = el => {
    if (!el || el.nodeType !== 1) return;
    const role = (el.getAttribute("role") || "").toLowerCase();
    const live = (el.getAttribute("aria-live") || "").toLowerCase() || (role === "alert" ? "assertive" : (role === "status" || role === "log" ? "polite" : ""));
    if (!["assertive", "polite"].includes(live) || !el.isConnected ||
        el.closest('[aria-hidden="true" i]') || !el.checkVisibility({visibilityProperty: true})) return;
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
  mo.observe(document, { childList: true, characterData: true, subtree: true, attributes: true, attributeFilter: ["aria-live", "role", "hidden"] });
  window.addEventListener("click", event => {
    if (!event.isTrusted) return;
    const path = event.composedPath(), active = document.activeElement;
    mo.lastClick = {path, time: event.timeStamp};
    // Native activation may focus a control and then remove it within one step.
    mo.focusedTrigger = active !== document.body && active !== document.documentElement && path.includes(active);
  }, true);
  window.__dvLiveObserver = mo;
})()"""

_DRAIN_LIVE_OBSERVER_JS = r"""(() => {
  const items = window.__dvLiveLog, mo = window.__dvLiveObserver, active = document.activeElement;
  const focusedTrigger = mo.focusedTrigger;
  mo.focusedTrigger = false;
  window.__dvLiveLog = [];
  return {items, focusedTrigger, atRoot: !active || active === document.body || active === document.documentElement};
})()"""


def _control_sites(snapshot):
    for node in snapshot["nodes"]:
        if node["kind"] == "UIControl" and "dom_identity" in node:
            yield node["dom_identity"], node.get("dom_unnamed")


_StateSig = tuple[tuple[str, str], str, str, str | None]
_Capture = tuple[dict, _StateSig, str | None]


def _state_sig(raw: dict) -> _StateSig:
    route = raw.get("route", ""), raw.get("fragment_sig", "")
    return route, raw.get("dom_sig", ""), raw.get("aria_sig", ""), raw.get("active_modal_id")


def _snapshot_from_raw(raw: dict, state_id: str, *, ax_summary: dict | None = None, gaps=()) -> _Capture:
    caveats = set(gaps).union(raw.get("caveats") or ())
    if ax_summary is not None and not axcheck.tree_available(ax_summary):
        caveats.add(axcheck.AX_GAP["audit"])
    canonical = {
        "schema_version": "ui-snapshot/1",
        "state_id": state_id,
        "framework": "web-dom",
        "provenance": "observed",
        "viewport": raw.get("viewport"),
        "route": raw.get("route", ""),
        "title": raw.get("title", ""),
        "active_modal_id": raw.get("active_modal_id"),
        "control_digest": pagecheck._control_digest(_control_sites(raw)),
        "caveats": sorted(caveats),
        "root_id": raw["root_id"],
        "nodes": raw["nodes"],
        "edges": raw["edges"],
    }
    if ax_summary is not None:
        canonical["ax_summary"] = ax_summary
    digest = hashlib.sha256(json.dumps(canonical, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()
    canonical["capture_digest"] = f"sha256:{digest}"
    return canonical, _state_sig(raw), raw.get("active_node_id")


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


def _candidate_controls(snap: dict, *, allow_destructive: bool = False) -> tuple[list[tuple[str, str]], list[str], bool]:
    """Return safe probes, destructive skips and whether they cover all visible enabled controls."""
    candidates: list[tuple[str, str]] = []
    skipped_destructive: list[str] = []
    complete = True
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
        if states.get("hidden") is True or ui_model._inactive(states):
            continue
        if states.get("aria_disabled") is True:
            # Don't click a declared unavailable action or infer a dead end from skipping it.
            complete = False
            continue
        role = (sem.get("role") or "").lower()
        if len(candidates) >= _MAX_CANDIDATES_PER_STATE:
            complete = False
            break
        sel = node.get("selector")
        if role not in _EXPLORE_ROLES or not isinstance(sel, str) or not sel.strip() or sel in seen_sels:
            complete = False
            continue
        label_blob = " ".join(part for part in (sem.get("name"), sem.get("visible_text"), sel) if part)
        if not allow_destructive and _DESTRUCTIVE_RE.search(label_blob):
            skipped_destructive.append(sel)
            complete = False
            continue
        seen_sels.add(sel)
        candidates.append((node["id"], sel))
    return candidates, skipped_destructive, complete


def _same_source(expected: _Capture, actual: _Capture) -> bool:
    saved, state, focus = expected
    fresh, observed, active = actual
    if state != observed or focus != active or saved["caveats"] != fresh["caveats"]:
        return False
    # A selector can now address a different action with the same label.
    # Check the ordered bindings separately from application state identity.
    return all(
        old["selector"] == new["selector"] and old.get("dom_identity") == new.get("dom_identity")
        for old, new in zip(saved["nodes"], fresh["nodes"]) if old["kind"] == "UIControl"
    )


async def _extract_async(
    target: str,
    *,
    root: str | None = None,
    live: bool = False,
    touch: bool = False,
    steps: list[dict] | tuple[dict, ...] = (),
    explore: bool = False,
    max_states: int = 8,
    allow_destructive: bool = False,
    initial_state_id: str = "state:initial",
    browser=None,
) -> tuple[list[dict], dict | None]:
    from playwright.async_api import Error, async_playwright

    if live:
        url, folder, base = livecheck._open_live(target, root=root)
        if explore and folder is None:
            raise ValueError(
                "Autonomous exploration requires a sandboxed local HTML file. "
                "For a live server, including localhost, use explicit steps without exploration."
            )
        offline = folder is not None
    else:
        source = pagecheck._source(target, root=root)
        url = source[0]
        # Even for an HTTPS source, only the bounded reader can contact the site.
        offline = True

    playwright = context = None
    owns_browser = browser is None
    try:
        if owns_browser:
            playwright = await async_playwright().start()
            try:
                browser = await chrome.launch(playwright, offline=offline)
            except Error:
                raise ValueError("Google Chrome didn't start, so nothing was extracted.") from None
        context = await browser.new_context(
            viewport={"width": 1280, "height": 800},
            java_script_enabled=bool(live),
            offline=offline,
            has_touch=touch,
            accept_downloads=False,
            service_workers="block",
        )
        if live:
            origin = await livecheck._route_live(context, url, folder, base)
        else:
            static_capture = pagecheck._StaticCapture(source)
            await context.route("**/*", static_capture.serve)

        page = await context.new_page()
        send = (await context.new_cdp_session(page)).send
        if live:
            live_capture = livecheck._LiveCapture(page, origin)
            if steps or explore:
                # Install before any script runs, including on a replacement document.
                await page.add_init_script(_INSTALL_LIVE_OBSERVER_JS)
            await livecheck._visit_live(page, url, capture=live_capture)
        else:
            page.on("requestfailed", static_capture.failed)
            await page.goto(url, wait_until="load", timeout=30_000)
            # Layout can start a font request after the load event.
            try:
                await asyncio.wait_for(page.evaluate(
                    """() => Object.getOwnPropertyDescriptor(Document.prototype, "fonts")
                        .get.call(document).ready.then(() => true)"""
                ), timeout=20)
            except asyncio.TimeoutError:
                static_capture.gaps.add("fonts")

        async def capture(state_id: str) -> _Capture:
            raw = await page.evaluate(_EXTRACT_TREE_JS, {"maxNodes": _MAX_NODES, "live": live, "explore": explore})
            ax_data = await axcheck.inspect_ax_tree(send)
            if live:
                live_capture.check_document()
                gaps = live_capture.gaps()
            else:
                gaps = static_capture.gaps
            return _snapshot_from_raw(raw, state_id, ax_summary=ax_data, gaps=gaps)

        current = await capture(initial_state_id)
        snapshots = [current[0]]
        if not live:
            return snapshots, None

        states = {initial_state_id: {"flags": _infer_flags(current[0])}}
        transitions = []
        dirty = False

        async def observe_step(src, step, sid, tid, ctrl_id, *, timeout=10_000):
            before, (prev_route, prev_dom, prev_aria, _), prev_focus = src
            await page.evaluate(_DRAIN_LIVE_OBSERVER_JS)
            document = live_capture._main
            t0 = time.monotonic()
            actions = await livecheck._run_step(page, step, timeout=timeout, capture=live_capture, send=send)
            observed = await page.evaluate(_DRAIN_LIVE_OBSERVER_JS)
            latency_ms = round((time.monotonic() - t0) * 1000, 1)
            dest = await capture(sid)
            _, (route, dom_sig, aria_sig, _), focus = dest
            delta = {
                "route_changed": route != prev_route,
                "document_changed": document != live_capture._main,
                "dom_changed": dom_sig != prev_dom,
                "aria_changed": aria_sig != prev_aria,
                "focus_before": prev_focus,
                "focus_after": focus,
                "focus_at_root": observed["atRoot"],
                "live_announcements": observed["items"],
            }
            if observed.get("focusedTrigger") and ctrl_id and "click" in step:
                delta["focus_at_activation"] = ctrl_id
            # The graph's action/control identify the trigger in the source
            # snapshot. Keep subsequent actions without exposing filled values.
            if len(actions) > 1:
                delta["actions"] = actions
            if live_capture.outcome is not None:
                delta["outcome"] = live_capture.outcome
            return dest, {
                "id": tid, "from_state": before["state_id"], "to_state": sid,
                "control_id": ctrl_id, "action": actions[0] if actions else "system",
                "latency_ms": latency_ms, "outcomes": [], "observed_delta": delta,
                "provenance": "observed",
            }

        scripted_sources = []
        for idx, step in enumerate(steps, 1):
            if explore:
                scripted_sources.append((current, step))
            sid = f"state:{step['name']}"
            if sid in states:
                sid = f"{sid}-{idx}"
            ctrl_id = _node_by_selector(current[0], step.get("click") or step.get("fill"))
            current, transition = await observe_step(current, step, sid, f"tr:{idx}:{step['name']}", ctrl_id)
            dirty = dirty or "fill" in step
            snapshots.append(current[0])
            states[sid] = {"flags": _infer_flags(current[0], dirty=dirty)}
            transitions.append(transition)

        behavior = {
            "schema_version": "ui-behavior/1",
            "provenance": "observed",
            "initial_state_id": initial_state_id,
            "states": states,
            "outcomes": {},
            "transitions": transitions,
        }

        expanded_states: set[str] = set()
        if explore:
            cur_sid = current[0]["state_id"]
            # Preserve different coverage of otherwise identical trees without
            # expanding the same controls again just because an input went missing.
            tree_states = {current[1]: {tuple(current[0]["caveats"]): cur_sid}}
            captures = {cur_sid: current}
            replay_of: dict[str, list[tuple[str, str]]] = {cur_sid: []}
            queue: deque[str] = deque([cur_sid])
            probed_controls: set[str] = set()
            skipped_destructive_all: list[str] = []
            seen_skipped: set[str] = set()

            async def can_probe(sel: str) -> bool:
                # Check the actual destination, including <base> and links changed
                # since capture. Do not click an off-sandbox link even if it has
                # a handler that would cancel navigation.
                live_capture.check_document()
                return await page.locator(sel).evaluate("""async (el, base) => {
                    // Replay and the next independent action are not a double
                    // click (state-duplicate-submission, double-click-time).
                    const last = window.__dvLiveObserver.lastClick;
                    if (last?.path.includes(el)) {
                        const remaining = 500 - (performance.now() - last.time);
                        if (remaining > 0) await new Promise(r => setTimeout(r, Math.ceil(remaining)));
                    }
                    if (!el.isConnected || (""" + livecheck._UNAVAILABLE_JS + """)(el)) return false;
                    const link = el.closest('a[href], area[href]');
                    return !link || (typeof link.href === 'string' && link.href.startsWith(base));
                }""", base, timeout=3_000)

            async def restored(saved: _Capture) -> bool:
                return _same_source(saved, await capture(saved[0]["state_id"]))

            async def ensure_state(want_sid: str) -> bool:
                nonlocal cur_sid
                if cur_sid == want_sid:
                    return True
                cur_sid = None
                try:
                    await livecheck._visit_live(page, url, capture=live_capture)
                    for saved, step in scripted_sources:
                        if not await restored(saved):
                            return False
                        await livecheck._run_step(page, step, capture=live_capture)
                except Error:
                    return False
                # Bad starting documents and explicit steps above are fatal.
                # Only the autonomous path can be abandoned as unexpanded.
                try:
                    # Check every source, not just the destination: a stale
                    # intermediate click could itself perform the wrong action.
                    for replay_sid, sel in replay_of[want_sid]:
                        if not await restored(captures[replay_sid]) or not await can_probe(sel):
                            return False
                        await livecheck._run_step(page, {"click": sel}, timeout=3_000, capture=live_capture)
                    if not await restored(captures[want_sid]):
                        return False
                except (Error, livecheck._NavigationError):
                    return False
                cur_sid = want_sid
                return True

            while queue and len(states) < max_states:
                src_sid = queue.popleft()
                src = captures[src_sid]
                candidates, skipped, completed = _candidate_controls(src[0], allow_destructive=allow_destructive)
                for ssel in skipped:
                    if ssel not in seen_skipped:
                        seen_skipped.add(ssel)
                        skipped_destructive_all.append(ssel)
                for ctrl_id, sel in candidates:
                    if len(states) >= max_states:
                        completed = False
                        break
                    if not await ensure_state(src_sid):
                        completed = False
                        break
                    sid = f"state:explore-{len(states)}"
                    try:
                        if not await can_probe(sel):
                            completed = False
                            continue
                        post, transition = await observe_step(
                            src, {"click": sel}, sid, f"tr:explore:{len(transitions) + 1}", ctrl_id, timeout=3_000,
                        )
                    except (Error, livecheck._NavigationError):
                        # Never sample the failed destination or act on it. The
                        # next candidate must restore and replay its source.
                        cur_sid = None
                        completed = False
                        continue
                    probed_controls.add(f"{src_sid}::{ctrl_id}")
                    variants = tree_states.setdefault(post[1], {})
                    coverage = tuple(post[0]["caveats"])
                    if coverage in variants:
                        cur_sid = transition["to_state"] = variants[coverage]
                        # Focus or locator drift alone doesn't create a state,
                        # but this document isn't a safe substitute for the source.
                        if cur_sid in captures and not _same_source(captures[cur_sid], post):
                            cur_sid = None
                    else:
                        cur_sid = variants[coverage] = sid
                        snapshots.append(post[0])
                        states[sid] = {"flags": _infer_flags(post[0], dirty=dirty)}
                        if len(variants) == 1 and len(states) < max_states:
                            captures[sid] = post
                            replay_of[sid] = [*replay_of[src_sid], (src_sid, sel)]
                            queue.append(sid)
                    transitions.append(transition)
                if completed:
                    expanded_states.add(src_sid)

            if probed_controls:
                behavior["probed_controls"] = sorted(probed_controls)
            if skipped_destructive_all:
                behavior["skipped_destructive"] = skipped_destructive_all

        # The end of a scripted trace is not evidence that no next action exists.
        for sid, state in states.items():
            if sid not in expanded_states:
                state["unexpanded"] = True
        return snapshots, behavior
    except Error:
        raise ValueError("Chrome stopped before the UI tree extraction finished.") from None
    finally:
        await chrome.close_async(
            browser if owns_browser else None,
            playwright if owns_browser else None,
            context=context,
        )


def extract_ui(
    target: str,
    *,
    root: str | None = None,
    live: bool = False,
    touch: bool = False,
    steps_path: str | Path | None = None,
    steps: list[dict] | tuple[dict, ...] = (),
    explore: bool = False,
    max_states: int = 8,
    allow_destructive: bool = False,
) -> tuple[list[dict], dict | None]:
    """Extract observed 4-channel UISnapshot(s) and optional BehaviorGraph via Chrome CDP."""
    if steps_path and steps:
        raise ValueError("Provide steps or steps_path, not both.")
    if (steps_path or steps) and not live:
        raise ValueError("steps_path requires live=True" if steps_path else "steps require live=True")
    if explore and not live:
        raise ValueError("explore requires live=True")
    if not isinstance(max_states, int) or isinstance(max_states, bool) or not (1 <= max_states <= _MAX_EXPLORE_STATES):
        raise ValueError(f"max_states must be an integer between 1 and {_MAX_EXPLORE_STATES}")
    if steps_path:
        steps = livecheck.load_steps(steps_path)
    try:
        with chrome.wait_for_turn():
            return asyncio.run(asyncio.wait_for(
                _extract_async(
                    os.fspath(target),
                    root=root and os.fspath(root),
                    live=live,
                    touch=touch,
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
                    initial_state_id=sid,
                    browser=browser,
                )
                snap = snaps[0]
                snapshots.append(snap)
                states[sid] = {
                    "flags": _infer_flags(snap, dirty=False),
                    "unexpanded": True,
                    "path": rel,
                }
        finally:
            await chrome.close_async(browser, playwright)

        transitions: list[dict] = []
        seen_nav: set[tuple[str, str, str]] = set()
        for snap in snapshots:
            src_sid = snap["state_id"]
            src_rel = src_sid.removeprefix("page:")
            for node in snap.get("nodes") or ():
                if node.get("kind") != "UIControl":
                    continue
                control_states = (node.get("semantics") or {}).get("states") or {}
                if control_states.get("hidden") or ui_model._unavailable(control_states):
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

    with chrome.wait_for_turn():
        return asyncio.run(_crawl_async())
