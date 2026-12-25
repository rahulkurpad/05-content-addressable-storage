import pytest

from casx import AuthorizationError, CasService, ChunkerSpec, Principal

ALICE = Principal("alice", "ta")
BOB = Principal("bob", "tb")
DATA = bytes((i * 7919 + i // 13) % 251 for i in range(50_000))


def test_same_tenant_non_owner_cannot_overwrite_or_regrant(svc):
    svc.ingest(ALICE, "doc", DATA)
    carol = Principal("carol", "ta")
    with pytest.raises(AuthorizationError):
        svc.ingest(carol, "doc", DATA + b"x")
    assert svc.ingest(carol, "other", DATA).version == 1
    svc.grant(ALICE, "ta", "doc", "carol", "write")
    assert svc.ingest(carol, "doc", DATA + b"x").version == 2
    with pytest.raises(AuthorizationError):
        svc.grant(carol, "ta", "doc", "bob")


@pytest.mark.parametrize("fmt", ["json", "binary"])
def test_manifest_formats_roundtrip_and_migrate(tmp_path, fmt):
    s = CasService(tmp_path / "s", ChunkerSpec("cdcm", 1024), manifest_format=fmt)
    s.ingest(ALICE, "a", DATA)
    assert s.get(ALICE, "ta", "a") == DATA and not s.scrub()["bad"]
    raw = next(f for *_, f in s.store.iter_objects("manifests")).read_bytes()
    assert raw.startswith(b"CASB") == (fmt == "binary")
    s.migrate("sha3-256")
    assert s.get(ALICE, "ta", "a") == DATA
    s.close()


def test_binary_manifest_is_smaller_with_same_chunks(tmp_path):
    j = CasService(tmp_path / "j", ChunkerSpec("fixed", 1024))
    b = CasService(tmp_path / "b", ChunkerSpec("fixed", 1024), manifest_format="binary")
    rj, rb = j.ingest(ALICE, "a", DATA), b.ingest(ALICE, "a", DATA)
    assert rj.manifest_digest != rb.manifest_digest and rj.chunk_count == rb.chunk_count
    assert b.stats()["manifest_bytes"] < j.stats()["manifest_bytes"]


def test_constant_work_rewrites_known_chunks_without_extra_storage(tmp_path):
    s = CasService(tmp_path / "c", ChunkerSpec("fixed", 1024), leak_mitigation="constant_work")
    s.ingest(ALICE, "v", DATA)
    before = s.stats()["chunk_bytes"]
    r = s.ingest(BOB, "p", DATA)
    assert r.new_bytes == len(DATA) and s.stats()["chunk_bytes"] == before
    assert s.get(BOB, "tb", "p") == DATA


def test_random_threshold_requires_enough_distinct_tenants(tmp_path):
    s = CasService(tmp_path / "r", ChunkerSpec("fixed", 1024), leak_mitigation="random_threshold", threshold_max=2)
    s.ingest(ALICE, "v", DATA)
    assert s.ingest(BOB, "p", DATA).new_bytes == len(DATA)
    assert s.ingest(Principal("carol", "tc"), "q", DATA).new_bytes == 0
    assert s.ingest(BOB, "p2", DATA).new_bytes == 0
    assert s.stats()["chunk_bytes"] == len(DATA)


def test_random_threshold_is_stable_per_chunk_and_bounded(tmp_path):
    s = CasService(tmp_path / "r", ChunkerSpec("fixed", 1024), leak_mitigation="random_threshold", threshold_max=5, secret=b"k" * 32)
    assert {s._chunk_threshold(1, f"{i:064x}") for i in range(200)} == {2, 3, 4, 5}
    assert s._chunk_threshold(1, "0" * 64) == s._chunk_threshold(1, "0" * 64)


def test_allocated_bytes_reported(svc):
    svc.ingest(ALICE, "a", DATA)
    st = svc.stats()
    assert st["chunk_alloc_bytes"] >= st["chunk_bytes"] and st["db_alloc_bytes"] > 0
