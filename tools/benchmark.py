"""Held-out Gate #4 calibration and independent, zero-tolerance detector regressions."""
from __future__ import annotations

import asyncio
from collections import Counter
import math
from pathlib import Path
import re
from tempfile import TemporaryDirectory
import time
from typing import Any

import yaml

import calculus
import catalog
import chrome
import pagecheck
import ui_extract
import ui_model


_COMMON_HEAD = """<!doctype html>
<html lang="en"><head><meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>{title}</title>
<style>
  body {{ margin: 0; font-family: Arial, sans-serif; font-size: 16px; line-height: 1.5; color: #1a1f24; background: #ffffff; }}
  main {{ max-width: 720px; margin: 0 auto; padding: 24px; }}
  h1 {{ font-size: 28px; line-height: 1.25; margin: 0 0 12px; }}
  a {{ color: #0a4d8c; text-decoration: underline; }}
  button {{ font: inherit; min-height: 44px; min-width: 44px; padding: 8px 16px; border: 1px solid #1a1f24; background: #f2f5f7; color: #1a1f24; }}
  {extra_css}
</style></head><body>{body}</body></html>"""


def _page(
    pid: str, kind: str, title: str, body: str, expected_rules: tuple[str, ...] = (), extra_css: str = "",
    *, slice_name: str = "synthetic", paint_gap: str | None = None,
) -> dict:
    # Native field and embedded media paint cannot be sampled. Test those detectors
    # as strict regressions, never as evidence for held-out discrimination.
    return {
        "id": pid,
        "kind": kind,
        "slice": "regression" if paint_gap else slice_name,
        "paint_gap": paint_gap,
        "title": title,
        "html": _COMMON_HEAD.format(title=title, body=body, extra_css=extra_css),
        "expected_rules": tuple(expected_rules),
    }


