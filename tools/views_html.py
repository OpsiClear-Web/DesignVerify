"""HTML directory, references, Lean, constitution, and inline SVG renderers (extracted from build.py)."""
from __future__ import annotations

from collections import Counter, defaultdict
from html import escape
import json
import re
from urllib.parse import quote

from catalog import ROOT, adopted
from decisions import PRIORITIES, look_groups, look_switch, scope_label
from livecheck import automation_sets
from policy import LIMITS, render
from rulebook import (
    AXIOMS, EVIDENCE_KINDS, GENERIC_TRACE_VIAS, INFERENCE_CALCULI, PROOF_CEILINGS,
    TIERS, VERIFICATION_CALCULI, automated_by, proof_ceiling,
    verification_calculus,
)
from ui_model import UI_MODEL_RULES


PAGECHECK_FAIL_RULES = frozenset({
    "color-contrast",
    "color-not-alone",
    "shape-text-alternatives",
    "state-accessible-names",
    "state-bypass-blocks",
    "state-dead-controls",
    "state-forms",
    "state-orientation",
    "state-platform-conventions",
    "state-scrollable-region-keyboard",
    "state-semantic-structure",
    "time-limits",
    "type-language",
})


GITHUB_LEAN_URL = "https://github.com/OpsiClear-Web/DesignVerify/blob/main/DesignVerify.lean"


EXAMPLE_DOMAINS = {"ehr": "Medical EHR", "rail": "Rail", "shop": "Online shop", "studio": "Audio studio"}


TOPIC_SHORT_LABELS = {
    "safety": "Safety",
    "access": "Accessibility",
    "task": "Tasks",
    "clarity": "Clarity",
    "consistency": "Consistency",
    "expression": "Visual & looks",
}


RULE_TOPICS = {
    "safety": "Mistakes here can cost someone money, data or privacy.",
    "access": "Some people can’t see, hear or operate the screen as designed.",
    "task": "People know what they want to do but can’t get it done.",
    "clarity": "Everything is there, but people can’t tell what matters.",
    "consistency": "It works, but people have to relearn it on every screen.",
    "expression": "Check shared system tokens and whether the page matches any look it claims.",
}


OBLIGATIONS = {"must": "Required", "should": "Recommended"}


RULE_LABELS = ("Beside a rule, “House rule” means it’s our own, with no outside source, and “Derivation” that it follows from "
               "stated assumptions. The rest says which designs it’s for: “Style: utility” means a dense working tool, "
               "and “Feature: graph” a diagram of linked boxes.")


LOOK_DRAWINGS = {
    "glass": '<circle class="mid" cx="17" cy="14" r="11"/><path class="mid" d="M30 40 46 18l12 22z"/>'
             '<rect class="pane" x="10" y="11" width="39" height="21" rx="3"/><path class="line" d="M16 18h20M16 24h12"/>',
    "monochrome": '<path class="pale" d="M0 0h15v40H0z"/><path class="mid" d="M15 0h15v40H15z"/>'
                  '<path class="deep" d="M30 0h15v40H30z"/><path class="ink" d="M45 0h15v40H45z"/>',
    "dark": '<path class="ink" d="M0 0h60v40H0z"/><circle class="paper" cx="13" cy="14" r="6"/>'
            '<path class="paper" d="M26 10h26v2H26zM26 16h16v2H26z"/><rect class="paper" x="7" y="27" width="22" height="7" rx="1"/>',
    "soft": '<path class="tint" d="M0 0h60v40H0z"/><rect class="mid" x="13" y="13" width="40" height="20" rx="10"/>'
            '<rect class="paper" x="7" y="7" width="40" height="20" rx="10"/><rect class="tint" x="10" y="10" width="40" height="20" rx="10"/>',
    "minimal": '<path class="ink" d="M7 15h22v2H7z"/><rect class="ink" x="7" y="24" width="14" height="6" rx="1"/>',
    "flat": '<rect class="ink" x="10" y="10" width="40" height="20" rx="10"/>',
    "grid": '<path class="pale" d="M6 6h13v28H6zM23.5 6h13v28h-13zM41 6h13v28H41z"/>'
            '<path class="ink" d="M6 6h30.5v12H6zM41 22h13v12H41z"/>',
    "dense": "".join(f'<path class="ink" d="M6 {y}h12v1.5H6zM22 {y}h12v1.5H22zM38 {y}h16v1.5H38z"/>' for y in range(6, 34, 5)),
}


NO_LOOK_AUDIT = ("Brutalist, editorial, skeuomorphic, maximalist, high-contrast, gradient-heavy and duotone designs have no audit "
                 "of their own: we found no reliable test for the claim, or no failure that general rules miss.")


PRODUCT_CASES = {
    "ehr": (0, "Two patients share one name. You’re recording a call to one of them, "
               "so check more than the name before you save the note.",
            "The open chart belongs to a different Mira Bell."),
    "rail": (0, "The signal drops while you book seats 8A and 8B. Keep the pair, check it again, then pay once.",
             "Nothing was sent, so neither seat is held."),
    "shop": (1, "You pay $48, but no reply arrives. Find out whether it went through without paying twice.",
             "Nobody can say yet whether the $48 was charged."),
    "studio": (1, "One of two exports fails: the full mix stops when its reverb won’t load. "
                  "Finish it without redoing the dry vocal.",
               "The full mix was never written. The dry vocal is safe. “Hall send” is the level going to the reverb."),
}


SCREEN_TOPICS = {
    "economy": ("Visual economy", ("space-common-region", "shape-single-divider")),
    "hierarchy": ("Hierarchy", ("time-first-glance", "state-primary-actions")),
    "unity": ("Unity", ("space-common-region", "type-role-count")),
    "semantics": ("Semantic consistency", ("state-primary-actions", "shape-signifiers")),
    "variation": ("Controlled variation", ("space-responsive-priority", "state-primary-actions")),
    "restraint": ("Restraint", ("color-accent-budget", "time-choreography")),
    "density": ("Information density", ("space-balance", "space-alignment-axes")),
    "comparison": ("Comparison integrity", ("space-alignment-axes", "time-first-glance")),
}


def _example_anchor(domain, key, variant=None):
    anchor = key if domain == "rail" else f"{domain}-{key}"
    return escape(f"{anchor}--{variant}" if variant else anchor)


def _reference_link(kind, key, label, *, local=False):
    if local:
        return f'<a href="#{kind}-{quote(key, safe="")}">{escape(label)}</a>'
    page = "lean.html" if kind == "lean" else "references.html"
    return f'<a href="{page}#{kind}-{quote(key, safe="")}">{escape(label)}</a>'


def _reference(kind, key, label, title, parts, *, data_kind=None):
    kind_attr = f' data-kind="{escape(data_kind or kind)}"'
    return (f'<article class="reference"{kind_attr}>\n<span class="kicker site-kicker">{label}</span>\n'
            f'<h2 id="{kind}-{escape(key)}" tabindex="-1">{escape(title)}</h2>\n'
            + "\n".join(parts) + "\n</article>")


def _source_name(source):
    """A source by name: its citation as far as the first link's words, or all of it if nothing is linked."""
    found = re.match(r"([^\[]*)\[([^\[\]]+)\]\(", source["cite"])
    return found[1] + found[2] if found else source["cite"]


def _example_citations(sources, label, *, local=False):
    links = [_reference_link("evidence", source["id"], _source_name(source), local=local) + (" (verify)" if "verify" in source else "")
             for source in sources]
    rows = "\n".join(f"<li>{link}</li>" for link in links)
    return f"<p><strong>{label}:</strong></p>\n<ul>\n{rows}\n</ul>"


def _example_source(ref, source):
    # Link only the catalogue's HTTPS citations. Allow balanced parentheses in DOI paths.
    char = r"(?:[a-zA-Z0-9._~:/?#@!$*+,;=%-]|&amp;)"
    cite = re.sub(
        r"(?<![!\\])\[([^\s\[\]][^\[\]\r\n]*)\]\((https://(?:[a-zA-Z0-9-]+\.)+[a-zA-Z]{2,}"
        rf"(?:[/?#](?:{char}|\({char}*\))*)?)\)",
        r'<a href="\2" rel="noreferrer">\1</a>', escape(source["cite"]))
    parts = [f'<p class="site-lead">{escape(source["claim"])}</p>']
    if "verify" in source:
        parts.append(f'<p><strong>Verify (not counted as support):</strong> {escape(source["verify"])}</p>')
    if "scope" in source:
        parts.append(f'<p><strong>Limits:</strong> {escape(source["scope"])}</p>')
    parts.append(f'<p><strong>Source:</strong> <span class="citation">{cite}</span></p>')
    return _reference("evidence", ref, EVIDENCE_KINDS[source["kind"]], _source_name(source), parts,
                      data_kind=source["kind"])


def _example_references(checks, principles, evidence, *, local=True):
    for key, check in checks.items():
        parts = [f'<p class="site-lead">{escape(check["definition"])}</p>']
        if check.get("evidence"):
            parts.append(_example_citations((evidence[ref] for ref in check["evidence"]), "Check sources", local=local))
            parts.append("<p>These sources inform the check, not the rule’s basis.</p>")
        yield _reference("check", key, "Check method", check["name"], parts, data_kind="check")
    for key, principle in principles.items():
        parts = [f'<p class="site-lead">{escape(principle["definition"])}</p>']
        if "review" in principle:
            parts.append(f'<p><strong>Review:</strong> {escape(principle["review"])}</p>')
        else:
            m = principle["measure"]
            target = "None" if m["threshold"] is None else str(m["threshold"])
            if "threshold_basis" in m:
                target += ". " + escape(m["threshold_basis"])
            parts.extend((
                f'<p><strong>Diagnostic ({escape(m["grade"])}):</strong> {escape(m["name"])}. {escape(m["formula"])}</p>',
                f'<p><strong>Statistic:</strong> {escape(m["statistic"])} · <strong>Input:</strong> {escape(m["input"])}</p>',
                f'<p><strong>Assumptions:</strong> {escape(m["assumes"])}</p>',
                f'<p><strong>Local target:</strong> {target}</p>',
                f'<p><strong>Limits:</strong> {escape(m["limits"])}</p>',
            ))
            if m.get("evidence"):
                parts.append(_example_citations((evidence[ref] for ref in m["evidence"]), "Diagnostic sources", local=local))
                parts.append("<p>These sources inform the diagnostic, not the rule’s basis.</p>")
        yield _reference("principle", key, "Principle", principle["name"], parts, data_kind="principle")
    for ref, source in evidence.items():
        yield _example_source(ref, source)


