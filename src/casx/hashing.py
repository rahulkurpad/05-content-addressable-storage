import hashlib
import re

ALGOS = {"sha256": 1, "sha3-256": 2}
ALGO_NAMES = {v: k for k, v in ALGOS.items()}
DIGEST_LEN = 32
_HEX = re.compile(r"^[0-9a-f]{64}$")


def new_hash(algo: str):
    if algo == "sha256":
        return hashlib.sha256()
    if algo == "sha3-256":
        return hashlib.sha3_256()
    raise ValueError(f"unsupported digest algorithm: {algo!r}")


def digest(algo: str, data: bytes) -> str:
    h = new_hash(algo)
    h.update(data)
    return h.hexdigest()


def valid_hex(s: object) -> bool:
    return isinstance(s, str) and _HEX.fullmatch(s) is not None