CORPUS: tuple[dict[str, Any], ...] = (
    # --- 10 diverse clean pages (ground truth: 0 expected faults) ---
    _page(
        "clean-prose", "clean", "Editorial Article",
        "<main><h1>Field Notes</h1><p>Short readable copy with high contrast and clear hierarchy.</p>"
        "<p>Follow the <a href='#details'>full notes</a> for methodology and references.</p>"
        "<section id='details'><h2>Details</h2><p>Measurements use exact arithmetic.</p></section></main>",
    ),
    _page(
        "clean-dark-dashboard", "clean", "Dark Metrics",
        "<main><h1>Service Overview</h1><p>All regions responding normally.</p>"
        "<section aria-label='Summary'><p>Latency: 42 ms</p><button type='button'>Refresh status</button></section></main>",
        extra_css="body { background: #121519; color: #e2e6ec; } button { background: #1f2630; color: #e2e6ec; border-color: #7c8798; } a { color: #8cbcff; }",
    ),
    _page(
        "clean-tabular", "clean", "Quarterly Ledger",
        "<main><h1>Quarterly Figures</h1><table><thead><tr><th>Quarter</th><th>Revenue</th></tr></thead>"
        "<tbody><tr><td>Q1</td><td class='n'>1,240</td></tr><tr><td>Q2</td><td class='n'>1,385</td></tr>"
        "<tr><td>Q3</td><td class='n'>1,512</td></tr></tbody></table></main>",
        extra_css="table { border-collapse: collapse; width: 100%; } th, td { padding: 8px; border-bottom: 1px solid #cbd2d9; text-align: left; } .n { font-variant-numeric: tabular-nums; }",
    ),
    _page(
        "clean-asymmetric", "clean", "Studio Notes",
        "<main class='grid'><div><h1>Selected Work</h1><p>Asymmetric columns keep reading width calm.</p></div>"
        "<aside><h2>Index</h2><p>Updated monthly for archived studies.</p></aside></main>",
        extra_css=".grid { display: grid; grid-template-columns: 2fr 1fr; gap: 24px; } aside { background: #f2f4f7; border: 1px solid #9aa5b1; padding: 16px; } @media (max-width: 600px) { .grid { grid-template-columns: 1fr; } }",
    ),
    _page(
        "clean-tabs", "clean", "Account Tabs",
        "<main><h1>Workspace</h1><div role='tablist' aria-label='Sections'>"
        "<button id='t1' role='tab' type='button' aria-controls='p1' aria-selected='true'>Overview</button>"
        "<button id='t2' role='tab' type='button' aria-controls='p2' aria-selected='false'>Billing</button></div>"
        "<div id='p1' role='tabpanel' aria-labelledby='t1' tabindex='0'><p>Active workspace summary.</p></div>"
        "<div id='p2' role='tabpanel' aria-labelledby='t2' hidden><p>Invoice archive.</p></div></main>",
    ),
    _page(
        "clean-form", "clean", "Contact Form",
        "<main><h1>Contact</h1><form><label for='email'>Email</label>"
        "<input id='email' type='email' autocomplete='email' required>"
        "<button type='submit'>Send message</button></form></main>",
        paint_gap="field",
        extra_css="label { display: block; margin-bottom: 4px; } input { font: inherit; min-height: 44px; padding: 8px; border: 1px solid #1a1f24; display: block; margin-bottom: 12px; width: 100%; box-sizing: border-box; }",
    ),
    _page(
        "clean-modal", "clean", "Modal Dialog",
        "<main><h1>Settings</h1><p>Preferences are saved locally.</p>"
        "<dialog open aria-labelledby='dlg-title'><h2 id='dlg-title'>Saved notice</h2>"
        "<p>Changes applied cleanly.</p><button type='button'>Close</button></dialog></main>",
        extra_css="dialog { border: 1px solid #1a1f24; background: #fff; color: #1a1f24; overscroll-behavior: contain; padding: 16px; }",
    ),
    _page(
        "clean-cards", "clean", "Card Grid",
        "<main><h1>Modules</h1><div class='cards'><article><h2>Parser</h2><p>Strict token validation.</p></article>"
        "<article><h2>Checker</h2><p>Deterministic rule checks.</p></article></div></main>",
        extra_css=".cards { display: grid; grid-template-columns: repeat(auto-fit, minmax(220px, 1fr)); gap: 16px; } article { border: 1px solid #7b8794; padding: 16px; background: #ffffff; }",
    ),
    _page(
        "clean-motion-reduced", "clean", "Animated Status",
        "<main><h1>Queue Status</h1><p>Running</p><div class='pulse'></div>"
        "<button type='button'>Pause animation</button></main>",
        extra_css="@keyframes p { from { opacity: 0.7; } to { opacity: 1; } } .pulse { height: 24px; background: currentColor; animation: p 2s infinite; } @media (prefers-reduced-motion: reduce) { .pulse { animation: none; } }",
    ),
    _page(
        "clean-svg", "clean", "Architecture Diagram",
        "<main><h1>System Map</h1><svg width='240' height='120' viewBox='0 0 240 120' role='img' aria-label='Two connected nodes'>"
        "<title>Two connected nodes</title><rect x='10' y='30' width='80' height='60' fill='#e6edf5' stroke='#1a1f24'/>"
        "<rect x='150' y='30' width='80' height='60' fill='#e6edf5' stroke='#1a1f24'/>"
        "<line x1='90' y1='60' x2='150' y2='60' stroke='#1a1f24' stroke-width='2'/></svg></main>",
        paint_gap="media",
    ),
    # --- 10 subtly flawed pages (each seeds concrete measurable flaws) ---
    _page(
        "flawed-low-contrast", "flawed", "Muted Copy",
        "<main><h1>Status</h1><p class='muted'>Important account notice in faint grey text.</p></main>",
        expected_rules=("color-contrast",),
        extra_css=".muted { color: #9a9a9a; background: #ffffff; }",
    ),
    _page(
        "flawed-fake-control", "flawed", "Fake Control",
        "<main><h1>Actions</h1><p>Choose an option below.</p><div class='fake' onclick='void 0'>Continue</div></main>",
        expected_rules=("shape-signifiers",),
        extra_css=".fake { cursor: pointer; display: inline-block; padding: 12px 16px; border: 1px solid #1a1f24; }",
    ),
    _page(
        "flawed-visual-heading", "flawed", "Fake Heading",
        "<main><div class='big'>Overview Section</div><p>First ordinary body paragraph for median sizing.</p>"
        "<p>Second ordinary body paragraph for median sizing.</p></main>",
        expected_rules=("state-semantic-structure",),
        extra_css=".big { font-size: 28px; font-weight: 700; margin-bottom: 12px; }",
    ),
    _page(
        "flawed-unlabelled-form", "flawed", "Placeholder Form",
        "<main><h1>Sign in</h1><form><input type='text' placeholder='Email'>"
        "<button type='submit' aria-label=''></button></form></main>",
        expected_rules=("state-forms", "state-accessible-names"),
        paint_gap="field",
        extra_css="input { min-height: 44px; padding: 8px; border: 1px solid #1a1f24; }",
    ),
    _page(
        "flawed-ambiguous-siblings", "flawed", "Ambiguous Actions",
        "<main><h1>Saved Items</h1><button type='button'>Delete</button> <button type='button'>Delete</button></main>",
        expected_rules=("state-record-identity",),
    ),
    _page(
        "flawed-silent-truncation", "flawed", "Truncated Text",
        "<main><h1>Records</h1><p class='clip'>This extraordinarily long important diagnostic identifier is silently cut off with no reveal.</p></main>",
        expected_rules=("space-silent-truncation",),
        extra_css=".clip { width: 400px; max-width: 100%; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }",
    ),
    _page(
        "flawed-reading-order", "flawed", "Reversed Row",
        "<main><h1>Steps</h1><div class='rev'><span>First step text</span><span>Second step text</span></div></main>",
        expected_rules=("space-reading-order",),
        extra_css=".rev { display: flex; flex-direction: row-reverse; gap: 16px; }",
    ),
    _page(
        "flawed-unexposed-canvas", "flawed", "Opaque Canvas",
        "<main><h1>Chart</h1><p>Interactive graph below.</p><canvas width='360' height='220'></canvas></main>",
        expected_rules=("state-nonvisual-graph",),
        paint_gap="media",
    ),
    _page(
        "flawed-unpausable-motion", "flawed", "Endless Spinner",
        "<main><h1>Syncing</h1><p>Working</p><div class='spin'></div></main>",
        expected_rules=("time-pause",),
        extra_css="@keyframes s { from { opacity: 0.4; } to { opacity: 1; } } .spin { height: 24px; background: currentColor; animation: s 1.2s infinite; }",
    ),
    _page(
        "flawed-weak-figure-ground", "flawed", "Faint Panel",
        "<main><h1>Summary</h1><aside class='faint'>Secondary note with barely perceptible tint and no border.</aside></main>",
        expected_rules=("depth-figure-ground",),
        extra_css=".faint { background: #f7f7f7; padding: 16px; border: 0; box-shadow: none; }",
    ),
    # --- 5 realistic messy CLEAN pages (ground truth: 0 expected faults) ---
    _page(
        "clean-utility-grid", "clean", "Operations Console",
        "<div class='shell'><nav aria-label='Workspace'><a href='#overview'>Overview</a>"
        "<a href='#queues'>Queues</a><a href='#reports'>Reports</a></nav>"
        "<main id='overview'><h1>Operations Console</h1>"
        "<div class='kpis'>"
        "<article class='card'><h2>Active workers</h2><p class='num'>24</p><span class='badge'>Healthy</span></article>"
        "<article class='card'><h2>Median latency</h2><p class='num'>38 ms</p><span class='badge'>Nominal</span></article>"
        "<article class='card'><h2>Open alerts</h2><p class='num'>0</p><span class='badge'>Clear</span></article>"
        "</div><section id='queues'><h2>Queues</h2><p>Background jobs are draining on schedule.</p></section>"
        "<section id='reports'><h2>Reports</h2><p>Daily digests exported cleanly.</p></section></main></div>",
        extra_css=(
            ":root { --bg: #f8fafc; --ink: #1e293b; --card: #ffffff; --line: #64748b; }"
            "body { background: var(--bg); color: var(--ink); }"
            ".shell { display: grid; grid-template-columns: 180px 1fr; gap: 24px; max-width: 960px; margin: 0 auto; padding: 24px; }"
            "nav { display: flex; flex-direction: column; gap: 8px; }"
            "nav a { display: inline-flex; align-items: center; min-height: 44px; padding: 0 8px; }"
            "main { max-width: none; padding: 0; margin: 0; }"
            ".kpis { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin: 16px 0; }"
            ".card { background: var(--card); border: 1px solid var(--line); padding: 16px; }"
            ".card h2 { font-size: 16px; margin: 0 0 8px; }"
            ".num { font-size: 20px; font-weight: 700; font-variant-numeric: tabular-nums; margin: 0 0 8px; }"
            ".badge { display: inline-block; padding: 2px 8px; background: #e2e8f0; color: #0f172a; font-size: 14px; border: 1px solid #64748b; }"
            "@media (max-width: 600px) { .shell, .kpis { grid-template-columns: 1fr; } }"
        ),
        slice_name="realistic",
    ),
    _page(
        "clean-dark-toggle-app", "clean", "Theme Aware Reader",
        "<a class='skip' href='#content'>Skip to main content</a>"
        "<header class='top'><strong>Field Manual</strong> <nav aria-label='Sections'><a href='#s1'>Setup</a> <a href='#s2'>Checks</a></nav></header>"
        "<main id='content'><h1>Theme Aware Reader</h1>"
        "<section id='s1' class='panel'><h2>Setup</h2><p>Color variables adapt cleanly between light and dark themes.</p></section>"
        "<section id='s2' class='panel'><h2>Checks</h2><p>Sticky header offsets anchor scroll positions cleanly.</p>"
        "<button type='button'>Copy link</button></section></main>",
        extra_css=(
            ":root { --bg: #ffffff; --fg: #0f172a; --surf: #f1f5f9; --line: #475569; --link: #0a4d8c; }"
            "@media (prefers-color-scheme: dark) { :root { --bg: #0f172a; --fg: #cbd5e1; --surf: #1e293b; --line: #94a3b8; --link: #93c5fd; } }"
            "body { background: var(--bg); color: var(--fg); }"
            "a { color: var(--link); display: inline-flex; align-items: center; min-height: 28px; padding: 2px 6px; }"
            ".skip { display: inline-flex; align-items: center; min-height: 28px; padding: 4px 12px; }"
            ".top { position: sticky; top: 0; background: var(--surf); border-bottom: 1px solid var(--line); padding: 12px 24px; display: flex; justify-content: space-between; align-items: center; gap: 16px; flex-wrap: wrap; }"
            ".panel { background: var(--surf); border: 1px solid var(--line); padding: 16px; margin-bottom: 16px; scroll-margin-top: 72px; }"
            "button { background: var(--surf); color: var(--fg); border: 1px solid var(--line); }"
        ),
        slice_name="realistic",
    ),
    _page(
        "clean-data-table-toolbar", "clean", "Invoice Ledger",
        "<main><h1>Invoice Ledger</h1>"
        "<form class='bar'><label for='q'>Filter invoices</label><input id='q' type='search' name='q'>"
        "<button type='submit'>Apply filter</button></form>"
        "<p><output aria-live='polite'>Showing 2 of 2 invoices</output></p>"
        "<table><thead><tr><th>ID</th><th>Client</th><th>Amount</th><th>Action</th></tr></thead>"
        "<tbody id='p1'>"
        "<tr><td>INV-101</td><td>Northwind</td><td class='n'>$1,240.00</td><td><button type='button'>View INV-101</button></td></tr>"
        "<tr><td>INV-102</td><td>Contoso</td><td class='n'>$890.00</td><td><button type='button'>View INV-102</button></td></tr>"
        "</tbody></table>"
        "<section id='p2'><h2>Archived pages</h2><p>Older invoices remain accessible in the archive.</p></section>"
        "<nav class='pager' aria-label='Pagination'><a href='#p1' aria-current='page'>Page 1</a><a href='#p2'>Page 2</a></nav></main>",
        extra_css=(
            ".bar { display: flex; gap: 12px; align-items: flex-end; flex-wrap: wrap; margin-bottom: 12px; }"
            "label { display: block; margin-bottom: 4px; }"
            "input { font: inherit; min-height: 44px; padding: 8px; border: 1px solid #1a1f24; box-sizing: border-box; }"
            "table { width: 100%; border-collapse: collapse; margin: 12px 0; }"
            "th, td { padding: 8px; border-bottom: 1px solid #94a3b8; text-align: left; }"
            ".n { font-variant-numeric: tabular-nums; }"
            ".pager { display: flex; gap: 16px; margin-top: 12px; }"
            ".pager a { display: inline-flex; align-items: center; min-height: 44px; }"
            "@media (max-width: 600px) { table, thead, tbody, tr, th, td { display: block; } }"
        ),
        paint_gap="field",
    ),
    _page(
        "clean-llm-landing", "clean", "Static Check Platform",
        "<header class='hero'><div class='inner'><h1>Ship reliable interfaces</h1>"
        "<p>Automated geometry and semantics checks without guesswork.</p>"
        "<a class='cta' href='#pricing'>View plans</a></div></header>"
        "<main><section class='features'>"
        "<article class='card'><h2>Contrast</h2><p>Exact WCAG luminance ratios.</p></article>"
        "<article class='card'><h2>Reflow</h2><p>Tests narrow 320 px layouts.</p></article>"
        "<article class='card'><h2>Semantics</h2><p>Checks names, roles, and landmarks.</p></article>"
        "</section><section id='pricing'><h2>Plans</h2>"
        "<table><thead><tr><th>Tier</th><th>Monthly</th></tr></thead>"
        "<tbody><tr><td>Team</td><td class='n'>$49</td></tr><tr><td>Org</td><td class='n'>$199</td></tr></tbody></table>"
        "</section><section><h2>FAQ</h2>"
        "<details open><summary>How is billing calculated?</summary><p>Monthly per active seat with no hidden overages.</p></details>"
        "</section></main><footer><div class='inner'><p>Copyright Example Corp.</p></div></footer>",
        extra_css=(
            ".hero { background: #0f172a; color: #cbd5e1; padding: 32px 24px; }"
            ".inner { max-width: 720px; margin: 0 auto; }"
            ".cta { display: inline-flex; align-items: center; min-height: 44px; padding: 8px 16px; background: #e2e8f0; color: #0f172a; border: 1px solid #e2e8f0; text-decoration: none; font-weight: 700; }"
            ".features { display: grid; grid-template-columns: repeat(3, 1fr); gap: 16px; margin-bottom: 24px; }"
            ".card { border: 1px solid #475569; padding: 16px; background: #ffffff; }"
            ".card h2 { font-size: 18px; margin: 0 0 8px; }"
            "table { width: 100%; border-collapse: collapse; margin: 12px 0; }"
            "th, td { padding: 8px; border-bottom: 1px solid #94a3b8; text-align: left; }"
            ".n { font-variant-numeric: tabular-nums; }"
            "summary { min-height: 44px; display: flex; align-items: center; cursor: pointer; font-weight: 700; }"
            "footer { background: #f1f5f9; border-top: 1px solid #475569; padding: 16px 24px; margin-top: 24px; }"
            "@media (max-width: 600px) { .features { grid-template-columns: 1fr; } }"
        ),
        slice_name="realistic",
    ),
    _page(
        "clean-dialog-drawer-form", "clean", "Notification Preferences",
        "<main><h1>Workspace Settings</h1><p>Configure delivery preferences.</p>"
        "<dialog open aria-labelledby='pref-title'><h2 id='pref-title'>Notification Preferences</h2>"
        "<form><fieldset><legend>Digest options</legend>"
        "<label for='freq'>Digest frequency</label>"
        "<select id='freq' name='freq'><option>Daily</option><option>Weekly</option></select>"
        "<label for='note'>Routing note</label>"
        "<textarea id='note' name='note' rows='2'></textarea>"
        "</fieldset><div class='acts'>"
        "<button type='submit'>Save preferences</button>"
        "<button type='button'>Cancel</button></div></form></dialog></main>",
        extra_css=(
            "dialog { border: 1px solid #1e293b; background: #ffffff; color: #1a1f24; padding: 16px; overscroll-behavior: contain; max-width: 480px; width: calc(100% - 32px); box-sizing: border-box; }"
            "fieldset { border: 1px solid #475569; padding: 12px; margin: 12px 0; }"
            "label { display: block; margin: 8px 0 4px; }"
            "select, textarea { font: inherit; width: 100%; min-height: 44px; padding: 8px; border: 1px solid #1a1f24; box-sizing: border-box; }"
            ".acts { display: flex; gap: 12px; flex-wrap: wrap; }"
        ),
        paint_gap="field",
    ),
    # --- 5 realistic messy FLAWED pages (real-world + LLM failure modes) ---
    _page(
        "flawed-llm-hero-contrast-and-divs", "flawed", "Hero Landing",
        "<main><h1>Build faster today</h1>"
        "<p class='subtitle'>Automated audits delivered in seconds for modern teams.</p>"
        "<div class='cta' onclick='void 0'>Get started</div></main>",
        expected_rules=("color-contrast", "shape-signifiers"),
        extra_css=(
            ".subtitle { color: #94a3b8; background: #ffffff; }"
            ".cta { display: inline-block; cursor: pointer; padding: 12px 20px; border: 1px solid #1a1f24; background: #e2e8f0; }"
        ),
        slice_name="realistic",
    ),
    _page(
        "flawed-dark-mode-contrast-collapse", "flawed", "Dark Mode Collapse",
        "<main><h1>Release Summary</h1>"
        "<section class='card'><h2>Build status</h2>"
        "<p class='body-copy'>All services deployed without interruption.</p></section></main>",
        expected_rules=("color-contrast",),
        extra_css=(
            ".card { background: #ffffff; border: 1px solid #475569; padding: 16px; }"
            ".body-copy { color: #334155; }"
            "@media (prefers-color-scheme: dark) { body { background: #0f172a; color: #f8fafc; } .card { background: #0f172a; border-color: #94a3b8; } }"
        ),
        slice_name="realistic",
    ),
    _page(
        "flawed-dense-table-actions-and-clip", "flawed", "Admin Panel",
        "<main><h1>Orders</h1>"
        "<p class='cell-clip'>ORD-2026-LONG-REFERENCE-IDENTIFIER-99887766</p>"
        "<div class='row-acts'><button type='button'>Edit</button> <button type='button'>Edit</button></div></main>",
        expected_rules=("state-record-identity", "space-silent-truncation"),
        extra_css=(
            ".cell-clip { width: 230px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }"
            ".row-acts { display: flex; gap: 8px; }"
        ),
        slice_name="realistic",
    ),
    _page(
        "flawed-blocking-overlay-div", "flawed", "Blocking Backdrop",
        "<main><h1>Workspace</h1><p>Current project.</p></main>"
        "<div class='modal-backdrop'><button type='button' aria-label=''></button></div>",
        expected_rules=("state-modal-focus", "state-accessible-names"),
        extra_css=(
            ".modal-backdrop { position: fixed; inset: 128px 0 0; z-index: 50; background: rgba(15, 23, 42, 0.7); display: flex; align-items: center; justify-content: center; }"
        ),
        slice_name="realistic",
    ),
    _page(
        "flawed-mobile-reflow-and-tiny-target", "flawed", "Rigid Toolbar",
        "<main><div class='sheet'><h1>Dashboard</h1>"
        "<p>Fixed-width sheet overflows narrow screens.</p>"
        "<button class='tiny' type='button' aria-label='Filter'>+</button></div></main>",
        expected_rules=("type-user-scaling", "state-target-size"),
        extra_css=(
            ".sheet { width: 960px; }"
            ".tiny { width: 14px; height: 14px; min-width: 14px; min-height: 14px; padding: 0; font-size: 12px; line-height: 1; }"
        ),
        slice_name="realistic",
    ),
    # --- 3 clean realistic pages covering new static MUST rules (0 expected faults) ---
    _page(
        "clean-rtl-bdi", "clean", "RTL Record View",
        "<main dir='rtl' lang='ar'><h1>تفاصيل السجل</h1>"
        "<p>رقم المرجع <bdi>D-1042/A</bdi> والرابط <bdi>https://example.invalid/v1</bdi>.</p></main>",
        slice_name="realistic",
    ),
    _page(
        "clean-copyable-code-and-error", "clean", "Copyable Code and Wrapping Alert",
        "<main><h1>Diagnostics</h1>"
        "<p>Reference code: <code>REC-9941</code></p>"
        "<p role='alert'>Please enter a valid nine-digit routing number before saving.</p>"
        "<button type='button'>Copy code</button></main>",
        extra_css="button { user-select: none; } code { font-family: monospace; }",
        slice_name="realistic",
    ),
    _page(
        "clean-gentle-motion-with-pause", "clean", "Gentle Pulse",
        "<main><h1>Sync Monitor</h1>"
        "<p>Background sync active</p><div class='gentle'></div>"
        "<button type='button'>Pause animation</button></main>",
        extra_css="@keyframes g { from { opacity: 0.75; } to { opacity: 1; } } .gentle { height: 24px; background: currentColor; animation: g 1.5s infinite; } @media (prefers-reduced-motion: reduce) { .gentle { animation: none; } }",
        slice_name="realistic",
    ),
    # --- 3 flawed realistic pages covering all 4 new static MUST rules ---
    _page(
        "flawed-rapid-flashing", "flawed", "Rapid Flashing Banner",
        "<main><h1>Critical Notice</h1><p>ALERT</p><div class='blink'></div></main>",
        expected_rules=("time-flashing",),
        extra_css="@keyframes fl { from { opacity: 0; } to { opacity: 1; } } .blink { background: currentColor; animation: fl 0.2s infinite; width: 120px; height: 48px; }",
        slice_name="realistic",
    ),
    _page(
        "flawed-clipboard-and-clipped-error", "flawed", "Blocked Copy and Clipped Error",
        "<main><h1>Checkout</h1>"
        "<code class='no-copy'>ORD-2026-9941</code>"
        "<p role='alert' class='err-clip'>Please enter a valid nine-digit routing number before saving.</p></main>",
        expected_rules=("state-clipboard", "type-error-wrap"),
        extra_css=".no-copy { user-select: none; } .err-clip { width: 250px; white-space: nowrap; overflow: hidden; }",
        slice_name="realistic",
    ),
    _page(
        "flawed-rtl-unisolated-id", "flawed", "Unisolated RTL Identifier",
        "<main><h1>RTL Issue</h1><p dir='rtl'>سجل المريض D-1042/A يحتاج مراجعة</p></main>",
        expected_rules=("type-bidirectional",),
        slice_name="realistic",
    ),
    # --- 2 clean realistic pages for accessible canvas, critical amounts & graphemes ---
    _page(
        "clean-accessible-canvas", "clean", "Accessible Canvas Mirror",
        "<main><h1>Service Map</h1>"
        "<div class='wrap'><canvas width='360' height='220' aria-label='Service topology' aria-describedby='topo-desc'></canvas>"
        "<div id='topo-desc' role='treegrid' aria-label='Topology table'><div role='row'><span role='gridcell'>API</span></div></div></div></main>",
        paint_gap="media",
    ),
    _page(
        "clean-dosage-and-emoji", "clean", "Dosage and Graphemes",
        "<main><h1>Dosage Guide</h1>"
        "<p>Administer 0.5 mg IV or 5 mg orally. Clinician: 👩‍⚕️ Region: 🇯🇵.</p></main>",
        slice_name="realistic",
    ),
    # --- 2 flawed realistic pages for critical amounts & broken graphemes ---
    _page(
        "flawed-critical-amounts", "flawed", "Unsafe Dosage Format",
        "<main><h1>Prescription</h1><p>Administer .5 mg IV or 5.0 mg orally.</p></main>",
        expected_rules=("type-critical-amounts",),
        slice_name="realistic",
    ),
    _page(
        "flawed-broken-grapheme", "flawed", "Corrupted Graphemes",
        "<main><h1>Profile</h1><p>Truncated badge: \uFFFD and split flag \U0001F1EF</p></main>",
        expected_rules=("type-grapheme-integrity",),
        slice_name="realistic",
    ),
    # --- 4 clean + 4 flawed realistic paired pages covering art-history/optics/spatial static rules ---
    _page(
        "clean-protan-and-subtle-pattern", "clean", "High-Contrast Alert and Subtle Texture",
        "<main><h1>Night Status</h1><div class='stripe'><p class='ok'>Clear amber alert</p></div></main>",
        extra_css="body { background: #141923; color: #e6eaf0; } .stripe { width: 240px; height: 240px; padding: 16px; background: repeating-linear-gradient(45deg, #1b2230 0 28px, #212a3a 28px 56px); } .ok { color: #ffe4b5; background: #1b2230; }",
        slice_name="realistic",
    ),
    _page(
        "clean-sticky-with-scroll-margin", "clean", "Sticky Header With Scroll Margin",
        "<header><a href='#details'>Details</a></header>"
        "<main><h1>Guide</h1><section id='details'><h2>Details</h2><p>Ordinary wrapping text keeps value and unit together.</p></section></main>",
        extra_css="html { scroll-padding-top: 64px; } header { position: fixed; top: 0; left: 0; right: 0; height: 48px; padding: 0 24px; display: flex; align-items: center; background: #f2f5f7; border-bottom: 1px solid #1a1f24; } main { padding-top: 72px; }",
        slice_name="realistic",
    ),
    _page(
        "clean-proximity-snap-and-math", "clean", "Proximity Snap and Superscript",
        "<main><h1>Formula</h1><div class='snap' tabindex='0' aria-label='Formula scroll'><div class='item'>Dose: 75 mg/m<sup>2</sup></div></div></main>",
        extra_css=".snap { height: 100px; overflow: auto; scroll-snap-type: y proximity; } .item { height: 220px; }",
        slice_name="realistic",
    ),
    _page(
        "clean-live-delta-and-disabled-note", "clean", "Delta Live Region and Linked Reason",
        "<main><h1>Orders</h1><div aria-live='polite' aria-atomic='false'><p>Ready</p></div>"
        "<button disabled aria-describedby='why'>Submit order</button>"
        "<p id='why'>Add a shipping postcode first.</p>"
        "<p>" + ("Flush-left prose stays easy to scan across lines with even spacing between words. " * 4) + "</p></main>",
        slice_name="realistic",
    ),
    _page(
        "flawed-protan-and-pattern-glare", "flawed", "Protanopia Drop and Pattern Glare",
        "<main><h1>Alerts</h1><p class='red'>Critical alert</p><div class='glare'></div></main>",
        expected_rules=("color-protan-contrast", "color-pattern-glare"),
        extra_css="body { background: #111111; color: #e6eaf0; } .red { color: #ff3838; } .glare { width: 240px; height: 240px; background: repeating-linear-gradient(45deg, #fff 0 4px, #000 4px 8px); }",
        slice_name="realistic",
    ),
    _page(
        "flawed-sticky-and-word-break", "flawed", "Sticky Occlusion and Break-All",
        "<header><a href='#details'>Details</a></header>"
        "<main><h1>Guide</h1><p class='brk'>LongLatinSentenceThatShouldNotBreakMidWordAnywhere</p>"
        "<section id='details'><h2>Details</h2><p>Target section lacks scroll margin.</p></section></main>",
        expected_rules=("space-sticky-occlusion", "type-line-breaks"),
        extra_css="header { position: fixed; top: 0; left: 0; right: 0; height: 56px; padding: 0 24px; display: flex; align-items: center; background: #f2f5f7; border-bottom: 1px solid #1a1f24; } main { padding-top: 80px; } .brk { word-break: break-all; }",
        slice_name="realistic",
    ),
    _page(
        "flawed-snap-trap-and-math", "flawed", "Mandatory Snap Trap and Flattened Math",
        "<main><h1>Formula</h1><div class='snap'><div class='item'>Long card</div></div>"
        "<p>x<sup class='flat'>2</sup></p></main>",
        expected_rules=("state-scroll-fidelity", "type-math-notation"),
        extra_css=".snap { height: 100px; overflow: auto; scroll-snap-type: y mandatory; } .item { height: 220px; } .flat { vertical-align: baseline; font-size: 1em; }",
        slice_name="realistic",
    ),
    _page(
        "flawed-live-flood-disabled-and-justify", "flawed", "Live Flood, Silent Disabled and Justified Rivers",
        "<main><h1>Orders</h1><div aria-live='polite' aria-atomic='true'><p>Row 1</p><p>Row 2</p><p>Row 3</p></div>"
        "<button disabled title='Add postcode first'>Submit order</button>"
        "<p class='just'>" + ("Long justified sentence without hyphenation creates distractingly wide spaces between words. " * 4) + "</p></main>",
        expected_rules=("state-live-region-pacing", "state-disabled-reason", "type-flush-left"),
        extra_css=".just { text-align: justify; width: 320px; }",
        slice_name="realistic",
    ),
    # --- 8 messy clean real-world production pages (ground truth: 0 expected faults) ---
    _page(
        "rw-clean-popover-clamped", "clean", "Clamped Popover Menu",
        "<main><h1>Workspace</h1><button type='button' aria-expanded='true' aria-controls='pop'>Options</button>"
        "<div id='pop' class='pop' role='menu'><button type='button' role='menuitem'>Duplicate item</button><button type='button' role='menuitem'>Archive item</button></div></main>",
        extra_css=".pop { position: fixed; left: 24px; top: 96px; width: 200px; padding: 8px; background: #fff; border: 1px solid #1a1f24; display: flex; flex-direction: column; gap: 4px; } [role=menuitem] { min-height: 44px; text-align: left; cursor: pointer; }",
        slice_name="realworld",
    ),
    _page(
        "rw-clean-heatmap-gutters", "clean", "Heatmap With Gutters",
        "<main><h1>Regional Latency</h1><div class='hm' role='group' aria-label='Latency grid'>"
        "<div style='background:#deebf7;color:#111'>12</div><div style='background:#c6dbef;color:#111'>24</div><div style='background:#1f5a99;color:#fff'>36</div><div style='background:#08306b;color:#fff'>48</div>"
        "<div style='background:#e5f5e0;color:#111'>10</div><div style='background:#c7e9c0;color:#111'>20</div><div style='background:#1d6f3d;color:#fff'>30</div><div style='background:#00441b;color:#fff'>40</div>"
        "<div style='background:#fee6ce;color:#111'>15</div><div style='background:#fdd0a2;color:#111'>25</div><div style='background:#a63603;color:#fff'>35</div><div style='background:#7f2704;color:#fff'>45</div>"
        "</div><p>Units: ms (lower is faster).</p></main>",
        extra_css=".hm { display: grid; grid-template-columns: repeat(4, 48px); gap: 2px; } .hm > div { height: 32px; border: 1px solid #334155; display: flex; align-items: center; justify-content: center; font-variant-numeric: tabular-nums; }",
        slice_name="realworld",
    ),
    _page(
        "rw-clean-inline-validation", "clean", "Accessible Form Validation",
        "<main><h1>Sign in</h1><form><label for='email'>Email</label>"
        "<input id='email' type='email' autocomplete='email' aria-invalid='true' aria-errormessage='email-err'>"
        "<p id='email-err' class='field-error' role='alert'>Enter a valid email address.</p>"
        "<button type='submit'>Continue</button></form></main>",
        extra_css="label { display: block; margin-bottom: 4px; } input { min-height: 44px; padding: 8px; border: 1px solid #1a1f24; display: block; margin-bottom: 8px; width: 100%; box-sizing: border-box; } .field-error { color: #b02e22; }",
        paint_gap="field",
    ),
    _page(
        "rw-clean-dark-saas-shell", "clean", "Dark SaaS Shell",
        "<header><nav aria-label='Primary'><a href='#overview'>Overview</a><a href='#metrics'>Metrics</a></nav></header>"
        "<main id='overview'><h1>Service Health</h1><p>All worker pools healthy.</p>"
        "<section id='metrics'><h2>Latency</h2><table><thead><tr><th>Pool</th><th>p95</th></tr></thead>"
        "<tbody><tr><td>eu-west</td><td class='n'>34 ms</td></tr><tr><td>us-east</td><td class='n'>41 ms</td></tr><tr><td>ap-south</td><td class='n'>52 ms</td></tr></tbody></table></section></main>",
        extra_css="html { scroll-padding-top: 72px; } body { background: #11161d; color: #e6edf3; } header { position: fixed; top: 0; left: 0; right: 0; height: 56px; padding: 0 24px; display: flex; align-items: center; background: #1a222c; border-bottom: 1px solid #6e7681; } nav { display: flex; gap: 16px; } a { color: #79c0ff; } main { padding-top: 80px; } table { border-collapse: collapse; width: 100%; } th, td { padding: 8px; border-bottom: 1px solid #484f58; text-align: left; } .n { font-variant-numeric: tabular-nums; }",
        slice_name="realworld",
    ),
    _page(
        "rw-clean-ecommerce-cards", "clean", "Product Catalog Grid",
        "<main><h1>Monitors</h1><div class='grid'>"
        "<article class='card'><svg width='120' height='60' viewBox='0 0 120 60' role='img' aria-label='Studio display outline'><title>Studio display outline</title><rect x='10' y='8' width='100' height='44' fill='#dbeafe' stroke='#1e293b'/></svg><h2>Studio 27</h2><p class='price'>$649</p></article>"
        "<article class='card'><svg width='120' height='60' viewBox='0 0 120 60' role='img' aria-label='Desk display outline'><title>Desk display outline</title><rect x='10' y='8' width='100' height='44' fill='#e2e8f0' stroke='#1e293b'/></svg><h2>Desk 24</h2><p class='price'>$329</p></article>"
        "</div></main>",
        extra_css=".grid { display: grid; grid-template-columns: repeat(2, 1fr); gap: 16px; } .card { border: 1px solid #64748b; padding: 16px; background: #fff; } .price { font-weight: 700; font-variant-numeric: tabular-nums; } @media (max-width: 600px) { .grid { grid-template-columns: 1fr; } }",
        paint_gap="media",
    ),
    _page(
        "rw-clean-modal-scroll", "clean", "Scrollable Modal Dialog",
        "<main><h1>Release Notes</h1><dialog open aria-labelledby='rn-title'><h2 id='rn-title'>Changes</h2>"
        "<p>Line 1: deterministic builds.</p><p>Line 2: tighter contrast checks.</p><p>Line 3: faster teardown.</p>"
        "<p>Line 4: expanded calibration.</p><button type='button'>Close</button></dialog></main>",
        extra_css="dialog { width: 280px; max-height: 160px; overflow: auto; overscroll-behavior: contain; border: 1px solid #1a1f24; background: #fff; color: #1a1f24; padding: 16px; }",
        slice_name="realworld",
    ),
    _page(
        "rw-clean-bilingual-rtl", "clean", "Bilingual RTL Receipt",
        "<main><article dir='rtl' lang='ar'><h1>إيصال الدفع</h1>"
        "<p>رقم الفاتورة <bdi>INV-2026-0412</bdi> مكتمل بنجاح.</p></article></main>",
        extra_css="article { letter-spacing: 0; }",
        slice_name="realworld",
    ),
    _page(
        "rw-clean-data-table-status", "clean", "Ledger With Output Status",
        "<main><h1>Exports</h1><output id='st'>3 exports ready.</output>"
        "<p id='why'>Select at least one row to export.</p>"
        "<button type='button' disabled aria-describedby='why'>Download CSV</button></main>",
        extra_css="output { display: block; margin: 12px 0; padding: 8px; background: #f1f5f9; border: 1px solid #64748b; }",
        slice_name="realworld",
    ),
    # --- 8 subtly flawed real-world pages ---
    _page(
        "rw-flawed-clipped-popover", "flawed", "Clipped Anchored Popover",
        "<main><h1>Actions</h1><div class='clip'><div class='pop' role='menu'><div role='menuitem'>Export full report</div></div></div></main>",
        expected_rules=("space-anchored-overlay",),
        extra_css=".clip { position: relative; width: 120px; height: 40px; overflow: hidden; border: 1px solid #1a1f24; } .pop { position: absolute; left: 0; top: 0; width: 180px; height: 80px; background: #fff; border: 1px solid #1a1f24; }",
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-offscreen-tooltip", "flawed", "Off-Viewport Tooltip",
        "<main><h1>Help</h1><div class='tip' role='tooltip'>Keyboard shortcut details</div></main>",
        expected_rules=("space-anchored-overlay",),
        extra_css=".tip { position: fixed; right: -120px; top: 40px; width: 220px; padding: 8px; background: #1a1f24; color: #fff; }",
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-unbordered-heatmap", "flawed", "Unbordered Heatmap",
        "<main><h1>Intensity</h1><div class='hm'>"
        "<div style='background:#fde0dd'></div><div style='background:#fa9fb5'></div><div style='background:#c51b8a'></div>"
        "<div style='background:#f7fcb9'></div><div style='background:#addd8e'></div><div style='background:#31a354'></div>"
        "<div style='background:#deebf7'></div><div style='background:#9ecae1'></div><div style='background:#3182bd'></div>"
        "</div></main>",
        expected_rules=("color-simultaneous-contrast",),
        extra_css=".hm { display: grid; grid-template-columns: repeat(3, 28px); gap: 0; width: 84px; } .hm > div { height: 28px; }",
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-unannounced-error", "flawed", "Unannounced Field Error",
        "<main><h1>Checkout</h1><form><label for='card'>Card</label>"
        "<input id='card' type='text' aria-invalid='true' aria-errormessage='card-err'>"
        "<p id='card-err' class='field-error'>Card number is incomplete.</p>"
        "<button type='submit'>Pay</button></form></main>",
        expected_rules=("state-announcements",),
        extra_css="label { display: block; } input { min-height: 44px; border: 1px solid #1a1f24; } .field-error { color: #b02e22; }",
        paint_gap="field",
    ),
    _page(
        "rw-flawed-unannounced-toast", "flawed", "Unannounced Toast Banner",
        "<main><h1>Settings</h1><p>Preferences panel.</p><div class='toast'>Changes saved to workspace.</div></main>",
        expected_rules=("state-announcements",),
        extra_css=".toast { padding: 12px; background: #1e293b; color: #fff; }",
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-sticky-occlusion", "flawed", "Sticky Header Anchor Occlusion",
        "<header><a href='#details'>Jump to details</a></header>"
        "<main><section id='details'><h2>Details</h2><p>Content obscured by sticky bar.</p></section></main>",
        expected_rules=("space-sticky-occlusion",),
        extra_css="header { position: fixed; top: 0; left: 0; right: 0; height: 56px; padding: 0 24px; display: flex; align-items: center; background: #f2f5f7; border-bottom: 1px solid #1a1f24; } main { padding-top: 80px; }",
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-disabled-title-only", "flawed", "Disabled Title-Only Control",
        "<main><h1>Publish</h1><button type='button' disabled title='Add summary first'>Publish page</button></main>",
        expected_rules=("state-disabled-reason",),
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-mandatory-snap-trap", "flawed", "Mandatory Snap Oversized Item",
        "<main><h1>Feed</h1><div class='snap'><div class='item'>Oversized section</div></div></main>",
        expected_rules=("state-scroll-fidelity",),
        extra_css=".snap { height: 100px; overflow: auto; scroll-snap-type: y mandatory; } .item { height: 240px; }",
        slice_name="realworld",
    ),
    _page(
        "rw-clean-pointer-cancellation", "clean", "Click Activation Control",
        "<main><h1>Checkout</h1><button type='button' onclick='window.__placed=true'>Place order</button></main>",
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-pointer-cancellation", "flawed", "Pointer-Down Activation Control",
        "<main><h1>Checkout</h1><button type='button' onpointerdown='window.__fired=1'>Place order</button></main>",
        expected_rules=("state-pointer-cancellation",),
        slice_name="realworld",
    ),
    _page(
        "rw-clean-drag-alternative", "clean", "Reorderable List With Buttons",
        "<main><h1>Queue</h1><ul>"
        "<li draggable='true'><span>Track A</span> <button type='button'>Move down</button></li>"
        "<li draggable='true'><span>Track B</span> <button type='button'>Move up</button></li>"
        "</ul></main>",
        extra_css="ul { list-style: none; padding: 0; } li { display: flex; align-items: center; gap: 12px; margin-bottom: 8px; }",
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-drag-alternative", "flawed", "Drag-Only Reorder List",
        "<main><h1>Queue</h1><ul>"
        "<li draggable='true'>Track A</li>"
        "<li draggable='true'>Track B</li>"
        "</ul></main>",
        expected_rules=("state-drag-alternative",),
        extra_css="ul { list-style: none; padding: 0; } li { padding: 8px; border: 1px solid #1a1f24; margin-bottom: 8px; }",
        slice_name="realworld",
    ),
    _page(
        "rw-clean-caption-fidelity", "clean", "Readable Video Captions",
        "<main><h1>Clip</h1><div class='player'>"
        "<video width='320' height='180' aria-label='Demo clip'><track kind='captions' srclang='en' label='EN'></video>"
        "<div class='caption-overlay' role='caption'>[Speaker] Welcome back.</div>"
        "<div class='controls'><button type='button'>Play</button></div>"
        "</div></main>",
        extra_css=".player { position: relative; max-width: 320px; width: 100%; } video { display: block; max-width: 100%; height: auto; } .caption-overlay { background: rgba(0,0,0,0.85); color: #e6eaf0; padding: 6px 10px; } .controls { margin-top: 8px; }",
        paint_gap="media",
    ),
    _page(
        "rw-flawed-caption-fidelity", "flawed", "Low-Contrast Caption Overlay",
        "<main><h1>Clip</h1><div class='player'>"
        "<video width='320' height='180' aria-label='Demo clip'><track kind='captions' srclang='en' label='EN'></video>"
        "<div class='caption-overlay' role='caption'>[Speaker] Welcome back.</div>"
        "<div class='controls'><button type='button'>Play</button></div>"
        "</div></main>",
        expected_rules=("time-caption-fidelity",),
        extra_css=".player { position: relative; max-width: 320px; width: 100%; } video { display: block; max-width: 100%; height: auto; } .caption-overlay { background: transparent; color: #e6eaf0; padding: 6px 10px; } .controls { margin-top: 8px; }",
        paint_gap="media",
    ),
    _page(
        "rw-clean-redundant-entry", "clean", "Single Entry Contact Form",
        "<main><h1>Account</h1><form>"
        "<label for='email'>Email</label><input id='email' type='email' autocomplete='email'>"
        "<label for='pw'>Password</label><input id='pw' type='password' autocomplete='new-password'>"
        "<label for='pw2'>Confirm password</label><input id='pw2' type='password' autocomplete='new-password'>"
        "<button type='submit'>Continue</button></form></main>",
        extra_css="label { display: block; margin-top: 8px; } input { font: inherit; min-height: 44px; padding: 8px; border: 1px solid #1a1f24; display: block; margin-bottom: 8px; }",
        paint_gap="field",
    ),
    _page(
        "rw-flawed-redundant-entry", "flawed", "Duplicate Confirm Email Form",
        "<main><h1>Account</h1><form>"
        "<label for='email'>Email</label><input id='email' type='email' autocomplete='email'>"
        "<label for='email2'>Confirm email</label><input id='email2' type='email' autocomplete='email'>"
        "<button type='submit'>Continue</button></form></main>",
        expected_rules=("state-redundant-entry",),
        extra_css="label { display: block; margin-top: 8px; } input { font: inherit; min-height: 44px; padding: 8px; border: 1px solid #1a1f24; display: block; margin-bottom: 8px; }",
        paint_gap="field",
    ),
    _page(
        "rw-flawed-dangling-aria", "flawed", "Dangling ARIA Reference",
        "<main><h1>Settings</h1><form>"
        "<label for='api-key'>API key</label>"
        "<input id='api-key' type='text' aria-describedby='missing-hint'>"
        "<button type='submit'>Save</button></form></main>",
        expected_rules=("state-aria-reference-integrity",),
        extra_css="label { display: block; } input { font: inherit; min-height: 44px; padding: 8px; border: 1px solid #1a1f24; display: block; margin-bottom: 12px; }",
        paint_gap="field",
    ),
    _page(
        "rw-flawed-placeholder-stub", "flawed", "Placeholder Stub Copy",
        "<main><h1>Overview</h1><p>Lorem ipsum dolor sit amet, consectetur adipiscing elit.</p></main>",
        expected_rules=("state-placeholder-content",),
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-tautological-alt", "flawed", "Tautological Image Alt",
        "<main><h1>Report</h1><img width='80' height='80' alt='image'></main>",
        expected_rules=("shape-text-alternatives",),
        paint_gap="media",
    ),
    _page(
        "rw-flawed-false-affordance", "flawed", "Decorative Control Mimic",
        "<main><h1>Product</h1><p><span class='pill'>AI Powered</span></p>"
        "<button type='button' class='cta'>Get started</button></main>",
        expected_rules=("shape-false-affordance",),
        extra_css=".pill { display: inline-block; padding: 6px 14px; border-radius: 999px; background: #1d4ed8; color: #ffffff; } .cta { background: #1d4ed8; color: #ffffff; border-radius: 999px; border: 1px solid #1d4ed8; }",
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-unfocusable-aria-button", "flawed", "Unfocusable ARIA Button",
        "<main><h1>Preferences</h1><div role='button'>Save preferences</div></main>",
        expected_rules=("state-keyboard",),
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-nested-interactive", "flawed", "Nested Interactive Controls",
        "<main><h1>Plans</h1><a href='#pro'><span>Pro tier</span> <button type='button'>Select</button></a>"
        "<section id='pro'><h2>Pro</h2><p>Plan details.</p></section></main>",
        expected_rules=("state-semantic-structure",),
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-aria-state-mismatch", "flawed", "ARIA State Mismatch",
        "<main><h1>Details</h1><button type='button' aria-expanded='false' aria-controls='panel-1'>Details</button>"
        "<div id='panel-1'>Panel visible while aria-expanded is false.</div></main>",
        expected_rules=("state-aria-reference-integrity",),
        slice_name="realworld",
    ),
    _page(
        "rw-flawed-stub-button-and-leak", "flawed", "Stub Button and Serialization Leak",
        "<main><h1>Export</h1><p>[object Object]</p>"
        "<button type='button' onclick=\"alert('Coming soon')\">Export CSV</button></main>",
        expected_rules=("state-dead-controls", "state-placeholder-content"),
        slice_name="realworld",
    ),
    _page(
        "rw-clean-roving-tablist", "clean", "Roving Tabindex Tablist",
        "<main><h1>Workspace</h1><div role='tablist' aria-label='Sections'>"
        "<button id='rt1' role='tab' type='button' aria-controls='rp1' aria-selected='true' tabindex='0'>Overview</button>"
        "<button id='rt2' role='tab' type='button' aria-controls='rp2' aria-selected='false' tabindex='-1'>Settings</button></div>"
        "<div id='rp1' role='tabpanel' aria-labelledby='rt1' tabindex='0'><p>Active summary.</p></div>"
        "<div id='rp2' role='tabpanel' aria-labelledby='rt2' hidden><p>Settings view.</p></div></main>",
        slice_name="realworld",
    ),
    _page(
        "rw-clean-prose-undefined", "clean", "Prose Mentioning Undefined",
        "<main><h1>Specification</h1><p>Behavior is undefined when callers omit required parameters. "
        "See the <a href='https://example.org/spec'>example specification</a> for details.</p></main>",
        slice_name="realworld",
    ),
    _page(
        "unavailable-export", "clean", "Unavailable export",
        "<main><h1>Reports</h1><p id='reason'>Choose a report before exporting.</p>"
        "<button disabled aria-describedby='reason'>Export report</button></main>",
        extra_css="h1 { background: #ff6600; color: #000; font-size: 18px; } button { background: white; color: #aaa; }",
        slice_name="regression",
    ),
    _page(
        "active-export", "flawed", "Available export",
        "<main><h1>Reports</h1><form action='/reports/export'><button>Export report</button></form></main>",
        extra_css="button { background: white; color: #aaa; }",
        expected_rules=("color-contrast",),
        slice_name="regression",
    ),
    _page(
        "transparent-state-layer", "flawed", "Report settings",
        "<main><h1>Settings</h1><form action='/reports/settings'><button data-disabled>"
        "Save settings</button></form></main>",
        extra_css="button { position: relative; background: #e9ecef; color: #adb5bd; } "
        "button::before { content: ''; position: absolute; inset: 0; background: #000; opacity: 0; }",
        expected_rules=("color-contrast",),
        slice_name="regression",
    ),
    _page(
        "release-link", "clean", "Download",
        "<main><h1>Download</h1><p>Check the <a href='/notes'>release notes</a> before installing.</p></main>",
        extra_css="@media (prefers-color-scheme: dark) { body { background: #162332; color: #d5dce5; } a { color: #acd3ff; } }",
        slice_name="regression",
    ),
    _page(
        "release-link-dark-only", "flawed", "Download",
        "<main><h1>Download</h1><p>Check the <a href='/notes'>release notes</a> before installing.</p></main>",
        extra_css="@media (prefers-color-scheme: dark) { body { background: #162332; color: #d5dce5; } a { color: #566474; } }",
        expected_rules=("color-contrast",),
        slice_name="regression",
    ),
    _page(
        "duplicate-controls-target", "flawed", "Ambiguous Controlled Panel",
        "<main><h1>Orders</h1><button type='button' aria-controls='panel'>Show details</button>"
        "<p id='panel'>Order date</p><p id='panel'>Shipping address</p></main>",
        expected_rules=("state-aria-reference-integrity",),
        slice_name="regression",
    ),
    _page(
        "logging-link", "clean", "Link With Analytics",
        "<main><h1>Account</h1><a href='/orders' onclick=\"console.log('orders')\">Orders</a></main>",
        extra_css="a { display: inline-block; padding: 12px; }",
        slice_name="regression",
    ),
    _page(
        "logging-button", "flawed", "Button With No Action",
        "<main><h1>Account</h1><button type='button' onclick=\"console.log('orders')\">Orders</button></main>",
        expected_rules=("state-dead-controls",),
        slice_name="regression",
    ),
)


