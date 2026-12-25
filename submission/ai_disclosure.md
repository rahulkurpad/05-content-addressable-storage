# AI-assistance disclosure

This file is the long form of the Acknowledgments paragraph in the manuscript. IEEE policy ("Guidelines for Artificial Intelligence (AI)-Generated Content", IEEE Author Center, checked 2026-12-24) requires that AI-generated content, including text, figures, images and code, be disclosed in the Acknowledgments section; that the AI system be identified; and that the sections using AI-generated content be identified with a brief explanation of the level of use. Editing and grammar assistance is outside the intent of the policy, and disclosure is recommended for it.

## System

Kiro, an agentic AI coding assistant. The underlying model was selected dynamically and varied during the work. Model identifiers and versions were not recorded, and I do not claim otherwise.

## What it did

| Material | Level of AI use |
|---|---|
| Prototype source code (`src/casx/`) | Generated and revised by the assistant under direction |
| Tests (`tests/`) | Generated and revised by the assistant |
| Benchmark, analysis and statistics scripts (`bench/`) | Generated and revised by the assistant; these scripts produce every table, figure and number in the manuscript |
| Reproduction, provenance, reference-check and submission scripts (`scripts/`) | Generated and revised by the assistant |
| Manuscript text: all sections, including abstract, related work, method, results, discussion, scope and limitations | Drafted and revised by the assistant, then edited by the author |
| Bibliography and reference-verification log | Entries and checks prepared by the assistant against Crossref, OpenAlex, publisher and standards pages; metadata verified in the log |
| Figures | Produced by plotting scripts (matplotlib) from the released raw data. No generative image model was used |
| Submission documents (cover letter, declarations, checklist, statements) | Drafted by the assistant, to be reviewed and signed by the author |

The revision that added the packed layout and the USGS and NIST corpora was done the same way: the assistant wrote the layout code, fetch scripts, experiments, analysis and the revised text under the author's direction.

## What the author did

The author defined the research questions and experiment designs, directed and reviewed the work, and takes responsibility for the content. The assistant is not an author.

## Needs the author's confirmation before submission

The assistant cannot verify the following statements, which the manuscript makes in the author's voice. The author must confirm each is true or change the wording:

1. The author reviewed the generated code and text.
2. The author checked reported numbers against the generated artifacts.
3. The author edited the AI-drafted text.

## Venue-specific note

The MSST 2026 call states that LLMs should not be used to generate significant quantities of text or to generate graphs. For MSST, the author should rewrite the text in their own words or obtain the program chairs' agreement first. See `venue.md`.
