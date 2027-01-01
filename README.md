# Study 05: Content-addressable storage for engineering and geospatial files

Reproducible artifact for the manuscript *Content-Addressable Storage for Engineering and Geospatial Files: Chunking, Storage Layout and Cross-Tenant Leakage in a Single-Node Prototype* (`paper/paper.pdf`, IEEEtran format). The manuscript is an unreviewed preprint.

## Scope and venue

The evidence is one shared node, a 47 MiB synthetic corpus per seed (six seeds) and five public real corpora in seven views: Natural Earth vector releases (1.2 GiB), US Census Bureau boundary files (131 MiB extracted, 87 MiB as ZIP), every historical version of two USGS 3DEP elevation tiles (612 MiB of compressed GeoTIFF), three USGS lidar tiles (363 MiB of LAZ) and the NIST MBE PMI CAD test models (140 MiB as ZIP, 276 MiB extracted). Two storage layouts are compared: one file per chunk and append-only 64 MiB pack files. That is not big-data scale, so this is not a fit for IEEE Transactions on Big Data. It is a storage-systems measurement study.

Primary target: the research track of IEEE MSST (International Conference on Massive Storage Systems and Technology), whose topics include deduplication, archival storage and storage security, and which takes full papers of up to 14 pages in IEEE conference format under double-blind review. Fallback: IEEE Access (APC-funded, broad scope). `submission/venue.md` gives the sources, the open items (the MSST 2027 call is not yet published, and the MSST 2026 AI policy limits LLM-generated text) and the reasons for the choice.

The submission package is in `submission/`: named and anonymous manuscripts, supplement, cover letter, declarations, checklist, data and code statement, AI disclosure and `SHA256SUMS`.

## What is here

| Path | Content |
|---|---|
| `src/casx/` | Library: two layouts (`store.py` one file per chunk, `pack.py` append-only pack files with a SQLite location table), chunkers (whole, fixed, Gear CDC legacy, size-matched Gear CDC, FastCDC-style normalized, Rabin), strict canonical manifests (JSON and binary), local blob store, SQLite catalog/index/ACL, crash-safe ingest, scrub, recovery, digest migration, leakage mitigations (constant work, randomized threshold), tenant-qualified grants |
| `src/casx/datagen.py`, `data/DATA_CARD.md` | Seeded synthetic engineering/geospatial-like corpus generator and the data card (synthetic and real corpora) |
| `scripts/clean_rerun.sh` | Load-gated clean-tree rerun of every timed and leakage experiment with per-stage provenance |
| `bench/` | Timed benchmark (`run_main.py`, `trial.py`), deterministic dedup sweeps (`run_dedup.py`), integrity, authorization and leakage experiments (`run_security.py`), real-corpus fetch (`fetch_real.py`, `fetch_census.py`, `fetch_extended.py`), extended-corpus sweeps (`run_dedup_extended.py`), layout comparison (`run_pack.py`: timing, byte-model check, integrity, leakage; tables in `analyze_pack.py`), DEM layout description (`explain_dem.py`), statistics helpers (`stats_extra.py`), release-diff check (`explain_release.py`), analysis (`analyze.py`, `analyze_macros.py`), provenance (`record_env.py`) |
| `src/casx/locks.py`, `bench/run_concurrency.py`, `bench/conc_workers.py`, `bench/run_failures.py`, `bench/failure_child.py`, `bench/analyze_concurrency.py`, `bench/concurrency_workload.json`, `scripts/concurrency_rerun.sh` | Optional shared multi-process mode (`CasService(shared=True)`: WAL-serialized commits, a store `flock` held by ingests and taken exclusively by recovery and migration, per-scope pack append locks) and its frozen benchmark: concurrent multi-tenant writers and readers, contention leakage (signed AUC and A*), simulated failures (kills around fsync and commit, truncated packs, lost or corrupted WAL frames, SIGKILL of four writers). Results in the paper's Section VII |
| `submission/READINESS_CHECKLIST.md`, `scripts/check_readiness.py` | 20-row final readiness checklist and its checker |
| `tests/` | Unit/property tests (chunker equivalence to sequential references for every CDC kind, Rabin polynomial checks, manifest validation for both encodings, corruption, interrupted ingest incl. process kill, migration, authorization, mitigations, path safety, no-network) |
| `data/real_corpus_manifest.json`, `data/census_corpus_manifest.json`, `data/extended_corpus_manifest.json` | Pinned sizes and SHA-256 of the real corpus files: Natural Earth (public domain, commit-pinned), US Census Bureau boundary files, USGS DEM and lidar files and NIST CAD archives with every member (US Government works) |
| `results/raw/` | Raw per-trial CSV, security CSV/JSON, dataset hashes, environment and provenance record, derived numbers |
| `results/figures/` | Figures (PDF and PNG) generated from the raw data |
| `paper/` | LaTeX sources (`body.tex` shared by `paper.tex` and `paper_anonymous.tex`, `supplement.tex`), `references.bib`, generated tables and number macros, built PDFs |
| `submission/` | Submission package (see above) |
| `docs/references_verification.md` | Reference verification log (Crossref, arXiv, publisher and standards pages) |

