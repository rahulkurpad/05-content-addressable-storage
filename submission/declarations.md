# Declarations

Items marked **Author to confirm** are statements only the author can verify. The assistant that prepared this file cannot.

**Originality and prior publication.** The manuscript reports original work. It has not been published and, to the knowledge recorded in this repository, is not under review elsewhere. A copy of the pre-revision manuscript is in this repository's history as an unreviewed preprint. **Author to confirm** it was not posted to a public server (for example arXiv) or submitted elsewhere, and check the target venue's rules on preprints under double-blind review.

**Authorship.** One author, Rahul Kurpad. No AI system is an author. AI-assisted content is disclosed in the manuscript's Acknowledgments and in `ai_disclosure.md`.

**Funding.** None received for this work. **Author to confirm.**

**Competing interests.** The work is personal, independent research. **Author to confirm** that no employer or other party has a claim on the work, or on the use of the author's time and equipment, and that any approval the author's employment terms require has been obtained. The repository's commit history contains a change that removed employer-related wording from the personal studies, but this file makes no statement about the author's employment terms.

**Data and materials.** Synthetic corpora are generated from integer seeds. Real corpora are downloaded from their publishers and are not redistributed:

- Natural Earth vector data: public domain (https://www.naturalearthdata.com/about/terms-of-use/). Files pinned by commit and SHA-256 in `data/real_corpus_manifest.json`.
- US Census Bureau cartographic boundary files: a US Government work, for which US copyright protection is not available (17 U.S.C. 105). No separate Census licence text was located during this work, so the author should confirm the terms on the Census site. Files pinned by SHA-256 in `data/census_corpus_manifest.json`.
- USGS 3DEP 1 arc-second DEM versions and lidar point-cloud tiles: US Government works (17 U.S.C. 105). The per-file USGS metadata state no access constraints, ask for acknowledgement of the originating agencies and require anyone who modifies the data to describe the modifications; the manuscript cites USGS as the source and modifies no file. The usgs.gov copyright page returned HTTP 403 when checked, so the author should confirm the terms there. Files pinned by URL, size and SHA-256 in `data/extended_corpus_manifest.json`.
- NIST MBE PMI CAD test models: NIST states that data created by NIST employees are subject to 17 U.S.C. 105 and generally not subject to copyright in the United States. Whether every file in the archives was created by NIST employees was not checked; the author should confirm before redistributing anything derived from them. Archives and every member pinned by SHA-256 in `data/extended_corpus_manifest.json`.

No personal data, human subjects or animals are involved. No credentials or secrets are stored in the repository.

**Licences.** Code Apache-2.0 (`LICENSE`). Data, text and figures CC BY 4.0 (`LICENSE-DATA`, `LICENSE-TEXT`). The venue may require the author to grant IEEE copyright or a licence on acceptance, which would apply to the manuscript text and not to the code or data.

**Ethics of the security experiments.** The leakage and authorization experiments run only against the author's own prototype in-process on the author's machine, with synthetic data. No external service was probed.

**Double-blind compliance.** `manuscript_anonymous.pdf` and `supplement.pdf` contain no author name, e-mail, ORCID or repository URL, and their PDF metadata carries no author field. `scripts/scan_submission.py` checks this. The anonymized artifact must be prepared without the git history, which contains the author's name and e-mail (see `checklist.md`).

**Reproducibility.** `scripts/reproduce.sh` regenerates tables, figures, number macros and the PDF. Every timing and leakage experiment was rerun from a clean committed tree on a quiet shared host, not a dedicated machine (see manuscript Section "Reproducibility and Availability"). Timing results are indicative only.
