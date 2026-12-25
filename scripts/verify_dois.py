"""Check references.bib against the manuscript and, optionally, against Crossref.

Always: every key cited in paper/body.tex exists in references.bib, and every entry is cited (body or supplement).
With --online: for every entry with a DOI, fetch https://api.crossref.org/works/<DOI> and compare title, first
author family name, year (+-1, since registration years can differ by volume) and page range with the entry.
The raw lookups are written to docs/crossref_lookup.json. Exit status is 1 on any failure.

Network access is used only by this optional script, never by the library or benchmarks.
"""

import json
import re
import sys
import urllib.error
import urllib.request
from pathlib import Path

STUDY = Path(__file__).resolve().parent.parent
BIB = STUDY / "paper" / "references.bib"
TEXTS = [STUDY / "paper" / "body.tex", STUDY / "paper" / "supplement.tex"]


def parse_bib(text: str) -> dict:
    entries = {}
    for m in re.finditer(r"@(\w+)\{([^,]+),(.*?)\n\}", text, flags=re.S):
        fields = {}
        for f in re.finditer(r"(\w+)\s*=\s*\{((?:[^{}]|\{[^{}]*\})*)\}", m.group(3)):
            fields[f.group(1).lower()] = f.group(2)
        entries[m.group(2).strip()] = {"type": m.group(1), **fields}
    return entries


def norm(s: str) -> str:
    return re.sub(r"[^a-z0-9]", "", re.sub(r"\\[a-zA-Z]+|[{}]", "", s).lower())


def cited_keys() -> set[str]:
    keys = set()
    for p in TEXTS:
        for m in re.finditer(r"\\cite\{([^}]*)\}", p.read_text()):
            keys.update(k.strip() for k in m.group(1).split(","))
    return keys


def crossref(doi: str) -> dict:
    req = urllib.request.Request(f"https://api.crossref.org/works/{doi}", headers={"User-Agent": "casx-reference-check/1.0"})
    try:
        with urllib.request.urlopen(req, timeout=30) as r:
            return json.load(r)["message"]
    except urllib.error.HTTPError as e:
        if e.code != 404:
            raise
    req = urllib.request.Request(f"https://api.datacite.org/dois/{doi}", headers={"User-Agent": "casx-reference-check/1.0"})
    with urllib.request.urlopen(req, timeout=30) as r:
        a = json.load(r)["data"]["attributes"]
    return {"title": [t["title"] for t in a["titles"]], "author": [{"family": c.get("familyName", "")} for c in a.get("creators", [])],
            "issued": {"date-parts": [[a.get("publicationYear")]]}, "registry": "DataCite"}


def check_entry(key: str, e: dict, m: dict) -> list[str]:
    problems = []
    title = " ".join(m.get("title", [""]))
    if norm(e.get("title", "")) not in norm(title) and norm(title) not in norm(e.get("title", "")):
        problems.append(f"title differs: bib={e.get('title')!r} crossref={title!r}")
    fam = (m.get("author") or [{}])[0].get("family", "")
    first = re.split(r"\s+and\s+", e.get("author", ""))[0] if e.get("author") else ""
    if fam and norm(fam.split()[-1]) not in norm(first):
        problems.append(f"first author differs: bib={first!r} crossref={fam!r}")
    parts = (m.get("issued") or m.get("published") or {}).get("date-parts", [[None]])[0]
    year = parts[0] if parts else None
    if year and e.get("year") and abs(int(e["year"]) - year) > 1:
        problems.append(f"year differs: bib={e['year']} crossref={year}")
    if m.get("page") and e.get("pages"):
        a = re.sub(r"[^0-9]", "", m["page"].split("-")[0])
        b = re.sub(r"[^0-9]", "", e["pages"].replace("--", "-").split("-")[0])
        if a and b and a != b:
            problems.append(f"first page differs: bib={e['pages']} crossref={m['page']}")
    return problems


def main() -> int:
    entries = parse_bib(BIB.read_text())
    cited = cited_keys()
    bad = 0
    for k in sorted(cited - set(entries)):
        print(f"MISSING  cited but not in bib: {k}")
        bad += 1
    for k in sorted(set(entries) - cited):
        print(f"UNCITED  in bib but never cited: {k}")
        bad += 1
    print(f"{len(entries)} entries, {len(cited)} cited keys")
    if "--online" in sys.argv:
        out = {}
        for k, e in sorted(entries.items()):
            if "doi" not in e:
                print(f"NO-DOI   {k} (url-only or standard page; verify by hand, see docs/references_verification.md)")
                continue
            try:
                m = crossref(e["doi"])
            except Exception as ex:
                print(f"FAIL     {k} {e['doi']}: {ex}")
                bad += 1
                continue
            out[e["doi"]] = {"title": m.get("title"), "author": [a.get("family") for a in m.get("author", [])], "issued": m.get("issued"), "container": m.get("container-title"),
                             "volume": m.get("volume"), "issue": m.get("issue"), "page": m.get("page")}
            probs = check_entry(k, e, m)
            print(("MISMATCH " if probs else "OK       ") + f"{k} {e['doi']}")
            for p in probs:
                print("         " + p)
            bad += bool(probs)
        (STUDY / "docs" / "crossref_lookup.json").write_text(json.dumps(out, indent=1, sort_keys=True))
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
