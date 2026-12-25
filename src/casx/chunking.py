"""Chunking strategies.

Kinds: whole, fixed, and four content-defined chunkers (CDC) that cut where a 40-bit hash value is
below a threshold, after a minimum size and at most at a maximum size.

cdc      Gear hash, power-of-two threshold (legacy; realized mean is larger than the nominal size).
cdcm     Gear hash, threshold solved so the expected realized mean equals the nominal size.
fastcdc  Gear hash with FastCDC-style normalized chunking (strict threshold below the nominal size,
         loose threshold above it), solved to the same expected realized mean.
rabin    Rabin fingerprint of a 48-byte window over GF(2)[x]/P with an irreducible degree-61 P, same
         threshold solving as cdcm.

Gear: h_i = (h_{i-1} << 1) + G[b_i] mod 2^64 equals sum_{k<64} G[b_{i-k}] << k, computed block-wise with
six doubling passes. Rabin: fp_i = sum_{k<48} b_{i-k}(x) x^{8k} mod P is linear, so it is a XOR of 48 table
lookups. Sequential reference implementations are kept for tests.
"""

from __future__ import annotations

from dataclasses import dataclass
from functools import lru_cache

import numpy as np

_WINDOW = 64
_BLOCK = 1 << 20
_GEAR = np.random.default_rng(0x5EED_CA5).integers(0, 2**64, size=256, dtype=np.uint64)
_VBITS = 40
RABIN_POLY = 0x3C562CC9057FA04F
RABIN_DEG = 61
RABIN_WINDOW = 48
KINDS = ("whole", "fixed", "cdc", "cdcm", "fastcdc", "rabin")
CDC_KINDS = ("cdc", "cdcm", "fastcdc", "rabin")


def _poly_mul_x8(v: int) -> int:
    for _ in range(8):
        v <<= 1
        if v >> RABIN_DEG & 1:
            v ^= RABIN_POLY
    return v


def poly_mod(value: int) -> int:
    """Remainder of the GF(2) polynomial `value` modulo RABIN_POLY (reference definition)."""
    while value.bit_length() > RABIN_DEG:
        value ^= RABIN_POLY << (value.bit_length() - 1 - RABIN_DEG)
    return value


def _rabin_tables() -> tuple[np.ndarray, list[int]]:
    cur = list(range(256))
    rows = []
    for _ in range(RABIN_WINDOW):
        rows.append(cur)
        cur = [_poly_mul_x8(v) for v in cur]
    return np.array(rows, dtype=np.uint64), cur


_RABIN, _RABIN_OUT = _rabin_tables()


