import hashlib

from casx.datagen import EDITS, KINDS, apply_edit, build_corpus, make_base


def test_deterministic(tmp_path):
    a = build_corpus(tmp_path / "a", 5, scale=0.05)
    b = build_corpus(tmp_path / "b", 5, scale=0.05)
    assert [f["sha256"] for f in a["files"]] == [f["sha256"] for f in b["files"]]
    c = build_corpus(tmp_path / "c", 6, scale=0.05)
    assert [f["sha256"] for f in a["files"]] != [f["sha256"] for f in c["files"]]


def test_hashes_match_files(tmp_path):
    d = build_corpus(tmp_path, 1, scale=0.05)
    for f in d["files"]:
        assert hashlib.sha256((tmp_path / f["file"]).read_bytes()).hexdigest() == f["sha256"]


def test_edits_behave():
    base = make_base("pointcloud", 1, 200_000)
    assert apply_edit(base, "exact", 1) == base
    assert len(apply_edit(base, "insert", 1)) == len(base) + 1001
    assert len(apply_edit(base, "delete", 1)) == len(base) - 1001
    assert len(apply_edit(base, "inplace", 1)) == len(base) and apply_edit(base, "inplace", 1) != base
    assert sorted(apply_edit(base, "reorder", 1)) == sorted(base)
    for e in EDITS:
        assert apply_edit(base, e, 3) == apply_edit(base, e, 3)


def test_kinds_generate_requested_size():
    for k in KINDS:
        d = make_base(k, 1, 300_000)
        assert 0.7 * 300_000 < len(d) < 1.6 * 300_000
