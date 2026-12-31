# DocVerify AI

AI-assisted PDF document verification with a human reviewer. This student prototype extracts document text, checks configured rules and retrieves reference excerpts to support a review. It does not establish authenticity or make final decisions.

## Deliverables

- [Final project report](docs/DocVerifyAI-Final-Project-Report.pdf)
- [Phase 4 evaluation report](docs/DocVerifyAI-Phase4-Evaluation-Testing-Report.pdf)
- [Evaluation results and methods](docs/phase-4-evaluation.md)
- **Video presentation** —- [Watch the DocVerify AI Final Presentation] https://mediadesignhochschule-my.sharepoint.com/:v:/g/personal/asbabu_stud_mediadesign_de/IQBs3gkU8euUSpsUJzkRIac1AWXVTonnjHNruuId5kxPoRs?nav=eyJyZWZlcnJhbEluZm8iOnsicmVmZXJyYWxBcHAiOiJPbmVEcml2ZUZvckJ1c2luZXNzIiwicmVmZXJyYWxBcHBQbGF0Zm9ybSI6IldlYiIsInJlZmVycmFsTW9kZSI6InZpZXciLCJyZWZlcnJhbFZpZXciOiJNeUZpbGVzTGlua0NvcHkifX0&e=f3mhOv
- [Presentation outline](docs/video-presentation-script.md)