## One command

```
scripts/reproduce.sh          # full run: 6 seeds x 2 repeats, scale 0.5, real corpus, PDF
scripts/reproduce.sh --quick  # smoke run: 2 seeds, 1 repeat, reduced experiments, scratch output
```

Requirements: Python 3.13 (the tested version; the script refuses others), network access for `pip` and for the real-corpus download, and Tectonic 0.17.0 for the PDF (`TECTONIC=/path/to/tectonic`; the script builds the PDF only with that exact version). The script creates `.venv` from `requirements.lock` (hash-checked), runs the tests, generates the corpora under `data/generated/` (git-ignored), runs all experiments, regenerates `paper/generated/*` and `results/figures/*`, and records the PDF hash in `results/raw/pdf_build.json`.

`--quick` sets `CASX_RESULTS` to a fresh temporary directory and writes all data, raw results, tables and figures there; tracked files are not modified. The full run refuses to start timing or leakage experiments while the one-minute load average exceeds 2 per logical core (`WAIT_QUIET_MIN=<minutes>` waits for a quiet host, `ALLOW_LOADED=1` runs anyway and the timing results are then diagnostic only). `REPEATS=<n>` overrides the two timing repeats; the committed timing data use the default of 2.

Provenance. Every timing and leakage result, and the deterministic dedup sweeps, come from one clean rerun on 2026-12-24 (`scripts/clean_rerun.sh`, then the sweep and analysis stages listed below). The study tree had no uncommitted changes when it started, and the recorded code state is `code_dirty_vs_parent=false` in every record. Each stage wrote a start and an end record to `results/raw/rerun_provenance.json` (`clean_<stage>_start`, `clean_<stage>_end`) with the parent commit, the git object ids of `src/`, `bench/`, `tests/`, `scripts/` and the dependency files, the blob ids of the stage's scripts, the one-minute load, the time and the exact command. `results/raw/environment.json` records the same ids at the start and end of the rerun, `results/raw/security_summary.json` at the start and end of the security experiments, and `results/raw/pack_summary.json` at the end of each packed-layout experiment. `python scripts/verify_provenance.py [commit]` compares all of them with a commit and exits non-zero on any DIFF or dirty record. The recorded parent commit is the local run commit, which was then squashed together with the regenerated results into one commit; its code trees are identical to that commit's, which is what the script checks. That commit is `b070181`, and `verify_provenance.py b070181` exits 0. A later commit added the direction-neutral leakage AUC, max(AUC, 1 - AUC), by changing only `bench/analyze.py`, `bench/analyze_macros.py`, `bench/analyze_pack.py`, `bench/stats_extra.py` and `tests/test_stats_extra.py`; it regenerated the tables, macros and `results/raw/derived_numbers.json` from the unchanged raw probe files and reran no experiment, so against that commit the script reports DIFF only for the `bench` and `tests` trees and those analysis files.

The host was an Apple M1 Pro with 10 logical CPUs, shared with other work and not dedicated. Timed and leakage stages waited for the load gate (one-minute load at most 2 per logical core) and none was overridden. Stages and exact commands, in order:

| Stage | Command | Load at start / end (1 min) |
|---|---|---|
| tests | `.venv/bin/python -m pytest -q -p no:cacheprovider` (140 passed) | 27.6 / 24.8 (not timed) |
| data | `bench/gen_data.py --seeds 6 --scale 0.5 && bench/fetch_extended.py` (no download: every cached file matched its pinned SHA-256) | 25.3 / 25.7 (not timed) |
| main | `bench/run_main.py --seeds 6 --repeats 2 --wait-quiet-min 240`: 168 trials, 151 within the limit, load 4.5-26.1 | 25.7 (gate waited) / 4.6 |
| security | `bench/run_security.py --wait-quiet-min 240`: leakage 5 runs x 3 sizes x 20 probes per level, load 5.5-19.5 | 4.6 / 11.3 |
| pack_model_integrity | `bench/run_pack.py model integrity` | 11.3 / 10.7 |
| pack_leakage | `bench/run_pack.py leakage --wait-quiet-min 240`: load 7.5-15.8 | 10.7 / 9.5 |
| pack_layout | `bench/run_pack.py layout --repeats 2 --real-repeats 2 --wait-quiet-min 240`: 96 synthetic and 24 real-corpus trials, all within the limit | 9.5 / 4.1 |
| analyze | `bench/analyze.py` | 4.1 / 4.7 |
| realdata | `bench/fetch_real.py && bench/fetch_census.py` (no download: cached files matched their pinned SHA-256) | 8.6 / 9.7 (not timed) |
| dedup | `bench/run_dedup.py --corpora natural_earth,census_zip,census_extracted && bench/run_dedup_extended.py` (deterministic byte counts) | 9.7 / 6.1 |
| analyze2 | `bench/analyze.py` | 6.1 / 5.6 |

