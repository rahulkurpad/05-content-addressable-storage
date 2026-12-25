"""Synthetic engineering/geospatial-like corpus generator (seeded, original, no external data).

File classes imitate the *layout* of common formats (fixed-size point records,
tiled rasters, binary triangle lists, tar archives). They are not conformant
files of those formats and carry no real-world content.
"""

from __future__ import annotations

import hashlib
import io
import json
import struct
import tarfile
from pathlib import Path

import numpy as np

KINDS = ("pointcloud", "raster", "mesh", "archive", "binary")
EDITS = ("exact", "inplace", "insert", "delete", "append", "header", "reorder", "transform")
GENERATOR_VERSION = "2"


def _terrain(rng: np.random.Generator, ny: int, nx: int) -> np.ndarray:
    y, x = np.mgrid[0:ny, 0:nx].astype(np.float64)
    z = np.zeros((ny, nx))
    for _ in range(6):
        fy, fx = rng.uniform(0.002, 0.03, 2)
        ph = rng.uniform(0, 6.28)
        z += rng.uniform(5, 40) * np.sin(fy * y + ph) * np.cos(fx * x + ph / 2)
    return z + 200.0


def gen_pointcloud(rng: np.random.Generator, size: int) -> bytes:
    n = max(1, (size - 227) // 20)
    side = int(np.ceil(np.sqrt(n)))
    z = _terrain(rng, side, side).ravel()[:n]
    ij = np.arange(n)
    rec = np.zeros(
        n,
        dtype=[("x", "<i4"), ("y", "<i4"), ("z", "<i4"), ("i", "<u2"), ("f", "u1"), ("c", "u1"), ("a", "i1"), ("u", "u1"), ("p", "<u2")],
    )
    rec["x"] = (ij % side) * 100 + rng.integers(-30, 30, n)
    rec["y"] = (ij // side) * 100 + rng.integers(-30, 30, n)
    rec["z"] = (z * 100).astype(np.int32) + rng.integers(-5, 5, n)
    rec["i"] = rng.integers(0, 4096, n)
    rec["f"] = rng.integers(0, 255, n)
    rec["c"] = np.where(z > 215, 5, 2)
    rec["a"] = rng.integers(-30, 30, n)
    rec["p"] = 1
    hdr = bytearray(227)
    hdr[0:4] = b"LASF"
    struct.pack_into("<I", hdr, 107, n)
    hdr[26:58] = b"synthetic casx lab".ljust(32, b"\0")
    return bytes(hdr) + rec.tobytes()


def gen_raster(rng: np.random.Generator, size: int) -> bytes:
    tile = 256
    n_tiles = max(1, (size - 64) // (tile * tile * 2))
    side = int(np.ceil(np.sqrt(n_tiles)))
    z = _terrain(rng, side * tile, side * tile)
    out = [b"II*\x00" + struct.pack("<IIII", 8, side, tile, n_tiles) + b"\0" * 44]
    k = 0
    for ty in range(side):
        for tx in range(side):
            if k >= n_tiles:
                break
            t = z[ty * tile : (ty + 1) * tile, tx * tile : (tx + 1) * tile]
            v = (t * 20).astype("<u2") + rng.integers(0, 8, t.shape).astype("<u2")
            out.append(v.tobytes())
            k += 1
    return b"".join(out)


def gen_mesh(rng: np.random.Generator, size: int) -> bytes:
    n_tri = max(2, (size - 84) // 50)
    side = int(np.ceil(np.sqrt(n_tri / 2))) + 1
    z = _terrain(rng, side, side).astype(np.float32) * 0.1
    gy, gx = np.mgrid[0 : side - 1, 0 : side - 1]
    gy, gx = gy.ravel(), gx.ravel()

    def v(dy, dx):
        return np.stack([(gx + dx).astype(np.float32), (gy + dy).astype(np.float32), z[gy + dy, gx + dx]], axis=1)

    a, b, c, d = v(0, 0), v(0, 1), v(1, 0), v(1, 1)
    tris = np.concatenate([np.stack([a, b, c], 1), np.stack([b, d, c], 1)])[:n_tri]
    m = len(tris)
    rec = np.zeros(m, dtype=[("n", "<f4", 3), ("v", "<f4", (3, 3)), ("attr", "<u2")])
    rec["v"] = tris
    nrm = np.cross(tris[:, 1] - tris[:, 0], tris[:, 2] - tris[:, 0])
    rec["n"] = nrm / np.maximum(np.linalg.norm(nrm, axis=1, keepdims=True), 1e-9)
    return b"synthetic casx lab mesh".ljust(80, b"\0") + struct.pack("<I", m) + rec.tobytes()


def gen_archive(rng: np.random.Generator, size: int) -> bytes:
    buf = io.BytesIO()
    with tarfile.open(fileobj=buf, mode="w", format=tarfile.USTAR_FORMAT) as tf:
        total, i = 0, 0
        while total < size:
            n = int(rng.integers(20_000, 120_000))
            if i % 3 == 0:
                body = rng.bytes(n)
            else:
                rows = rng.integers(0, 10**6, size=(n // 8, 2))
                body = "\n".join(f"{a},{b}" for a, b in rows).encode()
            ti = tarfile.TarInfo(f"layer/part_{i:04d}.dat")
            ti.size, ti.mtime, ti.mode = len(body), 1_700_000_000, 0o644
            tf.addfile(ti, io.BytesIO(body))
            total += len(body)
            i += 1
    return buf.getvalue()


def gen_binary(rng: np.random.Generator, size: int) -> bytes:
    return rng.bytes(size)


_GEN = {"pointcloud": gen_pointcloud, "raster": gen_raster, "mesh": gen_mesh, "archive": gen_archive, "binary": gen_binary}


def make_base(kind: str, seed: int, size: int) -> bytes:
    return _GEN[kind](np.random.default_rng(seed), size)


def apply_edit(data: bytes, edit: str, seed: int) -> bytes:
    rng = np.random.default_rng(seed)
    n = len(data)
    if edit == "exact":
        return data
    if edit == "inplace":
        b = bytearray(data)
        for _ in range(8):
            ln = max(1, n // 8000)
            off = int(rng.integers(0, max(1, n - ln)))
            b[off : off + ln] = rng.bytes(ln)
        return bytes(b)
    if edit == "insert":
        off = int(rng.integers(n // 8, n - n // 8))
        return data[:off] + rng.bytes(1001) + data[off:]
    if edit == "delete":
        off = int(rng.integers(n // 8, n - n // 8))
        return data[:off] + data[off + 1001 :]
    if edit == "append":
        return data + rng.bytes(max(1, n // 100))
    if edit == "header":
        return rng.bytes(200) + data[200:]
    if edit == "reorder":
        blk = 100_003
        blocks = [data[i : i + blk] for i in range(0, n, blk)]
        order = rng.permutation(len(blocks))
        return b"".join(blocks[i] for i in order)
    if edit == "transform":
        a = np.frombuffer(data, dtype=np.uint8).copy()
        a[::16] ^= 0x5A
        return a.tobytes()
    raise ValueError(edit)


BASE_SIZES = {"pointcloud": 2_000_000, "raster": 2_000_000, "mesh": 1_500_000, "archive": 1_000_000, "binary": 1_000_000}
BASE_COUNTS = {"pointcloud": 4, "raster": 3, "mesh": 3, "archive": 4, "binary": 2}


def build_corpus(out_dir: Path, seed: int, scale: float = 1.0, p_exact: float = 0.2, derived_per_base: int = 3) -> dict:
    """Write a corpus to out_dir and return its description (also saved as corpus.json)."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    rng = np.random.default_rng(seed)
    bases = []
    for kind in KINDS:
        for j in range(BASE_COUNTS[kind]):
            size = max(4096, int(BASE_SIZES[kind] * scale))
            bases.append((kind, f"{kind}_base{j}", make_base(kind, int(rng.integers(0, 2**31)), size)))
    order = [(kind, name, None, "base", data) for kind, name, data in bases]
    derived = []
    other = [e for e in EDITS if e != "exact"]
    for kind, name, data in bases:
        for j in range(derived_per_base):
            u, pick, esd = rng.random(), int(rng.integers(0, len(other))), int(rng.integers(0, 2**31))
            edit = "exact" if u < p_exact else other[pick]
            derived.append((kind, f"{name}_v{j}_{edit}", name, edit, apply_edit(data, edit, esd)))
    order += [derived[i] for i in rng.permutation(len(derived))]
    files = []
    for idx, (kind, name, parent, edit, data) in enumerate(order):
        fn = f"{idx:03d}_{name}.bin"
        (out_dir / fn).write_bytes(data)
        files.append({"file": fn, "name": name, "kind": kind, "parent": parent, "edit": edit, "size": len(data), "sha256": hashlib.sha256(data).hexdigest()})
    desc = {
        "generator_version": GENERATOR_VERSION,
        "seed": seed,
        "scale": scale,
        "p_exact": p_exact,
        "derived_per_base": derived_per_base,
        "logical_bytes": sum(f["size"] for f in files),
        "files": files,
    }
    (out_dir / "corpus.json").write_text(json.dumps(desc, indent=1))
    return desc


def load_corpus(d: Path):
    desc = json.loads((Path(d) / "corpus.json").read_text())
    return desc, [(f, (Path(d) / f["file"]).read_bytes()) for f in desc["files"]]
