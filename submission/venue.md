# Venue choice

## Primary: IEEE MSST (International Conference on Massive Storage Systems and Technology), research track

Basis (read from the MSST 2026 call for papers, https://www.msstconference.org/2026/research-cfp.html, fetched 2026-12-24):

- Listed topics include deduplication and compression, archival and backup storage, security and privacy of storage, and application- and workload-specific storage. The study covers all four.
- Short papers are 4 to 6 pages and full papers up to 14 pages, both excluding references. The manuscript is a full paper in IEEE conference format and is well under the limit.
- Review is double-blind and submission is through EasyChair. `manuscript_anonymous.pdf` is built for that.
- No abstract word limit is stated in the 2026 call (re-read 2026-12-24) or visible on its public EasyChair page, so no venue limit could be verified. The abstract was shortened from 290 to about 200 words, and is now about 220 after the direction-neutral leakage measure was added. Re-check the 2027 call and the EasyChair submission form.
- Formatting follows the standard IEEE conference proceedings format (US Letter), which the manuscript uses (`IEEEtran`, `conference` option).
- Re-read 2026-12-30 with `curl`: the 2026 call still states the 4-6 and 14-page limits excluding references, double-blind review, EasyChair, the IEEE conference format in US Letter, and the AI policy quoted below; `https://www.msstconference.org/2027/research-cfp.html` returned HTTP 404 and the home page text no longer mentions 2027. On 2026-12-24 MSST 2027 had been announced for the week of May 17-21, 2027. **The 2027 call for papers was not yet published when this was checked.** The 2026 research-track deadline was April 2026, so a 2027 deadline in about April 2027 is plausible but unconfirmed. Re-check the site before submitting.

Fit and risk:

- MSST accepts experience and measurement papers, and the paper is scoped as one. A reviewer may still find one machine and at most 1.2 GiB small for a conference named for massive storage. Section "Scope and Limitations" says so directly.
- **AI policy conflict to resolve before submitting.** The 2026 call says any LLM use must be disclosed, that LLMs may be used for editing or translation, and that they should not be used to generate significant quantities of text or to generate graphs. The manuscript text was drafted largely by an AI assistant (disclosed in the Acknowledgments). The author must rewrite the prose in their own words, or confirm with the PC chairs (the call names msst26@easychair.org for 2026; use the 2027 contact), before submitting to MSST. Figures come from plotting scripts, not from a generative model, and the disclosure says so.

## Fallback: IEEE Access

Basis (https://ieeeaccess.ieee.org/, fetched 2026-12-24): a multidisciplinary, online-only, gold open-access journal supported by article processing charges, advertising rapid peer review and 4 to 6 weeks from submission to publication.

- Fit: accepts original technical work across IEEE fields of interest, so a reproducible measurement study with a released artifact is in scope. It does not require novelty of the kind a top-tier systems venue does.
- Cost: an article processing charge applies. The amount was not checked here. Confirm it on the IEEE Access site before choosing this route.
- Format: IEEE Access uses its own LaTeX template, which is not bundled here. The content moves over unchanged. Use the named manuscript (single-blind) and the same disclosure, which the IEEE policy requires in the Acknowledgments for any venue.

## Venues considered and not chosen

- IEEE Transactions on Big Data: the evidence is a single node and at most 1.2 GiB, so a big-data claim would not be supported.
- A top-tier journal (for example, a storage or systems transactions): the study proposes no new technique, so contribution would be judged mainly on measurement depth.

## Multiple-submission rule

IEEE requires original work not under consideration elsewhere (IEEE submission and peer review policies, https://journals.ieeeauthorcenter.ieee.org/become-an-ieee-journal-author/publishing-ethics/guidelines-and-policies/submission-and-peer-review-policies/). Submit to one venue at a time. Posting the arXiv-style preprint or the repository publicly while under double-blind review can breach the venue's anonymity rules, so check the 2027 call before releasing either.
