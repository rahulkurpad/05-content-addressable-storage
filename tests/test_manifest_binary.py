import random

import pytest

from casx.errors import ManifestError
from casx.hashing import digest
from casx.manifest import Manifest, parse_manifest


def _m():
    d = digest("sha256", b"abc")
    return Manifest(algo="sha256", size=3, chunker={"kind": "whole"}, chunks=((d, 3),))


def test_binary_roundtrip_digest_and_size():
    m = _m()
    raw = m.canonical_binary()
    assert parse_manifest(raw, m.digest("binary")) == m
    assert len(raw) < len(m.canonical())
    assert m.digest("binary") != m.digest("json")


def test_binary_rejects_malformed():
    raw = _m().canonical_binary()
    bad_len = bytearray(raw)
    bad_len[7] = 4
    cases = [raw[:-1], raw + b"\x00", b"CASB", b"CASB\x02\x01\x03", raw[:4] + b"\x01\x09" + raw[6:], bytes(bad_len), raw[:6] + b"\x83\x00" + raw[7:]]
    for c in cases:
        with pytest.raises(ManifestError):
            parse_manifest(c)
    with pytest.raises(ManifestError):
        parse_manifest(raw, "0" * 64)


def test_binary_single_byte_mutations_only_raise_manifest_error():
    raw = _m().canonical_binary()
    rnd = random.Random(1)
    for _ in range(500):
        b = bytearray(raw)
        b[rnd.randrange(len(b))] = rnd.randrange(256)
        try:
            parse_manifest(bytes(b))
        except ManifestError:
            pass
