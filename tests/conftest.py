import pytest

from casx import CasService, ChunkerSpec, Principal

ALICE = Principal("alice", "ta")
BOB = Principal("bob", "tb")


@pytest.fixture
def svc(tmp_path):
    s = CasService(tmp_path / "s", ChunkerSpec("cdc", 1024))
    yield s
    s.close()
