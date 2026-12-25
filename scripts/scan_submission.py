"""Pre-submission scan.

1. Anonymity: the anonymous manuscript and supplement (LaTeX sources and, when present, built PDFs) must not contain
   the author's name, e-mail, ORCID or account names, and their PDF metadata must carry no author.
2. Secrets and internal markers: every text file in the study directory (excluding .venv and generated corpora) is
   searched for credential patterns, private-key headers, home-directory paths and internal host names.

PDF text extraction uses PyMuPDF (`pymupdf`) when it is installed; without it, only raw PDF bytes and metadata
fields are checked and the script says so. Exit status is 1 on any finding.
"""

import re
import sys
from pathlib import Path

STUDY = Path(__file__).resolve().parent.parent
IDENTITY = [r"kurpad", r"\brahul\b", r"rahulrpk", r"rahulkurpad", r"0009-0007-1478-9881", r"gmail\.com"]
ANON_SOURCES = ["paper/paper_anonymous.tex", "paper/body.tex", "paper/supplement.tex"]
ANON_PDFS = ["submission/manuscript_anonymous.pdf", "submission/supplement.pdf"]
SECRET_PATTERNS = {
    "aws access key id": r"\b(AKIA|ASIA)[0-9A-Z]{16}\b",
    "private key block": r"-----BEGIN [A-Z ]*PRIVATE KEY-----",
    "bearer token": r"(?i)\bbearer\s+[A-Za-z0-9._\-]{20,}",
    "password or secret assignment": r"(?i)\b(password|passwd|secret|api[_-]?key|token)\s*[:=]\s*['\"][^'\"\s]{8,}['\"]",
    "home directory path": r"/Users/[A-Za-z0-9_.-]+/",
    "internal host": r"(?i)\b[\w.-]+\.(corp|a2z|aws\.dev)\.|amazon\.(com|dev)/|\bmidway\b",
}
SKIP_DIRS = {".venv", "__pycache__", ".pytest_cache", "generated_corpora"}
TEXT_SUFFIXES = {".py", ".md", ".tex", ".bib", ".json", ".csv", ".sh", ".toml", ".in", ".txt", ".lock", ""}
SELF = Path(__file__).resolve()


def pdf_texts(path: Path) -> tuple[str, dict, bool]:
    raw = path.read_bytes().decode("latin-1")
    try:
        import pymupdf
    except ImportError:
        return raw, {}, False
    doc = pymupdf.open(path)
    return "\n".join(p.get_text() for p in doc) + "\n" + raw, doc.metadata or {}, True


def main() -> int:
    bad = 0
    for rel in ANON_SOURCES:
        p = STUDY / rel
        if not p.exists():
            print(f"MISSING {rel}")
            bad += 1
            continue
        for pat in IDENTITY:
            for m in re.finditer(pat, p.read_text(), flags=re.I):
                print(f"ANON-FAIL {rel}: matches {pat!r} at {m.start()}")
                bad += 1
    for rel in ANON_PDFS:
        p = STUDY / rel
        if not p.exists():
            print(f"SKIP    {rel} (not built)")
            continue
        text, meta, extracted = pdf_texts(p)
        if not extracted:
            print(f"NOTE    {rel}: PyMuPDF not installed; raw bytes and metadata only")
        for pat in IDENTITY:
            if re.search(pat, text, flags=re.I):
                print(f"ANON-FAIL {rel}: matches {pat!r}")
                bad += 1
        for key in ("author", "creator", "producer", "subject", "keywords"):
            val = (meta.get(key) or "").strip()
            if key == "author" and val:
                print(f"ANON-FAIL {rel}: PDF author metadata is {val!r}")
                bad += 1
        print(f"checked {rel}: author={meta.get('author')!r} title={meta.get('title')!r}")
    for p in sorted(STUDY.rglob("*")):
        if not p.is_file() or p == SELF or any(part in SKIP_DIRS for part in p.parts):
            continue
        rel = p.relative_to(STUDY)
        if rel.parts[:2] == ("data", "generated") or p.suffix not in TEXT_SUFFIXES:
            continue
        try:
            text = p.read_text()
        except UnicodeDecodeError:
            continue
        for name, pat in SECRET_PATTERNS.items():
            m = re.search(pat, text)
            if m:
                print(f"SECRET-SCAN {rel}: {name}: {m.group(0)[:40]!r}")
                bad += 1
    print("scan failed" if bad else "scan clean")
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
