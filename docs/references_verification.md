# Reference verification log

Checked 2026-12-23 and 2026-12-24. `python scripts/verify_dois.py --online` now parses `paper/references.bib` and, for every DOI entry, compares title, first author, year (within one year) and first page with Crossref (DataCite for arXiv DOIs), and checks that every cited key exists and every entry is cited. Entries without a DOI are verified by hand and listed below. "Crossref" = `https://api.crossref.org/works/<DOI>` (raw lookup of the final DOI list in `docs/crossref_lookup.json`, produced by `scripts/verify_dois.py`). "Publisher page" = the venue or standards body page fetched directly.

| Key | Source checked | Result |
|---|---|---|
| merkle1987 | Crossref 10.1007/3-540-48184-2_32 | Title, author, pages 369-378 match. Registered year is 1988 (LNCS volume year); the conference is CRYPTO '87. LNCS volume number not shown by Crossref, so omitted. |
| quinlan2002 | USENIX FAST 2002 abstract page | Authors and title match. Page numbers not verified, omitted. |
| zhu2008 | USENIX FAST 2008 paper page | Authors and title match. Pages not verified, omitted. |
| muthitacharoen2001 (LBFS) | Crossref 10.1145/502034.502052; paper text from the authors' public PDF | Authors, venue (18th ACM SOSP), pages 174-187 match. Text confirms Rabin-fingerprint break-points. |
| muthitacharoen2002 (Ivy) | USENIX OSDI '02 paper page | Dropped from the bibliography in revision 2 (no longer cited). Earlier note: venue is OSDI 2002, pp. 31-44, not SOSP 2001. |
| bhagwat2009 | Crossref 10.1109/MASCOT.2009.5366623 | Authors, title, pages 1-9 match. Abstract not retrievable; only the title is relied on. |
| xia2016fastcdc | USENIX ATC '16 presentation page | Authors, title match; claims used (Gear-based, cut-point skipping, normalized chunking) are in the abstract there. |
| xia2020 | Crossref 10.1109/TPDS.2020.2984632 | Nine authors, vol. 31 no. 9, pp. 2017-2031 match. |
| xia2016survey | Crossref 10.1109/JPROC.2016.2571298 | Nine authors, vol. 104 no. 9, pp. 1681-1710 match. |
| xia2014ddelta | Crossref 10.1016/j.peva.2014.07.016 | Six authors, vol. 79, pp. 258-272 match. Attribution of the Gear hash to this work follows the FastCDC paper's description. |
| meyer2012 | Crossref 10.1145/2078861.2078864 (with abstract) | Vol. 7 no. 4, 857 desktops, 3/4 and 87% figures quoted from the abstract. |
| harnik2010 | Crossref search; abstract via OpenAlex (2026-12-24) | **Revision 2:** the manuscript now describes this paper from its own abstract (cross-user deduplication has serious privacy implications; simple mechanisms can enable it while greatly reducing leakage risk), not from Armknecht et al. **Earlier correction:** DOI 10.1109/MSP.2010.90 (first guess) resolves to a different article; correct DOI is 10.1109/MSP.2010.187, vol. 8 no. 6, pp. 40-47.  The randomized-threshold mitigation is not attributed to it. |
| bellare2013 | Crossref 10.1007/978-3-642-38348-9_18 | Authors, pages 296-312 match. Only the title is relied on. |
| stevens2017 | Crossref search | **Correction:** DOI 10.1007/978-3-319-63688-4_19 returned 404; correct DOI is 10.1007/978-3-319-63688-7_19, pp. 570-596, five authors. |
| fips1804, fips202 | Crossref 10.6028/NIST.FIPS.180-4 / .202 | Registered, year 2015, NIST. |
| sp800131a | Crossref 10.6028/NIST.SP.800-131Ar2 | Barker & Roginsky, March 2019. Crossref also registers 10.6028/NIST.SP.800-131Ar3 (2026) and CSRC lists a Rev. 3 page; Rev. 3 was not read, and the paper says so. |
| nistsha1 | nist.gov news page | States SHA-1 should be phased out by 2030-12-31 in favour of SHA-2 and SHA-3. |
| benet2014 | arXiv abs/1407.3561 | Title and abstract match. |
| gitobjects, githash | git-scm.com pages | Quoted statements present. |
| ocidescriptor | github.com/opencontainers/image-spec descriptor.md | Digest/verification statements present. |
| gregoriadis2024 | arXiv API id 2409.06066 | Title, four authors and 2024-09-09 date match. Preprint; only title and subject are relied on. |
| ni2019rapidcdc | Crossref 10.1145/3357223.3362731 | Title, authors (Ni, Jiang), SoCC 2019, pp. 220-232 match. Title only is relied on. |
| udayashankar2024seqcdc | Crossref 10.1145/3652892.3700766 | Title, three authors, 25th Middleware Conference, pp. 292-298 match. Title only is relied on. |
| udayashankar2025vectorcdc | USENIX FAST '25 presentation page (citation meta tags) | Title, three authors, FAST 2025, pp. 513-522 match. Title only is relied on. |
| armknecht2017 | Crossref 10.1145/3052973.3053019; abstract at eprint.iacr.org/2016/977 | Title, five authors, AsiaCCS 2017, pp. 266-274 match. Statements used (formal definitions of deduplication strategies, bound on the leakage/efficiency trade-off, summary of Harnik et al.) are in the ePrint abstract. |
| restic | restic doc/design.rst (raw GitHub, fetched 2026-12-23) | States that restic uses Rabin fingerprints for content-defined chunking with a per-repository irreducible polynomial. |
| gitpackfiles | git-scm.com Pro Git "Git Internals - Packfiles" (fetched 2026-12-24) | States that Git occasionally packs loose objects into a single binary file called a packfile to save space. restic design.rst (re-fetched 2026-12-24) "Pack Format": pack files hold one or more blobs followed by a header at the end of the file. |
| usgsdem, usgslpc | Per-file FGDC metadata on prd-tnm.s3.amazonaws.com (USGS_1_n38w123_20250826.xml, USGS_LPC_CA_SanFrancisco_B23_05250255.xml), fetched 2026-12-24 | Titles "USGS 1 Arc Second n38w123 20250826" and "USGS Lidar Point Cloud CA_SanFrancisco_B23 05250255"; access constraints "None"; use constraints ask for acknowledgement of the originating agencies and a description of any modification. The usgs.gov copyright page returned HTTP 403 to the fetch. |
| nistpmi | nist.gov page title "Download Free CAD Models, STEP Files, and Test Results", fetched 2026-12-24; NIST copyright statement page ("Data/works created by NIST employees ... are subject to 17 U.S.C. §105 and generally are not subject to copyright protection within the United States") | Per-model authorship not checked. |
| ogccog | docs.ogc.org/is/21-026 | Page title "OGC Cloud Optimized GeoTIFF Standard". |
| zarrv3 | zarr-specs.readthedocs.io v3 core | Page title "Zarr core specification". |
| naturalearth | naturalearthdata.com terms of use | States the data are in the public domain. |

