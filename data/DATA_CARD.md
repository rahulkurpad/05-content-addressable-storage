# Data card: synthetic corpora and public real corpora

**Synthetic corpora.** Fully synthetic. Produced by `src/casx/datagen.py` (generator version 2) from integer seeds. No third-party data is used, so there is no upstream license. The generator code is Apache-2.0 (`LICENSE`). Generated corpora are not committed; the results derived from them (`results/raw/`) are CC BY 4.0 (`LICENSE-DATA`). Dependency licences are in `docs/LICENSES.md`. Version 2 draws the exact-copy decision, edit type and edit seed for every derived file regardless of `p_exact`, so corpora at different `p_exact` share their random stream.

**Real corpus (Natural Earth releases).** Six release tags (v4.1.0, v5.0.0, v5.0.1, v5.1.0, v5.1.1, v5.1.2) of the Natural Earth vector repository (`github.com/nvkelso/natural-earth-vector`), six 1:10m layers each (roads, populated places, admin-1 states/provinces, admin-0 countries, railroads, rivers and lake centerlines), `.shp`, `.dbf` and `.shx` files, 108 files and about 1.2 GiB. Natural Earth data are in the public domain (https://www.naturalearthdata.com/about/terms-of-use/). The files are not committed. `data/real_corpus_manifest.json` pins the commit, path, size and SHA-256 of every file; `python bench/fetch_real.py` downloads and verifies them. This is a real version history (releases revise geometry and attributes) but it is vector data in uncompressed shapefile form, a single source, and not engineering or point-cloud data. All inputs are synthetic or public-domain data.

**US Census Bureau cartographic boundary files.** See `data/census_corpus_manifest.json` and `bench/fetch_census.py`: states and counties (500k), 2018 to 2023, as published ZIP files and as extracted members. US Government work (17 U.S.C. 105); no Census-authored licence text was located.

**Extended real corpora (raster, point cloud, engineering).** Added to answer the review point that the earlier real data were vector files only. All are US Government works and are downloaded, not redistributed. `data/extended_corpus_manifest.json` pins the URL, size and SHA-256 of every file (plus the S3 ETag and Last-Modified time for the USGS DEM files, and the size and SHA-256 of every ZIP member for the NIST archives); `python bench/fetch_extended.py` downloads and verifies them and stops on any mismatch. The script refuses to download more than 1280 MiB or extract more than 1024 MiB.

| Corpus | Source | Content | Licence |
|---|---|---|---|
| `real_usgs_dem` | USGS 3DEP via The National Map (`prd-tnm.s3.amazonaws.com/StagedProducts/Elevation/1/TIFF/historical/`) | Every historical version of two 1x1-degree 1 arc-second DEM tiles (n38w123, n40w106) as published: compressed, tiled GeoTIFF. A real version history of the same raster | US Government work (17 U.S.C. 105); the file metadata state no access constraints and ask for acknowledgement of USGS and a description of any modification. The USGS copyright page returned HTTP 403 when re-checked |
| `real_usgs_lpc` | USGS 3DEP lidar point clouds (`rockyweb.usgs.gov`, project CA_SanFrancisco_B23) | Three LAZ tiles as published (compressed point clouds, no version history) | As for the DEM files |
| `real_nist_cad_zip`, `real_nist_cad_ext` | NIST MBE PMI CAD test models (`www.nist.gov/document/...`: PMI STEP files, FTC/CTC, STC, HTC, MTC assembly) | Five ZIP archives as published, and their members extracted: STEP AP203/AP242 exports of the same test parts from several CAD systems, native CAD files and PDF drawings | NIST-developed data are not subject to US copyright (17 U.S.C. 105); per-model provenance was not checked |

What these corpora are not: the DEM files are internally compressed, so chunk-level sharing between versions survives only where whole compressed tiles are unchanged; the LAZ tiles are compressed and are separate tiles, not versions; the CAD archive members are exports of the same parts by different systems, not an edit history. None of them is a proprietary engineering archive.

**Purpose.** Compare no-deduplication, whole-object, fixed-size and content-defined chunking on layouts typical of engineering and geospatial files, with controlled duplicate and edit structure.

**File classes (layout imitation only, not format-conformant).**

| Class | Layout |
|---|---|
| pointcloud | 227-byte header + 20-byte little-endian point records on a jittered grid over synthetic terrain |
| raster | 64-byte header + 256x256 uint16 tiles of synthetic terrain with low-bit noise |
| mesh | 80-byte header + count + 50-byte binary triangles from a synthetic height field |
| archive | USTAR tar of random-binary and numeric-CSV members with fixed metadata |
| binary | uniformly random bytes (incompressible control, no internal redundancy) |

**Corpus structure (per seed).** 16 base files (4 pointcloud, 3 raster, 3 mesh, 4 archive, 2 binary) and 48 derived files (3 per base). Each derived file is an exact copy with probability `p_exact` (default 0.2); otherwise one of seven edits: `inplace` (8 random overwrites totalling ~0.1% of bytes), `insert` (1001 random bytes mid-file), `delete` (1001 bytes removed), `append` (1% random tail), `header` (first 200 bytes replaced), `reorder` (100003-byte blocks permuted), `transform` (every 16th byte XOR 0x5A). Derived files are ingested after all bases in a seeded random order.

**Sizes.** Default scale 0.5 gives about 47 MiB logical per seed (64 files). Exact byte counts and SHA-256 of every file are in `results/raw/datasets.json`.

**Known limits.** Synthetic terrain is smoother and more regular than real survey data; real files are often compressed internally (e.g., LAZ, compressed GeoTIFF), which defeats chunk-level deduplication, and the extended corpora measure how much. Synthetic results are layout-level evidence, not a prediction for any particular real archive.

**Regeneration.** `python bench/gen_data.py --seeds 6 --scale 0.5` is deterministic; the generated files are not committed (see `.gitignore`). Outputs of `--quick` runs go to a scratch directory.
