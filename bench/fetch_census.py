"""Fetch a second public-domain real corpus: US Census Bureau cartographic boundary shapefiles, 2018-2023.

Two views of the same releases are built: `real_census_zip` (the ZIP files as published) and `real_census_ext`
(the members of those ZIP files, extracted). `--init` downloads the files and writes data/census_corpus_manifest.json
(URLs, sizes, SHA-256 of every ZIP and of every member). Without flags the files are downloaded, verified against
the manifest and corpus.json files are written for the benchmark scripts. Network access is used only by this script.
"""

import argparse
import hashlib
import io
import json
import sys
import urllib.request
import zipfile
from pathlib import Path

import common

YEARS = [2018, 2019, 2020, 2021, 2022, 2023]
LAYERS = ["state", "county"]
MANIFEST = common.STUDY / "data" / "census_corpus_manifest.json"
DEST_ZIP = common.DATA / "real_census_zip"
DEST_EXT = common.DATA / "real_census_ext"
SOURCE = "https://www2.census.gov/geo/tiger/GENZ{y}/shp/cb_{y}_us_{layer}_500k.zip"
LICENSE = "US Census Bureau data: a US Government work, for which US copyright protection is not available (17 U.S.C. 105); no separate Census licence text was located"


def _get(url: str) -> bytes:
    req = urllib.request.Request(url, headers={"User-Agent": "casx-real-corpus/1.0"})
    with urllib.request.urlopen(req, timeout=300) as r:
        return r.read()


def _members(data: bytes) -> list[dict]:
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in sorted(z.infolist(), key=lambda i: i.filename):
            if info.is_dir():
                continue
            b = z.read(info)
            out.append({"member": info.filename, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()})
    return out


def init_manifest() -> None:
    files = []
    for y in YEARS:
        for layer in LAYERS:
            url = SOURCE.format(y=y, layer=layer)
            data = _get(url)
            files.append({"year": y, "layer": layer, "url": url, "size": len(data), "sha256": hashlib.sha256(data).hexdigest(), "members": _members(data)})
            print(y, layer, len(data), file=sys.stderr)
    doc = {"source": "https://www.census.gov/geographies/mapping-files/time-series/geo/cartographic-boundary.html", "license": LICENSE, "files": files}
    MANIFEST.write_text(json.dumps(doc, indent=1))


def _desc(entries: list[dict], label: str, doc: dict) -> dict:
    return {"generator_version": label, "seed": 0, "scale": 1.0, "logical_bytes": sum(e["size"] for e in entries), "files": entries,
            "source": doc["source"], "license": doc["license"]}


def download() -> None:
    doc = json.loads(MANIFEST.read_text())
    DEST_ZIP.mkdir(parents=True, exist_ok=True)
    DEST_EXT.mkdir(parents=True, exist_ok=True)
    zips, exts = [], []
    for f in doc["files"]:
        name = f"{f['year']}__{Path(f['url']).name}"
        p = DEST_ZIP / name
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != f["sha256"]:
            data = _get(f["url"])
            if hashlib.sha256(data).hexdigest() != f["sha256"]:
                raise SystemExit(f"checksum mismatch for {f['url']}")
            p.write_bytes(data)
        zips.append({"file": name, "name": f"{f['year']}/{Path(f['url']).name}", "kind": "census-zip", "parent": None, "edit": "release", "size": f["size"], "sha256": f["sha256"]})
        with zipfile.ZipFile(p) as z:
            for m in f["members"]:
                b = z.read(m["member"])
                if hashlib.sha256(b).hexdigest() != m["sha256"]:
                    raise SystemExit(f"member checksum mismatch for {m['member']} in {name}")
                ename = f"{f['year']}__{m['member']}"
                (DEST_EXT / ename).write_bytes(b)
                exts.append({"file": ename, "name": f"{f['year']}/{m['member']}", "kind": "census-" + m["member"].rsplit(".", 1)[-1], "parent": None, "edit": "release",
                             "size": m["size"], "sha256": m["sha256"]})
    (DEST_ZIP / "corpus.json").write_text(json.dumps(_desc(zips, "real-census-zip", doc), indent=1))
    (DEST_EXT / "corpus.json").write_text(json.dumps(_desc(exts, "real-census-extracted", doc), indent=1))
    print(f"zip: {len(zips)} files, {sum(e['size'] for e in zips) / 2**20:.0f} MiB; extracted: {len(exts)} files, {sum(e['size'] for e in exts) / 2**20:.0f} MiB", file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true", help="rebuild data/census_corpus_manifest.json from the Census site")
    a = ap.parse_args()
    init_manifest() if a.init else download()
