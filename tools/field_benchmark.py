"""Score frozen field observations and gate a separate offline Chrome replay of their specimens."""
from __future__ import annotations

import argparse
import asyncio
from collections import Counter, defaultdict
from datetime import datetime, timedelta
from hashlib import sha256
from html import escape
import json
from pathlib import Path
import re
from tempfile import TemporaryDirectory

from playwright.async_api import Error, async_playwright

import chrome
import field_capture
import pagecheck
import policy
from primitives import nonblank, number, parse_json


_FIELD = Path(__file__).resolve().parents[1] / "field"
_DOCUMENT = {key: probe[0] for key, probe in field_capture._DOCUMENT.items()}
_FACTS = (*_DOCUMENT, "scripts", "user_scalable", "maximum_scale")
_STYLE = ("id", "where", "fg", "bg", "px", "weight", "tag", "context")
_ELEMENTS = {
    "text": ("span", ""), "link": ("a", ' href="/"'), "button": ("button", ""),
    "disabled": ("button", " disabled"), "aria-disabled": ("button", ' aria-disabled="true"'),
    "decorative": ("span", ' aria-hidden="true"'),
}
_COUNTS = tuple(k for k in field_capture._COUNT_KEYS if k != "complete")
_STATUSES = ("FAIL", "CLEAR", "REVIEW", "UNKNOWN")
_LABELS = ("fault", "clear", "exempt", "review", "unknown")


def _digest(value):
    return sha256(json.dumps(value, sort_keys=True, separators=(",", ":"), allow_nan=False).encode()).hexdigest()


def _index(rows, source):
    if not isinstance(rows, list):
        raise ValueError(f"{source}: expected a list")
    result = {}
    for row in rows:
        key = row.get("id") if isinstance(row, dict) else None
        if not nonblank(key) or not re.fullmatch(r"[a-z0-9]+(?:-[a-z0-9]+)*", key) or key in result:
            raise ValueError(f"{source}: invalid or duplicate id {key!r}")
        result[key] = row
    return result


def _text_status(dv, disposition):
    # An exemption is positive evidence from a particular REVIEW, not a measured negative.
    if dv == "REVIEW" and disposition == "exempt":
        return "EXEMPT"
    if ((dv == "FAIL" and disposition == "violation") or (dv == "CLEAR" and disposition is None)
            or (dv == "REVIEW" and disposition == "unresolved")
            or (dv == "UNKNOWN" and disposition in (None, "unresolved"))):
        return dv
    raise ValueError(f"Conflicting contrast result: {dv!r}, {disposition!r}")