@dataclass(frozen=True)
class ChunkerSpec:
    kind: str
    avg: int = 8192

    def __post_init__(self) -> None:
        if self.kind not in KINDS:
            raise ValueError(f"unknown chunker kind {self.kind!r}")
        if self.kind != "whole" and not (256 <= self.avg <= (1 << 24)):
            raise ValueError("avg chunk size out of range")

    @property
    def min_size(self) -> int:
        return max(64, self.avg // 4)

    @property
    def max_size(self) -> int:
        return self.avg * 4

    @property
    def mask_bits(self) -> int:
        return max(1, round(np.log2(self.avg - self.min_size)))

    @property
    def thresholds(self) -> tuple[int, int]:
        """(strict, loose) thresholds on the 40-bit hash value; equal unless the kind is normalized."""
        if self.kind == "cdc":
            t = 1 << (_VBITS - self.mask_bits)
            return t, t
        return _solve_thresholds(self.kind, self.avg)

    @property
    def normal_size(self) -> int:
        return self.avg if self.kind == "fastcdc" else self.min_size

    def label(self) -> str:
        return "whole" if self.kind == "whole" else f"{self.kind}-{self.avg // 1024}k"

    def params(self) -> dict:
        if self.kind == "whole":
            return {"kind": "whole"}
        if self.kind == "fixed":
            return {"kind": "fixed", "size": self.avg}
        if self.kind == "cdc":
            return {"kind": "cdc", "min": self.min_size, "avg": self.avg, "max": self.max_size, "bits": self.mask_bits}
        s, l = self.thresholds
        return {"kind": self.kind, "min": self.min_size, "avg": self.avg, "max": self.max_size, "thr": [s, l], "vbits": _VBITS}


def _expected_length(kind: str, avg: int, p: float) -> float:
    mn, mx = max(64, avg // 4), avg * 4
    ls = np.arange(mn, mx)
    if kind == "fastcdc":
        probs = np.where(ls < avg, p / 4, min(1.0, 4 * p))
    else:
        probs = np.full(len(ls), p)
    surv = np.cumprod(1.0 - probs)
    return mn + float(surv.sum())


@lru_cache(maxsize=None)
def _solve_thresholds(kind: str, avg: int) -> tuple[int, int]:
    """Cut probability p per byte such that the expected realized chunk length (random data) equals avg."""
    lo, hi = 1e-9, 0.5
    for _ in range(80):
        mid = (lo * hi) ** 0.5
        if _expected_length(kind, avg, mid) > avg:
            lo = mid
        else:
            hi = mid
    p = (lo * hi) ** 0.5
    scale = float(1 << _VBITS)
    if kind == "fastcdc":
        return max(1, round(p / 4 * scale)), max(1, round(min(1.0, 4 * p) * scale))
    t = max(1, round(p * scale))
    return t, t


def _hash_values(data: bytes, kind: str):
    """Yield (block_start, v) with v[j] the 40-bit hash value after byte block_start + j."""
    n = len(data)
    arr = np.frombuffer(data, dtype=np.uint8)
    rabin = kind == "rabin"
    win = RABIN_WINDOW if rabin else _WINDOW
    for start in range(0, n, _BLOCK):
        lo = max(0, start - (win - 1))
        hi = min(n, start + _BLOCK)
        seg = arr[lo:hi]
        if rabin:
            h = np.zeros(len(seg), dtype=np.uint64)
            for k in range(RABIN_WINDOW):
                if k >= len(seg):
                    break
                h[k:] ^= _RABIN[k][seg[: len(seg) - k]]
            shift = RABIN_DEG - _VBITS
        else:
            h = _GEAR[seg]
            m = 1
            while m < _WINDOW:
                shifted = np.zeros_like(h)
                shifted[m:] = h[:-m] << np.uint64(m)
                h = h + shifted
                m *= 2
            shift = 64 - _VBITS
        off = start - lo
        yield start, h[off:] >> np.uint64(shift)


def _candidates(data: bytes, kind: str, thresholds: tuple[int, ...]) -> list[np.ndarray]:
    outs: list[list[np.ndarray]] = [[] for _ in thresholds]
    for start, v in _hash_values(data, kind):
        for o, t in zip(outs, thresholds):
            o.append(np.flatnonzero(v < np.uint64(t)) + start)
    return [np.concatenate(o) if o else np.empty(0, dtype=np.int64) for o in outs]


def cdc_lengths(data: bytes, spec: ChunkerSpec) -> list[int]:
    n = len(data)
    if n == 0:
        return []
    ts, tl = spec.thresholds
    if ts == tl:
        cs = cl = _candidates(data, spec.kind, (ts,))[0]
    else:
        cs, cl = _candidates(data, spec.kind, (ts, tl))
    mn, mx, norm = spec.min_size, spec.max_size, spec.normal_size
    lengths = []
    start = 0
    while start < n:
        remaining = n - start
        if remaining <= mn:
            lengths.append(remaining)
            break
        lo = start + mn - 1
        i = int(np.searchsorted(cs, lo, side="left"))
        if i < len(cs) and cs[i] - start + 1 < norm:
            ln = int(cs[i]) - start + 1
        else:
            j = int(np.searchsorted(cl, max(lo, start + norm - 1), side="left"))
            ln = int(cl[j]) - start + 1 if j < len(cl) and cl[j] - start + 1 <= mx else min(mx, remaining)
        lengths.append(ln)
        start += ln
    return lengths


def cdc_lengths_reference(data: bytes, spec: ChunkerSpec) -> list[int]:
    """Sequential definition: roll the hash byte by byte and apply the cut rule."""
    n = len(data)
    ts, tl = spec.thresholds
    mn, mx, norm = spec.min_size, spec.max_size, spec.normal_size
    rabin = spec.kind == "rabin"
    gear = [int(x) for x in _GEAR]
    mask64 = (1 << 64) - 1
    h = 0
    lengths = []
    start = 0
    for i in range(n):
        if rabin:
            h = _poly_mul_x8(h) ^ data[i]
            if i >= RABIN_WINDOW:
                h ^= _RABIN_OUT[data[i - RABIN_WINDOW]]
            v = h >> (RABIN_DEG - _VBITS)
        else:
            h = ((h << 1) + gear[data[i]]) & mask64
            v = h >> (64 - _VBITS)
        size = i - start + 1
        t = ts if size < norm else tl
        if (size >= mn and v < t) or size >= mx:
            lengths.append(size)
            start = i + 1
    if start < n:
        lengths.append(n - start)
    return lengths


def chunk_lengths(data: bytes, spec: ChunkerSpec) -> list[int]:
    n = len(data)
    if n == 0:
        return []
    if spec.kind == "whole":
        return [n]
    if spec.kind == "fixed":
        q, r = divmod(n, spec.avg)
        return [spec.avg] * q + ([r] if r else [])
    return cdc_lengths(data, spec)
