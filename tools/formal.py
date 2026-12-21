# /// script
# requires-python = ">=3.10"
# dependencies = ["pyyaml>=6"]
# ///
"""Check the Lean model and supplied projections. Diagnostics only, not product compliance."""
import argparse
import json
import os
import re
import subprocess
import sys
from graphlib import TopologicalSorter
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SOURCES = (
    "lean-toolchain", "lakefile.toml", "DesignVerify.lean", "tools/formal.py", "tools/formal_browser.py",
    "tools/formal_cases.py", "tools/formal_graph.py", "tools/formal_profile.py", "tools/formal_target.py",
    "tools/layout_metrics.py", "tools/model_checks.py", "tools/verification/traces.py",
    "tools/verification/trace_sets.py", "tools/verification/trace_steps.py", "tools/verification/trial.py",
)
_THEOREM = re.compile(r"^theorem[ \t]+([a-z][a-z0-9]*(?:_[a-z0-9]+)*)(?=[ \t:({\[]|$)")
_CERTIFICATE = re.compile(r"example : (\S.* = .*\S) := by decide \+kernel")
_NOT_TERM = re.compile(r"[\x00-\x1f;]|:=|--|/-|-/|\bby\b")


def example(term, result=True):
    """Close a generated equality with the kernel, not a native evaluation axiom."""
    if isinstance(result, bool):
        result = "true" if result else "false"
    return f"example : {term} = {result} := by decide +kernel"


def theorem_lines(source=None):
    """Index the model's public naming convention for links, not proof checking."""
    if source is None:
        source = (ROOT / "DesignVerify.lean").read_text(encoding="utf-8")
    lines = {}
    for number, line in enumerate(source.splitlines(), 1):
        if match := _THEOREM.match(line):
            name = match[1]
            if name in lines:
                raise ValueError(f"Ambiguous model theorem {name} at lines {lines[name]} and {number}")
            lines[name] = number
    return lines


def _proof_index(rules, source):
    from build import adopted, validate_models

    lines = theorem_lines(source)
    errors = validate_models(rules, proof_lines=lines)
    if errors:
        raise ValueError("\n  ".join(errors))
    if not any(adopted(rule) and "proofs" in rule for rule in rules.values()):
        raise ValueError("No adopted rule links to model proofs")
    return lines


def _retained(examples, start=0):
    """Name every occurrence, including identical projections of distinct samples."""
    for index, example in enumerate(examples, start):
        # Accept only the generators' single-command envelope. Lean checks the equality itself.
        match = _CERTIFICATE.fullmatch(example) if isinstance(example, str) else None
        if not match or _NOT_TERM.search(example, *match.span(1)):
            raise ValueError(f"Lean certificate {index}: expected one equality proved by decide +kernel")
        yield example.replace("example", f"theorem GeneratedChecks.c{index}", 1)


def _lean_json(text):
    from measure import json_float, unique_object

    try:
        return json.loads(text, object_pairs_hook=unique_object, parse_constant=json_float)
    except (ValueError, RecursionError) as exc:
        raise ValueError(f"Invalid Lean diagnostic: {text}") from exc


def _information(output):
    completed = []
    for line in output.splitlines():
        message = _lean_json(line)
        if (not isinstance(message, dict) or message.get("severity") != "information"
                or not isinstance(message.get("data"), str)):
            raise ValueError(f"Lean diagnostic: {line}")
        completed.append(message["data"])
    return completed


def _dependency_graph(rows, lines):
    if not isinstance(rows, list):
        raise ValueError("Expected a list of Lean dependencies")
    graph = {}
    for row in rows:
        if not isinstance(row, list) or len(row) != 2:
            raise ValueError("Expected a Lean dependency pair for each theorem")
        name, direct = row
        if not isinstance(name, str) or name not in lines or name in graph:
            raise ValueError(f"Unexpected or duplicate Lean dependency root: {name!r}")
        if not isinstance(direct, list):
            raise ValueError(f"Expected a list of Lean dependencies for {name}")
        edges = set()
        for dep in direct:
            if not isinstance(dep, str) or dep not in lines or dep in edges:
                raise ValueError(f"Unexpected or duplicate Lean dependency of {name}: {dep!r}")
            edges.add(dep)
        graph[name] = edges
    if len(graph) != len(lines):
        missing = ", ".join(name for name in lines if name not in graph)
        raise ValueError(f"Missing Lean dependency records: {missing}")
    return graph


def _audit_messages(output, expected, lines, dependencies=None):
    completed = _information(output)
    prefix = "DesignVerify: dependencies "
    if (len(completed) != 3 or completed[0] != "DesignVerify: module audit complete"
            or not completed[1].startswith(prefix)
            or completed[2] != f"DesignVerify: parity audit complete (certificates: {expected})"):
        raise ValueError(f"Expected Lean audit completion for the proof module, dependencies and "
                         f"{expected} generated certificates")

    graph = _dependency_graph(_lean_json(completed[1][len(prefix):]), lines)
    order = TopologicalSorter(graph)
    if dependencies is None:
        order.prepare()  # Reject cycles even when the caller needs no links.
        return
    # Expand each public theorem only after all its prerequisites, including
    # theorems that are themselves conclusions for other rules.
    for name in order.static_order():
        direct = graph[name]
        if direct:
            graph[name] = direct.union(*(graph[dep] for dep in direct))
    for name in lines:
        dependencies[name] = tuple(sorted(graph[name], key=lines.__getitem__))