def _blind_site(site, obs):
    sid = site["id"]
    collected = obs.get("collected")
    if (not nonblank(collected) or "T" not in collected
            or datetime.fromisoformat(collected.replace("Z", "+00:00")).utcoffset() != timedelta(0)
            or not nonblank(obs.get("browser")) or type(obs.get("css_count")) is not int or obs["css_count"] < 0
            or any(not nonblank(obs.get(k)) or not re.fullmatch("[0-9a-f]{64}", obs[k])
                   for k in ("source_sha256", "css_sha256"))):
        raise ValueError(f"{sid}: invalid capture provenance")
    counts, gaps = obs.get("counts"), obs.get("gaps")
    if (not isinstance(counts, dict) or type(counts.get("complete")) is not bool
            or any(type(counts.get(k)) is not int or counts[k] < 0 for k in _COUNTS)
            or counts["complete"] != (not any(counts[k] for k in ("text_unmeasured", "targets_unmeasured", "UNKNOWN")))
            or not isinstance(gaps, list) or not all(map(nonblank, gaps)) or len(set(gaps)) != len(gaps)
            or type(obs.get("eligible_styles")) is not int):
        raise ValueError(f"{sid}: missing or invalid capture coverage")
    doc, decisions = obs.get("document"), obs.get("document_dv")
    if (not isinstance(doc, dict) or not doc.keys() >= set(_FACTS)
            or not isinstance(decisions, dict) or decisions.keys() != _DOCUMENT.keys()
            or any(v not in _STATUSES for v in decisions.values())
            or any(type(doc[k]) is not bool for k in ("title", "scripts"))
            or not (doc["zoom_locked"] is None or type(doc["zoom_locked"]) is bool)
            or any(doc[k] is not None and (not isinstance(doc[k], str) or not re.fullmatch(pattern, doc[k]))
                   for k, pattern in (("lang", r"[A-Za-z0-9_-]{0,35}|!"), ("user_scalable", r"yes|no|-?[0-9]{1,5}"),
                                      ("maximum_scale", r"[0-9]{1,5}(?:\.[0-9]{1,5})?")))):
        raise ValueError(f"{sid}: invalid document probes")
    samples = _index(obs.get("samples"), sid)
    if not samples or len(samples) != min(obs["eligible_styles"], 12):
        raise ValueError(f"{sid}: incomplete style selection")
    paths, styles, clean = set(), set(), []
    for i, (key, s) in enumerate(samples.items(), 1):
        if (key != f"t{i:02d}" or not s.keys() >= {*_STYLE, "dv", "disposition"}
                or not nonblank(s["where"]) or not re.fullmatch(r"html(?: > :nth-child\([1-9]\d*\))+ \[childNodes\[\d+\]\]", s["where"])
                or not policy.colour(s["fg"]) or not policy.colour(s["bg"])
                or not nonblank(s["tag"]) or not re.fullmatch(r"[a-z][a-z0-9]*", s["tag"])
                or not nonblank(s["context"]) or s["context"] not in _ELEMENTS
                or not 1 <= number(s["weight"], "weight") <= 1000 or number(s["px"], "px") <= 0):
            raise ValueError(f"{sid}/{key}: invalid contrast sample")
        style = (s["fg"].lower(), s["bg"].lower(), s["px"], s["weight"], s["context"])
        if s["where"] in paths or style in styles:
            raise ValueError(f"{sid}/{key}: duplicate location or style")
        paths.add(s["where"])
        styles.add(style)
        _text_status(s["dv"], s["disposition"])
        specimen = {k: s[k] for k in _STYLE}
        if "control" in s:
            if s["control"] != "button:disabled" or s["context"] != "disabled":
                raise ValueError(f"{sid}/{key}: conflicting native control evidence")
            specimen["control"] = s["control"]
        clean.append(specimen)
    if sum(s["dv"] in ("FAIL", "CLEAR") for s in samples.values()) > counts["text_runs"]:
        raise ValueError(f"{sid}: more direct contrast decisions than measured runs")
    # Commit to the complete capture (including provenance and results), but never show
    # the reviewer findings, dispositions, coverage, ratios or detector-selected subsets.
    return {"id": sid, "evidence_sha256": _digest([site, obs]),
            "document": {k: doc[k] for k in _FACTS}, "samples": clean}


def _inputs(root):
    sites = _index(parse_json((root / "sites.json").read_bytes()), "sites.json")
    observations = _index(parse_json((root / "observations.json").read_bytes()), "observations.json")
    if len(sites) != 30 or sites.keys() != observations.keys():
        raise ValueError("Expected exactly 30 sites with one observation each")
    hosts, sources, blind = set(), set(), {}
    for sid, site in sites.items():
        if not all(nonblank(site.get(k)) for k in ("name", "category", "url")):
            raise ValueError(f"{sid}: missing site name, category or URL")
        url = pagecheck._https(site["url"])
        if url.query or url.geturl() != site["url"]:
            raise ValueError(f"{sid}: expected a canonical public URL without a query or fragment")
        host = url.hostname.rstrip(".").removeprefix("www.")
        blind[sid] = _blind_site(site, observations[sid])
        source = observations[sid]["source_sha256"]
        if host in hosts or source in sources:
            raise ValueError(f"{sid}: duplicate host or source document")
        hosts.add(host)
        sources.add(source)
    return observations, blind


def _labels(blind, reviews):
    if reviews.keys() != blind.keys():
        raise ValueError("Review must cover exactly the captured sites")
    result = {}
    for sid, site in blind.items():
        review = reviews[sid]
        if review.get("evidence_sha256") != site["evidence_sha256"]:
            raise ValueError(f"{sid}: stale review; review the current --blind evidence")
        labels = review.get("labels")
        contexts = {s["id"]: s["context"] for s in site["samples"]}
        if not isinstance(labels, dict) or labels.keys() != contexts.keys() | _DOCUMENT.keys():
            raise ValueError(f"{sid}: missing or unexpected review cases")
        for key, label in labels.items():
            if (label not in _LABELS or (label == "exempt" and contexts.get(key) != "disabled")
                    or (key == "zoom_locked" and site["document"][key] is None and label != "unknown")):
                raise ValueError(f"{sid}/{key}: unsupported or conflicting label {label!r}")
            result[f"{sid}/{key}"] = label
    return result


