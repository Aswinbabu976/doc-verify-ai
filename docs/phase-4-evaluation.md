# DocVerify AI — Phase 4 Evaluation & Testing Report

## Scope

The system supports human reviewers using PDF extraction, local Ollama AI and Qdrant reference retrieval. The evaluation uses synthetic data only. It does not establish document authenticity or eligibility.

## Dataset

`DOCVERIFY-SYNTHETIC-EVAL-001` v1.0 contains five fictional PDFs, one each for valid, invalid, expired, inconsistent and manipulated documents. The fixed date for expiry checks is 2026-12-01. The manipulated case uses an explicit simulated warning marker. Five additional queries have expected reference source IDs.

## Software tests

The local run passed 20 backend tests and one Chromium end-to-end test. Unit and API integration tests cover authentication, role access, upload validation, PDF extraction, field grounding, conflicts and report evidence. The browser test exercises registration, sign-in, application creation, PDF upload, reviewer sign-in, document loading, AI reading, report generation and a final reviewer decision. It uses a separate `_e2e` MongoDB database and test-only deterministic substitutes for Ollama and Qdrant. Real model and retrieval quality are measured separately. GitHub Actions runs lint, builds, backend tests, synthetic evaluation, the browser test and Docker builds.

## AI and document results

The saved local `qwen2.5:1.5b` run measured classification accuracy 100% (5/5), field exact-match accuracy 60.87% (14/23), field precision 1.00, recall 0.54 and F1 0.70. Average AI processing time was 99.3637 seconds per document. The evaluator's exact-match treatment of conflicting multi-value fields requires a single unambiguous value.

PDF text capture was 100% of expected values. Deterministic verification findings had precision, recall and F1 of 1.00, with 5 true positives, 0 false positives and 0 false negatives. These findings are rule-based checks, not a measure of LLM verification accuracy.

### Hallucination and grounding

The post-validation field-value text-presence proxy found 0 unsupported values among 15 returned non-null values (0%). The score checks whether each value occurs in its source PDF. It cannot detect incorrect field assignment, contradictory values or unsupported prose. Application filtering can remove unsupported values before scoring. A separate raw-summary generation attempt stalled on local Ollama, so a general free-text hallucination rate remains unmeasured. The `evaluate_grounding.py generate` and `score` commands support subsequent manual claim annotation. Report unclear and unreviewed claims separately.

### Cost scenario

An illustrative electricity-only estimate uses 99.3637 AI seconds, assumed system power of 100 W and an assumed tariff of USD 0.20/kWh. Estimated electricity cost is USD 0.00055202 per document. Power and tariff were not measured. Hardware, idle time, OCR and hosting costs are excluded. Replace assumptions with measured local values for a real estimate.

## RAG configuration comparison

| Top-k | Query hit rate | Source precision | Source recall | MRR |
|---|---:|---:|---:|---:|
| 2 | 100% | 0.6250 | 1.0000 | 1.0000 |
| 4 | 100% | 0.3125 | 1.0000 | 1.0000 |
| 6 | 100% | 0.2273 | 1.0000 | 1.0000 |

The report now uses top-k 2, previously 4. In this sample, source precision rose from 0.3125 to 0.6250 while hit rate, recall and MRR remained unchanged. Source precision counts distinct retrieved source IDs. This small sample does not establish the best setting for other queries or generated answer quality. Prompt versions remain fixed for this comparison.

## Usability and improvements

The existing usability notes describe three participants and difficulties distinguishing document evidence from references, followed by clearer presentation and retesting. The person who conducted the sessions must confirm that these entries reflect actual observations before PH4-05 is closed. Suggested follow-up work includes clearer application identification.

Changes include quote deduplication, conflict handling, evidence display, document-type mismatch messages, regression tests and the selected retrieval setting. The report's quote coverage is a matching-quote measure, not authenticity confidence. The browser test checks the workflow with deterministic AI substitutes. It does not measure model quality.

## Reproduction

Run the backend tests with `python -m pytest` from `backend`. From `frontend`, install Chromium with `npx playwright install chromium` and run `npm run test:e2e -- --project=chromium`. Python dependencies and a MongoDB database ending in `_e2e` are required. Set `E2E_MONGODB_URL` to override the default. The test server refuses other database names.

Run `python evaluate_dataset.py --ai` and `python evaluate_retrieval.py --top-k 2` from the backend with Ollama and Qdrant available. Repeat retrieval with 4 and 6. Save the JSON outputs. Run `python evaluate_grounding.py score-fields PATH_TO_AI_JSON` and `python estimate_inference_cost.py --evaluation PATH_TO_AI_JSON --watts 100 --price-per-kwh 0.20 --currency USD` to reproduce the proxy and cost scenario.

Measured JSON results are in `docs/evaluation-results/`. The repository is [DocVerify AI](https://github.com/Aswinbabu976/doc-verify-ai) and the [CI workflow](https://github.com/Aswinbabu976/doc-verify-ai/actions/workflows/ci.yml) contains the passing runs. The [passing Phase 4 browser and backend run](https://github.com/Aswinbabu976/doc-verify-ai/actions/runs/50499592518) covers these code changes.

## Limitations

Five synthetic documents and five retrieval queries form a smoke test. The results do not cover broad layouts, real tampering, production sources or real-world eligibility. OCR quality, raw summary hallucinations and full operating cost need further measurement. Human review remains necessary.