def _level(entry):
    """In the reader's words. A rule with no outside source says what it rests on instead."""
    own = entry["basis"].removesuffix(" + Local choice")
    return OBLIGATIONS[entry["level"]] + (f" · {own}" if own in ("House rule", "Derivation") else "")


def _scoped_level(entry):
    """The level, and where the rule applies unless that is everywhere."""
    scope = entry["applicability"]
    return _level(entry) + (f" · {scope}" if scope != "Universal" else "")


_DIRECTORY_SCRIPT = """
<script src="../examples/demos.js" defer></script>
<script>
// A reload, or Back without the browser's page cache, starts afresh. This entry in the history remembers
// what was open and what was pressed last. The browser restores the scroll position.
const lists = [...document.querySelectorAll('main details')];
const stops = [...document.querySelectorAll('main a, main summary')];
function keep(at = history.state?.at) {
  history.replaceState({ ...history.state, open: lists.flatMap((list, i) => list.open ? i : []), at }, '');
}
function revealHash() {
  const id = location.hash.slice(1);
  if (!id) return false;
  let target;
  try { target = document.getElementById(decodeURIComponent(id)); } catch { return false; }
  if (!target) return false;
  let opened = false;
  for (let node = target; node; node = node.parentElement) {
    if (node.tagName === 'DETAILS' && !node.open) {
      node.open = true;
      opened = true;
    }
  }
  return opened;
}
function resume() {
  revealHash();
  if (!history.state) return;
  const place = stops[history.state.at] ?? document.getElementById(location.hash.slice(1));
  place?.focus({ preventScroll: true });
}
if (history.state?.open) lists.forEach((list, i) => { list.open = history.state.open.includes(i); });
resume();
addEventListener('popstate', resume);
addEventListener('hashchange', () => { revealHash(); keep(-1); });
document.addEventListener('toggle', event => {
  if (event.target.closest('dialog')) return;
  keep();
}, true);
document.addEventListener('click', event => {
  if (event.target.closest('dialog')) return;
  const stop = event.target.closest('a, summary');
  if (stop) {
    return keep(stops.indexOf(stop));
  }
  // The buttons drawn on a case can't work, so the drawing leads to the exercise where they do.
  // The link beside it does the same for a keyboard or a screen reader.
  const drawing = event.target.closest('.case :is(.sample, .field-map)');
  if (drawing && getSelection().isCollapsed)
    drawing.closest('.case').querySelector('.site-action').dispatchEvent(new MouseEvent('click', event));
});
</script>"""


def _directory_page(current, content, *, styles=("site.css", "directories.css"), page_title=None,
                    extra_script="", include_demos=True, current_kind="page", mono=False):
    links = []
    for label, href in (("Audit", "../audit.html"), ("Rules", "rules.html"), ("Cases", "cases.html"), ("Reference", "constitution.html")):
        active = f' aria-current="{current_kind}"' if label == current else ""
        links.append(f'<a href="{href}"{active}>{label}</a>')
    links.append('<a class="site-source" href="https://github.com/OpsiClear-Web/DesignVerify">GitHub</a>')
    sheets = "\n".join(f'<link rel="stylesheet" href="../{name}">' for name in styles)
    title = escape(page_title or current)
    scripts = (_DIRECTORY_SCRIPT if include_demos else "") + extra_script
    return f"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title} · DesignVerify</title>
<link rel="icon" href="../icon.svg">
{sheets}
<script{" data-mono" if mono else ""}>
{(ROOT / "fonts" / "roboto.js").read_text(encoding="utf-8")}</script>
</head>
<body class="site">
<a class="site-skip" href="#main">Skip to content</a>
<header class="site-header"><div class="site-bar"><a class="site-brand" href="../index.html">DesignVerify</a><nav class="site-links" aria-label="Main">{" ".join(links)}</nav></div></header>
<main id="main" tabindex="-1">
{content}
</main>{scripts}
</body>
</html>
"""


def _directory_row(href, title, meta, anchor="", symptom=""):
    """The link target, anchor and symptom are already escaped."""
    identity = f' id="{anchor}" tabindex="-1"' if anchor else ""
    if symptom:
        identity += f' data-symptom="{symptom}"'
    return (f'<li{identity}><a href="{href}">{escape(title)}</a> '
            f'<span class="row-meta site-note">{escape(meta)}</span></li>')


def _looks_directory(looks, rules, entries, primaries, look_auto=frozenset()):
    """One audit per look. Each rule keeps its own entry, and its ID, among the symptoms."""
    audits = []
    for look in looks:
        key, name = escape(look["id"]), escape(look["name"])
        drawing = LOOK_DRAWINGS.get(look["id"], "")
        if drawing:
            drawing = f'<svg viewBox="0 0 60 40" width="48" height="32" aria-hidden="true">{drawing}</svg>'
        groups = look_groups(look)
        has_auto = any(rid in look_auto for _, rids in groups for rid in rids)
        badge = ' <span class="badge">Automated check</span>' if has_auto else ""
        audits.append(f"""<details class="look"><summary>{drawing}<span>{name}</span></summary>
<div id="look-{key}" tabindex="-1" role="group" aria-label="{name}">
<p>{escape(look["means"])}</p>
<p class="look-head-meta"><code class="look-switch">{escape(look_switch(look))}</code>{badge}</p>
<dl>""")
        for label, rids in groups:
            audits.append(f'<dt class="site-kicker">{label}</dt>\n<dd><ul class="site-rows">')
            audits.extend(_directory_row(f"examples.html#{primaries[rid]}", rules[rid]["title"],
                                         _level(entries[rid])) for rid in rids)
            audits.append("</ul></dd>")
        audits.append(f"""<dt class="site-kicker">Beware</dt>
<dd class="look-beware">{escape(look["beware"])}</dd>
</dl>
</div>
</details>""")
    return f"""<section class="topic" id="looks" tabindex="-1" aria-labelledby="title-looks">
<header><h2 id="title-looks">Does it claim a look?</h2><p class="site-note">Test the claim, then check what often fails. A look never excuses a broken rule.</p></header>
<div class="looks">
{chr(10).join(audits)}
<p class="site-note">{NO_LOOK_AUDIT}</p>
</div>
</section>"""


def _reference_subnav(current):
    tabs = []
    for key, label, href in (
        ("constitution", "Constitution &amp; ontology", "constitution.html"),
        ("references", "References", "references.html"),
        ("lean", "Lean theorems", "lean.html"),
    ):
        active = ' aria-current="page"' if key == current else ""
        tabs.append(f'<a href="{href}"{active}>{label}</a>')
    return f'<nav class="sub-nav" aria-label="Reference sections">{"".join(tabs)}</nav>'


def _rules_directory(decisions, rules, entries, primaries, looks=(), *, automation=None):
    """Lead from a symptom, or from the look a design claims, to each rule's first example."""
    _, look_rules, _ = automation or automation_sets()
    grouped = defaultdict(list)
    for goal in decisions:
        grouped[goal["priority"]].append(goal)
    sections = []
    for key, title in PRIORITIES.items():
        if key not in grouped:
            continue
        sections.append(f"""<section class="topic" id="priority-{key}" tabindex="-1" aria-labelledby="title-priority-{key}">
<header><h2 id="title-priority-{key}">{escape(title)}</h2><p class="site-note">{escape(RULE_TOPICS[key])}</p></header>
<div class="goals">""")
        for goal in grouped[key]:
            symptom = escape(goal["symptom"])
            # Fragments point inside the disclosure so the browser opens it without a script.
            sections.append(f"""<details class="goal"><summary>{symptom}</summary>
<ul class="site-rows" id="goal-{escape(goal["id"])}" tabindex="-1" aria-label="{symptom}">""")
            for rid in goal["rules"]:
                rule = rules[rid]
                sections.append(_directory_row(f"examples.html#{primaries[rid]}", rule["title"],
                                               _scoped_level(entries[rid]), f"rule-{escape(rid)}", symptom))
            sections.append("</ul>\n</details>")
        sections.append("</div>\n</section>")
    topic_links = "\n".join(
        f'<li><a href="#priority-{escape(key)}">{escape(TOPIC_SHORT_LABELS.get(key, title))}</a></li>'
        for key, title in PRIORITIES.items() if key in grouped
    )
    topic_jumps = (
        f'\n<nav class="jump-links" aria-label="Rule topics"><p class="site-kicker">Jump to a topic</p>\n'
        f'<ul>\n{topic_links}\n</ul></nav>'
        if topic_links else ""
    )
    claims = ""
    if looks:
        sections.append(_looks_directory(looks, rules, entries, primaries, look_rules))
        links = "\n".join(f'<li><a href="#look-{escape(look["id"])}">{escape(look["name"])}</a></li>' for look in looks)
        claims = f"""
<div class="claims"><p class="site-kicker">Or test the look it claims</p>
<ul>
{links}
</ul></div>"""

    return _directory_page("Rules", f"""<header class="intro">
<h1>What’s going wrong?</h1>
<div><p class="site-lead">Open a symptom and select a rule. The intent check shows what to test before changing the design.</p>
<div class="intro-links"><button type="button" class="site-action quiet interactive" id="open-index" aria-haspopup="dialog" aria-controls="rule-index" disabled>Search all rules</button></div>{topic_jumps}{claims}</div>
</header>
{chr(10).join(sections)}
<p class="site-note rules-glossary">{RULE_LABELS}</p>
<footer><a href="../audit.html">Audit a design</a><a href="cases.html">Explore cases</a></footer>""",
        extra_script='\n<script defer src="../tools/search-core.js"></script>\n<script defer src="rules-search.js"></script>\n<script defer src="../tools/rules-search-ui.js"></script>',
        mono=True)