def _nested_caption(sample):
    return sample.get("control") == "button:disabled" and sample["tag"] != "button"


def _markup(obs):
    """Rebuild only the reviewed facts. No original text, scripts, IDs, selectors or URLs."""
    doc = obs["document"]
    lang = '' if doc["lang"] is None else f' lang="{escape(doc["lang"])}"'
    viewport = "width=device-width, initial-scale=1"
    for key in ("user_scalable", "maximum_scale"):
        if doc[key] is not None:
            viewport += f", {key.replace('_', '-')}={escape(doc[key])}"
    parts = [f'<!doctype html><html{lang}><head><meta name="viewport" content="{viewport}">',
             "<title>Account</title>" if doc["title"] else "",
             "<script></script>" if doc["scripts"] else "",  # inert marker for the script caveat
             "<style>body>*{display:block;appearance:none;margin:4px;padding:4px;border:0;"
             "line-height:1.5;font-family:sans-serif}</style></head><body>"]
    for s in obs["samples"]:
        tag, attrs = _ELEMENTS[s["context"]]
        caption = "<span>Account</span>" if _nested_caption(s) else "Account"
        parts.append(f'<{tag}{attrs} style="color:{s["fg"]};background:{s["bg"]};'
                     f'font-size:{s["px"]}px;font-weight:{s["weight"]}">{caption}</{tag}>')
    return "".join(parts) + "</body></html>"


def _outcomes(obs, replay=None):
    sid = obs["id"]
    decisions = obs["document_dv"] if replay is None else {
        key: field_capture.document_status(replay, key) for key in _DOCUMENT
    }
    results = {f"{sid}/{key}": value for key, value in decisions.items()}
    if replay is not None:
        # Duplicate or unparsed viewport directives cannot be reproduced by one safe
        # scalar. Keep the real field result, but never infer a clear replay from it.
        if obs["document"]["zoom_locked"] is None:
            results[f"{sid}/zoom_locked"] = "UNKNOWN"
        evidence = replay["observations"]
        if any(type(evidence.get("page", {}).get(fact)) is not bool for fact in ("title", "language", "zoom_locked")):
            raise ValueError(f"{sid}: missing document evidence in offline replay")
        runs = {r["where"]: r for r in evidence["text_runs"] if r["scheme"] == "light"}
    for i, s in enumerate(obs["samples"], 1):
        case = f'{sid}/{s["id"]}'
        if replay is None:
            outcome = _text_status(s["dv"], s["disposition"])
        else:
            child = " > :nth-child(1)" if _nested_caption(s) else ""
            where = f"html > :nth-child(2) > :nth-child({i}){child} [childNodes[0]]"
            outcome = _text_status(*field_capture.contrast_status(replay, where))
            run = runs.get(where)
            # A hidden label can still yield REVIEW, just like a measured ambiguous
            # one. Do not accept that status swap as unchanged paint coverage.
            if run is None and s["context"] != "disabled":
                raise ValueError(f"{case}: offline specimen lost its text measurement")
            if run is not None and (run["foreground"] != s["fg"].lower() or run["background"] != [s["bg"].lower()]
                                    or run["text_px"] != s["px"] or run["weight"] != s["weight"]):
                raise ValueError(f"{case}: rendered style does not match the specimen")
        results[case] = outcome
    return results


async def _replay(observations, browser=None):
    playwright = None
    results = {}
    try:
        if browser is None:
            playwright = await async_playwright().start()
            browser = await chrome.launch(playwright, offline=True)
        bounds = pagecheck.limits(None)
        with TemporaryDirectory(prefix="dv-field-") as tmp:
            path = Path(tmp) / "specimens.html"
            for obs in observations:
                path.write_text(_markup(obs), encoding="utf-8")
                report = await asyncio.wait_for(pagecheck._inspect(browser, pagecheck._source(str(path)), bounds),
                                                timeout=pagecheck._SECONDS)
                results.update(_outcomes(obs, report))
    finally:
        if playwright is not None:
            await chrome.close_async(browser, playwright)
    return results


def _rate(n, total):
    return {"numerator": n, "denominator": total, "value": n / total if total else None}


