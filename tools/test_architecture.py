"""Architectural regression guard: zero import cycles (static + lazy), measure parity, formal.SOURCES, and self_intents."""
from __future__ import annotations

import ast
from collections import defaultdict
from pathlib import Path
import unittest

import formal
import measure
import primitives
import ui_model


TOOLS = Path(__file__).resolve().parent
ROOT = TOOLS.parent


def _module_graph() -> tuple[dict[str, Path], dict[str, set[str]]]:
    files = sorted(
        p for p in TOOLS.rglob("*.py")
        if not p.name.startswith(("test_", "smoke"))
    )
    mod_of: dict[str, Path] = {}
    for p in files:
        parts = p.relative_to(TOOLS).with_suffix("").parts
        mod = ".".join(parts[:-1]) if parts[-1] == "__init__" else ".".join(parts)
        mod_of[mod] = p

    edges: dict[str, set[str]] = defaultdict(set)
    for mod, p in mod_of.items():
        tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
        pkg = mod.rpartition(".")[0]

        def resolve(name: str, level: int) -> str | None:
            if level:
                base = pkg.split(".") if pkg else []
                if level > 1:
                    base = base[:-(level - 1)]
                target = ".".join([*base, *(name.split(".") if name else [])])
            else:
                target = name
            if target in mod_of:
                return target
            if pkg and f"{pkg}.{target}" in mod_of:
                return f"{pkg}.{target}"
            return None

        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                for alias in node.names:
                    t = resolve(alias.name, 0)
                    if t and t != mod:
                        edges[mod].add(t)
            elif isinstance(node, ast.ImportFrom):
                t = resolve(node.module or "", node.level)
                if t and t != mod:
                    edges[mod].add(t)
                for alias in node.names:
                    sub = f"{node.module}.{alias.name}" if node.module else alias.name
                    t2 = resolve(sub, node.level)
                    if t2 and t2 != mod:
                        edges[mod].add(t2)
    return mod_of, edges


def _sccs(nodes, adj) -> list[list[str]]:
    idx = 0
    stack: list[str] = []
    on: set[str] = set()
    index: dict[str, int] = {}
    low: dict[str, int] = {}
    out: list[list[str]] = []

    def strongconnect(v: str) -> None:
        nonlocal idx
        index[v] = low[v] = idx
        idx += 1
        stack.append(v)
        on.add(v)
        for w in adj.get(v, ()):
            if w not in index:
                strongconnect(w)
                low[v] = min(low[v], low[w])
            elif w in on:
                low[v] = min(low[v], index[w])
        if low[v] == index[v]:
            comp: list[str] = []
            while True:
                w = stack.pop()
                on.remove(w)
                comp.append(w)
                if w == v:
                    break
            if len(comp) > 1:
                out.append(sorted(comp))

    for n in sorted(nodes):
        if n not in index:
            strongconnect(n)
    return out


class ArchitectureTests(unittest.TestCase):
    def test_zero_import_cycles_including_lazy(self):
        mod_of, edges = _module_graph()
        cycles = _sccs(mod_of, edges)
        self.assertEqual(cycles, [], f"Unexpected dependency cycle(s) in tools/: {cycles}")

    def test_measure_names_match_registered_measures(self):
        self.assertEqual(set(measure.MEASURES), set(primitives.MEASURE_NAMES))

    def test_formal_sources_exist(self):
        missing = [rel for rel in formal.SOURCES if not (ROOT / rel).is_file()]
        self.assertEqual(missing, [], f"Missing formal.SOURCES entries: {missing}")

    def test_self_intents_validate(self):
        path = ROOT / "graph" / "self_intents.yaml"
        self.assertTrue(path.is_file(), "graph/self_intents.yaml missing")
        doc = ui_model.load_json_or_yaml(path)
        self.assertEqual(ui_model.validate_intents(doc), [])

    def test_build_and_cli_are_leaf_modules(self):
        _, edges = _module_graph()
        build_importers = sorted(mod for mod, deps in edges.items() if "build" in deps)
        cli_importers = sorted(mod for mod, deps in edges.items() if "cli" in deps)
        self.assertEqual(build_importers, [], f"Non-test modules must not import build: {build_importers}")
        self.assertEqual(cli_importers, [], f"Non-test modules must not import cli: {cli_importers}")

    def test_zero_unused_top_level_imports(self):
        # Intentional public re-export facades only.
        reexport_allow = {
            "rulebook": {
                "AXIOMS", "EVIDENCE_KINDS", "GENERIC_TRACE_VIAS", "H_OVERRIDES",
                "INFERENCE_CALCULI", "PROOF_CEILINGS", "TIERS", "TIER_ORDER",
                "VERIFICATION_CALCULI", "proof_ceiling", "support", "verification_calculus",
            },
            "ontology": {"TBox", "derive_closure", "load_vocabularies", "validate_tbox_and_abox"},
            "measure": {"parse_json", "same_state", "wilson"},
        }
        mod_of, _ = _module_graph()
        offenders: list[str] = []
        for mod, p in sorted(mod_of.items()):
            tree = ast.parse(p.read_text(encoding="utf-8"), filename=str(p))
            used: set[str] = set()
            for node in tree.body:
                if isinstance(node, (ast.Import, ast.ImportFrom)):
                    continue
                for sub in ast.walk(node):
                    if isinstance(sub, ast.Name):
                        used.add(sub.id)
            allowed = reexport_allow.get(mod, set())
            for node in tree.body:
                if isinstance(node, ast.Import):
                    for a in node.names:
                        name = a.asname or a.name.split(".")[0]
                        if name not in used and name not in allowed:
                            offenders.append(f"{p.relative_to(ROOT).as_posix()}:{node.lineno} import {name}")
                elif isinstance(node, ast.ImportFrom) and node.module != "__future__":
                    for a in node.names:
                        name = a.asname or a.name
                        if name not in used and name not in allowed:
                            offenders.append(f"{p.relative_to(ROOT).as_posix()}:{node.lineno} from {node.module} import {name}")
        self.assertEqual(offenders, [], "Unused top-level import(s):\n  " + "\n  ".join(offenders))


if __name__ == "__main__":
    unittest.main()