_REF_BACK_AND_FILTER_SCRIPT = """
<script>
{
  function revealHash() {
    if (!location.hash) return;
    let id;
    try { id = decodeURIComponent(location.hash.slice(1)); } catch { return; }
    const el = document.getElementById(id);
    if (!el) return;
    let opened = false;
    for (let node = el; node; node = node.parentElement) {
      if (node.tagName === 'DETAILS' && !node.open) {
        node.open = true;
        opened = true;
      }
    }
    const r = el.getBoundingClientRect();
    if (opened || r.top < 0 || r.bottom > innerHeight) el.scrollIntoView({block: 'start'});
  }
  if (location.hash) {
    let userScrolled = false;
    const markScrolled = () => { userScrolled = true; };
    addEventListener('wheel', markScrolled, {once: true, passive: true});
    addEventListener('touchstart', markScrolled, {once: true, passive: true});
    requestAnimationFrame(() => { if (!userScrolled) revealHash(); });
    addEventListener('load', () => { if (!userScrolled) revealHash(); }, {once: true});
    document.fonts?.ready.then(() => {
      requestAnimationFrame(() => { if (!userScrolled) revealHash(); });
    });
  }
  addEventListener('hashchange', () => requestAnimationFrame(revealHash));
  const qInput = document.getElementById('ref-query');
  const kindSel = document.getElementById('ref-kind');
  const status = document.getElementById('ref-status');
  const items = [...document.querySelectorAll('[data-filter-item]')];
  const disclosures = [...document.querySelectorAll('details.const-disclosure')].filter(d => d.querySelector('[data-filter-item]'));
  if (qInput && status && items.length) {
    const total = items.length;
    function apply() {
      const q = qInput.value.trim().toLowerCase();
      const kind = kindSel ? kindSel.value : '';
      const filtering = Boolean(q || kind);
      let shown = 0;
      for (const item of items) {
        const ok = (!q || item.textContent.toLowerCase().includes(q) || (item.id || '').toLowerCase().includes(q))
          && (!kind || item.dataset.kind === kind);
        item.hidden = !ok;
        if (ok) shown++;
      }
      for (const det of disclosures) {
        const any = Boolean(det.querySelector('[data-filter-item]:not([hidden])'));
        det.hidden = filtering && !any;
        if (filtering && any) det.open = true;
      }
      status.textContent = filtering ? shown + ' of ' + total + ' shown' : total + ' entries';
    }
    let timer = 0;
    qInput.addEventListener('input', () => { clearTimeout(timer); timer = setTimeout(apply, 80); });
    if (kindSel) kindSel.addEventListener('change', apply);
    apply();
  }
  const ontSvg = document.querySelector('.ont-svg[data-tbox-map]');
  if (ontSvg) {
    const nodes = [...ontSvg.querySelectorAll('[data-ont-node]')];
    const edges = [...ontSvg.querySelectorAll('[data-rel]')];
    const barText = document.getElementById('ont-bar-text');
    const barActions = document.getElementById('ont-bar-actions');
    const filterBtn = document.getElementById('ont-filter-btn');
    const clearBtn = document.getElementById('ont-clear-btn');
    const defaultMsg = barText ? barText.textContent : '';
    let selected = null;
    function selectNode(id) {
      selected = (id && id !== selected) ? id : null;
      if (!selected) {
        ontSvg.classList.remove('has-selection');
        for (const n of nodes) {
          n.classList.remove('is-active');
          n.setAttribute('aria-pressed', 'false');
        }
        for (const e of edges) e.classList.remove('is-active');
        if (barText) barText.textContent = defaultMsg;
        if (barActions) barActions.hidden = true;
        if (filterBtn) filterBtn.disabled = true;
        if (clearBtn) clearBtn.disabled = true;
        return;
      }
      const connected = new Set([selected]);
      const outgoing = [];
      const incoming = [];
      for (const e of edges) {
        const hit = e.dataset.src === selected || e.dataset.dst === selected;
        e.classList.toggle('is-active', hit);
        if (hit) {
          connected.add(e.dataset.src);
          connected.add(e.dataset.dst);
          const rel = e.dataset.rel;
          if (e.dataset.src === selected) outgoing.push(rel + ' → ' + e.dataset.dst);
          else incoming.push(e.dataset.src + ' · ' + rel);
        }
      }
      ontSvg.classList.add('has-selection');
      for (const n of nodes) {
        const cid = n.dataset.ontNode;
        n.classList.toggle('is-active', connected.has(cid));
        n.setAttribute('aria-pressed', cid === selected ? 'true' : 'false');
      }
      if (barText) {
        const parts = [selected];
        if (outgoing.length) parts.push('out: ' + outgoing.join(', '));
        if (incoming.length) parts.push('in: ' + incoming.join(', '));
        barText.textContent = parts.join(' — ');
      }
      if (barActions) barActions.hidden = false;
      if (filterBtn) filterBtn.disabled = false;
      if (clearBtn) clearBtn.disabled = false;
    }
    for (const n of nodes) {
      n.addEventListener('click', () => selectNode(n.dataset.ontNode));
      n.addEventListener('keydown', ev => {
        if (ev.key === 'Enter' || ev.key === ' ') {
          ev.preventDefault();
          selectNode(n.dataset.ontNode);
        }
      });
    }
    if (clearBtn) clearBtn.addEventListener('click', () => selectNode(null));
    if (filterBtn && qInput) {
      filterBtn.addEventListener('click', () => {
        if (!selected) return;
        qInput.value = selected;
        if (kindSel) kindSel.value = '';
        qInput.dispatchEvent(new Event('input'));
        qInput.scrollIntoView({block: 'center'});
        qInput.focus();
      });
    }
    document.addEventListener('keydown', ev => {
      if (ev.key === 'Escape' && selected) selectNode(null);
    });
  }
}
</script>"""


def _references_page(checks, principles, evidence):
    articles = list(_example_references(checks, principles, evidence, local=True))
    tagged = [art.replace('<article class="reference"', '<article class="reference" data-filter-item', 1)
              for art in articles]
    check_arts = [art for art in tagged if 'data-kind="check"' in art]
    principle_arts = [art for art in tagged if 'data-kind="principle"' in art]
    evidence_arts = [art for art in tagged if 'data-kind="check"' not in art and 'data-kind="principle"' not in art]
    kind_opts = (
        '<option value="">All entries</option>'
        '<option value="check">Check methods</option>'
        '<option value="principle">Principles</option>'
        + "".join(f'<option value="{escape(k)}">{escape(v)}</option>' for k, v in EVIDENCE_KINDS.items())
    )
    sections = []
    for sec_id, label, group, is_open in (
        ("ref-checks", f"Check methods ({len(check_arts)})", check_arts, True),
        ("ref-principles", f"Principles ({len(principle_arts)})", principle_arts, False),
        ("ref-sources", f"Cited sources ({len(evidence_arts)})", evidence_arts, False),
    ):
        if not group:
            continue
        open_attr = " open" if is_open else ""
        sections.append(
            f'<details class="disclosure const-disclosure" id="{sec_id}"{open_attr}>'
            f'<summary>{escape(label)}</summary>'
            f'<div class="references-list">\n{chr(10).join(group)}\n</div>'
            f'</details>'
        )
    content = f"""{_reference_subnav("references")}
<header class="intro">
<h1>References</h1>
<div><p class="site-lead">Check methods, diagnostic principles and cited sources used across DesignVerify rules.</p></div>
</header>
<section class="ref-filter interactive" aria-label="Filter references">
<div class="ref-filter-row">
<label>Search title, claim, citation or ID<input id="ref-query" type="search" autocomplete="off" spellcheck="false" placeholder="e.g. WCAG, luminance, Fitts"></label>
<label>Kind<select id="ref-kind" autocomplete="off">{kind_opts}</select></label>
</div>
<p class="ref-filter-status" id="ref-status" role="status">{len(tagged)} entries</p>
</section>
{chr(10).join(sections)}
<footer><a href="constitution.html">Constitution &amp; ontology</a><a href="lean.html">Lean theorems</a><a href="../audit.html">Audit a design</a></footer>"""
    return _directory_page("Reference", content, page_title="References", include_demos=False,
                           extra_script=_REF_BACK_AND_FILTER_SCRIPT, current_kind="location", mono=True)


