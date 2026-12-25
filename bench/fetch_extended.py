"""Fetch the extended public corpora: versioned raster DEMs, lidar point clouds and CAD/STEP engineering files.

Corpora (all US Government works, see data/DATA_CARD.md):
  real_usgs_dem     USGS 3DEP 1 arc-second DEM GeoTIFFs, every historical version of two 1x1 degree tiles
  real_usgs_lpc     USGS 3DEP lidar point-cloud tiles (LAZ, as published) from one project
  real_nist_cad_zip NIST MBE PMI CAD test-model archives (ZIP, as published)
  real_nist_cad_ext the members of those archives, extracted (STEP, native CAD, PDF, ...)

`--init` lists the sources, enforces the download cap, downloads every file and writes
data/extended_corpus_manifest.json (URL, size, SHA-256, S3 ETag and Last-Modified where offered, ZIP member sums).
Without flags the files are downloaded, verified against the manifest and corpus.json files are written.
Network access is used only by this script. Total download is capped at MAX_DOWNLOAD_BYTES and extracted
bytes at MAX_EXTRACT_BYTES; the script stops before downloading if a cap would be exceeded.
"""

import argparse
import hashlib
import io
import json
import re
import sys
import time
import urllib.error
import urllib.request
import zipfile
from pathlib import Path

import common

MAX_DOWNLOAD_BYTES = 1280 * 2**20
MAX_EXTRACT_BYTES = 1024 * 2**20
MANIFEST = common.STUDY / "data" / "extended_corpus_manifest.json"
S3 = "https://prd-tnm.s3.amazonaws.com"
DEM_TILES = ["n38w123", "n40w106"]
DEM_PREFIX = "StagedProducts/Elevation/1/TIFF/historical/{t}/"
LPC_BASE = "https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/CA_SanFrancisco_B23/CA_SanFrancisco_1_B23/LAZ/"
LPC_TILES = ["USGS_LPC_CA_SanFrancisco_B23_05250255.laz", "USGS_LPC_CA_SanFrancisco_B23_05250205.laz", "USGS_LPC_CA_SanFrancisco_B23_04900260.laz"]
NIST_DOCS = ["nist-pmi-step-files", "nist-ftc-ctc-pmi-cad-models", "nist-stc-pmi-v4", "nist-htc-pmi-cad-models", "nist-cad-models-mtc-assembly"]
USGS_LICENSE = ("US Government work (17 U.S.C. 105). The per-file USGS metadata state no access constraints, ask for acknowledgement "
                "of the originating agencies and require users who modify the data to describe the modifications; the USGS copyright page "
                "(https://www.usgs.gov/information-policies-and-instructions/copyrights-and-credits) returned HTTP 403 when re-checked on 2026-12-24")
NIST_LICENSE = ("NIST-developed data are not subject to copyright protection in the United States (17 U.S.C. 105) "
                "(https://www.nist.gov/open/copyright-fair-use-and-licensing-statements-srd-data-software-and-technical-series-publications); "
                "the per-model provenance of the CAD files was not checked")
CORPORA = {
    "real_usgs_dem": ("raster", "USGS 3DEP 1 arc-second DEM, all historical versions of tiles " + ", ".join(DEM_TILES), USGS_LICENSE),
    "real_usgs_lpc": ("point-cloud", "USGS 3DEP lidar point cloud CA_SanFrancisco_B23, 3 LAZ tiles", USGS_LICENSE),
    "real_nist_cad_zip": ("engineering", "NIST MBE PMI CAD models, ZIP archives as published", NIST_LICENSE),
    "real_nist_cad_ext": ("engineering", "NIST MBE PMI CAD models, archive members extracted", NIST_LICENSE),
}


def _open(url: str, method: str = "GET"):
    req = urllib.request.Request(url, method=method, headers={"User-Agent": "casx-real-corpus/1.0"})
    for attempt in range(6):
        try:
            return urllib.request.urlopen(req, timeout=600)
        except (urllib.error.HTTPError, urllib.error.URLError, TimeoutError) as e:
            if isinstance(e, urllib.error.HTTPError) and e.code not in (429, 500, 502, 503, 504) or attempt == 5:
                raise
            time.sleep(5 * 2**attempt)


def _get(url: str) -> bytes:
    with _open(url) as r:
        return r.read()


def _list_s3(prefix: str) -> list[dict]:
    x = _get(f"{S3}/?list-type=2&prefix={prefix}").decode()
    out = []
    for blk in re.findall(r"<Contents>(.*?)</Contents>", x, re.S):
        key = re.search(r"<Key>(.*?)</Key>", blk).group(1)
        if key.endswith(".tif"):
            out.append({"url": f"{S3}/{key}", "size": int(re.search(r"<Size>(\d+)</Size>", blk).group(1)),
                        "etag": re.search(r"<ETag>&quot;(.*?)&quot;</ETag>", blk).group(1),
                        "last_modified": re.search(r"<LastModified>(.*?)</LastModified>", blk).group(1)})
    return out


def _head(url: str) -> tuple[str, int]:
    with _open(url, "HEAD") as r:
        return r.geturl(), int(r.headers["Content-Length"])


def _members(data: bytes) -> list[dict]:
    out = []
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        for info in sorted(z.infolist(), key=lambda i: i.filename):
            if info.is_dir() or info.filename.startswith("__MACOSX/") or Path(info.filename).name.startswith("."):
                continue
            b = z.read(info)
            out.append({"member": info.filename, "size": len(b), "sha256": hashlib.sha256(b).hexdigest()})
    return out


