"""Ontopsy ON2 v1, restricted to one uncompressed, typed DesignVerify ontology.

Only Ontopsy computes the model's semantic digest. Its logical root binds that
value to the exact exported bytes, so routine builds can reproduce the snapshot
without importing or running Ontopsy. Neither digest certifies the ontology.
"""
from __future__ import annotations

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
from primitives import parse_json


_LOCK = catalog.GRAPH / "ontology.on2.json"
_BLOCK = 256 * 1024
_JSON = json.JSONEncoder(ensure_ascii=False, allow_nan=False, separators=(",", ":"))


def encode(ir_doc: dict) -> bytes:
    """The same compact, LF-terminated UTF-8 for the JSON view and the archive."""
    return (_JSON.encode(ir_doc) + "\n").encode("utf-8")


def _check_size(payload: bytes) -> None:
    if len(payload) > 64 * 1024 * 1024:
        raise ValueError("Ontology exceeds the ON2 v1 limit of 64 MiB")


def _digest(value: object) -> str:
    if not isinstance(value, str) or not re.fullmatch(r"[0-9a-f]{64}", value):
        raise ValueError("Expected a lowercase hexadecimal ON2 SHA-256 digest")
    return value


def _parts(payload: bytes, root: str, semantic: str) -> tuple[bytes | memoryview, ...]:
    """Check the logical index before assembling the raw physical layout."""
    whole = sha256(payload).hexdigest()
    view = memoryview(payload)
    blocks = []
    numbers = {}
    order = []
    parts: list[bytes | memoryview] = []
    for start in range(0, len(payload), _BLOCK):
        block = view[start:start + _BLOCK]
        digest = whole if len(block) == len(payload) else sha256(block).hexdigest()
        if digest not in numbers:
            numbers[digest] = len(blocks)
            blocks.append((len(block), digest))
            parts.append(block)
        order.append(numbers[digest])

    entry = ("ontology", "ontology", len(payload), whole, semantic, [], order, [])
    index = _JSON.encode((blocks, [entry])).encode("utf-8")
    logical = sha256(b"ontopsy.on2/1\0")
    logical.update(index)
    raw_root = logical.digest()
    if raw_root.hex() != root:
        raise ValueError("ON2 root does not match the ontology bytes and semantic digest")

    header = struct.pack("<4sHHII32s", b"ON2\0", 1, 0, len(blocks), len(index), raw_root)
    parts.extend(struct.pack("<BI", 0, size) for size, _ in blocks)
    return (header, *parts, index)


def snapshot(payload: bytes) -> tuple[bytes, str]:
    """Return the raw archive and its pinned logical SHA-256, never the file hash."""
    _check_size(payload)
    try:
        binding = parse_json(_LOCK.read_bytes())
        if not isinstance(binding, dict) or binding.keys() != {"sha256", "semantic_sha256"}:
            raise ValueError("Expected only sha256 and semantic_sha256")
        root = _digest(binding["sha256"])
        parts = _parts(payload, root, _digest(binding["semantic_sha256"]))
    except (FileNotFoundError, ValueError) as exc:
        raise ValueError(
            f"Missing, invalid or stale graph/{_LOCK.name} ({exc}); "
            "run uv run tools/build.py --strict --ontopsy-on2 PATH_TO_EXE"
        ) from exc
    return b"".join(parts), root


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


@contextmanager
def build_snapshot(payload: bytes, executable: str | None = None) -> Iterator[bytes]:
    """Yield the archive and install a refreshed binding only if all build writes succeed."""
    if executable is None:
        yield snapshot(payload)[0]
        return
    _check_size(payload)
    exe = Path(executable).resolve(strict=True)
    with TemporaryDirectory(dir=_LOCK.parent) as tmp:
        source = Path(tmp) / "ontology.ontopsy.json"
        archive = Path(tmp) / "ontology.on2"
        source.write_bytes(payload)
        packed = _native(exe, "pack", archive, "--raw", "--item", "ontology", "ontology", source.name)
        root = _digest(packed.get("sha256"))
        listing = _native(exe, "list", archive, "--expect", root)
        checked = _native(exe, "check", archive, "--expect", root)
        if listing.get("sha256") != root or checked.get("sha256") != root or checked.get("integrity") is not True:
            raise ValueError("ontopsy-on2 did not verify the packed archive root and integrity")
        match listing.get("entries"):
            case [{"name": "ontology", "kind": "ontology", "semantic_sha256": value}]:
                semantic = _digest(value)
            case _:
                raise ValueError("Expected exactly one native ON2 ontology named 'ontology'")

        parts = _parts(payload, root, semantic)
        with archive.open("rb") as stream:
            if any(stream.read(len(part)) != part for part in parts) or stream.read(1):
                raise ValueError("DesignVerify ON2 bytes differ from ontopsy-on2 pack --raw")

        binding = {"sha256": root, "semantic_sha256": semantic}
        staged = Path(tmp) / _LOCK.name
        staged.write_text(json.dumps(binding, indent=2) + "\n", encoding="utf-8", newline="\n")
        yield b"".join(parts)
        staged.replace(_LOCK)