def _lean_page(proof_lines, lean_markup, rules, primaries):
    by_theorem = defaultdict(list)
    for rid, rule in sorted(rules.items()):
        if not adopted(rule) or "proofs" not in rule:
            continue
        for thm in rule["proofs"]:
            by_theorem[thm].append((rid, rule["title"]))

    cards = []
    for name, line in sorted(proof_lines.items(), key=lambda item: item[1]):
        gh_url = f"{GITHUB_LEAN_URL}#L{line}"
        citers = by_theorem.get(name, [])
        cited_html = ""
        if citers:
            links = ", ".join(
                f'<a href="examples.html#{escape(primaries[rid])}">{escape(title)}</a>'
                for rid, title in citers if rid in primaries
            )
            cited_html = f'<div class="lean-cited"><strong>Used by:</strong> {links}</div>'
        cards.append(f"""<article class="lean-card" data-filter-item data-kind="theorem">
<div class="lean-card-head">
<code><a href="#lean-{escape(name)}">{escape(name)}</a></code>
<a class="site-note" href="{gh_url}" rel="noreferrer">DesignVerify.lean:{line} (GitHub)</a>
</div>
{cited_html}
</article>""")

    content = f"""{_reference_subnav("lean")}
<header class="intro">
<h1>Lean theorems</h1>
<div><p class="site-lead">Public definitions and machine-checked theorem statements from DesignVerify.lean. Proof scripts and elaboration tests stay in the repository source.</p>
<div class="intro-links"><a href="{GITHUB_LEAN_URL}" rel="noreferrer">Open DesignVerify.lean on GitHub</a></div></div>
</header>
<section class="ref-filter interactive" aria-label="Filter theorems">
<div class="ref-filter-row">
<label>Search theorem name or citing rule<input id="ref-query" type="search" autocomplete="off" spellcheck="false" placeholder="e.g. contrast, overlap, focus"></label>
<p class="ref-filter-status" id="ref-status" role="status">{len(cards)} entries</p>
</div>
</section>
<details class="disclosure const-disclosure" id="lean-index-disclosure">
<summary>Theorem index ({len(cards)} theorems)</summary>
<div class="lean-index">
{chr(10).join(cards)}
</div>
</details>
<details class="disclosure const-disclosure" id="lean-source-disclosure">
<summary>Public statements (DesignVerify.lean)</summary>
{lean_markup}
</details>
<footer><a href="constitution.html">Constitution &amp; ontology</a><a href="references.html">References</a><a href="../audit.html">Audit a design</a></footer>"""
    return _directory_page("Reference", content, page_title="Lean theorems", include_demos=False,
                           extra_script=_REF_BACK_AND_FILTER_SCRIPT, current_kind="location", mono=True)


def _constitution_stats(rules, by_rule, looks, evidence, checks):
    page_rules, look_rules, live_rules = automation_sets()
    live = [rule for rule in rules.values() if adopted(rule)]
    proposed = [rule for rule in rules.values() if rule.get("status") == "proposed"]
    page_auto = {rid for rid in page_rules if rid in by_rule}
    page_fail = page_auto & PAGECHECK_FAIL_RULES
    page_review = page_auto - PAGECHECK_FAIL_RULES
    look_auto = {rid for rid in look_rules if rid in by_rule}
    live_auto = {rid for rid in live_rules if rid in by_rule}
    ui_auto = {rid for rid in UI_MODEL_RULES if rid in by_rule}
    combined_auto = page_auto | look_auto | live_auto | ui_auto
    domain_models = sum(1 for r in live if "model" in r and r["model"]["via"] not in GENERIC_TRACE_VIAS)
    generic_models = sum(1 for r in live if "model" in r and r["model"]["via"] in GENERIC_TRACE_VIAS)
    no_model = sum(1 for r in live if "model" not in r)
    universal = sum(1 for r in live if by_rule[r["id"]].get("when") is None)
    cited = sum(1 for r in live if r.get("evidence"))
    house = sum(1 for r in live if not r.get("evidence"))
    chosen = sum(1 for r in live if r.get("chosen") is True)
    by_ceiling = defaultdict(list)
    for r in live:
        by_ceiling[proof_ceiling(r)].append(r)
    by_calculus = defaultdict(list)
    for r in live:
        by_calculus[verification_calculus(r)].append(r)
    by_tier = defaultdict(list)
    for r in live:
        by_tier[r.get("tier", "")].append(r)
    by_axiom = defaultdict(list)
    for r in live:
        by_axiom[r.get("axiom") or "none"].append(r)
    return {
        "live": live, "proposed": proposed,
        "evidence": evidence, "checks": checks, "looks": looks,
        "page_auto": page_auto, "page_fail": page_fail, "page_review": page_review,
        "look_auto": look_auto, "live_auto": live_auto, "ui_auto": ui_auto, "combined_auto": combined_auto,
        "domain_models": domain_models, "generic_models": generic_models, "no_model": no_model,
        "universal": universal, "cited": cited, "house": house, "chosen": chosen,
        "by_ceiling": by_ceiling, "by_calculus": by_calculus, "by_tier": by_tier, "by_axiom": by_axiom,
    }


def _completeness_atlas_html(art_ref, completeness):
    """Render the 13 × 8 primitive × failure-operator completeness matrix and historical lineages."""
    if not art_ref:
        return ""
    ops = art_ref.get("operators") or ()
    prims = art_ref.get("primitives") or ()
    matrix = {(c["primitive"], c["operator"]): c for c in (art_ref.get("matrix") or ())}
    head_cells = "".join(
        f'<th scope="col" class="num" title="{escape(o["id"] + ": " + o["name"])}">{escape(o["id"].split("-", 1)[0])}</th>'
        for o in ops
    )
    body_rows = []
    for p in prims:
        cells = []
        for o in ops:
            c = matrix.get((p["id"], o["id"]))
            if not c:
                cells.append('<td class="num">—</td>')
            elif c["status"] == "covered":
                rules = c.get("rules") or ()
                cells.append(f'<td class="num" title="{escape(", ".join(rules))}">{len(rules)}</td>')
            elif c["status"] == "vacuous":
                cells.append(f'<td class="num" title="{escape(c.get("reason") or "vacuous")}">—</td>')
            else:
                cells.append(f'<td class="num" title="{escape(c.get("reason") or "Tier 3 excluded")}">T3</td>')
        body_rows.append(
            f'<tr><th scope="row"><code>{escape(p["id"])}</code> {escape(p["name"])}</th>{"".join(cells)}</tr>'
        )
    lineages = art_ref.get("lineages") or ()
    lin_rows = []
    for lin in lineages:
        concepts = lin.get("concepts") or ()
        disps = sorted({c.get("disposition", "") for c in concepts if c.get("disposition")})
        lin_rows.append(
            f'<tr><td><code>{escape(lin["id"])}</code></td><td>{escape(lin.get("name", ""))}</td>'
            f'<td class="num">{len(concepts)}</td><td>{escape(", ".join(disps))}</td></tr>'
        )
    summary_txt = ""
    if completeness:
        summary_txt = (
            f'<p class="site-note">{completeness["cells_covered"]} covered, '
            f'{completeness["cells_vacuous"]} vacuous, {completeness["cells_tier3"]} Tier 3 excluded '
            f'({completeness["cells_total"]} total cells · {len(completeness["uncovered_cells"])} uncovered · '
            f'{len(completeness["unmapped_rules"])} unmapped rules · '
            f'{completeness["lineages_count"]} historical lineages).</p>'
        )
    op_legend = " · ".join(
        f'{escape(o["id"].split("-", 1)[0])}: {escape(o["name"])}' for o in ops
    )
    legend_html = f'<p class="site-note atlas-legend">{op_legend}</p>' if op_legend else ""
    covered_txt = (
        f'{completeness["cells_total"] - len(completeness["uncovered_cells"])}/{completeness["cells_total"]} cells'
        if completeness else "13 × 8"
    )
    return f"""<details class="disclosure const-disclosure" id="c-atlas">
<summary>Art-history completeness atlas (13 × 8 · {escape(covered_txt)})</summary>
{summary_txt}
{legend_html}
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Primitive</th>{head_cells}</tr></thead>
<tbody>{"".join(body_rows)}</tbody></table></div>
<details class="disclosure"><summary>Historical lineages ({len(lineages)})</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>ID</th><th>Lineage</th><th class="num">Concepts</th><th>Dispositions</th></tr></thead>
<tbody>{"".join(lin_rows)}</tbody></table></div>
</details>
</details>"""