def _metrics(ids, labels, results):
    pairs = Counter((labels[k], results[k]) for k in ids)
    support = Counter(labels[k] for k in ids)
    tp, tn = pairs["fault", "FAIL"], pairs["clear", "CLEAR"]
    fp = pairs["clear", "FAIL"] + pairs["exempt", "FAIL"]
    # A fault left to REVIEW or UNKNOWN is still a miss, never a clean bill of health.
    fn = support["fault"] - tp
    direct = tp + tn + pairs["fault", "CLEAR"] + pairs["clear", "FAIL"]
    return {
        "count": len(ids), "labels": dict(support), "outcomes": dict(Counter(results[k] for k in ids)),
        "tp": tp, "fp": fp, "fn": fn, "tn": tn,
        "missed": {"CLEAR": pairs["fault", "CLEAR"], "REVIEW": pairs["fault", "REVIEW"] + pairs["fault", "EXEMPT"],
                   "UNKNOWN": pairs["fault", "UNKNOWN"]},
        "rates": {
            "recall": _rate(tp, support["fault"]), "miss_rate": _rate(fn, support["fault"]),
            "precision": _rate(tp, tp + fp),
            "false_positive_rate": _rate(fp, fp + tn),
            "false_alarm_exposure": _rate(fp, support["clear"] + support["exempt"]),
            "direct_coverage": _rate(direct, support["fault"] + support["clear"]),
            "exemptions": _rate(pairs["exempt", "EXEMPT"], support["exempt"]),
        },
    }


def _score(labels, results):
    if results.keys() != labels.keys() or any(v not in (*_STATUSES, "EXEMPT") for v in results.values()):
        raise ValueError("Missing, unexpected or unsupported benchmark outcomes")
    by_site, by_rule = defaultdict(list), defaultdict(list)
    ids = {k: [] for k in ("fp", "fn", "review", "unknown", "unscored", "missed_exemption", "wrong_exemption")}
    for case, label in labels.items():
        sid, key = case.split("/")
        by_site[sid].append(case)
        by_rule[_DOCUMENT.get(key, "color-contrast")].append(case)
        result = results[case]
        if label == "fault" and result != "FAIL":
            ids["fn"].append(case)
        if label in ("clear", "exempt") and result == "FAIL":
            ids["fp"].append(case)
        if label in ("review", "unknown"):
            ids["unscored"].append(case)
        if result in ("REVIEW", "UNKNOWN"):
            ids[result.lower()].append(case)
        if (label == "exempt") != (result == "EXEMPT"):
            ids["missed_exemption" if label == "exempt" else "wrong_exemption"].append(case)
    return {"aggregate": _metrics(labels, labels, results), "ids": ids,
            "per_rule": {k: _metrics(v, labels, results) for k, v in by_rule.items()},
            "per_site": {k: _metrics(v, labels, results) for k, v in by_site.items()}}


def _capture_coverage(observations):
    counts = {k: sum(o["counts"][k] for o in observations.values()) for k in _COUNTS}
    return {
        "counts": counts, "complete_sites": sum(o["counts"]["complete"] for o in observations.values()),
        "style_selection": _rate(sum(len(o["samples"]) for o in observations.values()),
                                 sum(o["eligible_styles"] for o in observations.values())),
        "text_coverage": _rate(counts["text_runs"], counts["text_runs"] + counts["text_unmeasured"]),
        "target_coverage": _rate(counts["targets"], counts["targets"] + counts["targets_unmeasured"]),
        "sites_with_gap": dict(Counter(g for o in observations.values() for g in o["gaps"])),
        "per_site": {k: {f: o[f] for f in ("counts", "gaps", "eligible_styles")} for k, o in observations.items()},
    }


def _baseline(blind, reviews, results):
    # Bind every reviewed case, not just totals. No changes to the corpus, labels or
    # approved per-case outcomes can be absorbed into an ordinary gate invocation.
    evidence = {k: site["evidence_sha256"] for k, site in blind.items()}
    return {"schema_version": "field-baseline/1", "sha256": _digest([evidence, reviews, results]), "replay": results}


def _regressions(labels, approved, actual):
    # A correct definite resolution can improve the floor, but another case cannot
    # compensate for a lost detection, an abstention or an incorrect exemption.
    correct = {"fault": "FAIL", "clear": "CLEAR", "exempt": "EXEMPT"}
    return {k: {"approved": approved[k], "actual": actual[k]} for k, label in labels.items()
            if actual[k] != approved[k] and actual[k] != correct.get(label)}


