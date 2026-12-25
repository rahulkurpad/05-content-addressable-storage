import os
import subprocess
import sys
import textwrap

import pytest

from casx import AuthorizationError, CasService, ChunkerSpec, IntegrityError, InvalidInput, ManifestError, Principal
from casx.baseline import NoDedupStore
from casx.errors import InjectedCrash
from casx.hashing import digest
from conftest import ALICE, BOB

DATA = os.urandom(60_000)


@pytest.mark.parametrize("spec", [ChunkerSpec("whole"), ChunkerSpec("fixed", 1024), ChunkerSpec("cdc", 1024)])
@pytest.mark.parametrize("algo", ["sha256", "sha3-256"])
def test_roundtrip_and_range(tmp_path, spec, algo):
    s = CasService(tmp_path, spec, algo)
    r = s.ingest(ALICE, "a/b.bin", DATA)
    assert s.get(ALICE, "ta", "a/b.bin") == DATA
    assert r.size == len(DATA) and r.version == 1
    for off, ln in [(0, 10), (5000, 20000), (59_990, 1000), (0, len(DATA)), (100, 0)]:
        assert s.read_range(ALICE, "ta", "a/b.bin", off, ln) == DATA[off : off + ln]
    s.close()


def test_empty_object(svc):
    svc.ingest(ALICE, "e", b"")
    assert svc.get(ALICE, "ta", "e") == b""


def test_exact_duplicate_stores_no_new_chunks(svc):
    r1 = svc.ingest(ALICE, "x", DATA)
    r2 = svc.ingest(ALICE, "y", DATA)
    assert r1.new_bytes == len(DATA) and r2.new_bytes == 0
    assert r1.manifest_digest == r2.manifest_digest
    st = svc.stats()
    assert st["chunk_bytes"] == len(DATA) and st["logical_bytes"] == 2 * len(DATA)


def test_versions(svc):
    svc.ingest(ALICE, "v", b"one")
    r = svc.ingest(ALICE, "v", b"two")
    assert r.version == 2
    assert svc.get(ALICE, "ta", "v") == b"two" and svc.get(ALICE, "ta", "v", version=1) == b"one"


def test_baseline_store(tmp_path):
    b = NoDedupStore(tmp_path)
    b.ingest("x", DATA)
    b.ingest("y", DATA)
    assert b.get("x") == DATA and b.read_range("y", 10, 100) == DATA[10:110]
    assert b.stats()["chunk_bytes"] == 2 * len(DATA)


def _chunk_files(svc):
    return [f for *_, f in svc.store.iter_objects("chunks")]


