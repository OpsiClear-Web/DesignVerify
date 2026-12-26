"""Layer-1 rulebook catalogue loader and validator (zero dependency on view rendering)."""
from __future__ import annotations

from importlib.metadata import PackageNotFoundError, version as _pkg_version
from pathlib import Path
import re

from decisions import load_decisions, load_looks, owners
from lean_emit import theorem_lines
import model_checks
from policy import render
from primitives import MEASURE_NAMES, load_yaml as load, nonblank as text
from profile_checks import MISSING, PROFILE_CHECKS, adopted, lookup
from tbox import AXIOMS, EVIDENCE_KINDS, TIERS, support


ROOT = Path(__file__).resolve().parent.parent
GRAPH, VIEWS, PROFILES = ROOT / "graph", ROOT / "views", ROOT / "profiles"
GRADES = ["grounded", "formal", "heuristic"]
LEVELS = ["must", "should"]
STATUSES = ("FAIL", "UNKNOWN", "REVIEW", "PASS")
_UNGROUNDED_TIERS = frozenset({"H3", "H4"})


def package_version() -> str:
    pyproject = ROOT / "pyproject.toml"
    if pyproject.is_file():
        match = re.search(r'^version = "(.+)"$', pyproject.read_text(encoding="utf-8"), re.M)
        if match:
            return match[1]
    try:
        return _pkg_version("designverify")
    except PackageNotFoundError:
        return "unknown"


def index(items, what, errors):
    out = {}
    if not isinstance(items, list) or not items:
        errors.append(f"expected a nonempty list of {what} records")
        return out
    for n, item in enumerate(items, 1):
        if not isinstance(item, dict) or not text(item.get("id")):
            errors.append(f"{what} #{n}: expected a record with a nonempty string id")
        elif item["id"] in out:
            errors.append(f"duplicate {what} id: {item['id']}")
        else:
            out[item["id"]] = item
    return out


def refs(errors, label, node, key, table=None, required=False):
    if key not in node and not required:
        return ()
    ids = node.get(key)
    if not isinstance(ids, list) or not ids or not all(map(text, ids)):
        errors.append(f"{label}: {key} must be a nonempty list of references")
        return ()
    if len(ids) != len(set(ids)):
        errors.append(f"{label}: duplicate reference in {key}")
    if table is not None:
        for ref in ids:
            if ref not in table:
                errors.append(f"{label}: unknown reference {ref} in {key}")
    return ids


