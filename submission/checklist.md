# Submission checklist

Status is as of the commit that adds this file. "Done" means a script or a read of the source checked it. "Owner" means only the author can do or confirm it.

## Package contents

| File | Purpose | Status |
|---|---|---|
| `manuscript_named.pdf` | Single-blind or camera-ready layout with author block | Done, built by `scripts/build_submission.sh` |
| `manuscript_anonymous.pdf` | Double-blind version for MSST (EasyChair) | Done, passes `scripts/scan_submission.py` |
| `supplement.pdf` | Tables and figures summarized in the manuscript (anonymous) | Done |
| `cover_letter.md` | Cover letter addressed to MSST research-track chairs | Done; Owner: review wording |
| `declarations.md` | Originality, authorship, funding, competing interests, data, ethics | Drafted; Owner must confirm marked items |
| `data_code_statement.md` | Data and code availability | Done |
| `ai_disclosure.md` | Long-form AI disclosure (short form is in the Acknowledgments) | Done; Owner must confirm three statements |
| `venue.md` | Primary and fallback venue with sources | Done |
| `SHA256SUMS` | Hashes of every package file except itself and `READINESS_CHECKLIST.md` | Done |
| `READINESS_CHECKLIST.md` | 20-row final readiness checklist; checked by `scripts/check_readiness.py` | Not submission-ready, see that file |

## Checks run

