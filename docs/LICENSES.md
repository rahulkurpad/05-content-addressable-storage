# Licences

| What | Licence | File |
|---|---|---|
| Source code (`src/`, `bench/`, `tests/`, `scripts/`) | Apache-2.0 | `LICENSE` |
| Data (`results/raw/`, `data/real_corpus_manifest.json`, `data/DATA_CARD.md`) | CC BY 4.0 | `LICENSE-DATA` |
| Manuscript text and figures (`paper/`, `results/figures/`, `README.md`, `docs/`) | CC BY 4.0 | `LICENSE-TEXT` |

The synthetic corpora are generated from integer seeds and are not committed. They carry no third-party content.

## Third-party data

Natural Earth vector data are in the public domain (https://www.naturalearthdata.com/about/terms-of-use/). The files are downloaded by `bench/fetch_real.py` from commit-pinned URLs and are not redistributed in this directory. Only paths, sizes and SHA-256 sums are committed.

## Dependencies

Declared in `requirements.in` and pinned with hashes in `requirements.lock`. The licences below are the ones declared in the package metadata at the locked versions. Nothing listed here is copied into this directory.

| Package | Locked version | Declared licence |
|---|---|---|
| numpy | 2.5.5 | BSD-3-Clause (the wheel also bundles components under 0BSD, MIT, Zlib and CC0-1.0) |
| matplotlib | 3.11.2 | Matplotlib licence (PSF-based) |
| pytest | 9.2.0 | MIT |
| contourpy | 1.4.0 | BSD-3-Clause |
| cycler | 0.12.1 | BSD-3-Clause |
| fonttools | 4.69.1 | MIT |
| iniconfig | 2.3.1 | MIT |
| kiwisolver | 1.5.1 | BSD-3-Clause (Kiwi terms) |
| packaging | 26.4 | Apache-2.0 or BSD-2-Clause |
| pillow | 13.0.0 | MIT-CMU |
| pluggy | 1.7.0 | MIT |
| Pygments | 2.21.1 | BSD-2-Clause |
| pyparsing | 3.3.4 | MIT |
| python-dateutil | 4.0.0 | BSD-3-Clause |
| tzdata | 2026.6 | Apache-2.0 |

The library uses the Python 3.13 standard library (Python Software Foundation licence) and the SQLite library linked into it (public domain). The PDF is built with Tectonic 0.17.0 (MIT) and the IEEEtran class (LaTeX Project Public License); neither is redistributed here.
