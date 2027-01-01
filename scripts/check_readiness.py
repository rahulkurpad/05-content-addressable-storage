"""Check submission/READINESS_CHECKLIST.md (the owner's 20 rows) and recompute its machine-checkable evidence.

Usage: python3 scripts/check_readiness.py [--offline] [--fast]
  --offline  skip the live GitHub, Crossref and MSST reads
  --fast     skip rows 3 (test suite) and 5 (full regeneration of tables and figures)

Rules enforced: exactly the owner's 20 items, in order, with an allowed status and non-empty evidence; cited
repository paths in PASS rows exist; rows needing live human or external evidence (1, 15, 16, 17, 20) are never PASS;
row 17 also requires a live versioned GitHub release before it may be PASS; rows 4, 14 and 19 may not be PASS while
their recorded failure still holds; every automated PASS row is recomputed; the verdict line matches the counts.
Exit 1 on any problem. A not-ready verdict is not a problem.
Run with a python3 that has PyMuPDF, from the study directory, with .venv built.
"""

import csv
import hashlib
import json
import re
import subprocess
import sys
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
CHECKLIST = ROOT / "submission" / "READINESS_CHECKLIST.md"
STATUSES = ("PASS", "FAIL", "BLOCKED-HUMAN", "BLOCKED-EXTERNAL", "NOT-APPLICABLE")
ITEMS = [
    "The research contribution is clearly differentiated from existing publications.",
    "All scientific claims are supported by experimental evidence.",
    "All automated tests pass, or deliberate exclusions are justified.",
    "Required full experiments have completed.",
    "Regenerated results have been compared against manuscript claims.",
    "Numerical discrepancies have been investigated and documented.",
    "Baseline comparisons are representative and fair.",
    "Statistical methods are appropriate.",
    "Limitations and unsuccessful outcomes are transparently reported.",
    "Datasets and external dependencies have verified provenance.",
    "The reproduction procedure works in the documented environment.",
    "External and hardware-dependent experiments are appropriately qualified.",
    "All citations are accurate and verified.",
    "AI-use disclosures are accurate and policy-compliant.",
    "The paper has no unsupported affiliations or endorsements.",
    "The repository is complete and references the correct manuscript.",
    "The final GitHub release is versioned and identifiable.",
    "The PDF is free from formatting and compilation problems.",
    "The target publication's submission requirements are satisfied.",
    "The human author has reviewed and approved all research claims and can defend the methodology.",
]
NEVER_PASS = {1, 15, 16, 17, 20}
VENV = str(ROOT / ".venv" / "bin" / "python")
RAW = ROOT / "results" / "raw"
REPO_API = "https://api.github.com/repos/rahulkurpad/research-artifacts"
BODY = re.sub(r"\s+", " ", (ROOT / "paper" / "body.tex").read_text())


def rows() -> list[dict]:
    out = []
    for line in CHECKLIST.read_text().splitlines():
        m = re.match(r"^\|\s*(\d+)\s*\|(.*?)\|\s*([A-Z-]+)\s*\|(.*)\|\s*$", line)
        if m:
            out.append({"n": int(m.group(1)), "item": m.group(2).strip(), "status": m.group(3), "evidence": m.group(4).strip()})
    return out


def run(cmd, timeout=3600) -> subprocess.CompletedProcess:
    return subprocess.run(cmd, cwd=ROOT, capture_output=True, text=True, timeout=timeout)


def need(texts, where=BODY):
    miss = [t for t in texts if t not in where]
    return f"missing: {miss}" if miss else None


def rd(name):
    with open(RAW / name) as f:
        return list(csv.DictReader(f))


