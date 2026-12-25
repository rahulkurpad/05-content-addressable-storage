import os

import numpy as np
import pytest

from casx.chunking import ChunkerSpec, cdc_lengths, cdc_lengths_reference, chunk_lengths
from casx.datagen import make_base


@pytest.mark.parametrize("avg", [512, 1024, 4096])
def test_cdc_matches_sequential_reference(avg):
    spec = ChunkerSpec("cdc", avg)
    for data in (os.urandom(200_000), make_base("pointcloud", 3, 150_000), bytes(50_000)):
        assert cdc_lengths(data, spec) == cdc_lengths_reference(data, spec)


def test_cdc_crosses_block_boundary():
    spec = ChunkerSpec("cdc", 4096)
    data = np.random.default_rng(1).bytes((1 << 20) + 300_000)
    assert cdc_lengths(data, spec) == cdc_lengths_reference(data, spec)


@pytest.mark.parametrize("kind", ["whole", "fixed", "cdc", "cdcm", "fastcdc", "rabin"])
def test_lengths_sum_and_bounds(kind):
    spec = ChunkerSpec(kind, 2048)
    data = os.urandom(100_001)
    ls = chunk_lengths(data, spec)
    assert sum(ls) == len(data) and all(n > 0 for n in ls)
    if kind in ("cdc", "cdcm", "fastcdc", "rabin"):
        assert all(n <= spec.max_size for n in ls) and all(n >= spec.min_size for n in ls[:-1])
    if kind == "fixed":
        assert all(n == 2048 for n in ls[:-1])


def test_empty_input():
    for kind in ("whole", "fixed", "cdc"):
        assert chunk_lengths(b"", ChunkerSpec(kind, 1024)) == []


def test_cdc_resynchronizes_after_insertion():
    spec = ChunkerSpec("cdc", 2048)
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
    fixed = ChunkerSpec("fixed", 2048)

    def fchunks(d):
        return {d[i : i + 2048] for i in range(0, len(d), 2048)}

    assert len(fchunks(a) & fchunks(b)) / len(fchunks(a)) < 0.6


def test_invalid_spec():
    with pytest.raises(ValueError):
        ChunkerSpec("bogus")
    with pytest.raises(ValueError):
        ChunkerSpec("cdc", 10)