def test_bit_flip_detected_and_silent_without_verify(svc):
    svc.ingest(ALICE, "x", DATA)
    f = _chunk_files(svc)[0]
    raw = bytearray(f.read_bytes())
    raw[len(raw) // 2] ^= 1
    f.write_bytes(bytes(raw))
    with pytest.raises(IntegrityError):
        svc.get(ALICE, "ta", "x")
    assert svc.get(ALICE, "ta", "x", verify=False) != DATA
    assert len(svc.scrub()["bad"]) == 1


def test_truncation_and_missing_chunk(svc):
    svc.ingest(ALICE, "x", DATA)
    fs = _chunk_files(svc)
    fs[0].write_bytes(fs[0].read_bytes()[:-1])
    with pytest.raises(IntegrityError):
        svc.get(ALICE, "ta", "x")
    svc.ingest(ALICE, "y", DATA)
    fs[0].write_bytes(fs[0].read_bytes() + b"?")
    fs[0].unlink()
    with pytest.raises(FileNotFoundError):
        svc.get(ALICE, "ta", "x")


def test_corrupt_manifest_detected(svc):
    svc.ingest(ALICE, "x", DATA)
    f = next(f for *_, f in svc.store.iter_objects("manifests"))
    f.write_bytes(f.read_bytes().replace(b'"size":', b'"size": ', 1))
    with pytest.raises(IntegrityError):
        svc.get(ALICE, "ta", "x")


def test_valid_digest_but_malicious_manifest_rejected(svc):
    svc.ingest(ALICE, "x", DATA)
    algo, scope = "sha256", ""
    evil = b'{"algo":"sha256","chunker":{},"chunks":[["' + b"0" * 64 + b'",5]],"schema":1,"size":99}'
    md = digest(algo, evil)
    svc.store.write("manifests", scope, algo, md, evil)
    svc.db.execute("UPDATE assets SET manifest=? WHERE name='x'", (bytes.fromhex(md),))
    with pytest.raises(ManifestError):
        svc.get(ALICE, "ta", "x")


@pytest.mark.parametrize("point,idx", [("chunk_written", 0), ("chunk_written", 3), ("manifest_written", 0), ("before_commit", 0), ("in_commit", 0)])
def test_interrupted_ingest_leaves_no_partial_asset(tmp_path, point, idx):
    def fault(p, i):
        if p == point and i == idx:
            raise InjectedCrash()

    s = CasService(tmp_path, ChunkerSpec("fixed", 1024), fault=fault)
    with pytest.raises(InjectedCrash):
        s.ingest(ALICE, "x", DATA)
    assert s.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0
    assert s.db.execute("SELECT COUNT(*) FROM chunks").fetchone()[0] == 0
    with pytest.raises(AuthorizationError):
        s.get(ALICE, "ta", "x")
    s.fault = None
    s.store.fault = None
    s.recover()
    assert _chunk_files(s) == []
    s.ingest(ALICE, "x", DATA)
    assert s.get(ALICE, "ta", "x") == DATA and s.scrub()["bad"] == []
    s.close()


def test_recover_keeps_live_objects(svc):
    svc.ingest(ALICE, "x", DATA)
    before = len(_chunk_files(svc))
    r = svc.recover()
    assert r["orphans_removed"] == 0 and len(_chunk_files(svc)) == before


def test_process_kill_mid_ingest(tmp_path):
    code = textwrap.dedent(
        f"""
        import os, sys
        sys.path.insert(0, {str(os.path.join(os.path.dirname(__file__), '..', 'src'))!r})
        from casx import CasService, ChunkerSpec, Principal
        def fault(p, i):
            if p == 'chunk_written' and i == 5:
                os._exit(9)
        s = CasService({str(tmp_path)!r}, ChunkerSpec('fixed', 1024), fault=fault)
        s.ingest(Principal('alice', 'ta'), 'x', os.urandom(60000))
        """
    )
    r = subprocess.run([sys.executable, "-c", code], capture_output=True)
    assert r.returncode == 9
    s = CasService(tmp_path, ChunkerSpec("fixed", 1024))
    assert s.db.execute("SELECT COUNT(*) FROM assets").fetchone()[0] == 0
    s.recover()
    assert _chunk_files(s) == []
    s.ingest(ALICE, "x", DATA)
    assert s.get(ALICE, "ta", "x") == DATA
    s.close()


def test_digest_migration_preserves_logical_references(tmp_path):
    s = CasService(tmp_path, ChunkerSpec("cdc", 1024), "sha256")
    other = os.urandom(30_000)
    s.ingest(ALICE, "a", DATA)
    s.ingest(ALICE, "a", DATA + other)
    s.ingest(ALICE, "b", DATA)
    old_man = s.db.execute("SELECT manifest FROM assets WHERE name='a' AND version=1").fetchone()[0]
    res = s.migrate("sha3-256")
    assert res["migrated_versions"] == 3
    assert s.get(ALICE, "ta", "a", version=1) == DATA
    assert s.get(ALICE, "ta", "a") == DATA + other
    assert s.get(ALICE, "ta", "b") == DATA
    assert s.db.execute("SELECT manifest FROM assets WHERE name='a' AND version=1").fetchone()[0] != old_man
    s.drop_unreferenced()
    assert all(a == "sha3-256" for _, a, _, _ in list(s.store.iter_objects("chunks")) + list(s.store.iter_objects("manifests")))
    assert s.scrub()["bad"] == []
    assert s.get(ALICE, "ta", "a", version=1) == DATA
    s.close()


def test_migration_detects_corrupt_source(tmp_path):
    s = CasService(tmp_path, ChunkerSpec("fixed", 1024), "sha256")
    s.ingest(ALICE, "a", DATA)
    f = _chunk_files(s)[0]
    f.write_bytes(b"x" + f.read_bytes()[1:])
    with pytest.raises(IntegrityError):
        s.migrate("sha3-256")
    s.close()


def test_digest_is_not_authorization(svc):
    r = svc.ingest(ALICE, "secret", DATA)
    with pytest.raises(AuthorizationError):
        svc.get(BOB, "ta", "secret")
    with pytest.raises(AuthorizationError):
        svc.read_range(BOB, "ta", "secret", 0, 10)
    assert r.manifest_digest not in repr([m for m in dir(svc) if "digest" in m and not m.startswith("_")])
    rb = svc.ingest(BOB, "mine", DATA)
    assert rb.manifest_digest == r.manifest_digest
    with pytest.raises(AuthorizationError):
        svc.get(BOB, "ta", "secret")
    assert svc.get(BOB, "tb", "mine") == DATA


def test_tenant_spoofing_and_missing_are_indistinguishable(svc):
    svc.ingest(ALICE, "secret", DATA)
    for tenant, name in [("ta", "secret"), ("ta", "nonexistent")]:
        with pytest.raises(AuthorizationError) as e:
            svc.get(BOB, tenant, name)
        assert str(e.value) == "not authorized"
    with pytest.raises(AuthorizationError):
        svc._authorize(BOB, "ta", "z", "write")


def test_grants(svc):
    svc.ingest(ALICE, "doc", DATA)
    with pytest.raises(AuthorizationError):
        svc.grant(BOB, "ta", "doc", "bob")
    svc.grant(ALICE, "ta", "doc", "bob", "read", principal_tenant="tb")
    assert svc.get(BOB, "ta", "doc") == DATA
    with pytest.raises(AuthorizationError):
        svc._authorize(BOB, "ta", "doc", "write")


def test_grant_to_same_tenant_principal_is_not_a_grant_to_same_id_elsewhere(svc):
    svc.ingest(ALICE, "doc", DATA)
    svc.grant(ALICE, "ta", "doc", "bob", "read")
    bob_ta, bob_tb = Principal("bob", "ta"), Principal("bob", "tb")
    assert svc.get(bob_ta, "ta", "doc") == DATA
    with pytest.raises(AuthorizationError):
        svc.get(bob_tb, "ta", "doc")
    with pytest.raises(AuthorizationError):
        svc.read_range(bob_tb, "ta", "doc", 0, 10)


def test_cross_tenant_grant_names_the_grantee_tenant(svc):
    svc.ingest(ALICE, "doc", DATA)
    svc.grant(ALICE, "ta", "doc", "bob", "read", principal_tenant="tb")
    assert svc.get(Principal("bob", "tb"), "ta", "doc") == DATA
    with pytest.raises(AuthorizationError):
        svc.get(Principal("bob", "tc"), "ta", "doc")
    with pytest.raises(AuthorizationError):
        svc.get(Principal("bob", "ta"), "ta", "doc")


def test_same_principal_id_in_another_tenant_has_no_owner_rights(svc):
    svc.ingest(ALICE, "doc", DATA)
    impostor = Principal("alice", "tb")
    with pytest.raises(AuthorizationError):
        svc.get(impostor, "ta", "doc")
    with pytest.raises(AuthorizationError):
        svc.grant(impostor, "ta", "doc", "alice", "read", principal_tenant="tb")
    assert svc.ingest(impostor, "doc", b"x" * 10).tenant == "tb"
    assert svc.get(ALICE, "ta", "doc") == DATA
    with pytest.raises(InvalidInput):
        svc.grant(ALICE, "ta", "doc", "bob", "read", principal_tenant="../tb")


def test_write_grant_does_not_cross_tenants_by_id(svc):
    svc.ingest(ALICE, "doc", DATA)
    svc.grant(ALICE, "ta", "doc", "carol", "write")
    carol_tb = Principal("carol", "tb")
    assert svc.ingest(carol_tb, "doc", DATA).tenant == "tb"
    assert svc.get(Principal("carol", "ta"), "ta", "doc") == DATA
    with pytest.raises(AuthorizationError):
        svc.get(carol_tb, "ta", "doc")
    assert svc.ingest(Principal("carol", "ta"), "doc", DATA + b"z").version == 2


def test_other_user_same_tenant_needs_grant(svc):
    svc.ingest(ALICE, "doc", DATA)
    carol = Principal("carol", "ta")
    with pytest.raises(AuthorizationError):
        svc.get(carol, "ta", "doc")


def test_cross_tenant_dedup_signal_global_vs_tenant_scope(tmp_path):
    victim_data = os.urandom(50_000)
    g = CasService(tmp_path / "g", ChunkerSpec("fixed", 1024), dedup_scope="global")
    g.ingest(ALICE, "v", victim_data)
    probe_hit = g.ingest(BOB, "p1", victim_data)
    probe_miss = g.ingest(BOB, "p2", os.urandom(50_000))
    assert probe_hit.new_bytes == 0 and probe_miss.new_bytes == 50_000
    t = CasService(tmp_path / "t", ChunkerSpec("fixed", 1024), dedup_scope="tenant")
    t.ingest(ALICE, "v", victim_data)
    assert t.ingest(BOB, "p1", victim_data).new_bytes == 50_000
    assert t.stats()["chunk_bytes"] == 100_000
    h = CasService(tmp_path / "h", ChunkerSpec("fixed", 1024), dedup_scope="global", expose_dedup_stats=False)
    h.ingest(ALICE, "v", victim_data)
    r = h.ingest(BOB, "p1", victim_data)
    assert r.new_bytes is None and r.new_chunks is None
    assert h.stats()["chunk_bytes"] == 50_000


@pytest.mark.parametrize("name", ["../x", "/abs", "a//b", "a/../b", "", "a\x00b", "x" * 300, "a b", "./a", "a/", "..", "%2e%2e/x"])
def test_unsafe_logical_names_rejected(svc, name):
    with pytest.raises(InvalidInput):
        svc.ingest(ALICE, name, b"1")


@pytest.mark.parametrize("tenant", ["../evil", "A", "a/b", "x" * 40, "a b"])
def test_unsafe_tenant_rejected(svc, tenant):
    with pytest.raises(InvalidInput):
        svc.ingest(Principal("p", tenant), "x", b"1")


def test_store_paths_stay_inside_root(svc):
    svc.ingest(ALICE, "x", DATA)
    root = svc.store.root
    for kind in ("chunks", "manifests"):
        for *_, f in svc.store.iter_objects(kind):
            assert root in f.resolve().parents
    with pytest.raises(InvalidInput):
        svc.store.read("chunks", "", "sha256", "../../" + "0" * 58)
    with pytest.raises(InvalidInput):
        svc.store.read("chunks", "../x", "sha256", "0" * 64)


def test_no_sockets_opened(tmp_path, monkeypatch):
    import socket

    def boom(*a, **k):
        raise AssertionError("network use")

    monkeypatch.setattr(socket.socket, "connect", boom)
    monkeypatch.setattr(socket.socket, "bind", boom)
    s = CasService(tmp_path, ChunkerSpec("cdc", 1024))
    s.ingest(ALICE, "x", DATA)
    assert s.get(ALICE, "ta", "x") == DATA
    s.close()