| Check | Command | Result |
|---|---|---|
| Unit and property tests | `.venv/bin/python -m pytest -q -p no:cacheprovider` | 158 passed on 2026-12-30 (140 in the clean rerun's tests stage; two tests for the direction-neutral AUC and 16 for the shared multi-process mode and the failure harness were added afterwards) |
| Concurrency and failure benchmark | `scripts/concurrency_rerun.sh` from clean commit a6362d6 on 2026-12-31 | Valid under the frozen gate: 43 of 48 throughput trials, 13 of 15 leakage blocks, 6 of 6 failure units; every cell of the plan has a valid unit; excluded units kept as `valid=0`; `verify_provenance.py b070181 --conc-commit a6362d6` exits 0 |
| Leakage metrics | `.venv/bin/python bench/analyze.py` | Signed AUC and direction-neutral AUC A* = max(AUC, 1 - AUC) regenerated from `results/raw/security_leakage_probes.csv` and `results/raw/pack_leakage_probes.csv` for every configuration, first probe and second tenant, both layouts; no experiment was rerun and every other file in `results/raw/` is byte-identical |
| Quick reproduction | `scripts/reproduce.sh --quick` | Completed into a scratch directory, including the packed-layout experiments; real-corpus stages skipped there because the corpora are not downloaded in quick mode |
| Clean rerun | `scripts/clean_rerun.sh` (`WAIT_QUIET_MIN=240`), then the sweep and analysis stages in the README | Every timed and leakage experiment rerun from a clean committed tree on a quiet shared host; 22 stage records, all `code_dirty_vs_parent=false`; no load gate overridden; dedup-sweep CSVs and synthetic corpora reproduced byte for byte |
| Extended corpora | `.venv/bin/python bench/fetch_extended.py` | 24 files, 1115 MiB (cap 1280 MiB); 219 ZIP members, 276 MiB extracted (cap 1024 MiB); every SHA-256 matched the manifest. The rerun downloaded nothing: cached copies verified against the pinned sums |
| Packed-layout byte model | `bench/run_pack.py model` | Apparent pack sizes equal the model in 12 of 12 cases; measured `st_blocks` equal to block rounding in all 12 |
| Provenance | `.venv/bin/python scripts/verify_provenance.py b070181` | Exit 0 against b070181, the commit whose code ran every experiment: every recorded code id matches and no record is dirty |
| Analysis-only change after the rerun | `git diff --stat b070181 HEAD -- src scripts bench tests` | Only `bench/analyze.py`, `bench/analyze_macros.py`, `bench/analyze_pack.py`, `bench/stats_extra.py` and `tests/test_stats_extra.py` changed (the direction-neutral AUC). No experiment script, library file or recorded raw result changed, so `verify_provenance.py` against a later commit reports DIFF only for the `bench` and `tests` trees and those analysis files |
| Citation check | `.venv/bin/python scripts/verify_dois.py --online` | Every cited key resolves, every entry is cited, every DOI entry matches Crossref or DataCite on title, first author, year and first page |
| Deterministic PDF | `scripts/build_submission.sh` run twice, hashes compared | Identical both times (Tectonic 0.17.0, `SOURCE_DATE_EPOCH=1798000000`) |
| Anonymity and secrets scan | `python3 scripts/scan_submission.py` (PyMuPDF installed for text extraction) | Clean: no identity strings in the anonymous sources or PDFs, empty PDF author fields, no secret or internal-host patterns |

## IEEE and MSST requirements

- [x] IEEE conference format (`IEEEtran`, `conference`), US Letter.
- [x] Length within MSST's 14-page limit for full papers, excluding references.
- [x] Double-blind manuscript has no author block, e-mail, ORCID, repository URL or PDF author metadata.
- [x] AI use disclosed in the Acknowledgments with system, sections and level (IEEE AI-content policy).
- [ ] **Owner:** MSST 2026 asks that LLMs not be used to generate significant quantities of text or graphs. Rewrite the prose in your own words or get the PC chairs' agreement. See `venue.md`.
- [ ] **Owner:** MSST 2027 call for papers was not published when checked. Confirm deadline, page limit, template, abstract limit and AI policy.
- [ ] **Owner:** No abstract word limit was found in the MSST 2026 call or on its EasyChair page. The abstract is about 220 words (it grew when the direction-neutral leakage measure was added); re-check against the 2027 call and the EasyChair form.
- [ ] **Owner:** Confirm the three statements in `ai_disclosure.md` ("Needs the author's confirmation").
- [ ] **Owner:** Confirm funding, competing-interest and employer-approval statements in `declarations.md`.
- [ ] **Owner:** Confirm the Census data terms on the Census site; no Census-authored licence text was found.
- [ ] **Owner:** Prepare the anonymized artifact without git history (the history carries the author's name and e-mail) before sharing it with reviewers.
- [ ] **Owner:** Do not post the manuscript or repository publicly while under double-blind review unless the call allows it.
- [ ] **Owner:** Submit to one venue at a time (IEEE multiple-submission policy).
- [ ] **Owner:** On acceptance, complete the IEEE copyright or licence form and check the template's reference style.

## Known weaknesses a reviewer may raise

- One shared machine, about 2.8 GiB of real files across seven views, single-threaded Python. The manuscript says so in "Scope and Limitations" and does not claim big-data results.
- Real raster, lidar and CAD files are now included, but only the DEM corpus is a version history and it has two tiles; the lidar tiles and CAD exports share almost nothing. No proprietary engineering archive.
- The packed layout is minimal: no compaction, garbage collection, index rebuild or per-pack checksum. Its allocation is block-rounded per pack; measured `st_blocks` matched that model in the rerun.
- All timing and leakage experiments were rerun from a clean committed tree on a quiet shared host, not a dedicated machine. Every stage waited for the load gate, but load rose during the main benchmark: 151 of 168 trials stayed within it. All 120 layout trials did.
- Leakage: five runs, in-process timing on a shared host within the load gate, no network. The permutation tests are unadjusted for five configurations.
- Leakage strength is reported as a signed AUC (present faster) and as A* = max(AUC, 1 - AUC). A* assumes the attacker knows the direction, the direction is read from the same probes, and its no-signal mean is 0.52, not 0.5. Neither is a classification accuracy; no decision threshold was fitted.
- The real-corpus matched comparison uses interpolation across nominal sizes, not thresholds tuned on the data, and its intervals reflect corpus composition, not sampling error.
