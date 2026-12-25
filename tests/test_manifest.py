import json

import pytest

from casx.errors import ManifestError
from casx.hashing import digest
from casx.manifest import Manifest, parse_manifest


def _m(algo="sha256"):
    d = digest(algo, b"abc")
    return Manifest(algo=algo, size=3, chunker={"kind": "whole"}, chunks=((d, 3),))


def test_roundtrip_and_digest():
    m = _m()
    assert parse_manifest(m.canonical(), m.digest()) == m


def _mut(f):
    doc = json.loads(_m().canonical())
    f(doc)
    return json.dumps(doc, sort_keys=True, separators=(",", ":")).encode()


@pytest.mark.parametrize(
    "mutate",
    [
        lambda d: d.update(schema=2),
        lambda d: d.update(algo="md5"),
        lambda d: d.update(size=4),
        lambda d: d.update(extra=1),
        lambda d: d.pop("chunks"),
        lambda d: d["chunks"].append(["../../etc/passwd", 1]),
        lambda d: d["chunks"][0].__setitem__(1, -3),
        lambda d: d["chunks"][0].__setitem__(1, True),
        lambda d: d["chunks"][0].__setitem__(0, "A" * 64),
        lambda d: d.update(size="3"),
    ],
)
def test_rejects_malformed(mutate):
    with pytest.raises(ManifestError):
        parse_manifest(_mut(mutate))


def test_rejects_garbage_and_noncanonical_and_wrong_digest():
    for raw in (b"\xff\xfe", b"[]", b"{", b""):
        with pytest.raises(ManifestError):
            parse_manifest(raw)
    pretty = json.dumps(json.loads(_m().canonical()), indent=2).encode()
    with pytest.raises(ManifestError):
        parse_manifest(pretty)
    with pytest.raises(ManifestError):
        parse_manifest(_m().canonical(), "0" * 64)