def _gate(root, observations, blind, write_baseline):
    reviews = _index(parse_json((root / "review.json").read_bytes()), "review.json")
    labels = _labels(blind, reviews)
    path = root / "baseline.json"
    if not write_baseline:
        baseline = parse_json(path.read_bytes())
        approved = baseline.get("replay") if isinstance(baseline, dict) else None
        if not isinstance(approved, dict) or baseline != _baseline(blind, reviews, approved):
            raise ValueError("Stale or changed field inputs, review or baseline")
        approved_metrics = _score(labels, approved)["aggregate"]
    elif path.exists():
        raise ValueError("Will not overwrite an approved field baseline")
    original = {}
    for obs in observations.values():
        original.update(_outcomes(obs))
    field = _score(labels, original)
    with chrome.wait_for_turn():
        actual = asyncio.run(_replay(observations.values()))
    replay = _score(labels, actual)
    if write_baseline:
        approved, approved_metrics = actual, replay["aggregate"]
    errors = []
    for name, score in (("field", field), ("replay", replay)):
        contrast = score["per_rule"]["color-contrast"]
        for rule, metrics in score["per_rule"].items():
            if not metrics["rates"]["direct_coverage"]["numerator"]:
                errors.append(f"{name}: no measured labelled cases for {rule}")
        if not contrast["tp"] or not contrast["tn"] or not contrast["rates"]["exemptions"]["numerator"]:
            errors.append(f"{name}: require measured contrast faults, negatives and confirmed native exemptions")
        if score["ids"]["wrong_exemption"] or score["ids"]["missed_exemption"]:
            errors.append(f"{name}: incorrect exemption handling")
    regressions = _regressions(labels, approved, actual)
    passed = not errors and not regressions
    if passed and write_baseline:
        with path.open("x", encoding="utf-8", newline="\n") as output:
            json.dump(_baseline(blind, reviews, actual), output, indent=2, sort_keys=True)
            output.write("\n")
    return {"schema_version": "field-benchmark/1", "passed": passed, "sites": len(blind),
            "field": field, "capture_coverage": _capture_coverage(observations), "replay": replay,
            "status_agreement": _rate(sum(actual[k] == original[k] for k in labels), len(labels)),
            "cases": {k: {"field": original[k], "replay": actual[k], "label": labels[k]} for k in labels},
            "gate": {"approved": approved_metrics, "regressions": regressions, "errors": errors}}


def _summary(report):
    print(f'{report["sites"]} sites; cases are selected static probes, not whole-site verdicts.')
    for key, title in (("field", "Frozen source pages"), ("replay", "Offline specimens")):
        section = report[key]
        print(title)
        for name, m in (("all", section["aggregate"]), *section["per_rule"].items()):
            counts = " ".join(f"{k.upper()}={m[k]}" for k in ("tp", "fp", "fn", "tn"))
            rates = " ".join(f'{k}={r["numerator"]}/{r["denominator"]}' if r["denominator"] else f"{k}=n/a"
                             for k, r in m["rates"].items())
            print(f'  {name}: {counts} missed={m["missed"]} {rates}')
        for name, ids in section["ids"].items():
            if ids:
                print(f'  {name}: {", ".join(ids)}')
    print("Source-page coverage:", report["capture_coverage"]["counts"])
    print("Sites with gaps:", report["capture_coverage"]["sites_with_gap"])
    for error in report["gate"]["errors"]:
        print(error)
    for key, change in report["gate"]["regressions"].items():
        print(f'{key}: {change["approved"]} -> {change["actual"]}')
    print("Field regression gate:", "passed" if report["passed"] else "failed")


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__, allow_abbrev=False)
    mode = parser.add_mutually_exclusive_group()
    mode.add_argument("--blind", action="store_true", help="emit sanitized JSON for review before scoring")
    mode.add_argument("--write-baseline", action="store_true", help="create field/baseline.json once for explicit review")
    parser.add_argument("--json", action="store_true", help="emit metrics, errors and per-site denominators as JSON")
    args = parser.parse_args(argv)
    try:
        observations, blind = _inputs(_FIELD)
        if args.blind:
            print(json.dumps(list(blind.values())))
            return 0
        report = _gate(_FIELD, observations, blind, args.write_baseline)
    except (ValueError, OSError, asyncio.TimeoutError, Error) as exc:
        message = str(exc) or "Offline specimen measurement timed out"
        print(json.dumps({"passed": False, "error": message}) if args.json or args.blind else message)
        return 2
    if args.json:
        print(json.dumps(report))
    else:
        _summary(report)
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