def validate(rules, elements, principles, evidence, checks, profile, proof_lines, decisions=None, *,
             require_constitution=False, measures=None):
    """Expand policy text in place before checking the numeric claims it makes."""
    errors = []

    def fields(label, node, required, optional=()):
        for key in required:
            if not text(node.get(key)):
                errors.append(f"{label}: missing or invalid {key}")
            elif key in ("rule", "formula"):
                try:
                    node[key] = render(node[key])
                except ValueError as exc:
                    errors.append(f"{label} {key}: {exc}")
        for key in node:
            if key not in required and key not in optional:
                errors.append(f"{label}: unknown field {key}")

    for eid, el in elements.items():
        fields(eid, el, ("id", "name", "definition"))
    for eid, ev in evidence.items():
        fields(eid, ev, ("id", "kind", "claim", "cite"), ("scope", "verify"))
        if text(ev.get("kind")) and ev["kind"] not in EVIDENCE_KINDS:
            errors.append(f"{eid}: kind must be one of {', '.join(EVIDENCE_KINDS)}")
        if ("scope" in ev or ev.get("kind") in ("empirical", "heuristic")) and not text(ev.get("scope")):
            errors.append(f"{eid}: scope must be nonempty text")
        if "verify" in ev and not text(ev["verify"]):
            errors.append(f"{eid}: verify must be nonempty text")
    for cid, ch in checks.items():
        fields(cid, ch, ("id", "name", "definition"), ("evidence",))
        refs(errors, cid, ch, "evidence", evidence)
    for pid, p in principles.items():
        fields(pid, p, ("id", "name", "definition"), ("measure", "review"))
        if ("measure" in p) == ("review" in p):
            errors.append(f"{pid}: specify exactly one of measure or review")
            continue
        if "review" in p:
            if not text(p["review"]):
                errors.append(f"{pid}: review needs a nonempty instruction")
            if pid in MEASURE_NAMES:
                errors.append(f"{pid}: review cannot replace a registered measure")
            continue
        has_measure = callable(measures.get(pid)) if measures is not None else (pid in MEASURE_NAMES)
        if not has_measure:
            errors.append(f"{pid}: no implementation in tools/measure.py")
        m = p.get("measure")
        if not isinstance(m, dict):
            errors.append(f"{pid}: missing or invalid measure")
            continue
        fields(f"{pid} measure", m, ("name", "formula", "statistic", "input", "grade", "assumes", "limits"),
               ("threshold", "threshold_basis", "evidence"))
        sources = refs(errors, pid, m, "evidence", evidence)
        grade = m.get("grade")
        if grade not in GRADES:
            errors.append(f"{pid}: measure grade must be one of {GRADES}")
        if grade == "grounded" and not support(sources, evidence).intersection(("empirical", "standard")):
            errors.append(f"{pid}: grounded needs empirical or standard evidence without a verify flag")
        threshold = m.get("threshold", MISSING)
        if threshold is not None and (type(threshold) not in (int, float) or not 0 <= threshold <= 1):
            errors.append(f"{pid}: threshold must be explicit null or a number in [0, 1]")
        if (threshold is not None or "threshold_basis" in m) and not text(m.get("threshold_basis")):
            errors.append(f"{pid}: a threshold needs a threshold_basis")
    errors.extend(model_checks.validate_models(rules, proof_lines))
    titles = {}
    for rid, r in rules.items():
        fields(rid, r, ("id", "rule"), ("title", "elements", "principles", "evidence", "params", "level",
                                        "status", "check", "tag", "why", "chosen", "metric", "proofs", "model",
                                        "tier", "axiom"))
        status = r.get("status", "adopted")
        if status not in ("adopted", "proposed"):
            errors.append(f"{rid}: status must be adopted or proposed")
        refs(errors, rid, r, "elements", elements, required=True)
        refs(errors, rid, r, "principles", principles, required=True)
        sources = refs(errors, rid, r, "evidence", evidence)
        for ref in refs(errors, rid, r, "params"):
            if lookup(profile, ref) is MISSING:
                errors.append(f"{rid}: unknown profile parameter {ref}")
        live = adopted(r)
        if live or "title" in r:
            if not text(r.get("title")):
                errors.append(f"{rid}: title must be a nonempty name for the rule")
            elif (other := titles.setdefault(" ".join(r["title"].casefold().split()), rid)) != rid:
                errors.append(f"{rid}: duplicate title from {other}")
        if (live or "metric" in r) and not text(r.get("metric")):
            errors.append(f"{rid}: metric must be a nonempty measurement plan")
        if (live or "level" in r) and r.get("level") not in LEVELS:
            errors.append(f"{rid}: level must be one of {LEVELS}")
        if (live or "check" in r) and (not text(r.get("check")) or r["check"] not in checks):
            errors.append(f"{rid}: unknown check {r.get('check')}")
        if "tag" in r or "why" in r:
            if r.get("tag") != "principle" or not text(r.get("why")) or sources:
                errors.append(f"{rid}: use tag: principle with a why instead of evidence")
        if "chosen" in r and not isinstance(r["chosen"], bool):
            errors.append(f"{rid}: chosen must be a boolean")
        if "tier" in r and r["tier"] not in TIERS:
            errors.append(f"{rid}: tier must be one of {', '.join(TIERS)}")
        if "axiom" in r and r["axiom"] is not None and r["axiom"] not in AXIOMS:
            errors.append(f"{rid}: axiom must be one of {', '.join(AXIOMS)} or null")
        if live:
            if require_constitution and r.get("tier") not in TIERS:
                errors.append(f"{rid}: adopted rule needs a valid tier ({', '.join(TIERS)})")
            if require_constitution and ("axiom" not in r or (r["axiom"] is not None and r["axiom"] not in AXIOMS)):
                errors.append(f"{rid}: adopted rule needs a valid axiom ({', '.join(AXIOMS)} or null for H3/H4)")
            if r.get("tier") == "tier0" and "model" not in r:
                errors.append(f"{rid}: tier0 rule must carry a Lean model")
            if "axiom" in r and r["axiom"] is None and r.get("tier") not in _UNGROUNDED_TIERS:
                errors.append(f"{rid}: null axiom is permitted only in H3 or H4, not {r.get('tier')}")
        if (live and text(r.get("rule")) and re.search(r"\d", r["rule"])
                and r.get("chosen") is not True and r.get("tag") != "principle"
                and not support(sources, evidence).intersection(("standard", "principle"))):
            errors.append(f"{rid}: numbers without a standard or derivation need chosen: true")
    if decisions is not None:
        by_rule = owners(decisions)
        for rid, r in rules.items():
            if not adopted(r) or rid not in by_rule:
                continue
            when = by_rule[rid].get("when") or ""
            is_look = when.startswith("look:")
            if is_look != (r.get("tier") == "H5"):
                errors.append(f"{rid}: look:* scope vs H5 tier mismatch (when={when!r}, tier={r.get('tier')!r})")
    return errors