_REPRO_ID_RE = re.compile(r"^[a-z0-9][a-z0-9-]{1,63}$")


def _expected_rules(rules, known_rules, source: str) -> tuple[str, ...]:
    if not isinstance(rules, (tuple, list)) or any(not isinstance(r, str) or not r.strip() for r in rules):
        raise ValueError(f"{source}: expected a list of non-empty rule IDs")
    expected = tuple(dict.fromkeys(r.strip() for r in rules))
    unknown = [r for r in expected if r not in known_rules]
    if unknown:
        raise ValueError(f"Unknown rule ID(s) in {source}: {', '.join(unknown)}")
    return expected


def _read_html(path: Path) -> str:
    html = path.read_text(encoding="utf-8")
    if not html.strip():
        raise ValueError(f"{path}: empty benchmark page")
    return html


def scaffold_repro(
    corpus_dir: Path,
    repro_id: str,
    html_path: Path,
    *,
    expected_rules: tuple[str, ...] = (),
    title: str | None = None,
) -> dict[str, Any]:
    """Promote a minimized HTML repro into corpus_dir/manifest.yaml as a permanent regression case."""
    if not isinstance(repro_id, str) or not _REPRO_ID_RE.fullmatch(repro_id):
        raise ValueError(
            f"Invalid repro id {repro_id!r}: use 2-64 lowercase letters, digits, or hyphens starting with a letter/digit."
        )
    src = Path(html_path)
    if not src.is_file() or src.suffix.lower() not in (".html", ".htm"):
        raise ValueError(f"Expected an existing .html/.htm repro file, got {html_path!r}.")

    if any(page["id"] == repro_id for page in CORPUS):
        raise ValueError(f"Repro id {repro_id!r} already exists in the built-in corpus")
    expected = _expected_rules(expected_rules, catalog.load_bundle("default")["by_rule"], "--expect")

    target_dir = Path(corpus_dir).resolve()
    target_dir.mkdir(parents=True, exist_ok=True)
    manifest = target_dir / "manifest.yaml"
    if manifest.exists():
        entries = yaml.safe_load(manifest.read_text(encoding="utf-8"))
        if entries is None:
            entries = []
        if not isinstance(entries, list):
            raise ValueError(f"{manifest}: expected a list of page entries")
    else:
        entries = []

    if any(isinstance(e, dict) and e.get("id") == repro_id for e in entries):
        raise ValueError(f"Repro id {repro_id!r} already exists in {manifest}")

    dest = target_dir / f"{repro_id}.html"
    if dest.exists():
        raise ValueError(f"Repro file already exists and will not be overwritten: {dest}")

    dest.write_text(_read_html(src), encoding="utf-8")
    kind = "flawed" if expected else "clean"
    entry = {
        "id": repro_id,
        "file": dest.name,
        "kind": kind,
        "slice": "regression",
        "title": title or repro_id,
        "expected_rules": list(expected),
    }
    entries.append(entry)
    manifest.write_text(yaml.safe_dump(entries, sort_keys=False, allow_unicode=True), encoding="utf-8")
    return {
        "schema_version": "benchmark-repro/1",
        "id": repro_id,
        "kind": kind,
        "corpus_dir": str(target_dir),
        "file": str(dest),
        "manifest": str(manifest),
        "expected_rules": list(expected),
        "next_command": f"designverify benchmark --corpus {target_dir}",
    }