def c2_claims():
    t, b, f = rd("conc_trials.csv"), rd("conc_leakage_blocks.csv"), json.loads((RAW / "fail_summary.json").read_text())
    vt = sum(r["valid"] == "1" for r in t)
    units = {(r["run"], r["object_bytes"]): r["valid"] for r in b}
    vu = sum(v == "1" for v in units.values())
    vf = sum(u["valid"] for u in f["units"])
    d = json.loads((RAW / "conc_derived.json").read_text())
    torn = d["fail_torn"]
    surv = [torn[k] for k in ("wal_intact", "wal_flip_last_frame", "wal_last_frame_half", "wal_half", "wal_header_only")]
    slope = d["index_growth_chunks_per_logical_mib"]
    g = json.loads((RAW / "conc_gate_log.json").read_text())
    loads = [x[1] for x in g["load1m_observations"]]
    errs = []
    if (vt, len(t), vu, len(units), vf, len(f["units"])) != (43, 48, 13, 15, 6, 6):
        errs.append(f"valid counts {(vt, len(t), vu, len(units), vf, len(f['units']))}")
    if surv != [[6], [5], [5], [2, 3], [0]]:
        errs.append(f"WAL survivors {surv}")
    if not all(25 <= v <= 27 for v in slope.values()):
        errs.append(f"index slope {slope}")
    if (round(min(loads)), round(max(loads))) != (314, 554):
        errs.append(f"first-attempt load {min(loads)}-{max(loads)}")
    if d["fail_conc"]["acked"] != 18061 or d["fail_conc"]["surviving"] < d["fail_conc"]["acked"]:
        errs.append("acknowledged ingests")
    if d.get("diagnostic_include_invalid"):
        errs.append("conc_derived.json is a diagnostic analysis")
    for s in ("43 of 48 throughput trials", "13 of 15 contention-leakage blocks", "all 6 failure units"):
        if s not in (ROOT / "README.md").read_text():
            errs.append(f"README lacks {s!r}")
    return "; ".join(errs) or need(["6, 5, 5, 2 to 3 and 0", "about 26 entries per logical MiB", "314--554"])


def c3_tests():
    r = run([VENV, "-m", "pytest", "-q", "-p", "no:cacheprovider"])
    last = (r.stdout.strip().splitlines() or ["no output"])[-1]
    return None if r.returncode == 0 and "skipped" not in last else last


def c4_cells():
    t = rd("conc_trials.csv")
    b = rd("conc_leakage_blocks.csv")
    f = json.loads((RAW / "fail_summary.json").read_text())["units"]
    gaps = []
    for lay in ("file", "pack"):
        for w in ("1", "2", "4", "8"):
            if not any(r["layout"] == lay and r["writers"] == w and r["valid"] == "1" for r in t):
                gaps.append(f"throughput {lay} W={w}")
        if not any(u["layout"] == lay and u["valid"] for u in f):
            gaps.append(f"failures {lay}")
    for size in ("65536", "262144", "1048576"):
        if not any(r["object_bytes"] == size and r["valid"] == "1" for r in b):
            gaps.append(f"leakage {size} B")
    return f"cells without a valid unit: {gaps}" if gaps else None


GENERATED = ["paper/generated", "results/figures", "results/raw/derived_numbers.json", "results/raw/conc_derived.json"]


def c5_drift():
    for script in ("bench/analyze.py", "bench/analyze_concurrency.py"):
        if run([VENV, script]).returncode != 0:
            return f"{script} failed"
    d = run(["git", "status", "--porcelain", "--", *GENERATED]).stdout.strip()
    return f"regenerated outputs differ: {d[:300]}" if d else None


def c6_docs():
    readme = (ROOT / "README.md").read_text()
    stmt = (ROOT / "submission" / "data_code_statement.md").read_text()
    if "analysis stage stopped" not in readme or "skip a cell with no valid trial" not in stmt or not (RAW / "conc_gate_log.json").exists():
        return "analysis fix or gate log undocumented"
    return need(["so the two are not compared number for number", "Timings, leakage AUCs and the measured pack"], BODY + readme)


def c7_baselines():
    return need(["at matched realized chunk size", "paired per-seed differences", "I did not run restic or other deployed tools"])