def _catalog(profile_name):
    """Keep transient source positions out of the policy data."""
    if not text(profile_name):
        raise ValueError("expected a profile name or .yaml path")
    candidate = Path(profile_name)
    if candidate.suffix.lower() in (".yaml", ".yml"):
        profile = load(candidate)
        template = load(PROFILES / "default.yaml")
    else:
        if profile_name in (".", "..") or re.search(r"[/\\:]", profile_name):
            raise ValueError("expected a profile name, not a path")
        profile = load(PROFILES / f"{profile_name}.yaml")
        template = profile if profile_name == "default" else load(PROFILES / "default.yaml")
    errors = []
    elements = index(load(GRAPH / "elements.yaml"), "element", errors)
    principles = index(load(GRAPH / "principles.yaml"), "principle", errors)
    evidence = index(load(GRAPH / "evidence.yaml"), "evidence", errors)
    checks = index(load(GRAPH / "checks.yaml"), "check", errors)
    rules = index(load(GRAPH / "rules.yaml"), "rule", errors)
    model_checks.bind_models(rules)
    if not isinstance(profile, dict) or not text(profile.get("name")):
        errors.append("profile: expected a mapping with a nonempty name")
    proof_lines = theorem_lines()
    errors += validate(rules, elements, principles, evidence, checks, template, proof_lines,
                       require_constitution=True)
    errors.extend(f"profile check names unknown rule {rid}" for rid in PROFILE_CHECKS if rid not in rules)
    if errors:
        raise ValueError("\n  ".join(errors))
    return (profile, elements, principles, evidence, checks, rules), proof_lines, template


def catalog(profile_name):
    """Load and validate the profile and indexed graph without writing views."""
    return _catalog(profile_name)[0]


def load_bundle(profile_name="default"):
    """Load validated catalog, decisions, rule owners, and looks (list + dict)."""
    cat = catalog(profile_name)
    _, _, _, evidence, _, rules = cat
    decisions = load_decisions(GRAPH / "decisions.yaml", rules)
    looks_list = load_looks(GRAPH / "looks.yaml", decisions, evidence)
    return {
        "catalog": cat,
        "decisions": decisions,
        "by_rule": owners(decisions),
        "looks_list": looks_list,
        "looks": {look["id"]: look for look in looks_list},
    }
