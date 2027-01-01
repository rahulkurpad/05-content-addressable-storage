Rahul Kurpad
Independent researcher
rahul.kurpad@gmail.com
ORCID 0009-0007-1478-9881

To the Program Committee Co-Chairs, IEEE MSST research track

Subject: Submission of "Content-Addressable Storage for Engineering and Geospatial Files: Chunking, Storage Layout and Cross-Tenant Leakage in a Single-Node Prototype"

I submit the attached full paper for the research track. It is a measurement study of a single-node content-addressable store with two layouts, one file per chunk and append-only pack files. It asks four questions: how much content-defined chunking saves over fixed-size chunks at the same realized chunk size, how much manifests and block rounding take back in each layout, which edits create or remove the saving, and what global deduplication reveals to another tenant.

Main results:

- On six seeded synthetic corpora, size-matched content-defined chunkers store clearly fewer bytes than fixed chunks.
- On five public real corpora at matched realized chunk size, the gain is large on a USGS elevation-raster version history, moderate on Natural Earth vector releases, small on Census and NIST CAD files and zero on lidar tiles and ZIP archives.
- With one file per chunk and 4 KiB blocks, the smaller real-corpus gains reverse; in the packed layout they do not, so the reversal is a layout cost.
- With global deduplication, ingest timing identifies whether another tenant stored an object. Rewriting known chunks and a randomized threshold reverse the sign of that signal (AUC 0.41 and 0.36, present objects slower) but leave a direction-neutral attack strength, max(AUC, 1 - AUC), of 0.59 and 0.64 against 0.99 unmitigated; the threshold fails against a second colluding tenant (0.87), and tenant scoping showed no detectable signal. Packing narrows the timing gap without closing it and makes constant-work ingest cost storage.
- With several local processes sharing one store, packed ingest scaled to four writers and then fell as lock waits grew, racing duplicate appends raised stored bytes by up to a quarter, background tenants did not hide the unmitigated timing signal, and every valid simulated failure (process kills, truncated packs, lost WAL frames) recovered without returning wrong bytes. This is one host, not a distributed or power-loss evaluation.

The paper is not a big-data evaluation. The evidence is one shared machine and about 2.8 GiB of real files, and the Scope and Limitations section says what that does and does not support. I chose MSST because deduplication, archival storage and storage security are listed topics and because the work is a measurement and experience study.

Format and policies:

- The manuscript is in IEEE conference format. A double-blind version and a separate supplement are attached.
- The work is original, has not been published, and is not under review elsewhere (see the declarations file).
- AI use is disclosed in the Acknowledgments, as the IEEE policy requires. An AI coding assistant wrote or revised much of the code and a first draft of the text under my direction. I am aware that the MSST call asks that LLMs not be used to generate significant quantities of text; the disclosure states what was done, and I accept the committee's judgment on whether the submission is eligible.
- Code, scripts, raw results and corpus manifests are available as an anonymized artifact for review and will be public after review. Third-party data are downloaded from their publishers and not redistributed.

Sincerely,
Rahul Kurpad
