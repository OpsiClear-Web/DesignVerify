"""Pure-Python tests for ontology IR exports, 13x8 completeness atlas, diff, and DOT/Mermaid serialization."""
from __future__ import annotations

from base64 import b64decode
from collections import defaultdict
from contextlib import redirect_stderr, redirect_stdout
from copy import deepcopy
from hashlib import sha256
from io import BytesIO, StringIO, TextIOWrapper
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

import catalog
import cli
import mcp_server
import ontology
import ontology_ir
import ontology_on2


class OntologyIRTests(unittest.TestCase):
    def test_art_reference_matrix_complete_and_valid(self):
        report = ontology_ir.audit_completeness()
        self.assertEqual(report["engine"], "python")
        self.assertTrue(report["ok"], report["errors"])
        self.assertEqual(report["primitives_count"], 13)
        self.assertEqual(report["operators_count"], 8)
        self.assertEqual(report["cells_total"], 104)
        self.assertEqual(report["uncovered_cells"], [])
        self.assertEqual(report["unmapped_rules"], [])
        self.assertEqual(report["unserved_principles"], [])
        self.assertEqual(report["lineages_count"], 25)

    def test_ontopsy_ir_and_dsl_generation(self):
        import ui_model

        book = ontology.load_ontology()
        ui = ui_model.load_ui_ontology()
        ir_doc = ontology_ir.build_ontopsy_ir(book, ui)
        self.assertEqual(ir_doc["ir"], "ontopsy-ir/0.1")
        for key in ("meta", "tbox", "epistemic", "logic", "alignments"):
            self.assertIn(key, ir_doc)
        self.assertIn("ArtPrimitive", ir_doc["tbox"]["concepts"])
        self.assertIn("FailureOperator", ir_doc["tbox"]["concepts"])
        self.assertEqual(ir_doc["meta"]["version"], catalog.package_version())
        dsl = ontology_ir.export_ontopsy_dsl(ir_doc)
        self.assertIn("ontology <", dsl)
        self.assertIn("concept ArtPrimitive", dsl)
        self.assertIn("relation constrains_primitive", dsl)
        self.assertIn("disjoint ui-vs-rule : Rule | UIEntity", dsl)

        rules = ir_doc["epistemic"]["rules"]
        self.assertEqual(
            {rid: rule["requires"] for rid, rule in rules.items() if rule.get("requires")},
            {rid: sorted(set(reqs)) for rid, reqs in book["prerequisites"]["reverse"].items()},
        )
        logic = ir_doc["logic"]
        self.assertIn('served_principle(P) :- edge("serves", R, P).', logic["datalog"])
        self.assertIn('covered_rule(R) :- edge("manifests_as", M, R).', logic["datalog"])
        self.assertIn('forall p:Principle : exists r:Rule : edge("serves", r, p)', logic["axioms"])
        self.assertIn('forall r:Rule : exists m:FailureMechanism : edge("manifests_as", m, r)', logic["axioms"])

    def test_exported_views_match_source(self):
        ir_path = catalog.VIEWS / "ontology.ontopsy.json"
        dsl_path = catalog.VIEWS / "ontology.ontopsy"
        ir = ontology_ir.build_ontopsy_ir()
        self.assertEqual(
            ir_path.read_text(encoding="utf-8"),
            json.dumps(ir, ensure_ascii=False, separators=(",", ":")) + "\n",
        )
        self.assertEqual(dsl_path.read_text(encoding="utf-8"), ontology_ir.export_ontopsy_dsl(ir))

    def test_on2_contains_the_published_ontology_and_its_rule_graph(self):
        archive = (catalog.VIEWS / "ontology.on2").read_bytes()
        binding = json.loads((catalog.GRAPH / "ontology.on2.json").read_bytes())
        magic, version, flags, count, length, root = struct.unpack_from("<4sHHII32s", archive)
        self.assertEqual((magic, version, flags), (b"ON2\0", 1, 0))
        index = archive[-length:]
        self.assertEqual(root, sha256(b"ontopsy.on2/1\0" + index).digest())
        self.assertEqual(root.hex(), binding["sha256"])
        blocks, entries = json.loads(index)
        self.assertEqual(index, json.dumps([blocks, entries], separators=(",", ":")).encode())
        graph_entry, model_entry = entries

        # Read the raw v1 block table independently of the exporter, in physical order.
        table = len(archive) - length - 5 * count
        self.assertEqual(len(blocks), count)
        self.assertEqual(len({digest for _, digest in blocks}), count)
        chunks = []
        offset = 48
        block_size = 256 * 1024
        for i, (decoded_size, block_digest) in enumerate(blocks):
            self.assertTrue(0 < decoded_size <= block_size)
            self.assertEqual(struct.unpack_from("<BI", archive, table + 5 * i), (0, decoded_size))
            chunk = memoryview(archive)[offset:offset + decoded_size]
            self.assertEqual(sha256(chunk).hexdigest(), block_digest)
            chunks.append(chunk)
            offset += decoded_size
        self.assertEqual(offset, table)
        order = []
        file_digest = sha256(archive).hexdigest()

        def stream(ids):
            order.extend(ids)
            for block_id in ids[:-1]:
                self.assertEqual(len(chunks[block_id]), block_size)
            return b"".join(chunks[i] for i in ids)

        def read_entry(entry, expected, dependencies, pinned):
            name, kind, size, digest, semantic, deps, ids, adjacency = entry
            self.assertEqual((name, kind, deps), (expected, expected, dependencies))
            payload = stream(ids)
            self.assertEqual((size, digest), (len(payload), sha256(payload).hexdigest()))
            self.assertRegex(semantic, r"^[0-9a-f]{64}\Z")
            self.assertNotIn(semantic, (digest, file_digest))
            self.assertEqual(semantic, pinned)
            self.assertTrue(payload.endswith(b"}\n"))
            return payload, stream(adjacency)

        raw, adjacency = read_entry(graph_entry, "graph", ["ontology"], binding["graph_semantic_sha256"])
        model, empty = read_entry(model_entry, "ontology", [], binding["semantic_sha256"])
        self.assertEqual(empty, b"")
        self.assertEqual(list(dict.fromkeys(order)), list(range(count)))
        self.assertEqual(model, (catalog.VIEWS / "ontology.ontopsy.json").read_bytes())
        graph = json.loads(raw)
        self.assertEqual(graph["graph_id"], "designverify.rulebook")
        self.assertEqual(graph["ontology_sha256"], binding["semantic_sha256"])
        self.assertNotEqual(graph["ontology_sha256"], binding["graph_semantic_sha256"])
        for name in ("nodes", "edges", "evidences"):
            ids = [item["id"] for item in graph[name]]
            self.assertEqual(ids, sorted(set(ids)), name)
        self._assert_adjacency(adjacency, graph["edges"])
        self._assert_rule_graph(graph, json.loads(model))

    def _assert_adjacency(self, data, edges):
        # Resolve every endpoint's outgoing and incoming ordinals from the ON2 query index.
        links = defaultdict(lambda: ([], []))
        for ordinal, edge in enumerate(edges):
            links[edge["src"]][0].append(ordinal)
            links[edge["dst"]][1].append(ordinal)
        e, n = struct.unpack_from("<II", data)
        self.assertEqual((e, n), (len(edges), len(links)))
        fields = e + 3 * n
        offsets = struct.unpack_from(f"<{fields + 1}I", data, 8)
        self.assertEqual((offsets[0], offsets[-1]), (4 * (fields + 3), len(data)))

        def field(i):
            self.assertLessEqual(offsets[i], offsets[i + 1])
            return data[offsets[i]:offsets[i + 1]]

        for i, edge in enumerate(edges):
            self.assertEqual(field(i), edge["id"].encode())
        for i, node in enumerate(sorted(links)):
            self.assertEqual(field(e + i), node.encode())
            for direction, expected in enumerate(links[node]):
                raw = field(e + n + 2 * i + direction)
                self.assertEqual([v for v, in struct.iter_unpack("<I", raw)], expected, node)

    def _assert_rule_graph(self, graph, model):
        book = ontology.load_ontology()
        nodes = {node["id"]: node for node in graph["nodes"]}
        self.assertEqual({key for key, node in nodes.items() if node["kind"] == "Rule"},
                         set(book["entities"]["rules"]))
        records = {record["id"]: record for record in graph["evidences"]}
        sources = book["entities"]["evidence_sources"]
        self.assertEqual(set(records), {f"evidence:{key}" for key in sources})
        for source_id, source in sources.items():
            node = nodes[f"EvidenceSource:{source_id}"]
            self.assertEqual(node["kind"], "EvidenceSource")
            for attr in ("kind", "claim", "cite", "scope", "verify"):
                self.assertEqual(node["attrs"].get(attr), source.get(attr), source_id)
            self.assertEqual(node["evidence_ids"], [f"evidence:{source_id}"])
            record = records[node["evidence_ids"][0]]
            self.assertEqual(record["record_id"], source_id)
            self.assertEqual(record["locator"]["file"], "graph/evidence.yaml")
            self.assertEqual((record["origin"], record["authority"]), ("declared", "hypothesis"))

        # Use the published relation signatures to recover the complete asserted graph, not closure.
        edges = {(edge["src"], edge["kind"], edge["dst"]): edge for edge in graph["edges"]}
        triples = set(book["triples"])
        self.assertEqual(len(graph["edges"]), len(triples))
        self.assertIn(("state-keyboard", "entails_prerequisite", "state-focus-visible"), edges)
        for source, kind, target in triples:
            relation = model["tbox"]["relations"][kind]
            domain, = relation["from"]
            codomain, = relation["to"]
            src = source if domain == "Rule" else f"{domain}:{source}"
            dst = target if codomain == "Rule" else f"{codomain}:{target}"
            edge = edges[src, kind, dst]
            self.assertEqual((nodes[src]["kind"], nodes[dst]["kind"]), (domain, codomain))
            if kind == "cited_by":
                self.assertEqual(edge["evidence_ids"], nodes[dst]["evidence_ids"])
            elif kind == "entails_prerequisite":
                self.assertEqual(edge["attrs"]["reason"], book["prerequisites"]["reasons"][source, target])
            elif kind == "manifests_as":
                mechanism = book["mechanisms"][source]
                role = next(role for role in ("necessary", "primary", "secondary") if target in mechanism[role])
                self.assertEqual(edge["attrs"]["role"], role)

    def test_on2_rejects_stale_native_binding(self):
        book = ontology.load_ontology()
        payload = (catalog.VIEWS / "ontology.ontopsy.json").read_bytes()
        ir = json.loads(payload)
        ir["meta"]["version"] += "-draft"
        with self.assertRaises(ValueError):
            ontology_on2.snapshot(ontology_on2.encode(ir), book)

        # A changed citation must invalidate the snapshot even with byte-identical schema.
        cited = next(dst for _, kind, dst in book["triples"] if kind == "cited_by")
        book["entities"]["evidence_sources"][cited]["cite"] += " (revised)"
        with self.assertRaises(ValueError):
            ontology_on2.snapshot(payload, book)

    def test_on2_binary_and_json_delivery(self):
        archive = (catalog.VIEWS / "ontology.on2").read_bytes()
        argv = ["ontology", "--format", "on2"]
        with TemporaryDirectory() as directory, redirect_stdout(StringIO()):
            path = Path(directory) / "export.on2"
            self.assertEqual(cli.main([*argv, "--output", str(path)]), 0)
            self.assertEqual(path.read_bytes(), archive)
        with TextIOWrapper(BytesIO(), write_through=True) as stream, redirect_stdout(stream):
            self.assertEqual(cli.main(argv), 0)
            self.assertEqual(stream.buffer.getvalue(), archive)
        with redirect_stdout(StringIO()) as output:
            self.assertEqual(cli.main([*argv, "--json"]), 0)
        result = mcp_server.handle_request({
            "jsonrpc": "2.0", "id": 1, "method": "tools/call",
            "params": {"name": "query_ontology", "arguments": {"format": "on2"}},
        })["result"]
        self.assertFalse(result["isError"], result["content"][0]["text"])
        for envelope in (json.loads(output.getvalue()), json.loads(result["content"][0]["text"])):
            self.assertEqual(b64decode(envelope.pop("data"), validate=True), archive)
            self.assertIs(envelope.pop("certified"), False)
            self.assertEqual(envelope, {"format": "on2", "encoding": "base64", "sha256": archive[16:48].hex()})

    def test_incomplete_on2_pipe_is_not_a_successful_export(self):
        reader, writer = os.pipe()
        os.close(reader)
        with os.fdopen(writer, "wb") as pipe:
            result = subprocess.run(
                [sys.executable, "-B", cli.__file__, "ontology", "--format", "on2"],
                stdout=pipe, stderr=subprocess.PIPE,
            )
        self.assertEqual(result.returncode, 2, result.stderr)
        self.assertIn(b"ON2", result.stderr)
        self.assertIn(b"pipe", result.stderr)

    def test_on2_rejects_scoped_or_conflicting_requests(self):
        prior = str(catalog.VIEWS / "ontology.ontopsy.json")
        argv = ["ontology", "--format", "on2"]
        with TemporaryDirectory() as directory, redirect_stderr(StringIO()), redirect_stdout(StringIO()) as output:
            path = Path(directory) / "forbidden.on2"
            for flags in (["--ui"], ["--diff", prior], ["--json", "--output", str(path)]):
                with self.subTest(flags=flags):
                    with self.assertRaises(SystemExit) as exc:
                        cli.main([*argv, *flags])
                    self.assertEqual(exc.exception.code, 2)
            self.assertEqual(cli.main(argv), 2)  # Text-only stdout cannot carry a binary archive.
            self.assertEqual(output.getvalue(), "")
            state = mcp_server.ServerState()
            for options in ({"ui": True}, {"diff_path": prior}, {"output": str(path)}):
                report, failed = mcp_server.call_tool("query_ontology", {"format": "on2", **options}, state)
                self.assertTrue(failed, options)
                self.assertIn("error", report)
            self.assertFalse(path.exists())

    def test_diff_ontology_ir_detects_breaking_changes(self):
        ont_data = ontology.load_ontology()
        current_ir = ontology_ir.build_ontopsy_ir(ont_data)

        same = ontology_ir.diff_ontology_ir(catalog.VIEWS / "ontology.ontopsy.json", ont_data)
        self.assertEqual(same["engine"], "python")
        self.assertFalse(same["has_breaking_changes"])
        self.assertEqual(same["invalidated_rule_ids"], [])

        old_ir = deepcopy(current_ir)
        old_ir["epistemic"]["rules"]["legacy-removed-rule"] = {"title": "Removed", "level": "must"}
        changed = ontology_ir.diff_ontology_ir(old_ir, ont_data)
        self.assertTrue(changed["has_breaking_changes"])
        self.assertIn("legacy-removed-rule", changed["invalidated_rule_ids"])

    def test_export_ontology_graph_dot_and_mermaid(self):
        ont_data = ontology.load_ontology()
        for fmt, marker in (("dot", "digraph Ontology"), ("mermaid", "graph LR")):
            unified = ontology_ir.export_ontology_graph(fmt, ont_data, ui_only=False)
            self.assertEqual(unified["engine"], "python")
            self.assertEqual(unified["scope"], "unified")
            self.assertIn(marker, unified["text"])
            self.assertIn("Rule", unified["text"])

            ui = ontology_ir.export_ontology_graph(fmt, ont_data, ui_only=True)
            self.assertEqual(ui["scope"], "ui")
            self.assertIn(marker, ui["text"])
            self.assertIn("UINode", ui["text"])

    def test_cli_and_mcp_ontology_ir_endpoints(self):
        for argv, check in (
            (["ontology", "--completeness", "--json"], lambda p: p["ok"] and p["cells_total"] == 104),
            (["ontology", "--format", "ontopsy-ir", "--json"], lambda p: p["ir"] == "ontopsy-ir/0.1"),
            (["ontology", "--format", "ontopsy-ir"], lambda p: p["ir"] == "ontopsy-ir/0.1"),
            (["ontology", "--format", "jsonld"], lambda p: "@graph" in p and "@context" in p),
            (["ontology", "--format", "umlxx-overlay"], lambda p: p["schema_version"] == 1 and p["concepts"]),
            (["ontology", "--format", "ontopsy-dsl", "--json"], lambda p: p["format"] == "ontopsy-dsl" and "concept ArtPrimitive" in p["text"]),
            (["ontology", "--format", "dot", "--json"], lambda p: p["format"] == "dot" and "digraph Ontology" in p["text"]),
            (["ontology", "--format", "mermaid", "--json"], lambda p: p["format"] == "mermaid" and "graph LR" in p["text"]),
            (["ontology", "--diff", str(catalog.VIEWS / "ontology.ontopsy.json"), "--json"], lambda p: not p["has_breaking_changes"]),
        ):
            buf = StringIO()
            with redirect_stdout(buf):
                code = cli.main(argv)
            self.assertEqual(code, 0, argv)
            self.assertTrue(check(json.loads(buf.getvalue())), argv)

        state = mcp_server.ServerState()
        for call_id, arguments, check in (
            (1, {"completeness": True}, lambda p: p["ok"] and p["cells_total"] == 104),
            (2, {"format": "ontopsy-ir"}, lambda p: p["ir"] == "ontopsy-ir/0.1"),
            (3, {"format": "ontopsy-dsl"}, lambda p: p["format"] == "ontopsy-dsl"),
            (4, {"format": "dot"}, lambda p: "digraph Ontology" in p["text"]),
            (5, {"format": "mermaid"}, lambda p: "graph LR" in p["text"]),
            (6, {"diff_path": str(catalog.VIEWS / "ontology.ontopsy.json")}, lambda p: not p["has_breaking_changes"]),
        ):
            resp = mcp_server.handle_request({
                "jsonrpc": "2.0", "id": call_id, "method": "tools/call",
                "params": {"name": "query_ontology", "arguments": arguments},
            }, state)
            self.assertFalse(resp["result"]["isError"], resp["result"]["content"][0]["text"])
            self.assertTrue(check(json.loads(resp["result"]["content"][0]["text"])), arguments)


if __name__ == "__main__":
    unittest.main()
