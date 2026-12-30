# DocVerify AI architecture

The [README](../README.md) contains the current system, data relationship and AI/RAG diagrams, API guide and local setup instructions.

## Components

- React and Vite provide the applicant, reviewer and administrator interface.
- FastAPI authenticates users, enforces roles, handles applications and documents, and records audit events.
- MongoDB stores account data, application records, document metadata, rule versions, reports and audit events. References between records are managed by the application.
- A Docker volume holds uploaded PDFs. Text extraction uses PDF parsing and OCR where needed.
- Ollama runs the configured local language model for classification, extraction and summaries.
- Qdrant stores embedded reference chunks. Reference search provides excerpts for evidence-based reports.

## Review flow

1. The applicant creates an application and uploads a PDF.
2. The backend validates the upload and extracts text.
3. The reviewer inspects the document and its extracted evidence.
4. The report checks saved rule versions against document evidence and relevant references.
5. The reviewer records the final decision or requests additional documents.

The model cannot establish document authenticity. Synthetic demo sources are not official policy. Missing or conflicting evidence requires human attention.

## Delivery

Docker Compose runs the local services. GitHub Actions checks pull requests and pushes to main with linting, builds, backend tests, synthetic evaluation, browser tests and Docker builds. The browser test uses deterministic substitutes for AI and retrieval. Production deployment requires additional security and operational controls.
