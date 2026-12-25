import os

import numpy as np
import pytest

from casx.chunking import RABIN_DEG, RABIN_POLY, RABIN_WINDOW, _RABIN, ChunkerSpec, cdc_lengths, cdc_lengths_reference, chunk_lengths, poly_mod
from casx.datagen import make_base

NEW_KINDS = ["cdcm", "fastcdc", "rabin"]


@pytest.mark.parametrize("kind", NEW_KINDS)
@pytest.mark.parametrize("avg", [512, 2048])
def test_matches_sequential_reference(kind, avg):
    spec = ChunkerSpec(kind, avg)
    for data in (os.urandom(120_000), make_base("pointcloud", 3, 90_000), bytes(30_000)):
        assert cdc_lengths(data, spec) == cdc_lengths_reference(data, spec)


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_crosses_block_boundary(kind):
    spec = ChunkerSpec(kind, 4096)
    data = np.random.default_rng(2).bytes((1 << 20) + 200_000)
    ls = cdc_lengths(data, spec)
    assert sum(ls) == len(data)
    assert ls == cdc_lengths_reference(data, spec)


def _mulmod(a, b):
    r = 0
    while b:
        if b & 1:
            r ^= a
        b >>= 1
        a <<= 1
        if a >> RABIN_DEG & 1:
            a ^= RABIN_POLY
    return r


def test_rabin_polynomial_irreducible_and_fingerprint_is_remainder():
    x = 2
    for _ in range(RABIN_DEG):
        x = _mulmod(x, x)
    assert x == 2 and RABIN_POLY & 1 and bin(RABIN_POLY).count("1") % 2 == 1 and RABIN_POLY.bit_length() == RABIN_DEG + 1
    win = np.random.default_rng(5).bytes(RABIN_WINDOW)
    got = 0
    for k, b in enumerate(reversed(win)):
        got ^= int(_RABIN[k][b])
    assert got == poly_mod(int.from_bytes(win, "big"))


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_matched_kinds_realize_nominal_mean(kind):
    data = np.random.default_rng(9).bytes(8_000_000)
    assert abs(np.mean(chunk_lengths(data, ChunkerSpec(kind, 8192))) / 8192 - 1) < 0.08
    assert np.mean(chunk_lengths(data, ChunkerSpec("cdc", 8192))) > 1.1 * 8192


def test_fastcdc_normalization_narrows_size_distribution():
    data = np.random.default_rng(10).bytes(8_000_000)
    plain = chunk_lengths(data, ChunkerSpec("cdcm", 8192))
    norm = chunk_lengths(data, ChunkerSpec("fastcdc", 8192))
    assert np.std(norm) < 0.7 * np.std(plain)


@pytest.mark.parametrize("kind", NEW_KINDS)
def test_resynchronize_after_insertion(kind):
    spec = ChunkerSpec(kind, 2048)
    a = os.urandom(400_000)
    b = a[:100_000] + os.urandom(777) + a[100_000:]

    def chunks(d):
        out, p = set(), 0
        for n in chunk_lengths(d, spec):
            out.add(d[p : p + n])
            p += n
        return out

    ca, cb = chunks(a), chunks(b)
    assert len(ca & cb) / len(ca) > 0.9