def _constitution_page(rules, by_rule, looks, evidence, checks, primaries, ont_data=None, art_ref=None, completeness=None):
    s = _constitution_stats(rules, by_rule, looks, evidence, checks)

    def group_table(order, groups):
        rows = []
        for key, label in order.items():
            grp = groups[key]
            must = sum(1 for r in grp if r["level"] == "must")
            should = sum(1 for r in grp if r["level"] == "should")
            short_label = label.split(" · ", 1)[-1]
            rows.append(
                f'<tr><td><code>{escape(key)}</code></td><td>{escape(short_label)}</td>'
                f'<td class="num">{must}</td><td class="num">{should}</td><td class="num">{len(grp)}</td></tr>'
            )
        return "\n".join(rows)

    stat_cards = [
        ("Adopted rules", str(len(s["live"])), f'{s["universal"]} universal · {len(s["looks"])} looks'),
        ("Evidence sources", str(len(s["evidence"])), f'{s["cited"]} cited rules · {len(s["checks"])} check methods'),
        ("Automated rules", str(len(s["combined_auto"])),
         f'{len(s["page_auto"])} static · {len(s["live_auto"])} live · {len(s["look_auto"])} look · {len(s["ui_auto"])} ui-model'),
    ]
    if s["proposed"]:
        stat_cards.append(("Proposed rules", str(len(s["proposed"])), "Awaiting adoption"))
    if ont_data is not None:
        os_stats = ont_data["stats"]
        stat_cards.append(("Ontology TBox", f'{os_stats["classes"]} / {os_stats["relations"]}',
                           f'classes / relations · {os_stats["triples"]} triples'))
        stat_cards.append(("Failure mechanisms", str(os_stats["mechanisms"]),
                           f'{os_stats["mechanism_covered_rules"]}/{os_stats["rules"]} rules covered'))
    if completeness is not None:
        stat_cards.append(("Completeness atlas", f'{completeness["cells_total"] - len(completeness["uncovered_cells"])} / {completeness["cells_total"]}',
                           f'{completeness["primitives_count"]} primitives × {completeness["operators_count"]} operators · {completeness["lineages_count"]} lineages'))
    stats_html = "\n".join(
        f'<div class="const-stat"><span class="const-stat-lbl">{escape(lbl)}</span>'
        f'<span class="const-stat-val">{escape(val)}</span>'
        f'<span class="const-stat-sub">{escape(sub)}</span></div>'
        for lbl, val, sub in stat_cards
    )

    content = f"""{_reference_subnav("constitution")}
<header class="intro">
<h1>Constitution</h1>
<div><p class="site-lead">How DesignVerify grades evidence, what automated checks can and cannot prove, and the formal ontology behind the catalogue.</p>
<nav class="claims" aria-label="Sections"><ul>
<li><a href="#c-tiers">Tiers &amp; axioms</a></li>
<li><a href="#c-atlas">Completeness atlas</a></li>
<li><a href="#o-map">Ontology map</a></li>
<li><a href="#o-classes">Reference tables</a></li>
</ul></nav></div>
</header>

<section class="const-section" aria-labelledby="c-snap">
<h2 id="c-snap">Snapshot</h2>
<div class="const-stats">
{stats_html}
</div>
</section>

<section class="const-section" aria-labelledby="c-tiers">
<h2 id="c-tiers">Epistemic tiers</h2>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Tier</th><th>Classification</th><th class="num">Must</th><th class="num">Should</th><th class="num">Total</th></tr></thead>
<tbody>{group_table(TIERS, s["by_tier"])}</tbody></table></div>
</section>

<section class="const-section" aria-labelledby="c-axioms">
<h2 id="c-axioms">Axiom families</h2>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Family</th><th>Focus</th><th class="num">Must</th><th class="num">Should</th><th class="num">Total</th></tr></thead>
<tbody>{group_table({**AXIOMS, **({"none": "none · Ungrounded Tier 2 hygiene or local review trigger"} if s["by_axiom"].get("none") else {})}, s["by_axiom"])}</tbody></table></div>
</section>

<details class="disclosure const-disclosure" id="c-ceilings">
<summary>Proof ceilings A–D</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Ceiling</th><th>Scope of proof</th><th class="num">Must</th><th class="num">Should</th><th class="num">Total</th></tr></thead>
<tbody>{group_table(PROOF_CEILINGS, s["by_ceiling"])}</tbody></table></div>
</details>

<details class="disclosure const-disclosure" id="c-calculus">
<summary>Verification calculi</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Calculus</th><th>Popperian verdict structure</th><th class="num">Must</th><th class="num">Should</th><th class="num">Total</th></tr></thead>
<tbody>{group_table(VERIFICATION_CALCULI, s["by_calculus"])}</tbody></table></div>
</details>

<details class="disclosure const-disclosure" id="c-depth">
<summary>Proof depth, scope and citations</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Measure</th><th class="num">Count</th><th>Notes</th></tr></thead>
<tbody>
<tr><td>Domain-specific Lean models</td><td class="num">{s["domain_models"]}</td><td><code>via</code> outside generic accounting wrappers</td></tr>
<tr><td>Generic accounting wrappers</td><td class="num">{s["generic_models"]}</td><td>{", ".join(f"<code>{v}</code>" for v in sorted(GENERIC_TRACE_VIAS))}</td></tr>
<tr><td>No Lean model</td><td class="num">{s["no_model"]}</td><td>Empirical, visual, or review only</td></tr>
<tr><td>Universal scope</td><td class="num">{s["universal"]}</td><td>Adopted decisions with no <code>when:</code> selector</td></tr>
<tr><td>External citations</td><td class="num">{s["cited"]}</td><td>Adopted rules citing at least one source in <code>evidence.yaml</code></td></tr>
<tr><td>House rules</td><td class="num">{s["house"]}</td><td>Adopted rules with no external source</td></tr>
<tr><td>Carry <code>chosen: true</code></td><td class="num">{s["chosen"]}</td><td>Local numbers or extensions beyond cited sources</td></tr>
</tbody></table></div>
</details>
{_completeness_atlas_html(art_ref, completeness)}
{_ontology_sections(ont_data) if ont_data is not None else ""}
<footer><a href="references.html">References</a><a href="lean.html">Lean theorems</a><a href="../audit.html">Audit a design</a></footer>"""
    return _directory_page("Reference", content, page_title="Constitution", include_demos=False,
                           extra_script=_REF_BACK_AND_FILTER_SCRIPT, current_kind="page", mono=True)


def _tbox_svg(ont_data):
    """Build-time deterministic layered SVG of the TBox classes, relations, subClassOf and disjointWith."""
    tbox = ont_data["tbox"]
    classes = tbox["classes"]
    class_map = {c["id"]: c for c in classes}
    ent = ont_data["entities"]
    counts = ont_data["stats"].get("class_counts")
    if not counts:
        counts = {
            "Element": len(ent["elements"]),
            "Principle": len(ent["principles"]),
            "Scope": len({d.get("when") or "universal" for d in ent["decisions"].values()}
                         | {lk["set_by"] for lk in ent["looks"].values() if lk.get("set_by")}
                         | {t["scope"] for t in ont_data["tensions"] if t.get("scope")}),
            "Decision": len(ent["decisions"]),
            "Rule": len(ent["rules"]),
            "Look": len(ent["looks"]),
            "AxiomFamily": len(ent["axioms"]),
            "EpistemicTier": len(ent["tiers"]),
            "ProofCeiling": len(ent["proof_ceilings"]),
            "VerificationCalculus": len(ent["verification_calculi"]),
            "Caveat": len(ont_data["caveats"]),
            "CheckMethod": len(ent["checks"]),
            "EvidenceKind": len(ent["evidence_kinds"]),
            "EvidenceSource": len(ent["evidence_sources"]),
            "LeanTheorem": len(ent["lean_theorems"]),
            "FailureMechanism": len(ont_data["mechanisms"]),
        }

    lanes = [
        ("Domain & causal", 16, ["Element", "Principle", "FailureMechanism"]),
        ("Normative core", 302, ["Decision", "Rule", "Look", "Scope"]),
        ("Epistemic axes", 588, ["AxiomFamily", "EpistemicTier", "ProofCeiling", "VerificationCalculus"]),
        ("Verification", 874, ["CheckMethod", "EvidenceKind", "EvidenceSource", "LeanTheorem", "Caveat"]),
    ]
    placed = {cid for _, _, ids in lanes for cid in ids}
    role_to_lane = {"domain": 0, "causal": 0, "normative": 1, "epistemic": 2, "verification": 3}
    for c in classes:
        if c["id"] not in placed:
            lanes[role_to_lane.get(c.get("role"), 0)][2].append(c["id"])

    w, h = 228, 50
    max_rows = max(len(ids) for _, _, ids in lanes)
    top_y, row_step = 58, 86
    vb_h = top_y + max_rows * row_step + 16
    pos = {}
    lane_heads = []
    for label, x, ids in lanes:
        present = [cid for cid in ids if cid in class_map]
        y_offset = (max_rows - len(present)) * row_step / 2
        lane_heads.append(
            f'<text class="ont-lane-label" x="{x}" y="28">{escape(label)}</text>'
            f'<line class="ont-lane-rule" x1="{x}" y1="36" x2="{x + w}" y2="36"/>'
        )
        for idx, cid in enumerate(present):
            pos[cid] = (x, int(round(top_y + y_offset + idx * row_step)))

    edges_svg = []
    for idx, rel in enumerate(tbox["relations"]):
        src, dst, rid = rel["domain"], rel["range"], rel["id"]
        if src not in pos or dst not in pos:
            continue
        sx, sy = pos[src]
        dx, dy = pos[dst]
        props = rel.get("properties") or ()
        is_func = "functional" in props
        cls = "ont-edge ont-edge--func" if is_func else "ont-edge"
        prop_txt = f" [{', '.join(props)}]" if props else ""
        tip = f"{rid}: {src} → {dst}{prop_txt}"
        if src == dst:
            x0, y0 = sx + w, sy + 12
            y1 = sy + h - 10
            d = f"M {x0} {y0} C {x0 + 34} {y0 - 6}, {x0 + 34} {y1 + 6}, {x0} {y1}"
        elif sx == dx:
            side = -1 if src == "Decision" else 1
            x0 = sx if side < 0 else sx + w
            curve = side * (26 + (idx % 3) * 8)
            d = f"M {x0} {sy + h / 2:.1f} C {x0 + curve} {sy + h / 2:.1f}, {x0 + curve} {dy + h / 2:.1f}, {x0} {dy + h / 2:.1f}"
        elif sx < dx:
            x0, y0 = sx + w, sy + h / 2
            x1, y1 = dx, dy + h / 2
            span = max(36, (x1 - x0) * 0.45)
            d = f"M {x0:.1f} {y0:.1f} C {x0 + span:.1f} {y0:.1f}, {x1 - span:.1f} {y1:.1f}, {x1:.1f} {y1:.1f}"
        else:
            x0, y0 = sx, sy + h / 2
            x1, y1 = dx + w, dy + h / 2
            span = max(36, (x0 - x1) * 0.45)
            d = f"M {x0:.1f} {y0:.1f} C {x0 - span:.1f} {y0:.1f}, {x1 + span:.1f} {y1:.1f}, {x1:.1f} {y1:.1f}"
        edges_svg.append(
            f'<path class="{cls}" data-src="{escape(src)}" data-dst="{escape(dst)}" data-rel="{escape(rid)}" '
            f'marker-end="url(#ont-arrow)" d="{d}"><title>{escape(tip)}</title></path>'
        )

    for c in classes:
        cid, parent = c["id"], c.get("subClassOf")
        if parent and cid in pos and parent in pos:
            sx, sy = pos[cid]
            dx, dy = pos[parent]
            x0 = sx + w / 2
            edges_svg.append(
                f'<path class="ont-edge ont-edge--sub" data-src="{escape(cid)}" data-dst="{escape(parent)}" '
                f'data-rel="subClassOf" marker-end="url(#ont-sub)" '
                f'd="M {x0:.1f} {sy:.1f} L {dx + w / 2:.1f} {dy + h:.1f}">'
                f'<title>{escape(cid)} subClassOf {escape(parent)}</title></path>'
            )

    seen_disj = set()
    for c in classes:
        cid = c["id"]
        for other in c.get("disjointWith") or ():
            pair = (cid, other) if cid <= other else (other, cid)
            if pair in seen_disj or cid not in pos or other not in pos:
                continue
            seen_disj.add(pair)
            sx, sy = pos[cid]
            dx, dy = pos[other]
            edges_svg.append(
                f'<path class="ont-edge ont-edge--disj" data-src="{escape(cid)}" data-dst="{escape(other)}" '
                f'data-rel="disjointWith" d="M {sx + 20:.1f} {sy + h:.1f} L {dx + 20:.1f} {dy:.1f}">'
                f'<title>{escape(cid)} disjointWith {escape(other)}</title></path>'
            )

    nodes_svg = []
    for cid, (x, y) in pos.items():
        c = class_map[cid]
        role = c.get("role", "")
        core_cls = " ont-node--core" if role == "normative" else ""
        cnt = counts.get(cid)
        sub = f"{c['name']} ({cnt})" if cnt is not None else c["name"]
        if len(sub) > 28:
            sub = sub[:27].rstrip() + "…"
        label = f"{cid} {sub} — {role}: {c['definition']}"
        nodes_svg.append(
            f'<g class="ont-node{core_cls}" role="button" tabindex="0" aria-pressed="false" '
            f'data-ont-node="{escape(cid)}" data-ont-role="{escape(role)}" aria-label="{escape(label)}" '
            f'transform="translate({x},{y})">'
            f'<title>{escape(label)}</title>'
            f'<rect width="{w}" height="{h}" rx="2"/>'
            f'<text class="ont-node-title" x="12" y="21">{escape(cid)}</text>'
            f'<text class="ont-node-sub" x="12" y="40">{escape(sub)}</text>'
            f'</g>'
        )

    has_sub = any(c.get("subClassOf") and c["id"] in pos and c["subClassOf"] in pos for c in classes)
    has_disj = bool(seen_disj)
    legend_items = [
        '<span class="ont-legend-item"><svg class="ont-legend-line" viewBox="0 0 24 12" aria-hidden="true"><line x1="0" y1="6" x2="22" y2="6" stroke="currentColor" stroke-width="1.2" opacity=".6"/><path d="M18,3 L23,6 L18,9 Z" fill="currentColor" opacity=".6"/></svg>Typed relation</span>',
        '<span class="ont-legend-item"><svg class="ont-legend-line" viewBox="0 0 24 12" aria-hidden="true"><line x1="0" y1="6" x2="22" y2="6" stroke="currentColor" stroke-width="1.6"/><path d="M18,3 L23,6 L18,9 Z" fill="currentColor"/></svg>Functional relation</span>',
    ]
    if has_sub:
        legend_items.append('<span class="ont-legend-item"><svg class="ont-legend-line" viewBox="0 0 24 12" aria-hidden="true"><line x1="0" y1="6" x2="20" y2="6" stroke="currentColor" stroke-width="1.4" stroke-dasharray="5 3"/><path d="M16,3 L22,6 L16,9 Z" fill="var(--site-paper)" stroke="currentColor" stroke-width="1.1"/></svg>subClassOf</span>')
    if has_disj:
        legend_items.append('<span class="ont-legend-item"><svg class="ont-legend-line" viewBox="0 0 24 12" aria-hidden="true"><line x1="0" y1="6" x2="22" y2="6" stroke="currentColor" stroke-width="1.3" stroke-dasharray="2 3"/></svg>disjointWith</span>')
    s = ont_data["stats"]
    return f"""<div class="ont-legend" aria-label="Diagram key">
{chr(10).join(legend_items)}
</div>
<div class="const-scroll ont-diagram-wrap" tabindex="0" aria-label="Scrollable TBox ontology diagram">
<svg class="ont-svg" data-tbox-map viewBox="0 0 1120 {vb_h}" role="img" aria-label="Layered map of {s['classes']} ontology classes and {s['relations']} typed relations">
<defs>
<marker id="ont-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,1 L7,4 L0,7 Z" fill="currentColor"/></marker>
<marker id="ont-sub" viewBox="0 0 10 10" refX="9" refY="5" markerWidth="7" markerHeight="7" orient="auto-start-reverse"><path d="M0,1 L9,5 L0,9 Z" fill="var(--site-paper)" stroke="currentColor" stroke-width="1.2"/></marker>
</defs>
{"".join(lane_heads)}
{"".join(edges_svg)}
{"".join(nodes_svg)}
</svg>
</div>
<div class="ont-bar interactive">
<span id="ont-bar-text" class="ont-bar-text" role="status" aria-live="polite">Select any class box to highlight its relations and filter the tables below. Press Escape to clear.</span>
<div class="ont-bar-actions" id="ont-bar-actions" hidden>
<button type="button" id="ont-filter-btn" class="site-action" disabled>Filter tables</button>
<button type="button" id="ont-clear-btn" class="site-action" disabled>Clear</button>
</div>
</div>"""


