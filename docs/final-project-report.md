# DocVerify AI — Final Project Report

Draft for review. Individual contributions and the recorded video link must be confirmed before submission.

## 1. Introduction

DocVerify AI is a student project that helps reviewers examine submitted PDF documents. Applicants submit documents, the system extracts text and prepares evidence-based findings, and a reviewer records the final decision. The system is a decision-support prototype. It cannot establish authenticity or replace institutional verification.

## 2. Requirements

The applicant must be able to register, sign in, create an application and upload a PDF up to 10 MB. Reviewers must be able to open the queue, preview documents, inspect extracted text and evidence, generate a report, request additional documents and record a reason for a decision. Administrators manage roles, versioned rules and reference indexing.

The prototype also needs role-based access, traceable audit events, repeatable tests, local deployment and clear handling of missing or conflicting evidence. Development and evaluation use fictional documents.

## 3. Design and architecture

The React/Vite interface calls a FastAPI backend. MongoDB stores users, application records, document metadata, rule versions, reports and audit records. Uploaded files are stored in a Docker volume. Ollama runs the local language model. Qdrant stores embeddings and reference chunks for retrieval. The backend checks roles before protected operations.

The reviewer workflow separates document reading from verification. PDF extraction works page by page and can use OCR for scanned content. The system presents extracted text and evidence so reviewers can inspect the source. Verification evaluates configured rules and relevant references. A document-type mismatch, missing evidence or conflicting fields should be escalated for review.

The README contains the system, data relationship and AI/RAG diagrams. MongoDB relationships are application-level references, not enforced relational foreign keys.

## 4. Implementation

The frontend provides applicant and reviewer workflows. The backend validates uploads, checks authorization, saves metadata and records audit events. Rule versions are saved with applications so a later report can refer to the selected versions. The report includes findings, evidence and reference citations for human review.

Reference Markdown files are split into chunks and indexed in Qdrant. Search embeds a query and retrieves matching chunks. The project includes synthetic reference material for testing; it is not an official policy source. Reference indexing requires an administrator.

## 5. AI integration

The local Ollama model classifies documents, extracts requested fields and produces a document summary. Extracted values and evidence are checked against document text where supported. The report combines model-assisted analysis with deterministic document findings. Conflicting completion dates, conflicting award statuses and an explicit synthetic alteration marker trigger review in the test fixtures.

The reference retrieval setting was compared at top-k 2, 4 and 6. The selected top-k 2 reduced irrelevant source retrieval in the small test set. Prompt versions were fixed during this comparison, so it does not demonstrate a prompt-version improvement.

## 6. Evaluation and testing

The synthetic dataset contains five PDFs: valid, invalid, expired, inconsistent and manipulated. Classification accuracy was 5/5 (100%). Field exact-match accuracy was 14/23 (60.87%), with precision 1.00, recall 0.54 and F1 0.70. PDF text capture was 100% of expected values. Deterministic findings achieved precision, recall and F1 of 1.00 on five expected findings. These findings do not measure language-model verification accuracy.

Retrieval hit rate, recall and MRR were 1.00 for all three settings across five queries. Source precision was 0.6250 for k=2, 0.3125 for k=4 and 0.2273 for k=6. Source precision counts distinct source IDs. The sample is too small to establish general performance.

Average local AI processing time was 99.3637 seconds per document. An illustrative electricity-only cost was USD 0.00055202 per document using assumed 100 W power and USD 0.20/kWh. Actual power, hardware, idle time, OCR and hosting costs were not measured.

The post-validation field text-presence proxy found 0 unsupported values out of 15 returned values. It cannot detect incorrect field assignment or unsupported prose. A raw-summary generation attempt stalled, so general summary hallucination rate remains unmeasured. Quote coverage measures matching evidence and does not measure authenticity.

The recorded Phase 4 run passed 20 backend tests and one Chromium end-to-end test. CI runs lint, frontend build, backend tests, synthetic evaluation, browser tests and Docker builds. The browser test uses deterministic test substitutes for AI and retrieval and therefore does not measure model quality. See the Phase 4 report and saved JSON results for details.

Usability notes identify confusion between document evidence and reference sources. The report presentation was improved to separate evidence and explain review findings. The session notes are in docs/usability-testing.md. Confirm the notes against the actual sessions before final submission.

## 7. Ethics, limitations and reflection

Human reviewers retain responsibility for decisions. Extracted text and matching quotes cannot prove a document is authentic. A model can miss fields, misunderstand a layout or produce unsupported prose. Synthetic markers are controlled test signals and cannot detect real-world fraud.

Use fictional documents for demonstrations. Real deployments would require a lawful basis for processing, retention and deletion policies, access controls, secure storage, encryption, consent where appropriate and independent evaluation for bias. The local Compose configuration is intended for development. It is not production hardened.

The evaluation showed why extraction, evidence matching and verification need separate measures. Small synthetic tests are useful for regression checks and provide limited evidence about real documents. Further work should include diverse layouts, scanned documents, measured operating costs, broader retrieval queries and manually annotated summary claims.

## 8. Individual contributions

Author listed in the repository: Aswin Babu. Confirm the actual work completed and add any other contributors before submission.

| Contributor | Confirmed contributions |
|---|---|
| Aswin Babu | To be confirmed |

## 9. References and deliverables

- Repository and final setup guide: https://github.com/Aswinbabu976/doc-verify-ai
- Passing Phase 4 browser and backend CI: https://github.com/Aswinbabu976/doc-verify-ai/actions/runs/50499592518
- Passing merged main CI: https://github.com/Aswinbabu976/doc-verify-ai/actions/runs/50500213158
- Evaluation source and results: docs/phase-4-evaluation.md and docs/evaluation-results/
- Usability notes: docs/usability-testing.md
- Recorded presentation: link pending recording and upload.