| broder1993 | Crossref 10.1007/978-1-4613-9323-8_11 | Author, title, Sequences II, pp. 143-152, 1993 match. Cited as the source of Rabin-fingerprint applications. |
| halevi2011 | Crossref 10.1145/2046707.2046765; abstract via OpenAlex | Four authors, CCS 2011, pp. 491-500 match. Statement used (a client knowing only a file's hash can claim ownership and download it; proofs of ownership) is in the abstract. |
| shin2017 | Crossref 10.1145/3017428 | Three authors, ACM Computing Surveys 49(4), 2017 match. Cited as a survey. |
| meister2012 | Crossref 10.1109/SC.2012.14; abstract via OpenAlex | Six authors, SC 2012 pp. 1-11 match. Only the topic (deduplication in HPC storage systems) is relied on. |
| fawcett2006 | Crossref 10.1016/j.patrec.2005.10.010 | Pattern Recognition Letters 27(8), pp. 861-874 match. Cited for the AUC. |
| phipson2010 | Crossref 10.2202/1544-6115.1585 | Stat. Appl. Genet. Mol. Biol. 9(1), 2010 match. Cited for the add-one permutation p-value. |
| censuscb | census.gov cartographic boundary page (200 OK, 2026-12-24) | Page exists. No Census-authored licence or copyright text was found on the pages fetched; the manuscript relies on 17 U.S.C. 105 and says so. |

Not cited because no primary source could be verified in this session: Rabin (1981), Harvard technical report TR-15-81 (the early brief's entry); LBFS is cited for Rabin-fingerprint chunking instead.
Mulazzani et al. (USENIX Security 2011, Dropbox deduplication attack) was considered for the side-channel paragraph and omitted: no publisher page with a verifiable abstract was reached in this session.
IEEE AI-content policy and MSST 2026 call for papers were read from the IEEE Author Center and msstconference.org on 2026-12-24; see `submission/venue.md`.