def c8_stats():
    r = run([VENV, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_stats_extra.py", "tests/test_stats.py"])
    if r.returncode != 0:
        return "statistics tests fail"
    return need(["stratified permutation", "5000 permutations", "unadjusted for the 24 cells", "I do not adjust for that"])


def c9_limits():
    return need(["throughput trials", "contention-leakage blocks and no failure unit were excluded",
                 "acknowledged writes were lost", "stored it more than once", "do not show durability under power loss"])


def c10_data():
    r = run([VENV, "-m", "pytest", "-q", "-p", "no:cacheprovider", "tests/test_corpus_manifests.py", "tests/test_datagen.py"])
    if r.returncode != 0:
        return "corpus or generator tests fail"
    lock = (ROOT / "requirements.lock").read_text()
    pkgs = [l for l in lock.splitlines() if re.match(r"^[A-Za-z0-9_.-]+==", l)]
    return None if pkgs and lock.count("--hash=sha256:") >= len(pkgs) else "requirements.lock entries without hashes"


def c11_repro():
    log = RAW / "reproduce_quick_2026-12-30.log"
    if not log.exists() or "quick run complete" not in log.read_text():
        return "quick reproduction log missing or incomplete"
    r = run([VENV, "scripts/verify_provenance.py", "b070181", "--conc-commit", "a6362d6"])
    return None if r.returncode == 0 else "verify_provenance failed"


FORBIDDEN = [r"dedicated (machine|host|hardware)", r"distributed (system|store)", r"power-loss durab\w+ (is|was) (tested|verified)"]


def c12_qualified():
    bad = []
    for pat in FORBIDDEN:
        for m in re.finditer(pat, BODY):
            if not re.search(r"\bnot\b|\bno\b|nothing|out of scope|say nothing", BODY[max(0, m.start() - 80): m.end()]):
                bad.append(m.group(0))
    return f"unhedged: {bad}" if bad else need(["Apple M1 Pro", "The host was shared with other work, not dedicated", "Nothing here is distributed",
                                                  "none of this tests power loss"])


def c13_cites(online):
    r = run([VENV, "scripts/verify_dois.py"] + (["--online"] if online else []), timeout=900)
    if r.returncode != 0:
        return r.stdout.strip()[-300:]
    log = (ROOT / "docs" / "references_verification.md").read_text()
    keys = set(re.findall(r"@\w+\{([^,]+),", (ROOT / "paper" / "references.bib").read_text()))
    logged = set()
    for line in log.splitlines():
        if line.startswith("| ") and not line.startswith("| Key"):
            logged.update(k.strip().split(" ")[0] for k in line.split("|")[1].split(","))
    return f"keys without a verification row: {sorted(keys - logged)}" if keys - logged else None


def c14_ai():
    ok = "\\textbf{Use of AI tools.}" in BODY and "drafted and revised the text of all sections" in BODY
    return "MSST AI rule conflict still recorded" if ok else None


def c18_pdf():
    sums = dict(reversed(line.split()) for line in (ROOT / "submission" / "SHA256SUMS").read_text().splitlines())
    sub = ROOT / "submission"
    want = {p.name for p in sub.iterdir() if p.is_file()} - {"SHA256SUMS", "READINESS_CHECKLIST.md"}
    if set(sums) != want or any(hashlib.sha256((sub / n).read_bytes()).hexdigest() != h for n, h in sums.items()):
        return "SHA256SUMS does not match the package"
    pb = json.loads((RAW / "pdf_build.json").read_text())
    if pb["engine"] != "Tectonic 0.17.0" or any(pb["pdf_sha256"][k] != sums[f"{k}.pdf"] for k in pb["pdf_sha256"]):
        return "pdf_build.json differs from the PDFs"
    for log in ("paper.log", "paper_anonymous.log", "supplement.log"):
        t = (ROOT / "paper" / log).read_text(errors="ignore")
        if re.search(r"(Reference|Citation) .* undefined|Overfull", t):
            return f"{log}: undefined reference or overfull box"
    import pymupdf

    pages = {}
    for n in ("manuscript_named", "manuscript_anonymous", "supplement"):
        d = pymupdf.open(sub / f"{n}.pdf")
        pages[n] = d.page_count
        if any(f[1] == "Type3" or not f[3] for p in d for f in p.get_fonts()):
            return f"{n}: Type 3 or unembedded font"
    if pages != {"manuscript_named": 13, "manuscript_anonymous": 13, "supplement": 8}:
        return f"page counts {pages}"
    r = run([sys.executable, "scripts/scan_submission.py"])
    return None if r.returncode == 0 and "scan clean" in r.stdout and "PyMuPDF not installed" not in r.stdout else "scan_submission failed"


def c19_venue():
    return "AI rule fails and MSST 2027 call unpublished"


def live() -> dict:
    out = {}
    for k, u in (("releases", REPO_API + "/releases"), ("tags", REPO_API + "/tags"), ("studies_dir", REPO_API + "/contents/studies"),
                 ("msst2027_cfp", "https://www.msstconference.org/2027/research-cfp.html")):
        try:
            with urllib.request.urlopen(u, timeout=20) as r:  # noqa: S310 (fixed public URLs)
                body = r.read().decode(errors="ignore")
                out[k] = len(json.loads(body)) if k in ("releases", "tags") else "present"
        except urllib.error.HTTPError as e:
            out[k] = f"HTTP {e.code}"
        except Exception as e:  # noqa: BLE001
            out[k] = f"unreachable: {type(e).__name__}"
    return out


def main(argv) -> int:
    online, fast = "--offline" not in argv, "--fast" in argv
    rs = rows()
    probs = []
    if [r["n"] for r in rs] != list(range(1, 21)):
        probs.append(f"expected rows 1..20, found {[r['n'] for r in rs]}")
    by = {r["n"]: r for r in rs}
    for n, item in enumerate(ITEMS, 1):
        if by.get(n, {}).get("item") != item:
            probs.append(f"row {n}: item text differs from the owner's list")
    for r in rs:
        if r["status"] not in STATUSES:
            probs.append(f"row {r['n']}: status {r['status']!r} not allowed")
        if not r["evidence"]:
            probs.append(f"row {r['n']}: no evidence")
        if r["status"] == "PASS":
            if r["n"] in NEVER_PASS:
                probs.append(f"row {r['n']}: needs live human or external evidence and may not be PASS")
            for path in re.findall(r"`([A-Za-z0-9_./-]+)`", r["evidence"]):
                if "/" in path and not path.startswith(("http", "-", "/")) and not (ROOT / path.rstrip("/")).exists():
                    probs.append(f"row {r['n']}: cited path {path} does not exist")
    checks = {2: c2_claims, 4: c4_cells, 6: c6_docs, 7: c7_baselines, 8: c8_stats, 9: c9_limits, 10: c10_data, 11: c11_repro,
              12: c12_qualified, 13: lambda: c13_cites(online), 14: c14_ai, 18: c18_pdf, 19: c19_venue}
    if not fast:
        checks[3], checks[5] = c3_tests, c5_drift
    for n in sorted(checks):
        err = checks[n]()
        if err and by.get(n, {}).get("status") == "PASS":
            probs.append(f"row {n}: PASS but check fails: {err}")
        if not err and n in (4, 14, 19) and by.get(n, {}).get("status") != "PASS":
            print(f"note: row {n}'s recorded failure no longer holds; re-verify it")
        print(f"row {n:2d} check: {'ok' if not err else err}")
    if online:
        lv = live()
        print(f"live: {lv}")
        if by.get(17, {}).get("status") == "PASS" and not (isinstance(lv["releases"], int) and lv["releases"] > 0):
            probs.append("row 17: PASS without a live GitHub release")
    blocking = [r["n"] for r in rs if r["status"] in ("FAIL", "BLOCKED-HUMAN", "BLOCKED-EXTERNAL")]
    head = ", ".join(f"{sum(r['status'] == s for r in rs)} {s}" for s in STATUSES)
    want = "NOT SUBMISSION-READY" if blocking else "SUBMISSION-READY"
    if f"**Verdict: {want}.** {head}." not in CHECKLIST.read_text():
        probs.append(f"verdict line must read: **Verdict: {want}.** {head}.")
    for p in probs:
        print("problem:", p)
    print(f"readiness: {head}; blocking rows {blocking}; problems {len(probs)}; "
          f"verdict {'NOT SUBMISSION-READY' if blocking or probs else 'SUBMISSION-READY'}")
    return 1 if probs else 0


if __name__ == "__main__":
    sys.exit(main(sys.argv))
