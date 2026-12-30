"""Raw ON2 v1 snapshot of the DesignVerify ontology and its asserted graph.

Only Ontopsy computes the two semantic digests. The logical root binds them to
the exact exported bytes and graph index, so routine builds can reproduce the
snapshot without importing or running Ontopsy. Integrity is not certification.
"""
from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterator
from contextlib import contextmanager
from hashlib import sha256
import json
from pathlib import Path
import re
import struct
import subprocess
from tempfile import TemporaryDirectory

import catalog
import ontology_graph
from primitives import parse_json


_LOCK = catalog.GRAPH / "ontology.on2.json"
_BLOCK = 256 * 1024
_WORD = struct.Struct("<I")
_JSON = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def encode(ir_doc: dict) -> bytes:
    """The same compact, LF-terminated UTF-8 for the JSON view and the archive."""
    return (_JSON.encode(ir_doc) + "\n").encode("utf-8")


def _check_size(size: int, label: str) -> None:
    if size > 64 * 1024 * 1024:
        raise ValueError(f"{label} exceeds the ON2 v1 limit of 64 MiB")


def _digest(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Expected a lowercase hexadecimal ON2 SHA-256 digest")
    return value


def _adjacency(edges: list[dict]) -> bytearray:
    """ON2 ordinals refer to the native edge order, not the order of the endpoints."""
    postings = defaultdict(lambda: (bytearray(), bytearray()))
    previous = ""
    for ordinal, edge in enumerate(edges):
        if edge["id"] <= previous:
            raise ValueError("Expected graph edges in strictly increasing native ID order")
        previous = edge["id"]
        word = _WORD.pack(ordinal)
        postings[edge["src"]][0].extend(word)
        postings[edge["dst"]][1].extend(word)
    endpoints = sorted(postings)

    def fields():
        for edge in edges:
            yield edge["id"].encode("utf-8")
        for endpoint in endpoints:
            yield endpoint.encode("utf-8")
        for endpoint in endpoints:
            yield from postings[endpoint]  # outgoing, then incoming, including empty lists

    # Two counts, one absolute offset per field, and the final EOF offset.
    start = 4 * (3 + len(edges) + 3 * len(endpoints))
    _check_size(start + 8 * len(edges), "Graph adjacency")
    data = bytearray(start)
    struct.pack_into("<II", data, 0, len(edges), len(endpoints))
    for i, field in enumerate(fields(), 2):
        _check_size(len(data) + len(field), "Graph adjacency")
        _WORD.pack_into(data, 4 * i, len(data))
        data.extend(field)
    _WORD.pack_into(data, start - 4, len(data))
    return data


def _graph_streams(ont_data: dict, semantic: str) -> tuple[bytes, bytearray]:
    graph = ontology_graph.build_graph(ont_data, semantic)
    if graph.get("ontology_sha256") != semantic:
        raise ValueError("Graph does not reference the ontology's semantic digest")
    raw = encode(graph)
    _check_size(len(raw), "Graph")
    return raw, _adjacency(graph["edges"])


def _archive(payload: bytes, graph: bytes, adjacency: bytearray, binding: dict,
             native: Path | None = None) -> bytes:
    # Three streams capped at 64 MiB each: at most 768 block references in all.
    blocks = []
    numbers = {}
    chunks = []
    table = bytearray()

    def add(data: bytes | bytearray, whole: str | None = None) -> list[int]:
        view = memoryview(data)
        order = []
        for start in range(0, len(view), _BLOCK):
            block = view[start:start + _BLOCK]
            digest = whole if whole and len(block) == len(view) else sha256(block).hexdigest()
            number = numbers.get(digest)
            if number is None:
                number = numbers[digest] = len(blocks)
                blocks.append((len(block), digest))
                chunks.append(block)
                table.extend(struct.pack("<BI", 0, len(block)))
            order.append(number)
        return order

    # Assign block IDs on first use in archive name order, object before adjacency.
    graph_hash = sha256(graph).hexdigest()
    model_hash = sha256(payload).hexdigest()
    entries = [
        ("graph", "graph", len(graph), graph_hash, binding["graph_semantic_sha256"],
         ["ontology"], add(graph, graph_hash), add(adjacency)),
        ("ontology", "ontology", len(payload), model_hash, binding["semantic_sha256"],
         [], add(payload, model_hash), []),
    ]
    index = _JSON.encode((blocks, entries)).encode("utf-8")
    logical = sha256(b"ontopsy.on2/1\0")
    logical.update(index)
    raw_root = logical.digest()
    if raw_root.hex() != binding["sha256"]:
        raise ValueError("ON2 root does not match the ontology, graph and semantic digests")

    header = struct.pack("<4sHHII32s", b"ON2\0", 1, 0, len(blocks), len(index), raw_root)
    parts = (header, *chunks, table, index)
    if native is not None:
        with native.open("rb") as stream:
            if any(stream.read(len(part)) != part for part in parts) or stream.read(1):
                raise ValueError("DesignVerify ON2 bytes differ from ontopsy-on2 pack --raw")
    return b"".join(parts)


def snapshot(payload: bytes, ont_data: dict) -> tuple[bytes, str]:
    """Return the raw archive and its pinned logical SHA-256, never the file hash."""
    _check_size(len(payload), "Ontology")
    try:
        binding = parse_json(_LOCK.read_bytes())
        if not isinstance(binding, dict) or binding.keys() != {"sha256", "semantic_sha256", "graph_semantic_sha256"}:
            raise ValueError("Expected the ON2 root and both native semantic digests")
        for value in binding.values():
            _digest(value)
        graph, adjacency = _graph_streams(ont_data, binding["semantic_sha256"])
        archive = _archive(payload, graph, adjacency, binding)
    except (FileNotFoundError, ValueError) as exc:
        raise ValueError(
            f"Missing, invalid or stale graph/{_LOCK.name} ({exc}); "
            "run uv run tools/build.py --strict --ontopsy-on2 PATH_TO_EXE"
        ) from exc
    return archive, binding["sha256"]


def _native(executable: Path, command: str, archive: Path, *args: str) -> dict:
    result = subprocess.run([executable, command, archive.name, *args], cwd=archive.parent, capture_output=True)
    if result.returncode:
        detail = result.stderr.decode("utf-8", errors="replace").strip()
        raise ValueError(f"ontopsy-on2 {command} failed ({result.returncode}): {detail}")
    try:
        report = parse_json(result.stdout)
    except ValueError as exc:
        raise ValueError(f"Invalid JSON from ontopsy-on2 {command}: {exc}") from exc
    if not isinstance(report, dict) or report.get("certified") is not False:
        raise ValueError(f"Invalid report from ontopsy-on2 {command}")
    return report


def _pack(exe: Path, archive: Path, *items: str) -> tuple[str, list]:
    packed = _native(exe, "pack", archive, "--raw", *items)
    root = _digest(packed.get("sha256"))
    listing = _native(exe, "list", archive, "--expect", root)
    if listing.get("sha256") != root or not isinstance(listing.get("entries"), list):
        raise ValueError("ontopsy-on2 did not list the packed archive at the expected root")
    return root, listing["entries"]


def _refresh(exe: Path, directory: Path, payload: bytes, ont_data: dict) -> tuple[bytes, dict]:
    # Bootstrap the model pin before building the graph. Full native verification
    # of the final archive covers both objects, including this same model.
    source = directory / "ontology.ontopsy.json"
    source.write_bytes(payload)
    item = ("--item", "ontology", "ontology", source.name)
    _, entries = _pack(exe, directory / "model.on2", *item)
    match entries:
        case [{"name": "ontology", "kind": "ontology", "dependencies": [], "semantic_sha256": value} as model]:
            semantic = _digest(value)
        case _:
            raise ValueError("Expected exactly one native ON2 ontology named 'ontology'")

    graph, adjacency = _graph_streams(ont_data, semantic)
    graph_path = directory / "graph.json"
    graph_path.write_bytes(graph)
    archive = directory / "ontology.on2"
    root, entries = _pack(exe, archive, *item, "--item", "graph", "graph", graph_path.name,
                          "--depends", "graph", "ontology")
    match entries:
        case [{"name": "graph", "kind": "graph", "dependencies": ["ontology"], "semantic_sha256": value},
              ontology] if ontology == model:
            graph_semantic = _digest(value)
        case _:
            raise ValueError("Expected a native ON2 graph depending on the same ontology")
    checked = _native(exe, "check", archive, "--expect", root)
    if checked.get("sha256") != root or checked.get("integrity") is not True:
        raise ValueError("ontopsy-on2 did not verify the packed archive root and integrity")

    binding = {"sha256": root, "semantic_sha256": semantic, "graph_semantic_sha256": graph_semantic}
    return _archive(payload, graph, adjacency, binding, native=archive), binding


@contextmanager
def build_snapshot(payload: bytes, ont_data: dict, executable: str | None = None) -> Iterator[bytes]:
    """Yield the archive and install a refreshed binding only if all build writes succeed."""
    if executable is None:
        yield snapshot(payload, ont_data)[0]
        return
    _check_size(len(payload), "Ontology")
    exe = Path(executable).resolve(strict=True)
    with TemporaryDirectory(dir=_LOCK.parent) as tmp:
        archive, binding = _refresh(exe, Path(tmp), payload, ont_data)
        staged = Path(tmp) / _LOCK.name
        staged.write_text(json.dumps(binding, indent=2) + "\n", encoding="utf-8", newline="\n")
        yield archive
        staged.replace(_LOCK)
