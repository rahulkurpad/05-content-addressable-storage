import importlib.util
import json
import re
from pathlib import Path

STUDY = Path(__file__).resolve().parent.parent
HEX = re.compile(r"^[0-9a-f]{64}$")


def _load(name):
    spec = importlib.util.spec_from_file_location(name, STUDY / "scripts" / f"{name}.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def test_census_manifest_is_complete_and_well_formed():
    doc = json.loads((STUDY / "data" / "census_corpus_manifest.json").read_text())
    files = doc["files"]
    assert {(f["year"], f["layer"]) for f in files} == {(y, l) for y in range(2018, 2024) for l in ("state", "county")}
    for f in files:
        assert HEX.match(f["sha256"]) and f["size"] > 0 and f["url"].startswith("https://www2.census.gov/")
        names = [m["member"] for m in f["members"]]
        assert len(names) == len(set(names))
        assert any(n.endswith(".shp") for n in names) and any(n.endswith(".dbf") for n in names)
        for m in f["members"]:
            assert HEX.match(m["sha256"]) and m["size"] > 0 and "/" not in m["member"] and ".." not in m["member"]
    assert "17 U.S.C. 105" in doc["license"]


def test_natural_earth_manifest_is_pinned():
    doc = json.loads((STUDY / "data" / "real_corpus_manifest.json").read_text())
    assert len(doc["files"]) == 108
    for f in doc["files"]:
        assert HEX.match(f["sha256"]) and re.match(r"^[0-9a-f]{40}$", f["commit"])


def test_every_citation_resolves_and_every_entry_is_cited():
    v = _load("verify_dois")
    entries = v.parse_bib(v.BIB.read_text())
    cited = v.cited_keys()
    assert cited <= set(entries), cited - set(entries)
    assert set(entries) <= cited, set(entries) - cited


def test_extended_manifest_is_pinned_licensed_and_capped():
    doc = json.loads((STUDY / "data" / "extended_corpus_manifest.json").read_text())
    files = doc["files"]
    assert {f["corpus"] for f in files} == {"real_usgs_dem", "real_usgs_lpc", "real_nist_cad_zip"}
    assert sum(f["size"] for f in files) <= doc["caps"]["download_bytes"]
    extracted = sum(m["size"] for f in files for m in f.get("members", []))
    assert 0 < extracted <= doc["caps"]["extract_bytes"]
    for f in files:
        assert HEX.match(f["sha256"]) and f["size"] > 0 and f["url"].startswith("https://")
        assert any(host in f["url"] for host in ("prd-tnm.s3.amazonaws.com/StagedProducts/", "rockyweb.usgs.gov/", "www.nist.gov/"))
        for m in f.get("members", []):
            assert HEX.match(m["sha256"]) and ".." not in m["member"].split("/")
    for name, c in doc["corpora"].items():
        assert c["license"] and c["class"] in ("raster", "point-cloud", "engineering")
    assert "17 U.S.C. 105" in doc["corpora"]["real_nist_cad_ext"]["license"]
    dem = [f for f in files if f["corpus"] == "real_usgs_dem"]
    assert all(f.get("etag") and f.get("last_modified") for f in dem)
    assert len({f["group"] for f in dem}) == 2 and len(dem) >= 10
