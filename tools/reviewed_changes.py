"""Compile one checked-in review proposal for an isolated autofix measurement."""
from __future__ import annotations

import json
import re
from typing import Any


_ATTRIBUTE = re.compile(r"aria-[a-z][a-z0-9-]*|title|alt|lang|role|tabindex|for|id|type|href|autocomplete")
_REMOVE_ONLY = {"onclick", "src"}

# Resolve the entire group before writing: a changed id must not retarget a later edit.
_APPLY_EDITS = r"""(edits => {
    const targets = [];
    const links = new Map();
    const dummy = /^https?:\/\/(?:via\.placeholder\.com|placehold\.co|placehold\.it|dummyimage\.com|(?:www\.)?placeholder\.com|loremflickr\.com|picsum\.photos)\//i;
    for (const edit of edits) {
        let nodes;
        try {
            nodes = document.querySelectorAll(edit.selector);
        } catch (error) {
            if (error.name !== 'SyntaxError') throw error;
            return {lost: true};
        }
        if (!nodes.length) return {lost: true};
        const autocomplete = edit.set?.autocomplete !== undefined || edit.remove?.includes('autocomplete');
        for (const node of nodes) {
            if (node.localName === 'script' || node.localName === 'style' ||
                ('text' in edit && node.childElementCount)) return {lost: true};
            if ('leading_text' in edit && (node.firstChild?.nodeType !== Node.TEXT_NODE ||
                !node.firstChild.data.trim())) return {lost: true};
            if (autocomplete && !node.matches('input,select,textarea,form')) return {lost: true};
            if (edit.remove?.includes('src') && (node.localName !== 'img' || !dummy.test(node.src)))
                return {lost: true};
            if (edit.tag) {
                if (!node.matches('div,button') || links.has(node)) return {lost: true};
                links.set(node, document.createElement('a'));
            }
        }
        targets.push(nodes);
    }
    for (const [node, link] of links) {
        for (const name of ['id', 'class']) {
            if (node.hasAttribute(name)) link.setAttribute(name, node.getAttribute(name));
        }
        while (node.firstChild) link.appendChild(node.firstChild);
        node.replaceWith(link);
    }
    for (const [index, edit] of edits.entries()) {
        const attributes = Object.entries(edit.set || {});
        for (const target of targets[index]) {
            const node = links.get(target) || target;
            for (const [name, value] of attributes) node.setAttribute(name, value);
            if (edit.remove) for (const name of edit.remove) node.removeAttribute(name);
            if ('text' in edit) node.textContent = edit.text;
            if ('leading_text' in edit) node.firstChild.data = edit.leading_text;
        }
    }
    // Another edit in this group can add or rename the destination.
    for (const edit of edits) {
        if (!edit.set?.href) continue;
        const id = CSS.escape(edit.set.href.slice(1));
        if (document.querySelectorAll('#' + id).length !== 1) return {lost: true};
    }
    return {};
})"""


# Run in the same isolated world as the edits. A selector in an audit record
# doesn't constrain a stylesheet: combinators, inheritance and variables can
# reach other controls, including ones absent from the measured text runs.
_GUARD = r"""((apply, css, protectedSites, selector, sites) => {
    let matched;
    if (selector) {
        let scope;
        try {
            scope = Array.from(document.querySelectorAll(selector));
        } catch (error) {
            if (error.name !== 'SyntaxError') throw error;
            return {lost: true};
        }
        if (!scope.length) return {lost: true};
        matched = sites.filter(path => {
            if (path === 'document') return true;
            const el = document.querySelector(path);
            return el && scope.some(node => node.contains(el) || el.contains(node));
        });
        if (!matched.length) return {stale: true};
    }
    // :disabled includes the fieldset rules, including the first legend
    // exception. ARIA is protected because its operability is *unknown*.
    const roots = new Set(document.querySelectorAll(':disabled:not(fieldset), [inert]'));
    const control = 'a[href],button,input,select,textarea,summary,[role],[tabindex]';
    for (const node of document.querySelectorAll(control)) {
        if (node.closest('[aria-disabled="true" i]')) roots.add(node);
    }
    for (const field of roots) {
        for (const label of field.labels || []) roots.add(label);
        for (const id of (field.getAttribute('aria-labelledby') || '').split(/\s+/)) {
            const label = id && document.getElementById(id);
            if (label) roots.add(label);
        }
    }
    for (const path of protectedSites) {
        const node = document.querySelector(path);
        if (!node) return {lost: true};
        roots.add(node);
    }
    const guarded = new Set(roots);
    for (const root of roots) {
        for (const child of root.querySelectorAll('*')) guarded.add(child);
    }
    const appearance = node => {
        const s = getComputedStyle(node);
        return [s.color, s.webkitTextFillColor, s.textShadow, s.textDecoration, s.font,
                s.background, s.opacity, s.visibility, s.display, s.pointerEvents, s.filter,
                s.transform, s.border, s.padding, s.width, s.height, s.position].join('|');
    };
    const before = new Map();
    for (const node of guarded) before.set(node, appearance(node));
    const markup = new Map();
    for (const root of roots) markup.set(root, root.outerHTML);
    const result = apply();
    if (result.lost || result.collision) return result;
    if (css) {
        const style = document.createElement('style');
        style.setAttribute('data-dv-autofix', '1');
        style.textContent = css;
        (document.head || document.documentElement).appendChild(style);
    }
    // Only static preview worlds provide this hook, never scripted replays.
    if (typeof finishPreviewTransitions === 'function') finishPreviewTransitions();
    for (const [node, html] of markup) {
        if (!node.isConnected || node.outerHTML !== html) return {protected: true};
    }
    for (const [node, original] of before) {
        if (original !== appearance(node)) return {protected: true};
    }
    if (matched) result.matched = matched;
    return result;
})"""