Repository: [DocVerify AI](https://github.com/Aswinbabu976/doc-verify-ai) · [CI runs](https://github.com/Aswinbabu976/doc-verify-ai/actions/workflows/ci.yml)

## Roles and workflow

Applicants register, create an application and upload a PDF up to 10 MB. Reviewers load the application, preview or read the PDF, generate a verification report and request documents or record a decision with a reason. Administrators manage roles, versioned rules and reference indexing.

Use fictional documents for development. Text extraction, model output and matching quotes cannot establish authenticity. A human reviewer must assess the evidence.

## System architecture

```mermaid
flowchart LR
  U[Applicant / reviewer / admin] --> UI[React + Vite]
  UI --> API[FastAPI]
  API --> DB[(MongoDB)]
  API --> Files[(PDF upload volume)]
  API --> OCR[PDF extraction / OCR]
  OCR --> Files
  API --> LLM[Ollama local model]
  API --> Q[(Qdrant reference chunks)]
```

## Data relationships

MongoDB stores documents with logical references. The diagram shows application-level relationships, which MongoDB does not enforce as foreign keys.

```mermaid
erDiagram
  USERS ||--o{ APPLICATIONS : "applicant email"
  APPLICATIONS ||--o{ DOCUMENTS : "application ID"
  APPLICATIONS ||--o{ VERIFICATION_REPORTS : "application ID"
  USERS ||--o{ AUDIT_EVENTS : "actor email"
  APPLICATIONS }o--o{ RULE_VERSIONS : "saved rule versions"
  APPLICATIONS {
    object id
    string applicant_email
    string status
  }
  DOCUMENTS {
    object id
    object application_id
    string filename
  }
  VERIFICATION_REPORTS {
    object id
    object application_id
    string recommendation
  }
  RULE_VERSIONS {
    string rule_key
    int version
  }
  USERS {
    string email
    string role
  }
  AUDIT_EVENTS {
    string actor_email
    string event_type
  }
```

## AI and retrieval architecture

```mermaid
flowchart TD
  P[Uploaded PDF] --> X[Page text / OCR]
  X --> C[Ollama classification and field extraction]
  X --> S[Document summary with evidence]
  R[Reference Markdown] --> K[Chunk and embed]
  K --> Q[(Qdrant)]
  C --> T[Configured rule and search query]
  T --> B[Embed query]
  B --> Q
  Q --> E[Relevant reference excerpts]
  C --> V[Verification checks]
  E --> V
  X --> V
  V --> H[Report with evidence]
  H --> D[Human reviewer decision]
```

The report uses a top-k reference search. The Phase 4 comparison selected k=2 on five synthetic queries. Missing, conflicting or mismatched evidence should trigger human review. Demo references are fictional and are not official requirements.

## API

Start the application and open [Swagger UI](http://localhost:8000/docs) for request schemas and interactive examples. The [OpenAPI schema](http://localhost:8000/openapi.json) is also available.

| Method and path | Purpose |
|---|---|
| `GET /health` | Service health |
| `POST /auth/register`, `POST /auth/login` | Register and obtain a bearer token |
| `GET /auth/me` | Current account and role |
| `POST /applications`, `GET /applications/mine` | Create and list own applications |
| `POST /documents` | Upload a PDF with application ID |
| `GET /applications/reviewer/queue` | Reviewer queue |
| `GET /applications/{application_id}/documents` | List application documents |
| `GET /documents/{document_id}/file` | Preview an authorized PDF |
| `POST /documents/{document_id}/analysis` | Read and analyze a PDF |
| `POST /applications/{application_id}/verification-report` | Generate a review report |
| `POST /applications/{application_id}/request-documents`, `PATCH /applications/{application_id}/status` | Request documents or record a decision |
| `GET /admin/users`, `PATCH /admin/users/{user_id}/role` | Admin role management |
| `GET /admin/rules`, `POST /admin/rules` | Manage verification rules |
| `POST /reference-sources/reindex`, `POST /reference-sources/search` | Index and search reference chunks |
| `GET /admin/audit` | Audit history |

Protected endpoints require `Authorization: Bearer <token>`. Role checks are enforced by the backend. Swagger contains the full endpoint list.

## Local setup

Install Docker Desktop and Git. From the repository root run

```powershell
docker compose up --build -d
docker compose exec ollama ollama pull qwen2.5:1.5b
docker compose ps
```

Open [the frontend](http://localhost:5173), [Swagger](http://localhost:8000/docs) or the [health endpoint](http://localhost:8000/health). The [Qdrant dashboard](http://localhost:6333/dashboard) is available locally.

Register test accounts in the frontend. New accounts start as applicants. Use an authorized administrator to assign reviewer and administrator roles. For a fresh local database, an operator with Docker access can open the MongoDB shell and promote an already registered test account.

```powershell
docker compose exec mongodb mongosh docverify
```

In the MongoDB shell, replace the example email with the registered test account email, then exit.

```javascript
db.users.updateOne({email: "admin@example.test"}, {$set: {role: "admin"}})
exit
```

This local bootstrap bypasses the application's audit trail. Sign in as the admin and use `POST /reference-sources/reindex` in Swagger with the bearer token to index the included demo references. Assign a reviewer role through `PATCH /admin/users/{user_id}/role`. Create an active verification rule with `POST /admin/rules`, such as a fictional transcript-required rule, before creating the demo application. Applications retain the rule versions active at creation. Use separate applicant and reviewer accounts for the demo. The initial reference indexing may download the embedding model and require internet access.

For example, submit this demo rule in Swagger after authorizing with the admin token. Use an effective date at or before the application creation time.

```json
{
  "rule_key": "transcript-required",
  "name": "Transcript required",
  "description": "Review the transcript for the student name, institution, program and completion date.",
  "effective_from": "2026-01-01T00:00:00Z",
  "active": true
}
```

Check logs with `docker compose logs backend ollama qdrant`. Stop with `docker compose down`. Named volumes retain data. Avoid `down -v` unless you intend to delete local data.

## Deployment and security

Compose is a local development deployment with services bound to loopback. For a hosted deployment, configure a persistent strong `JWT_SECRET`, TLS, restricted CORS, authenticated private databases and model access, encrypted storage, backups, retention policies and monitoring. Review dependencies and obtain approval for any real personal data. The default configuration is not production hardened.

For a local demonstration deployment, build and start with `docker compose up --build -d`, pull the model, initialize the demo accounts, rules and references as above, and check `docker compose ps` and `http://localhost:8000/health`. Verify an applicant upload and reviewer report in the frontend. Keep the named volumes when restarting. A hosted deployment also needs a reachable API URL in the frontend build and a matching backend CORS allowlist. The repository does not provision a public hosting environment.

## Testing and CI/CD

GitHub Actions runs on pull requests to main and pushes to main. It installs dependencies, lints and builds the frontend, lints and tests the backend with MongoDB, evaluates synthetic PDFs, runs Chromium browser tests and builds Docker images. The browser test uses deterministic AI and retrieval substitutes. No production deployment is configured.

Run backend tests from `backend` after installing `requirements-dev.txt` and starting MongoDB. Run frontend checks from `frontend`.

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
python evaluate_dataset.py
```

```powershell
npm ci
npm run lint
npm run build
npx playwright install chromium
npm run test:e2e -- --project=chromium
```

Browser tests need a separate MongoDB database ending in `_e2e`. See [the Phase 4 report](docs/phase-4-evaluation.md) for evaluation commands, results and limitations. Model evaluation requires Ollama and retrieval evaluation requires indexed Qdrant references.

The [passing main-branch CI run](https://github.com/Aswinbabu976/doc-verify-ai/actions/runs/50500213158) records the automated checks for the merged Phase 4 implementation.

## Repository layout

- `frontend/` — React interface and browser tests
- `backend/` — FastAPI, extraction, prompts, reference material and evaluation scripts
- `docs/` — reports, evaluation results and usability notes
- `personas/`, `scenarios/`, `user-stories/` — project discovery and requirements
- `.github/workflows/` — CI workflow

Project backlog: [DocVerify AI Backlog](https://github.com/users/Aswinbabu976/projects/2/views/1?layout=board).

## Author

Aswin Babu · MIT 5.2 Senior IT Project Retake
