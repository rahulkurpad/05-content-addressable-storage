"""Immutable manifests with two canonical encodings (JSON and binary); digest = H(canonical bytes).

Binary layout: b"CASB", format byte (1), algo byte, uvarint size, uvarint chunker-JSON length, canonical
chunker JSON, uvarint chunk count, then per chunk the raw 32-byte digest and a uvarint length.
"""

from __future__ import annotations

import json
from dataclasses import dataclass

from .errors import ManifestError
from .hashing import ALGOS, DIGEST_LEN, digest, valid_hex

SCHEMA_VERSION = 1
MAX_CHUNKS = 1 << 22
MAX_SIZE = 1 << 40
_KEYS = {"schema", "algo", "size", "chunker", "chunks"}
BIN_MAGIC = b"CASB"
BIN_FORMAT = 1
FORMATS = ("json", "binary")


def _uvarint(n: int) -> bytes:
    out = bytearray()
    while True:
        b = n & 0x7F
        n >>= 7
        if n:
            out.append(b | 0x80)
        else:
            out.append(b)
            return bytes(out)


def _read_uvarint(raw: bytes, pos: int) -> tuple[int, int]:
    n = shift = 0
    while True:
        if pos >= len(raw) or shift > 63:
            raise ManifestError("truncated or oversized varint")
        b = raw[pos]
        pos += 1
        n |= (b & 0x7F) << shift
        if not b & 0x80:
            return n, pos
        shift += 7


@dataclass(frozen=True)
class Manifest:
    algo: str
    size: int
    chunker: dict
    chunks: tuple[tuple[str, int], ...]
    schema: int = SCHEMA_VERSION

    def canonical(self) -> bytes:
        doc = {
            "schema": self.schema,
            "algo": self.algo,
            "size": self.size,
            "chunker": self.chunker,
            "chunks": [[d, n] for d, n in self.chunks],
        }
        return json.dumps(doc, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")

    def canonical_binary(self) -> bytes:
        ch = json.dumps(self.chunker, sort_keys=True, separators=(",", ":"), ensure_ascii=True).encode("ascii")
        out = bytearray(BIN_MAGIC + bytes([BIN_FORMAT, ALGOS[self.algo]]))
        out += _uvarint(self.size) + _uvarint(len(ch)) + ch + _uvarint(len(self.chunks))
        for d, n in self.chunks:
            out += bytes.fromhex(d) + _uvarint(n)
        return bytes(out)

    def encode(self, fmt: str = "json") -> bytes:
        if fmt not in FORMATS:
            raise ManifestError(f"unknown manifest format {fmt!r}")
        return self.canonical() if fmt == "json" else self.canonical_binary()

    def digest(self, fmt: str = "json") -> str:
        return digest(self.algo, self.encode(fmt))

    def offsets(self) -> list[int]:
        out, pos = [], 0
        for _, n in self.chunks:
            out.append(pos)
            pos += n
        return out


def _parse_binary(raw: bytes) -> Manifest:
    if len(raw) < 6 or raw[4] != BIN_FORMAT:
        raise ManifestError("unsupported binary manifest format")
    algo = {v: k for k, v in ALGOS.items()}.get(raw[5])
    if algo is None:
        raise ManifestError("unsupported digest algorithm")
    size, pos = _read_uvarint(raw, 6)
    if size > MAX_SIZE:
        raise ManifestError("invalid size")
    clen, pos = _read_uvarint(raw, pos)
    if clen > len(raw) - pos:
        raise ManifestError("invalid chunker length")
    try:
        chunker = json.loads(raw[pos : pos + clen].decode("ascii"))
    except (UnicodeDecodeError, ValueError):
        raise ManifestError("invalid chunker") from None
    if not isinstance(chunker, dict):
        raise ManifestError("invalid chunker")
    pos += clen
    count, pos = _read_uvarint(raw, pos)
    if count > MAX_CHUNKS or count * 33 > len(raw) - pos:
        raise ManifestError("invalid chunk list")
    chunks, total = [], 0
    for _ in range(count):
        d = raw[pos : pos + DIGEST_LEN].hex()
        n, pos = _read_uvarint(raw, pos + DIGEST_LEN)
        if n <= 0:
            raise ManifestError("invalid chunk entry")
        total += n
        chunks.append((d, n))
    if pos != len(raw):
        raise ManifestError("trailing bytes")
    if total != size:
        raise ManifestError(f"chunk lengths sum to {total}, manifest says {size}")
    m = Manifest(algo=algo, size=size, chunker=chunker, chunks=tuple(chunks))
    if m.canonical_binary() != raw:
        raise ManifestError("manifest is not in canonical form")
    return m


def parse_manifest(raw: bytes, expected_digest: str | None = None) -> Manifest:
    if len(raw) > (1 << 31):
        raise ManifestError("manifest too large")
    if raw[:4] == BIN_MAGIC:
        m = _parse_binary(raw)
        if expected_digest is not None and digest(m.algo, raw) != expected_digest:
            raise ManifestError("manifest digest mismatch")
        return m
    try:
        doc = json.loads(raw.decode("ascii"))
    except (UnicodeDecodeError, ValueError) as e:
        raise ManifestError(f"manifest is not valid ASCII JSON: {e}") from None
    if not isinstance(doc, dict) or set(doc) != _KEYS:
        raise ManifestError("manifest has missing or unexpected keys")
    if doc["schema"] != SCHEMA_VERSION or isinstance(doc["schema"], bool):
        raise ManifestError(f"unsupported manifest schema {doc['schema']!r}")
    algo = doc["algo"]
    if algo not in ALGOS:
        raise ManifestError(f"unsupported digest algorithm {algo!r}")
    size = doc["size"]
    if type(size) is not int or not 0 <= size <= MAX_SIZE:
        raise ManifestError("invalid size")
    chunker = doc["chunker"]
    if not isinstance(chunker, dict):
        raise ManifestError("invalid chunker")
    chunks = doc["chunks"]
    if not isinstance(chunks, list) or len(chunks) > MAX_CHUNKS:
        raise ManifestError("invalid chunk list")
    total = 0
    out = []
    for c in chunks:
        if not (isinstance(c, list) and len(c) == 2 and valid_hex(c[0]) and type(c[1]) is int and c[1] > 0):
            raise ManifestError("invalid chunk entry")
        total += c[1]
        out.append((c[0], c[1]))
    if total != size:
        raise ManifestError(f"chunk lengths sum to {total}, manifest says {size}")
    m = Manifest(algo=algo, size=size, chunker=chunker, chunks=tuple(out), schema=doc["schema"])
    if m.canonical() != raw:
        raise ManifestError("manifest is not in canonical form")
    if expected_digest is not None and m.digest() != expected_digest:
        raise ManifestError("manifest digest mismatch")
    return m