def _prereq_cascade_svg(ont_data):
    """Collapsible build-time SVG of multi-hop prerequisite chains and derived transitive shortcuts."""
    fwd = ont_data["prerequisites"]["forward"]
    derived = [
        d for d in (ont_data.get("closure") or {}).get("derived", ())
        if d["rule"] == "transitive-prerequisite-compromise" and d["fact"][0] == "entails_prerequisite"
    ]
    # Keep roots and bridges participating in depth >= 2 paths plus their immediate leaves.
    multi_roots = []
    bridges = []
    leaves = []
    for src in sorted(fwd):
        for mid in fwd[src]:
            if mid in fwd and fwd[mid]:
                if src not in multi_roots:
                    multi_roots.append(src)
                if mid not in bridges:
                    bridges.append(mid)
                for leaf in fwd[mid]:
                    if leaf not in leaves and leaf not in bridges and leaf not in multi_roots:
                        leaves.append(leaf)
    if not multi_roots:
        return ""

    w, h = 292, 42
    cols = [("Root rule", 16, multi_roots), ("Bridge rule", 414, bridges), ("Downstream leaf", 812, leaves)]
    max_rows = max(len(ids) for _, _, ids in cols)
    top_y, row_step = 54, 58
    vb_h = top_y + max_rows * row_step + 24
    pos = {}
    heads = []
    for label, x, ids in cols:
        y_offset = (max_rows - len(ids)) * row_step / 2
        heads.append(
            f'<text class="ont-lane-label" x="{x}" y="24">{escape(label)}</text>'
            f'<line class="ont-lane-rule" x1="{x}" y1="32" x2="{x + w}" y2="32"/>'
        )
        for idx, rid in enumerate(ids):
            pos[rid] = (x, int(round(top_y + y_offset + idx * row_step)))

    edge_svg = []
    for src in sorted(pos):
        for tgt in fwd.get(src, ()):
            if tgt not in pos:
                continue
            sx, sy = pos[src]
            dx, dy = pos[tgt]
            x0, y0 = sx + w, sy + h / 2
            x1, y1 = dx, dy + h / 2
            span = max(30, (x1 - x0) * 0.45)
            edge_svg.append(
                f'<path class="ont-edge ont-edge--func" marker-end="url(#pc-arrow)" '
                f'd="M {x0:.1f} {y0:.1f} C {x0 + span:.1f} {y0:.1f}, {x1 - span:.1f} {y1:.1f}, {x1:.1f} {y1:.1f}">'
                f'<title>{escape(src)} entails_prerequisite {escape(tgt)}</title></path>'
            )
    for item in derived:
        _, src, tgt = item["fact"]
        if src not in pos or tgt not in pos:
            continue
        sx, sy = pos[src]
        dx, dy = pos[tgt]
        y_arc = min(sy, dy) - 18
        edge_svg.append(
            f'<path class="ont-edge ont-edge--derived" marker-end="url(#pc-arrow)" '
            f'd="M {sx + w / 2:.1f} {sy:.1f} Q {(sx + dx + w) / 2:.1f} {y_arc:.1f}, {dx + w / 2:.1f} {dy:.1f}">'
            f'<title>Derived [s{item["stratum"]}]: {escape(src)} → {escape(tgt)}</title></path>'
        )

    node_svg = []
    for rid, (x, y) in pos.items():
        node_svg.append(
            f'<a class="ont-node" href="rules.html#rule-{escape(rid)}" aria-label="{escape(rid)}">'
            f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="2"/>'
            f'<text class="ont-node-title" x="{x + 12}" y="{y + 26}">{escape(rid)}</text>'
            f'</a>'
        )

    n_nodes = len(pos)
    n_derived = len(derived)
    return f"""<details class="disclosure ont-details">
<summary>Prerequisite cascade map ({n_nodes} multi-hop rules, {n_derived} derived transitive links)</summary>
<div class="const-scroll ont-diagram-wrap" tabindex="0" aria-label="Scrollable prerequisite cascade diagram">
<svg class="ont-svg" viewBox="0 0 1120 {vb_h}" role="img" aria-label="Multi-hop prerequisite compromise chains">
<defs>
<marker id="pc-arrow" viewBox="0 0 8 8" refX="7" refY="4" markerWidth="6" markerHeight="6" orient="auto-start-reverse"><path d="M0,1 L7,4 L0,7 Z" fill="currentColor"/></marker>
</defs>
{"".join(heads)}
{"".join(edge_svg)}
{"".join(node_svg)}
</svg>
</div>
</details>"""


