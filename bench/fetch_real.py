"""Fetch the public-domain Natural Earth vector release history used as the real geospatial corpus.

`--init` resolves each release tag to a commit, lists the selected layers via the GitHub API and writes
data/real_corpus_manifest.json (URLs, sizes, SHA-256). Without flags the files are downloaded from the
commit-pinned URLs, verified against the manifest and a corpus.json is written for the benchmark scripts.
Network access is used only by this script.
"""

import argparse
import hashlib
import json
import sys
import time
import urllib.error
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import common

REPO = "nvkelso/natural-earth-vector"
TAGS = ["v4.1.0", "v5.0.0", "v5.0.1", "v5.1.0", "v5.1.1", "v5.1.2"]
LAYERS = [
    "10m_cultural/ne_10m_roads",
    "10m_cultural/ne_10m_populated_places",
    "10m_cultural/ne_10m_admin_1_states_provinces",
    "10m_cultural/ne_10m_admin_0_countries",
    "10m_cultural/ne_10m_railroads",
    "10m_physical/ne_10m_rivers_lake_centerlines_scale_rank",
]
EXTS = (".shp", ".dbf", ".shx")
MANIFEST = common.STUDY / "data" / "real_corpus_manifest.json"
DEST = common.DATA / "real_ne"


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "casx-real-corpus/1.0"})
    for attempt in range(8):
        try:
            with urllib.request.urlopen(req, timeout=120) as r:
                return r.read()
        except urllib.error.HTTPError as e:
            if e.code not in (429, 502, 503) or attempt == 7:
                raise
            time.sleep(5 * 2**attempt)


def init_manifest() -> None:
    files = []
    commits = {}
    for tag in TAGS:
        commits[tag] = json.loads(_get(f"https://api.github.com/repos/{REPO}/commits/{tag}"))["sha"]
        tree = json.loads(_get(f"https://api.github.com/repos/{REPO}/git/trees/{commits[tag]}?recursive=1"))["tree"]
        want = {layer + e for layer in LAYERS for e in EXTS}
        for e in tree:
            if e["type"] == "blob" and e["path"] in want:
                files.append({"tag": tag, "commit": commits[tag], "path": e["path"], "size": e["size"], "git_blob": e["sha"]})
    print(f"{len(files)} files, {sum(f['size'] for f in files) / 2**20:.0f} MiB", file=sys.stderr)

    def fetch(f):
        data = _get(f"https://raw.githubusercontent.com/{REPO}/{f['commit']}/{f['path']}")
        assert len(data) == f["size"], f
        f["sha256"] = hashlib.sha256(data).hexdigest()
        return f

    with ThreadPoolExecutor(8) as ex:
        files = list(ex.map(fetch, files))
    doc = {
        "source": f"https://github.com/{REPO}",
        "license": "Public domain (https://www.naturalearthdata.com/about/terms-of-use/)",
        "tags": commits,
        "files": files,
    }
    MANIFEST.write_text(json.dumps(doc, indent=1))


def download() -> None:
    doc = json.loads(MANIFEST.read_text())
    DEST.mkdir(parents=True, exist_ok=True)
    entries = []

    def one(f):
        name = f"{f['tag']}__{Path(f['path']).name}"
        p = DEST / name
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != f["sha256"]:
            data = _get(f"https://raw.githubusercontent.com/{REPO}/{f['commit']}/{f['path']}")
            if hashlib.sha256(data).hexdigest() != f["sha256"]:
                raise SystemExit(f"checksum mismatch for {f['path']}@{f['tag']}")
            p.write_bytes(data)
        return {"file": name, "name": f"{f['tag']}/{Path(f['path']).name}", "kind": "shapefile-" + Path(f["path"]).suffix[1:], "parent": None,
                "edit": "release", "size": f["size"], "sha256": f["sha256"]}

    with ThreadPoolExecutor(3) as ex:
        entries = list(ex.map(one, doc["files"]))
    order = {t: i for i, t in enumerate(TAGS)}
    entries.sort(key=lambda e: (order[e["name"].split("/")[0]], e["name"]))
    desc = {"generator_version": "real-natural-earth", "seed": 0, "scale": 1.0, "logical_bytes": sum(e["size"] for e in entries), "files": entries,
            "source": doc["source"], "license": doc["license"]}
    (DEST / "corpus.json").write_text(json.dumps(desc, indent=1))
    print(f"{len(entries)} files, {desc['logical_bytes'] / 2**20:.0f} MiB in {DEST}", file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true", help="rebuild data/real_corpus_manifest.json from GitHub")
    a = ap.parse_args()
    init_manifest() if a.init else download()