def _lean(*args, source=None):
    # Let elan select lean-toolchain in ROOT, but never load project .oleans via Lake's path.
    env = os.environ.copy()
    env.pop("LEAN_PATH", None)
    try:
        result = subprocess.run(("lean", *args), cwd=ROOT, env=env, input=source,
                                capture_output=True, encoding="utf-8", timeout=60)
    except FileNotFoundError as exc:
        raise ValueError("Lean not found on PATH; install the compiler pinned in lean-toolchain") from exc
    except subprocess.TimeoutExpired as exc:
        raise ValueError(f"Lean timed out after {exc.timeout} seconds") from exc
    if result.stderr.strip():
        raise ValueError(f"Lean: {result.stderr.strip()}")
    if result.returncode:
        if source is not None:
            _information(result.stdout)  # Prefer the compiler's error over a bare exit status.
        raise ValueError(f"Lean exited with status {result.returncode}")
    return result.stdout


def verify(rules, decisions, profile, *, certificates=(), dependencies=None) -> str:
    """Audit the model and certificates, optionally filling an empty dict with supporting theorems."""
    from formal_cases import cases

    if not isinstance(profile, dict) or not profile:
        raise ValueError("Expected a nonempty profile for Lean parity")
    if dependencies is not None and (not isinstance(dependencies, dict) or dependencies):
        raise ValueError("Expected an empty dict for Lean dependencies")
    source = (ROOT / "DesignVerify.lean").read_text(encoding="utf-8")
    lines = _proof_index(rules, source)
    parts = [source, "open DesignVerify"]
    start = len(parts)
    try:
        parts.extend(_retained(cases(rules, decisions, profile)))
        parity = len(parts) - start
        if not parity:
            raise ValueError("No Lean parity examples generated")
        parts.extend(_retained(certificates, parity))
    except (ArithmeticError, KeyError, TypeError) as exc:
        raise ValueError(f"Invalid Lean parity input: {exc}") from exc
    total = len(parts) - start
    # Ask Lean to resolve every public theorem in this exact source, not just rule links.
    names = ", ".join(f"`DesignVerify.{name}" for name in lines)
    parts.append(f"run_cmd auditProofs {total} [{names}]\n")

    toolchain = (ROOT / "lean-toolchain").read_text(encoding="utf-8").strip()
    version = _lean("--short-version").strip()
    if not version or toolchain != f"leanprover/lean4:v{version}":
        raise ValueError(f"Expected {toolchain}, found Lean {version!r}")
    output = _lean("--stdin", "--json", "-DwarningAsError=true", source="\n".join(parts))
    _audit_messages(output, total, lines, dependencies)
    return (f"Lean {version}: model proofs and axiom audit passed; "
            f"certificates checked: {parity} parity, {total - parity} supplied")


def _trace_results(rules, plan, observed, certificates):
    from build import adopted
    from model_checks import computation
    from verification import traces

    if not isinstance(plan, dict) or not plan or not isinstance(observed, dict) or plan.keys() != observed.keys():
        raise ValueError("plan and observations must name exactly the same nonempty set of rule IDs")
    results = {}
    for rid, samples in plan.items():
        if rid not in rules or not adopted(rules[rid]):
            raise ValueError(f"{rid!r}: expected an adopted rule ID")
        model = rules[rid].get("model")
        if not isinstance(model, dict):
            raise ValueError(f"{rid}: no standalone trace check without a model")
        via = model.get("via")
        if not isinstance(via, str) or via not in traces.THEOREMS:
            raise ValueError(f"{rid}: no standalone trace check for {via!r}")
        satisfied = traces.check(rid, via, samples, observed[rid], certificates)
        results[rid] = dict(model, computed=computation(rules[rid]), theorem=traces.THEOREMS[via],
                            samples=len(samples), satisfied=satisfied)
    return results


def main(argv=None):
    import yaml

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("plan", type=Path, metavar="PLAN.json")
    parser.add_argument("observed", type=Path, metavar="OBSERVED.json")
    parser.add_argument("--profile", default="default")
    args = parser.parse_args(argv)
    try:
        import build
        from decisions import load_decisions
        from measure import parse_json

        plan = parse_json(args.plan.read_bytes())
        observed = parse_json(args.observed.read_bytes())
        profile, *_, rules = build.catalog(args.profile)
        decisions = load_decisions(build.GRAPH / "decisions.yaml", rules)
        certificates = []
        results = _trace_results(rules, plan, observed, certificates)
        audit = verify(rules, decisions, profile, certificates=certificates)
    except (ArithmeticError, ImportError, OSError, ValueError, yaml.YAMLError) as exc:
        print(json.dumps({"diagnostic": True, "error": str(exc)}))
        return 2
    print(json.dumps({"diagnostic": True, "profile": args.profile, "audit": audit, "rules": results}, sort_keys=True))
    return int(not all(row["satisfied"] for row in results.values()))


if __name__ == "__main__":
    sys.dont_write_bytecode = True
    sys.exit(main())