def _ontology_sections(ont_data):
    s = ont_data["stats"]
    calc_rows = "\n".join(
        f'<tr><td><code>{escape(cid)}</code></td><td>{escape(label.split(" · ", 1)[-1])}</td></tr>'
        for cid, label in INFERENCE_CALCULI.items()
    )
    chains = ont_data["tbox"].get("property_chains") or []
    closure_derived = (ont_data.get("closure") or {}).get("derived") or []
    chain_rows = "\n".join(
        f'<tr data-filter-item data-kind="chain"><td><code>{escape(ch["id"])}</code></td>'
        f'<td><code>{escape(ch["first"])}</code> ∘ <code>{escape(ch["second"])}</code> ⊑ <code>{escape(ch["implies"])}</code></td>'
        f'<td>{escape(ch["reason"])}</td></tr>'
        for ch in chains
    )
    derived_rows = "\n".join(
        f'<tr data-filter-item data-kind="chain"><td><code>s{int(d["stratum"])}</code></td>'
        f'<td><code>({escape(d["fact"][1])}, {escape(d["fact"][0])}, {escape(d["fact"][2])})</code></td>'
        f'<td><code>{escape(d["rule"])}</code></td>'
        f'<td>{escape("; ".join(f"({p[1]}, {p[0]}, {p[2]})" for p in d["premises"]))}</td></tr>'
        for d in closure_derived
    )
    class_row_parts = []
    for c in ont_data["tbox"]["classes"]:
        tags = []
        if c.get("kind"):
            tags.append(f'<span class="badge">{escape(c["kind"])}</span>')
        if c.get("subClassOf"):
            tags.append(f'<span class="badge">subClassOf {escape(c["subClassOf"])}</span>')
        for disj in c.get("disjointWith") or ():
            tags.append(f'<span class="badge">disjointWith {escape(disj)}</span>')
        tag_html = f'<div class="ont-tags">{"".join(tags)}</div>' if tags else ""
        class_row_parts.append(
            f'<tr data-filter-item data-kind="class"><td><code>{escape(c["id"])}</code>{tag_html}</td>'
            f'<td>{escape(c.get("role", "").capitalize())}</td>'
            f'<td>{escape(c["definition"])}</td></tr>'
        )
    class_rows = "\n".join(class_row_parts)
    disjoint_groups = ont_data["tbox"].get("disjoint_groups") or []
    disjoint_note = ""
    if disjoint_groups:
        items = " · ".join(
            f'<code>{escape(g["id"])}</code> ({len(g.get("classes") or ())} mutually disjoint classes)'
            for g in disjoint_groups
        )
        disjoint_note = f'<p class="site-note">Declared disjoint partitions: {items}.</p>'
    rel_row_parts = []
    for r in ont_data["tbox"]["relations"]:
        props = r.get("properties") or ()
        tag_html = (
            '<div class="ont-tags">' + "".join(f'<span class="badge">{escape(p)}</span>' for p in props) + '</div>'
            if props else ""
        )
        rel_row_parts.append(
            f'<tr data-filter-item data-kind="relation"><td><code>{escape(r["id"])}</code>{tag_html}</td>'
            f'<td><code>{escape(r["domain"])}</code> → <code>{escape(r["range"])}</code></td>'
            f'<td>{escape(r["definition"])}</td></tr>'
        )
    rel_rows = "\n".join(rel_row_parts)
    mech_rows = "\n".join(
        f'<tr data-filter-item data-kind="mechanism"><td><code>{escape(m["id"])}</code></td>'
        f'<td>{escape(m["name"])}</td>'
        f'<td>{escape(", ".join(m["primary"]))}</td>'
        f'<td>{escape(m["discriminating_test"])}</td></tr>'
        for m in ont_data["mechanisms"].values()
    )
    caveat_rows = "\n".join(
        f'<tr data-filter-item data-kind="caveat"><td><code>{escape(cav)}</code></td>'
        f'<td>{escape(", ".join(spec.get("masks") or ()))}</td>'
        f'<td>{escape(spec["unmask_action"])}</td></tr>'
        for cav, spec in sorted(ont_data["caveats"].items())
    )
    total_entries = s["classes"] + s["relations"] + len(chains) + len(closure_derived) + s["mechanisms"] + s["caveats"]
    return f"""<details class="disclosure const-disclosure" id="o-calc">
<summary>Four inference calculi (deduction, induction, abduction, analogy)</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Calculus</th><th>Role in DesignVerify</th></tr></thead>
<tbody>{calc_rows}</tbody></table></div>
</details>
<section class="const-section" aria-labelledby="o-map">
<h2 id="o-map">Formal ontology map</h2>
<p>Deterministic build-time view of all {s["classes"]} classes and {s["relations"]} typed relations generated from <code>graph/ontology.yaml</code>. No external libraries or layout jitter; full text tables follow below.</p>
<div class="intro-links"><a href="ontology.json">ontology.json</a><a href="ontology.ontopsy">ontology.ontopsy</a><a href="ontology.ontopsy.json">ontology.ontopsy.json</a><a href="ontology-ir.json">ontology-ir.json</a></div>
{_tbox_svg(ont_data)}
{_prereq_cascade_svg(ont_data)}
</section>
<section class="ref-filter interactive" aria-label="Filter ontology">
<div class="ref-filter-row">
<label>Search classes, relations, chains, mechanisms or caveats<input id="ref-query" type="search" autocomplete="off" spellcheck="false" placeholder="e.g. contrast, Caveat, focus"></label>
<label>Kind<select id="ref-kind" autocomplete="off">
<option value="">All entries</option>
<option value="class">Classes</option>
<option value="relation">Relations</option>
<option value="chain">Property chains &amp; closure</option>
<option value="mechanism">Failure mechanisms</option>
<option value="caveat">Caveats</option>
</select></label>
</div>
<p class="ref-filter-status" id="ref-status" role="status">{total_entries} entries</p>
</section>
<details class="disclosure const-disclosure" id="o-classes">
<summary>Ontology classes ({s["classes"]})</summary>
{disjoint_note}
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Class</th><th>Role</th><th>Definition</th></tr></thead>
<tbody>{class_rows}</tbody></table></div>
</details>
<details class="disclosure const-disclosure" id="o-rels">
<summary>Typed relations ({s["relations"]})</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Relation</th><th>Signature</th><th>Definition</th></tr></thead>
<tbody>{rel_rows}</tbody></table></div>
</details>
<details class="disclosure const-disclosure" id="o-chains">
<summary>Property chains &amp; derived closure ({len(chains)} rules, {len(closure_derived)} derived triples)</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Chain</th><th>Composition law</th><th>Reason</th></tr></thead>
<tbody>{chain_rows}</tbody></table></div>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Stratum</th><th>Derived triple</th><th>Rule</th><th>Premises</th></tr></thead>
<tbody>{derived_rows}</tbody></table></div>
</details>
<details class="disclosure const-disclosure" id="o-mechs">
<summary>Failure mechanisms ({s["mechanisms"]}, covering {s["mechanism_covered_rules"]}/{s["rules"]} rules)</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Mechanism</th><th>Name</th><th>Primary rules</th><th>Discriminating test</th></tr></thead>
<tbody>{mech_rows}</tbody></table></div>
</details>
<details class="disclosure const-disclosure" id="o-caveats">
<summary>Observation caveats ({s["caveats"]})</summary>
<div class="const-scroll"><table class="const-table">
<thead><tr><th>Caveat</th><th>Masked rules</th><th>Unmask action</th></tr></thead>
<tbody>{caveat_rows}</tbody></table></div>
</details>"""


def _rules_index_json(rules, by_rule, primaries, automation, descriptions):
    page_rules, look_rules, live_rules = automation
    items = []
    for rid in sorted(rules):
        rule = rules[rid]
        if adopted(rule) and rid in by_rule:
            items.append({
                "id": rid,
                "status": "adopted",
                "title": rule["title"],
                "level": rule["level"],
                "tier": rule.get("tier", ""),
                "axiom": rule.get("axiom"),
                "proof_ceiling": proof_ceiling(rule),
                "verification_calculus": verification_calculus(rule),
                "scope": scope_label(by_rule[rid].get("when")),
                "check": rule["check"],
                "automated_by": automated_by(rid, automation),
                "requirement": render(rule["rule"]),
                "intent_guidance": descriptions[rid]["intent_guidance"],
                "remedy": by_rule[rid]["remedy"],
                "anchor": f"examples.html#{primaries[rid]}",
            })
    return json.dumps(items, ensure_ascii=False, separators=(",", ":")) + "\n"


def _audit_meta_js(rules, by_rule, primaries, mechanisms=None):
    page_rules, _, _ = automation_sets()
    tested = sorted(rid for rid in page_rules if rid in by_rule and adopted(rules[rid]))
    titles = {rid: rules[rid]["title"] for rid in sorted(by_rule) if adopted(rules[rid])}
    anchors = {rid: f"#{primaries[rid]}" for rid in sorted(by_rule) if rid in primaries}
    meta = {
        rid: {
            "level": rules[rid]["level"],
            "tier": rules[rid].get("tier", ""),
            "axiom": rules[rid].get("axiom"),
        }
        for rid in sorted(by_rule) if adopted(rules[rid])
    }
    payload = {
        "limits": dict(LIMITS),
        "titles": titles,
        "anchors": anchors,
        "meta": meta,
        "total": len(by_rule),
        "tested": sum(1 for r in tested if r != "state-focus-visible"),
        "tested_cli": len(tested),
    }
    if mechanisms:
        payload["mechanisms"] = [
            {
                "id": mid,
                "name": m["name"],
                "primary": list(m.get("primary") or ()),
                "secondary": list(m.get("secondary") or ()),
                "summary": m.get("summary", ""),
                "remedy": m.get("remedy", ""),
            }
            for mid, m in sorted(mechanisms.items())
        ]
    return "window.AuditMeta = " + json.dumps(payload, ensure_ascii=False, separators=(",", ":")) + ";\n"


