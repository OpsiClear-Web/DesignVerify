"""Held-out Gate #4 calibration benchmark across clean and subtly flawed web pages."""
from __future__ import annotations

import asyncio
from collections import Counter
import math
from pathlib import Path
from tempfile import TemporaryDirectory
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


def _page(pid: str, kind: str, title: str, body: str, expected_rules: tuple[str, ...] = (), extra_css: str = "") -> dict:
    return {
        "id": pid,
        "kind": kind,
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
        "<main><h1>Queue Status</h1><div class='pulse'>Running</div>"
        "<button type='button'>Pause animation</button></main>",
        extra_css="@keyframes p { from { opacity: 0.7; } to { opacity: 1; } } .pulse { animation: p 2s infinite; } @media (prefers-reduced-motion: reduce) { .pulse { animation: none; } }",
    ),
    _page(
        "clean-svg", "clean", "Architecture Diagram",
        "<main><h1>System Map</h1><svg width='240' height='120' viewBox='0 0 240 120' role='img' aria-label='Two connected nodes'>"
        "<title>Two connected nodes</title><rect x='10' y='30' width='80' height='60' fill='#e6edf5' stroke='#1a1f24'/>"
        "<rect x='150' y='30' width='80' height='60' fill='#e6edf5' stroke='#1a1f24'/>"
        "<line x1='90' y1='60' x2='150' y2='60' stroke='#1a1f24' stroke-width='2'/></svg></main>",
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
        extra_css=".clip { width: 140px; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }",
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
    ),
    _page(
        "flawed-unpausable-motion", "flawed", "Endless Spinner",
        "<main><h1>Syncing</h1><div class='spin'>Working</div></main>",
        expected_rules=("time-pause",),
        extra_css="@keyframes s { from { opacity: 0.4; } to { opacity: 1; } } .spin { animation: s 1.2s infinite; }",
    ),
    _page(
        "flawed-weak-figure-ground", "flawed", "Faint Panel",
        "<main><h1>Summary</h1><aside class='faint'>Secondary note with barely perceptible tint and no border.</aside></main>",
        expected_rules=("depth-figure-ground",),
        extra_css=".faint { background: #f7f7f7; padding: 16px; border: 0; box-shadow: none; }",
    ),
)


def load_corpus(corpus_dir: Path | None = None) -> list[dict[str, Any]]:
    """Return built-in benchmark corpus plus any manifest.yaml pages under corpus_dir."""
    items = list(CORPUS)
    if corpus_dir is None:
        return items
    manifest = corpus_dir / "manifest.yaml"
    if not manifest.is_file():
        raise ValueError(f"Expected manifest.yaml in {corpus_dir}")
    doc = yaml.safe_load(manifest.read_text(encoding="utf-8"))
    if not isinstance(doc, list):
        raise ValueError(f"{manifest}: expected a list of page entries")
    for entry in doc:
        if not isinstance(entry, dict) or not entry.get("id") or not entry.get("file"):
            raise ValueError(f"{manifest}: each entry needs 'id' and 'file'")
        html_path = (corpus_dir / entry["file"]).resolve()
        if corpus_dir.resolve() not in html_path.parents or not html_path.is_file():
            raise ValueError(f"{manifest}: invalid file {entry['file']!r}")
        expected = tuple(entry.get("expected_rules") or ())
        kind = entry.get("kind") or ("flawed" if expected else "clean")
        items.append({
            "id": str(entry["id"]),
            "kind": kind,
            "title": str(entry.get("title") or entry["id"]),
            "html": html_path.read_text(encoding="utf-8"),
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
    corpus = load_corpus(corpus_dir)

    page_results = []
    tp = fn = fp = tn = 0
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
            for item in corpus:
                page_path = tmp_dir / f"{item['id']}.html"
                page_path.write_text(item["html"], encoding="utf-8")
                kept = list(browser.contexts)
                try:
                    checked = await asyncio.wait_for(
                        pagecheck._inspect(browser, pagecheck._source(str(page_path), None), bounds),
                        timeout=pagecheck._SECONDS,
                    )
                finally:
                    for ctx in list(browser.contexts):
                        if ctx not in kept:
                            try:
                                await ctx.close()
                            except Exception:
                                pass
                findings = list(checked.get("findings") or ())
                if include_ui:
                    snaps, _ = await ui_extract._extract_async(str(page_path), browser=browser)
                    ui_report = ui_model.audit_ui_model(snaps, adopted_rules=adopted_ids)
                    findings.extend(ui_report.get("findings") or ())

                detected = _detected_rules(findings)
                expected = set(item["expected_rules"])
                if item["kind"] == "clean":
                    # Unexpected FAIL or REVIEW on clean corpus counts as FP.
                    bad_fp = sorted(detected)
                    if bad_fp:
                        fp += 1
                        for r in bad_fp:
                            per_rule_fp[r] += 1
                    else:
                        tn += 1
                    missed = []
                else:
                    missed = sorted(expected - detected)
                    hit = sorted(expected & detected)
                    if not missed:
                        tp += 1
                    else:
                        fn += 1
                    for r in hit:
                        per_rule_tp[r] += 1
                    for r in missed:
                        per_rule_fn[r] += 1
                    bad_fp = []

                page_results.append({
                    "id": item["id"],
                    "kind": item["kind"],
                    "expected_rules": sorted(expected),
                    "detected_rules": sorted(detected),
                    "missed_rules": missed,
                    "false_positive_rules": bad_fp,
                })
    finally:
        if owns_browser:
            if browser is not None:
                try:
                    await browser.close()
                except Exception:
                    pass
            if playwright is not None:
                try:
                    await asyncio.wait_for(playwright.stop(), timeout=15)
                except Exception:
                    pass

    gate4 = calculus.held_out_discrimination(tp, fn, fp, tn)
    gate4_json = {
        k: (None if isinstance(v, float) and not math.isfinite(v) else v)
        for k, v in gate4.items()
    }
    all_rules = sorted(set(per_rule_tp) | set(per_rule_fn) | set(per_rule_fp))
    per_rule = {
        r: {"tp": per_rule_tp[r], "fn": per_rule_fn[r], "fp": per_rule_fp[r]}
        for r in all_rules
    }
    return {
        "schema_version": "benchmark/1",
        "include_ui": include_ui,
        "corpus_size": len(corpus),
        "aggregate": {"tp": tp, "fn": fn, "fp": fp, "tn": tn},
        "gate4": gate4_json,
        "passed": bool(gate4["passes_gate4"]),
        "per_rule": per_rule,
        "pages": page_results,
    }


def run_benchmark(*, include_ui: bool = True, corpus_dir: Path | None = None) -> dict[str, Any]:
    """Execute held-out Gate #4 calibration benchmark and compute discrimination metrics."""
    chrome.wait_for_turn()
    return asyncio.run(_run_benchmark_async(include_ui=include_ui, corpus_dir=corpus_dir))
