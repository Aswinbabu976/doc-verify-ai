# DocVerify AI — 12-minute presentation outline

Record a screen and voice presentation using fictional test documents. Check that the recording shows no passwords, tokens or personal data. Upload the finished video to your institution-approved platform and add its accessible link to the README and final report.

## 0:00–1:15 | Problem and vision

Introduce DocVerify AI. Explain how reviewing PDFs manually can be time-consuming and how evidence-backed assistance helps reviewers inspect information. State that the reviewer makes the final decision.

## 1:15–5:45 | Live demonstration

1. Sign in as a test applicant, create an application and upload a fictional valid transcript PDF.
2. Sign in as a reviewer in a separate browser session. Open the queue, load the documents and preview the PDF.
3. Select Read PDF with AI. Show extracted text, classification and evidence.
4. Generate the verification report. Explain the findings and distinguish document evidence from synthetic reference sources.
5. Record a human decision with a reason. Show a separate inconsistent fixture if time permits and explain why it needs review.

Prepare test accounts and index demo references before recording. Local model responses may take time. If you edit out waiting, identify the edit.

## 5:45–7:45 | Architecture and CI/CD

Show the README diagrams. Explain React, FastAPI, MongoDB, the PDF volume, Ollama and Qdrant. Walk through chunking, retrieval, evidence checks and human review. Show the GitHub Actions workflow and a passing run. Explain that browser tests use deterministic AI substitutes.

## 7:45–9:45 | Evaluation and configuration

Show the Phase 4 evaluation report. Explain the five-document sample, 100% classification and 60.87% field exact match. Distinguish deterministic findings from model performance. Compare k=2, 4 and 6, including source precision 0.6250, 0.3125 and 0.2273. Explain why k=2 was selected and why the small sample limits the conclusion.

## 9:45–11:00 | Lessons and ethics

Discuss the usability notes and improvements using only feedback you actually collected. Explain limitations in OCR, unsupported summaries and authenticity checks. Describe privacy safeguards and human oversight.

## 11:00–12:00 | Future work and contributions

State your actual individual contributions. Describe future work such as broader datasets, more scanned PDFs, measured operating costs and production security. Close with the repository and report links.