def _shared_symbols(template, markup):
    """Copy the reader's symbols, and the gradients they use, for drawings shown on another page."""
    found, wanted = {}, re.findall(r'<use href="#([\w-]+)"', markup)
    while wanted:
        key = wanted.pop()
        if key in found:
            continue
        match = re.search(rf'<(symbol|linearGradient) id="{key}".*?</\1>', template, re.S)
        if not match:
            raise ValueError(f"examples.html: missing shared symbol {key}")
        found[key] = match[0]
        wanted += re.findall(r"url\(#([\w-]+)\)", match[0])
    return ('<svg width="0" height="0" aria-hidden="true" style="position:absolute"><defs>\n'
            + "\n".join(found.values()) + "\n</defs></svg>")


def _case_band(label, key, headline, picture, summary, action):
    return f"""<div class="band">
<header><p class="product site-kicker">{escape(label)}</p><h2 id="title-{key}">{escape(headline)}</h2></header>
{picture}
<div class="next"><p class="site-lead">{escape(summary)}</p>{action}</div>
</div>"""


PUBLIC_SITE_REPORTS = (
    ("ai-slop-demo", "NovaPulse AI (specimen)"),
    ("pypi", "PyPI"),
    ("eff", "EFF"),
    ("git-scm", "Git"),
    ("sqlite", "SQLite"),
    ("hacker-news", "Hacker News"),
    ("gov-uk", "GOV.UK"),
)


def _public_site_reports_section():
    """Render links to saved web-example/ static audits with detection and advisory remedies."""
    items = []
    for slug, site_name in PUBLIC_SITE_REPORTS:
        json_path = ROOT / "web-example" / slug / "report.json"
        html_path = ROOT / "web-example" / slug / "report.html"
        if not json_path.is_file() or not html_path.is_file():
            continue
        data = json.loads(json_path.read_text(encoding="utf-8"))
        counts = data.get("counts") or {}
        findings = data.get("findings") or []
        fail_n = int(counts.get("FAIL", 0))
        rev_n = int(counts.get("REVIEW", 0))
        unk_n = int(counts.get("UNKNOWN", 0))
        text_runs = int(counts.get("text_runs", 0))
        targets = int(counts.get("targets", 0))
        targets_unm = int(counts.get("targets_unmeasured", 0))
        verdict = str(data.get("verdict") or "unverified")

        fail_by_rule = Counter(f.get("rule") for f in findings if f.get("status") == "FAIL" and f.get("rule"))
        rev_by_rule = Counter(f.get("rule") for f in findings if f.get("status") == "REVIEW" and f.get("rule"))
        unk_by_rule = Counter(f.get("rule") for f in findings if f.get("status") == "UNKNOWN" and f.get("rule"))
        fail_rule_set = set(fail_by_rule)

        det_bits = []
        if fail_by_rule:
            top_fail = ", ".join(f"{r} ({n})" for r, n in fail_by_rule.most_common(3))
            first_fail = next((f for f in findings if f.get("status") == "FAIL"), None)
            sample = ""
            if first_fail and first_fail.get("observed"):
                sample = f" (for example {first_fail['observed']})"
            det_bits.append(f"{fail_n} FAIL: {top_fail}{sample}.")
        else:
            det_bits.append("0 FAIL in static capture.")
        if targets == 0 and targets_unm > 0:
            det_bits.append(f"0 of {targets_unm} control targets sized (stylesheet unavailable).")
        if rev_by_rule:
            top_rev = ", ".join(f"{r} ({n})" for r, n in rev_by_rule.most_common(3))
            det_bits.append(f"Top REVIEW: {top_rev}.")
        if unk_by_rule:
            det_bits.append(f"{unk_n} UNKNOWN caveat{'s' if unk_n != 1 else ''}.")
        detection = " ".join(det_bits)

        abd = (data.get("diagnosis") or {}).get("abduction") or {}
        hyps = abd.get("hypotheses") or []
        top_hyp = hyps[0] if hyps and isinstance(hyps[0], dict) else {}
        cand_map = {
            str(m.get("id")): m
            for m in (abd.get("candidate_mechanisms") or ())
            if isinstance(m, dict) and m.get("id")
        }
        remedy_rows = []
        for idx, mid in enumerate(top_hyp.get("mechanisms") or ()):
            m = cand_map.get(str(mid))
            if m and m.get("remedy"):
                covered = set(m.get("covered") or ())
                remedy_rows.append((not bool(fail_rule_set & covered), idx, str(m["remedy"]).strip()))
        if not remedy_rows:
            for idx, text in enumerate(top_hyp.get("remedies") or ()):
                if text:
                    remedy_rows.append((True, idx, str(text).strip()))
        remedy_rows.sort()
        unique_remedies = []
        for _, _, text in remedy_rows:
            if text not in unique_remedies:
                unique_remedies.append(text)
            if len(unique_remedies) == 1:
                break
        correction = " ".join(unique_remedies) or "Re-run with --live or inspect unmeasured caveats manually."
        def _delta_txt(before_v: int, after_v: int) -> str:
            return f"{before_v} → {after_v}" if before_v != after_v else f"{after_v}"
        preview = data.get("autofix") or {}
        delta = preview.get("delta")
        link_text = "Compare screenshots" if preview.get("visual_change") else "Open annotated report"
        if isinstance(delta, dict):
            meta = (
                f"Static: {_delta_txt(fail_n, int(delta.get('fail_after', 0)))} FAIL · "
                f"{_delta_txt(rev_n, int(delta.get('review_after', 0)))} REVIEW · "
                f"{_delta_txt(unk_n, int(delta.get('unknown_after', 0)))} UNKNOWN "
                f"({text_runs} text, {targets} targets)"
            )
        else:
            meta = f"Static verdict: {verdict} · {fail_n} FAIL · {rev_n} REVIEW · {unk_n} UNKNOWN · {text_runs} text / {targets} targets"

        items.append(f"""<li>
<div class="report-head">
<div>
<h3>{escape(site_name)}</h3>
<p class="site-note">{escape(meta)}</p>
</div>
<div class="report-links">
<a href="../web-example/{escape(slug)}/report.html">{link_text}</a>
<a href="../web-example/{escape(slug)}/report.json">JSON</a>
</div>
</div>
<dl class="report-pair">
<div><dt class="site-kicker">Detection</dt><dd>{escape(detection)}</dd></div>
<div><dt class="site-kicker">Proposed correction (advisory)</dt><dd>{escape(correction)}</dd></div>
</dl>
</li>""")

    if not items:
        return ""
    return f"""<section class="case public-reports" id="public-reports" tabindex="-1" aria-labelledby="title-public-reports">
<header class="public-reports-head">
<p class="site-kicker">Real-world static checks &amp; AI-slop specimen</p>
<h2 id="title-public-reports">Public site reports</h2>
<p class="site-lead">An LLM reviewed each site’s findings and proposed changes. DesignVerify remeasured them and checked mechanical fixes on an isolated copy with page scripts disabled. Compare screenshots where the rendering changed. Zero observed failures is not certification.</p>
</header>
<ul class="report-list site-rows">
{chr(10).join(items)}
</ul>
</section>"""


def _cases_directory(screens, journeys, template):
    """Open each product on the screen where its main journey fails, then list the rest."""
    sections = []
    for domain, product in EXAMPLE_DOMAINS.items():
        step, summary, caption = PRODUCT_CASES[domain]
        main, key = _example_anchor(domain, "journey"), f"case-{domain}"
        rows = []
        for anchor, record, challenge in journeys[domain]:
            if anchor != main:
                rows.append(_directory_row(f"examples.html#{anchor}", record["title"], challenge, anchor))
                continue
            name = record["title"]
            sample_html = re.sub(
                r'^<div class="sample([^"]*)"',
                r'<div class="sample\1" aria-hidden="true"',
                record["steps"][step]["sample"],
                count=1,
            )
            picture = f"""<figure class="site-panel" id="{main}" tabindex="-1">
{sample_html}
<figcaption><strong>{escape(caption)}</strong> <a href="examples.html#{main}">All {len(record["steps"])} steps: {escape(name)}</a></figcaption>
</figure>"""
        first = screens[domain][0]
        topic, _ = SCREEN_TOPICS[first.partition("screen-")[2]]
        rows.append(_directory_row(f"examples.html#{first}", f"Browse {len(screens[domain])} {product} screens",
                                   f"One at a time, starting with {topic}"))
        action = f'<a class="site-action" href="../examples/{domain}.html">Practise: {escape(name)}</a>'
        # The page says EHR here first.
        label = product.replace("EHR", "EHR (electronic health record)")
        sections.append(f"""<section class="case" id="{key}" data-domain="{domain}" tabindex="-1" aria-labelledby="title-{key}">
{_case_band(label, key, name, picture, summary, action)}
<h3>More from {escape(product)}</h3>
<ul class="more site-rows">
{chr(10).join(rows)}
</ul>
</section>""")
    drawings = "\n".join(sections)
    public_reports = _public_site_reports_section()
    jumps = [f'<li><a href="#case-{domain}">{escape(product)}</a></li>' for domain, product in EXAMPLE_DOMAINS.items()]
    if public_reports:
        jumps.append('<li><a href="#public-reports">Public site reports</a></li>')
    return _directory_page("Cases", f"""{_shared_symbols(template, drawings)}
<header class="intro">
<h1>Cases</h1>
<div><p class="site-lead">Small flaws break real tasks. Follow one of four failures, then practise the recovery.</p>
<nav class="claims" aria-label="Cases">
<ul>
{chr(10).join(jumps)}
</ul></nav></div>
</header>
{drawings}
{public_reports}
<footer><a href="../audit.html">Audit a design</a><a href="rules.html">Browse rules</a></footer>""", styles=("site.css", "samples.css", "directories.css"))