def load_corpus(corpus_dir: Path | None = None, *, adopted_rules: frozenset[str] | None = None) -> list[dict[str, Any]]:
    """Return built-in benchmark corpus plus any manifest.yaml pages under corpus_dir."""
    items = list(CORPUS)
    if corpus_dir is None:
        return items
    manifest = corpus_dir / "manifest.yaml"
    if not manifest.is_file():
        raise ValueError(f"Expected manifest.yaml in {corpus_dir}")
    doc = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    if not isinstance(doc, list) or not doc:
        raise ValueError(f"{manifest}: expected a non-empty list of page entries")
    root = corpus_dir.resolve()
    ids = {item["id"] for item in items}
    for entry in doc:
        if not isinstance(entry, dict) or any(
            not isinstance(entry.get(key), str) or not entry[key].strip() for key in ("id", "file")
        ):
            raise ValueError(f"{manifest}: each entry needs a non-empty 'id' and 'file'")
        pid = entry["id"]
        if pid in ids:
            raise ValueError(f"{manifest}: duplicate page id {pid!r}")
        ids.add(pid)
        html_path = (root / entry["file"]).resolve()
        if root not in html_path.parents or not html_path.is_file():
            raise ValueError(f"{manifest}: invalid file {entry['file']!r}")
        if adopted_rules is None:
            adopted_rules = frozenset(catalog.load_bundle("default")["by_rule"])
        expected = _expected_rules(entry.get("expected_rules", ()), adopted_rules, f"{manifest}: {pid}")
        kind = "flawed" if expected else "clean"
        if entry.get("kind", kind) != kind:
            raise ValueError(f"{manifest}: {pid} must be {kind!r} given its expected_rules")
        slice_name = entry.get("slice", "external")
        if not isinstance(slice_name, str) or not slice_name.strip():
            raise ValueError(f"{manifest}: {pid} needs a non-empty slice name")
        items.append({
            "id": pid,
            "kind": kind,
            "slice": slice_name.strip(),
            "title": str(entry.get("title") or pid),
            "html": _read_html(html_path),
            "expected_rules": expected,
        })
    return items