All commands run with `.venv/bin/python` from the study directory. The first eight rows are `scripts/clean_rerun.sh` with `WAIT_QUIET_MIN=240`; the last three were run afterwards from the same commit with `bench/record_env.py --stage rerun` around each. The `clean_tests_*` records carry a correction note: the driver passed the directory `tests` as a file, so their blob list was emptied; the `tests` tree id in the same records identifies the code.

The rerun reproduced `results/raw/datasets.json` and every dedup-sweep CSV byte for byte. Timings, leakage AUCs and the measured pack `st_blocks` changed; the manuscript reports the rerun values.

## Safety

Local files only; no sockets or listeners (a test enforces this). Store paths come only from validated hex digests, algorithm identifiers and tenant identifiers; logical names are validated and never used as paths. No secrets or credentials are used or stored. The study uses only synthetic data and public-domain Natural Earth and US Census Bureau files.

## Limitations (see the paper for detail)

- Synthetic data imitate file layouts, not real files; ratios are properties of the generator. The real corpora are public files; only the Natural Earth, Census and DEM corpora are version histories, the DEM result rests on two tiles, and none is a proprietary engineering archive.
- Chunkers are compared on real data at a matched realized chunk size obtained by interpolation across nominal sizes. The intervals reflect corpus composition, not sampling error.
- Single node, local file system, single-threaded Python per process, SQLite index; no networked or distributed stores and no power-loss testing. The concurrency results are local processes sharing one store with advisory locks, run once from clean commit a6362d6 on 2026-12-31 (`scripts/concurrency_rerun.sh`, 09:07 to 10:13 PST, one-minute load 11.1-26.2 over the units). Under the frozen load rule 43 of 48 throughput trials, 13 of 15 contention-leakage blocks and all 6 failure units were valid; excluded units stay in the raw files with `valid=0`, and every cell of the plan has a valid unit. This run replaces the 2026-12-30 run from commit 7016e6a (31 of 48, 4 of 15, 2 of 6), which is kept only in git history and is not mixed with it. An earlier attempt that never passed the gate is logged in `results/raw/conc_gate_log.json`, and the quick smoke runs in `results/raw/conc_smoke_invalid/` are excluded. In the 2026-12-30 run the analysis stage stopped on a cell with no valid trial; `bench/analyze_concurrency.py` was fixed to skip empty cells before this run, and `verify_provenance.py a6362d6 --conc-commit a6362d6` checks the provenance.
- Timing claims are only as good as the host: a clean, quiet shared-host rerun, not a dedicated machine. The paper's timing section gives the load recorded with every trial.
- "Cold" reads use an `F_NOCACHE` hint; the page cache was not purged, so no true cold-cache result is claimed.
- The leakage and authorization experiments cover the stated attacker models only; leakage runs are five in-process runs on a shared host within the load gate and are tested with a stratified permutation test. Each result is reported as a signed AUC (probability that a present object ingests faster) and as the direction-neutral strength max(AUC, 1 - AUC), which assumes the attacker knows the direction; neither is a classification accuracy. Encryption, key management, deletion and audit logging are out of scope.

## Licences

| What | Licence | File |
|---|---|---|
| Code (`src/`, `bench/`, `tests/`, `scripts/`) | Apache-2.0 | `LICENSE` |
| Data (`results/raw/`, `data/real_corpus_manifest.json`, `data/DATA_CARD.md`) | CC BY 4.0 | `LICENSE-DATA` |
| Text and figures (`paper/`, `results/figures/`, this README, `docs/`) | CC BY 4.0 | `LICENSE-TEXT` |

Natural Earth data are public domain; Census, USGS and NIST files are US Government works. All are downloaded, not redistributed. `bench/fetch_extended.py` refuses to download more than 1280 MiB or extract more than 1024 MiB. Dependency licences at the locked versions are listed in `docs/LICENSES.md`.
