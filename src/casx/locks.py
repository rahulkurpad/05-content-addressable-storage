"""Advisory file locks for several processes sharing one store on one host (flock; no network locking)."""

from __future__ import annotations

import fcntl
import os
import time
from pathlib import Path


class FileLock:
    """flock(2) on a dedicated lock file. Each instance holds its own open file description, so it is per process."""

    def __init__(self, path: str | os.PathLike):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.fd = os.open(self.path, os.O_RDWR | os.O_CREAT, 0o600)

    def acquire(self, exclusive: bool) -> float:
        """Block until the lock is held; return the seconds spent waiting."""
        t0 = time.perf_counter()
        fcntl.flock(self.fd, fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH)
        return time.perf_counter() - t0

    def release(self) -> None:
        fcntl.flock(self.fd, fcntl.LOCK_UN)

    def close(self) -> None:
        if self.fd >= 0:
            os.close(self.fd)
            self.fd = -1


__all__ = ["FileLock"]