def _detected_rules(findings: list[dict] | tuple[dict, ...]) -> set[str]:
    out = set()
    for f in findings:
        if f.get("status") not in ("FAIL", "REVIEW"):
            continue
        if f.get("rule") == "state-focus-visible" and f.get("observed") == "keyboard interaction not exercised":
            continue
        if f.get("rule") == "color-contrast" and f.get("reason") == "skipped":
            continue
        out.add(f["rule"])
    return out


def discrimination_json(tp: int, fn: int, fp: int, tn: int, *, alpha: float = 0.05) -> dict:
    """Report exact Gate #4 results with unbounded likelihood ratios as JSON null."""
    result = calculus.held_out_discrimination(tp, fn, fp, tn, alpha=alpha)
    for key, value in result.items():
        if isinstance(value, float) and not math.isfinite(value):
            result[key] = None
    return result


def _only_paint_gap(checked: dict, reason: str) -> bool:
    counts = checked["counts"]
    return (
        counts["text_runs"] > 0 and not counts["text_unmeasured"] and not counts["targets_unmeasured"]
        and counts["UNKNOWN"] == 1
        and any(f["status"] == "UNKNOWN" and f["rule"] == "color-contrast" and f.get("reason") == reason
                for f in checked["findings"])
    )


async def _run_benchmark_async(
    *,
    include_ui: bool = True,
    corpus_dir: Path | None = None,
    browser=None,
) -> dict[str, Any]:
    """Execute held-out Gate #4 calibration benchmark on one shared Chrome browser."""
    from playwright.async_api import async_playwright

    bundle = catalog.load_bundle("default")
    profile = bundle["catalog"][0]
    bounds = pagecheck.limits(profile["targets"])
    adopted_ids = frozenset(bundle["by_rule"])
    corpus = load_corpus(corpus_dir, adopted_rules=adopted_ids)

    page_results = []
    regression_count = 0
    failed_ids = []
    incomplete_ids = []
    aggregate = {"tp": 0, "fn": 0, "fp": 0, "tn": 0}
    by_slice: dict[str, dict[str, int]] = {}
    per_rule_tp: Counter[str] = Counter()
    per_rule_fn: Counter[str] = Counter()
    per_rule_fp: Counter[str] = Counter()

    owns_browser = browser is None
    playwright = None
    try:
        if owns_browser:
            playwright = await async_playwright().start()
            browser = await chrome.launch(playwright, offline=True)
        with TemporaryDirectory(prefix="dv-bench-") as tmp:
            tmp_dir = Path(tmp)
            for index, item in enumerate(corpus):
                t0 = time.perf_counter()
                page_path = tmp_dir / f"{index}.html"
                page_path.write_text(item["html"], encoding="utf-8")
                checked = await asyncio.wait_for(
                    pagecheck._inspect(browser, pagecheck._source(str(page_path), None), bounds),
                    timeout=pagecheck._SECONDS,
                )
                ui_complete = True
                detected = _detected_rules(checked["findings"])
                if include_ui:
                    snaps, _ = await ui_extract._extract_async(str(page_path), browser=browser)
                    if not snaps:
                        raise ValueError(f"{item['id']}: no UI snapshots extracted")
                    ui_report = ui_model.audit_ui_model(snaps, adopted_rules=adopted_ids)
                    ui_model.require_valid_audit(ui_report)
                    ui_complete = ui_report["counts"]["complete"]
                    detected.update(_detected_rules(ui_report["findings"]))

                complete = checked["counts"]["complete"] and ui_complete
                expected = set(item["expected_rules"])
                clean = item["kind"] == "clean"
                missed = sorted(expected - detected)
                bad_fp = sorted(detected) if clean else []
                slice_name = item["slice"]
                page_results.append({
                    "id": item["id"],
                    "kind": item["kind"],
                    "slice": slice_name,
                    "complete": complete,
                    "expected_rules": sorted(expected),
                    "detected_rules": sorted(detected),
                    "missed_rules": missed,
                    "false_positive_rules": bad_fp,
                    "duration_ms": round((time.perf_counter() - t0) * 1000.0, 3),
                })
                if slice_name == "regression":
                    regression_count += 1
                    covered = complete
                    if gap := item.get("paint_gap"):
                        page_results[-1]["paint_gap"] = gap
                        covered = complete or (ui_complete and _only_paint_gap(checked, gap))
                    if not covered or missed or bad_fp:
                        failed_ids.append(item["id"])
                    continue

                if slice_name not in by_slice:
                    by_slice[slice_name] = {"tp": 0, "fn": 0, "fp": 0, "tn": 0, "count": 0}
                row = by_slice[slice_name]
                row["count"] += 1
                if not complete:
                    incomplete_ids.append(item["id"])
                    continue
                if clean:
                    outcome = "fp" if bad_fp else "tn"
                    per_rule_fp.update(bad_fp)
                else:
                    outcome = "fn" if missed else "tp"
                    per_rule_tp.update(expected & detected)
                    per_rule_fn.update(missed)
                aggregate[outcome] += 1
                row[outcome] += 1
    finally:
        if owns_browser:
            await chrome.close_async(browser, playwright)

    gate4 = discrimination_json(**aggregate)
    if incomplete_ids:
        gate4["incomplete_ids"] = incomplete_ids
        gate4["passes_gate4"] = False
    all_rules = sorted(set(per_rule_tp) | set(per_rule_fn) | set(per_rule_fp))
    per_rule = {
        r: {"tp": per_rule_tp[r], "fn": per_rule_fn[r], "fp": per_rule_fp[r]}
        for r in all_rules
    }
    out = {
        "schema_version": "benchmark/1",
        "include_ui": include_ui,
        "corpus_size": len(corpus),
        "aggregate": aggregate,
        "by_slice": by_slice,
        "gate4": gate4,
        "regressions": {
            "passed": not failed_ids if regression_count else None,
            "count": regression_count,
            "failed_ids": failed_ids,
        },
        "passed": gate4["passes_gate4"] and not failed_ids,
        "per_rule": per_rule,
        "pages": page_results,
    }
    return out


def run_benchmark(
    *,
    include_ui: bool = True,
    corpus_dir: Path | None = None,
) -> dict[str, Any]:
    """Execute held-out Gate #4 calibration benchmark and compute discrimination metrics."""
    with chrome.wait_for_turn():
        return asyncio.run(_run_benchmark_async(include_ui=include_ui, corpus_dir=corpus_dir))
