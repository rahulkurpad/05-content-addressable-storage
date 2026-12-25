import os
import subprocess
import sys

import numpy as np
import pytest

from casx import CasService, ChunkerSpec, IntegrityError, InvalidInput, Principal
from casx.errors import InjectedCrash
from casx.pack import HEADER

P = Principal("u", "t")
Q = Principal("q", "tq")


def _svc(path, **kw):
    kw.setdefault("pack_bytes", 1 << 20)
    return CasService(path, kw.pop("spec", ChunkerSpec("cdcm", 4096)), layout="pack", **kw)


def _data(n, seed=1):
    return np.random.default_rng(seed).bytes(n)


def test_layout_validated(tmp_path):
    with pytest.raises(InvalidInput):
        CasService(tmp_path, layout="tree")


@pytest.mark.parametrize("spec", [ChunkerSpec("whole"), ChunkerSpec("fixed", 4096), ChunkerSpec("cdcm", 4096), ChunkerSpec("rabin", 4096)])
def test_roundtrip_range_and_reopen(tmp_path, spec):
    s = _svc(tmp_path, spec=spec)
    d = _data(300_000)
    s.ingest(P, "a/b.bin", d)
    assert s.get(P, "t", "a/b.bin") == d
    for off, ln in [(0, 10), (4095, 3), (123_456, 70_000), (299_990, 100)]:
        assert s.read_range(P, "t", "a/b.bin", off, ln) == d[off : off + ln]
        assert s.read_range(P, "t", "a/b.bin", off, ln, verify=False) == d[off : off + ln]
    s.close()
    s = _svc(tmp_path, spec=spec)
    assert s.get(P, "t", "a/b.bin") == d
    assert s.scrub()["bad"] == []
    s.close()


def test_duplicate_adds_no_pack_bytes_and_packs_roll(tmp_path):
    s = _svc(tmp_path, pack_bytes=200_000)
    d = _data(1_000_000)
    r1 = s.ingest(P, "x", d)
    size1 = s.store.bytes_on_disk("chunks")
    r2 = s.ingest(P, "y", d)
    assert r2.new_chunks == 0 and s.store.bytes_on_disk("chunks") == size1
    st = s.stats()
    assert st["layout"] == "pack" and st["chunk_payload_bytes"] == len(d)
    assert st["chunk_bytes"] == len(d) + HEADER.size * r1.new_chunks
    assert sum(1 for kd, *_ in s.store.pack_files("chunks")) >= 5
    for *_, p in s.store.pack_files("chunks"):
        assert p.stat().st_size <= 200_000 + 4 * 4096 * 4 + HEADER.size
    assert s.get(P, "t", "y") == d
    s.close()


def test_payload_bit_flip_detected_and_silent_without_verify(tmp_path):
    s = _svc(tmp_path)
    d = _data(100_000)
    s.ingest(P, "x", d)
    *_, p = next(s.store.pack_files("chunks"))
    raw = bytearray(p.read_bytes())
    raw[HEADER.size + 10] ^= 4
    p.write_bytes(bytes(raw))
    s.store.close_fds()
    with pytest.raises(IntegrityError):
        s.get(P, "t", "x")
    assert s.get(P, "t", "x", verify=False) != d
    assert any(b[0] == "chunk" for b in s.scrub()["bad"])
    s.close()


def test_header_corruption_found_by_scrub_not_by_read(tmp_path):
    s = _svc(tmp_path)
    d = _data(100_000)
    s.ingest(P, "x", d)
    *_, p = next(s.store.pack_files("chunks"))
    raw = bytearray(p.read_bytes())
    raw[HEADER.size - 1] ^= 1
    p.write_bytes(bytes(raw))
    s.store.close_fds()
    assert s.get(P, "t", "x") == d
    assert any(b[0] == "pack_header" for b in s.scrub()["bad"])
    s.close()