def guarded_step(css: str, js: str, protected: set[str], *, selector: str | None, sites: list[str]) -> str:
    """Measure both parts atomically, retaining the pre-edit selector matches."""
    data = ", ".join(json.dumps(value) for value in (css, sorted(protected), selector, sites))
    return f"{_GUARD}(() => ({js or '{}'}), {data})"


def _required(record: dict, key: str, where: str) -> str:
    value = record.get(key)
    if not isinstance(value, str) or not value.strip():
        raise ValueError(f"{where}.{key} must be a nonempty string")
    return value


def _validate_edit(edit: dict, where: str) -> None:
    if not isinstance(edit, dict):
        raise ValueError(f"{where} must be a mapping")
    if unknown := edit.keys() - {"selector", "set", "remove", "text", "leading_text", "tag"}:
        raise ValueError(f"{where} has unknown fields: {unknown}")
    _required(edit, "selector", where)
    attributes = edit.get("set", {})
    remove = edit.get("remove", [])
    if not isinstance(attributes, dict) or not isinstance(remove, list):
        raise ValueError(f"{where}.set must be a mapping and .remove must be a list")
    if "tag" in edit and (edit["tag"] != "a" or "href" not in attributes):
        raise ValueError(f"{where}.tag only supports 'a' with a local set.href")
    if "text" in edit and "leading_text" in edit:
        raise ValueError(f"{where} cannot replace both text and leading_text")
    if "text" in edit:
        _required(edit, "text", where)
    elif "leading_text" in edit:
        _required(edit, "leading_text", where)
    elif not attributes and not remove:
        raise ValueError(f"{where} needs attributes to set or remove, or replacement text")
    for name in remove:
        if not isinstance(name, str) or not (_ATTRIBUTE.fullmatch(name) or name in _REMOVE_ONLY):
            raise ValueError(f"{where} cannot remove attribute {name!r}")
    for name, value in attributes.items():
        if not isinstance(name, str) or not _ATTRIBUTE.fullmatch(name):
            raise ValueError(f"{where} cannot set attribute {name!r}")
        if not isinstance(value, str):
            raise ValueError(f"{where}.set.{name} must be a string")
        if name in ("aria-disabled", "aria-hidden") and value.strip().lower() == "true":
            raise ValueError(f"{where} cannot suppress findings by setting {name} to true")
        if name == "href" and not re.fullmatch(r"#\S+", value):
            raise ValueError(f"{where}.set.href must be a local fragment such as #main")
        if name in remove:
            raise ValueError(f"{where} cannot both set and remove {name!r}")


def compile_group(group: dict[str, Any]) -> tuple[str, str, list[dict[str, Any]]]:
    """Return trusted CSS, a fixed DOM operation over JSON data, and its audit record."""
    if not isinstance(group, dict):
        raise ValueError("proposal must be a mapping")
    if unknown := group.keys() - {"rule", "selector", "detail", "css", "edits"}:
        raise ValueError(f"proposal has unknown fields: {unknown}")
    rule = _required(group, "rule", "proposal")
    selector = _required(group, "selector", "proposal")
    detail = _required(group, "detail", "proposal")
    css = _required(group, "css", rule) if "css" in group else ""
    edits = group.get("edits", [])
    if not isinstance(edits, list):
        raise ValueError(f"{rule}.edits must be a list")
    if not css and not edits:
        raise ValueError(f"{rule} needs CSS or at least one edit")
    for index, edit in enumerate(edits):
        _validate_edit(edit, f"{rule}.edits[{index}]")

    action: dict[str, Any] = {
        "rule": rule, "selector": selector, "source": "llm",
        "action": "HTML" if edits else "CSS", "detail": "LLM: " + detail,
    }
    js = ""
    if css:
        action["css"] = css
    if edits:
        action["edits"] = edits
        data = json.dumps(edits).replace("<", r"\u003c")
        js = f"{_APPLY_EDITS}({data})"
    return css, js, [action]
