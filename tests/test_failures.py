import sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "bench"))
import run_failures as rf  # noqa: E402


@pytest.fixture(autouse=True)
def _work(tmp_path, monkeypatch):
    monkeypatch.setattr(rf, "WORK", tmp_path / "work")
    (tmp_path / "work").mkdir()


@pytest.mark.parametrize("layout", ["file", "pack"])
def test_kill_points_recover_and_verify(layout):
    rows = rf.case_kill(layout, 1)
    assert rows and all(r["as_expected"] == 1 for r in rows)
    assert {r["exit_code"] for r in rows} == {9}
    assert all(r["post_silent_wrong"] == 0 and r["extra_post_silent_wrong"] == 0 for r in rows)


@pytest.mark.parametrize("layout", ["file", "pack"])
def test_truncation_is_detected_never_silent(layout):
    rows = rf.case_truncate(layout, 2)
    assert all(r["as_expected"] == 1 for r in rows)
    lost = [r for r in rows if r["expected"] == "detected_loss"]
    assert lost and all(r["extra_post_detected"] == 1 and r["scrub_bad"] >= 1 for r in lost)


@pytest.mark.parametrize("layout", ["file", "pack"])
def test_torn_wal_keeps_a_committed_prefix(layout):
    rows = {r["case"]: r for r in rf.case_torn_wal(layout, 3)}
    assert all(r["as_expected"] == 1 for r in rows.values())
    assert rows["wal_intact"]["late_surviving"] == 6 and rows["wal_header_only"]["late_surviving"] == 0
    assert rows["wal_last_frame_half"]["late_surviving"] < 6


def test_concurrent_kill_keeps_every_acknowledged_commit():
    rows = rf.case_conc_kill("pack", 1)[-1:]
    assert rows[0]["as_expected"] == 1 and rows[0]["late_surviving"] >= rows[0]["late_acked"] > 0