@pytest.mark.parametrize("point,idx", [("chunk_written", 0), ("chunk_written", 7), ("manifest_written", 0), ("before_commit", 0), ("in_commit", 0)])
def test_interrupted_ingest_tail_truncated(tmp_path, point, idx):
    def fault(p, i):
        if p == point and i == idx:
            raise InjectedCrash()

    s = _svc(tmp_path, spec=ChunkerSpec("fixed", 1024))
    s.ingest(P, "keep", _data(5000, 9))
    s.fault = s.store.fault = fault
    before = s.store.bytes_on_disk("chunks")
    data = _data(61_440)
    with pytest.raises(InjectedCrash):
        s.ingest(P, "x", data)
    assert s.db.execute("SELECT COUNT(*) FROM assets WHERE name='x'").fetchone()[0] == 0
    s.fault = s.store.fault = None
    rec = s.recover()
    assert s.store.bytes_on_disk("chunks") == before
    assert rec["dead_records"] == 0
    s.ingest(P, "x", data)
    assert s.get(P, "t", "x") == data and s.get(P, "t", "keep") == _data(5000, 9)
    assert s.scrub()["bad"] == []
    s.close()


def test_after_commit_crash_keeps_asset(tmp_path):
    def fault(p, i):
        if p == "after_commit":
            raise InjectedCrash()

    s = _svc(tmp_path, fault=fault)
    d = _data(50_000)
    with pytest.raises(InjectedCrash):
        s.ingest(P, "x", d)
    s.fault = None
    s.recover()
    assert s.get(P, "t", "x") == d
    s.close()


def test_process_kill_mid_append(tmp_path):
    src = os.path.join(os.path.dirname(__file__), "..", "src")
    code = (
        "import os,sys\n"
        f"sys.path.insert(0,{src!r})\n"
        "from casx import CasService, ChunkerSpec, Principal\n"
        "def fault(p,i):\n"
        "    if p=='chunk_written' and i==20: os._exit(9)\n"
        f"s=CasService({str(tmp_path)!r}, ChunkerSpec('fixed', 1024), fault=fault, layout='pack')\n"
        "import numpy\n"
        "s.ingest(Principal('u','t'),'x',numpy.random.default_rng(5).bytes(61440))\n"
    )
    assert subprocess.run([sys.executable, "-c", code], capture_output=True).returncode == 9
    s = _svc(tmp_path, spec=ChunkerSpec("fixed", 1024))
    assert s.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0
    assert s.store.bytes_on_disk("chunks") > 0
    rec = s.recover()
    assert rec["tail_bytes_truncated"] > 0 and s.store.bytes_on_disk("chunks") == 0
    data = np.random.default_rng(5).bytes(61440)
    s.ingest(P, "x", data)
    assert s.get(P, "t", "x") == data
    s.close()


def test_constant_work_appends_dead_copies(tmp_path):
    s = _svc(tmp_path, leak_mitigation="constant_work", expose_dedup_stats=False)
    d = _data(200_000)
    s.ingest(P, "x", d)
    one = s.store.bytes_on_disk("chunks")
    s.ingest(Q, "y", d)
    assert s.store.bytes_on_disk("chunks") > 1.9 * one
    assert s.stats()["chunk_payload_bytes"] == len(d)
    s.ingest(Q, "z", _data(50_000, 3))
    rec = s.recover()
    assert rec["dead_records"] > 0 and rec["dead_bytes"] >= len(d)
    assert s.get(Q, "tq", "y") == d and s.scrub()["bad"] == []
    s.close()


def test_tenant_scope_uses_separate_packs(tmp_path):
    s = _svc(tmp_path, dedup_scope="tenant")
    d = _data(80_000)
    s.ingest(P, "x", d)
    s.ingest(Q, "x", d)
    scopes = {sc for _, sc, _, _ in s.store.pack_files("chunks")}
    assert scopes == {"t", "tq"}
    s.close()


def test_migration_in_pack_layout(tmp_path):
    s = _svc(tmp_path)
    d = {f"n{i}": _data(40_000 + i, i) for i in range(5)}
    for n, v in d.items():
        s.ingest(P, n, v)
    assert s.migrate("sha3-256")["migrated_versions"] == 5
    s.drop_unreferenced()
    assert all(s.get(P, "t", n) == v for n, v in d.items())
    assert {a for _, a, _, _ in s.store.iter_payloads("chunks")} == {"sha3-256"}
    assert s.scrub()["bad"] == []
    s.close()