def init_manifest() -> None:
    plan = []
    for t in DEM_TILES:
        for f in sorted(_list_s3(DEM_PREFIX.format(t=t)), key=lambda f: f["url"]):
            plan.append({"corpus": "real_usgs_dem", "group": t, **f})
    for name in LPC_TILES:
        url, size = _head(LPC_BASE + name)
        plan.append({"corpus": "real_usgs_lpc", "group": "CA_SanFrancisco_B23", "url": url, "size": size})
    for d in NIST_DOCS:
        url, size = _head(f"https://www.nist.gov/document/{d}")
        plan.append({"corpus": "real_nist_cad_zip", "group": d, "page": f"https://www.nist.gov/document/{d}", "url": url, "size": size})
    total = sum(f["size"] for f in plan)
    print(f"plan: {len(plan)} files, {total / 2**20:.0f} MiB (cap {MAX_DOWNLOAD_BYTES / 2**20:.0f} MiB)", file=sys.stderr)
    if total > MAX_DOWNLOAD_BYTES:
        raise SystemExit("download cap exceeded; reduce the selection")
    extracted = 0
    for f in plan:
        data = _get(f["url"])
        if len(data) != f["size"]:
            raise SystemExit(f"size mismatch for {f['url']}")
        f["sha256"] = hashlib.sha256(data).hexdigest()
        _store(f, data)
        if f["corpus"] == "real_nist_cad_zip":
            f["members"] = _members(data)
            extracted += sum(m["size"] for m in f["members"])
            if extracted > MAX_EXTRACT_BYTES:
                raise SystemExit("extraction cap exceeded")
        print(f["corpus"], Path(f["url"]).name, f["size"], file=sys.stderr)
    doc = {"retrieved": time.strftime("%Y-%m-%d", time.gmtime()), "caps": {"download_bytes": MAX_DOWNLOAD_BYTES, "extract_bytes": MAX_EXTRACT_BYTES},
           "corpora": {k: {"class": v[0], "description": v[1], "license": v[2]} for k, v in CORPORA.items()}, "files": plan}
    MANIFEST.write_text(json.dumps(doc, indent=1))


def _local(f: dict) -> Path:
    return common.DATA / f["corpus"] / f"{f['group']}__{Path(f['url']).name}"


def _store(f: dict, data: bytes) -> None:
    p = _local(f)
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_bytes(data)


def _kind(name: str) -> str:
    ext = Path(name).suffix.lower().lstrip(".") or "none"
    return ext if len(ext) <= 8 else "other"


def download() -> None:
    doc = json.loads(MANIFEST.read_text())
    if sum(f["size"] for f in doc["files"]) > MAX_DOWNLOAD_BYTES:
        raise SystemExit("manifest exceeds download cap")
    entries = {k: [] for k in CORPORA}
    ext_dir = common.DATA / "real_nist_cad_ext"
    ext_dir.mkdir(parents=True, exist_ok=True)
    extracted = 0
    for f in doc["files"]:
        p = _local(f)
        if not p.exists() or hashlib.sha256(p.read_bytes()).hexdigest() != f["sha256"]:
            data = _get(f["url"])
            if hashlib.sha256(data).hexdigest() != f["sha256"]:
                raise SystemExit(f"checksum mismatch for {f['url']}")
            _store(f, data)
        rel = p.name
        entries[f["corpus"]].append({"file": rel, "name": f"{f['group']}/{Path(f['url']).name}", "kind": f"{CORPORA[f['corpus']][0]}-{_kind(rel)}",
                                     "parent": None, "edit": "release", "size": f["size"], "sha256": f["sha256"]})
        if f["corpus"] == "real_nist_cad_zip":
            with zipfile.ZipFile(p) as z:
                for i, m in enumerate(f["members"]):
                    b = z.read(m["member"])
                    if hashlib.sha256(b).hexdigest() != m["sha256"]:
                        raise SystemExit(f"member checksum mismatch for {m['member']}")
                    extracted += len(b)
                    if extracted > MAX_EXTRACT_BYTES:
                        raise SystemExit("extraction cap exceeded")
                    ename = f"{f['group']}__{i:04d}{Path(m['member']).suffix.lower()}"
                    (ext_dir / ename).write_bytes(b)
                    safe = re.sub(r"[^A-Za-z0-9._/-]", "_", m["member"]).strip("/")[-150:]
                    entries["real_nist_cad_ext"].append({"file": ename, "name": f"{f['group']}/{safe}", "kind": f"engineering-{_kind(m['member'])}",
                                                         "parent": None, "edit": "release", "size": m["size"], "sha256": m["sha256"]})
    for k, es in entries.items():
        d = common.DATA / k
        d.mkdir(parents=True, exist_ok=True)
        desc = {"generator_version": k.replace("_", "-"), "seed": 0, "scale": 1.0, "logical_bytes": sum(e["size"] for e in es), "files": es,
                "source": CORPORA[k][1], "license": CORPORA[k][2]}
        (d / "corpus.json").write_text(json.dumps(desc, indent=1))
        print(f"{k}: {len(es)} files, {desc['logical_bytes'] / 2**20:.0f} MiB", file=sys.stderr)


if __name__ == "__main__":
    ap = argparse.ArgumentParser()
    ap.add_argument("--init", action="store_true", help="rebuild data/extended_corpus_manifest.json from the sources")
    a = ap.parse_args()
    init_manifest() if a.init else download()
