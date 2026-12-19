"""Test-only application adapter. Never run against a production database."""

import json
import os
import tempfile
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

from fastapi.middleware.cors import CORSMiddleware

import documents
import verification_reports
from auth import password_hash, users
from main import app

if os.getenv("DOCVERIFY_E2E") != "1" or not urlparse(
    os.getenv("MONGODB_URL", "")
).path.endswith("_e2e"):
    raise RuntimeError("E2E server requires DOCVERIFY_E2E=1 and a database ending in _e2e")

app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:15173", "http://127.0.0.1:15173"],
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


def fixture_model(prompt_name, payload, response_model):
    """Deterministic substitute for Ollama; only the synthetic valid fixture is used."""
    text = "\n".join(page["text"] for page in payload.get("pages", []))
    lines = text.splitlines()
    if not lines:
        lines = [payload.get("extracted_text", "")]
    joined = "\n".join(lines) + "\n" + payload.get("extracted_text", "")
    if response_model is documents.ClassificationDraft:
        return documents.ClassificationDraft(
            document_type="academic_transcript", explanation="Synthetic transcript fixture.",
            evidence=[documents.EvidenceQuote(page_number=1, quote="Document type: Academic transcript")],
        )
    if response_model is documents.FieldExtractionDraft:
        values = {"student_name": "Riley Example", "institution": "Example University",
                  "program": "Sample Computing Program", "award_status": "Completed",
                  "completion_date": "2025-06-30"}
        labels = {"student_name": "Student name", "institution": "Institution", "program": "Program",
                  "award_status": "Award status", "completion_date": "Completion date"}
        evidence = [documents.EvidenceQuote(field=key, page_number=1, quote=f"{labels[key]}: {value}")
                    for key, value in values.items() if value in joined]
        return documents.FieldExtractionDraft(fields=documents.ExtractedFields(**values), evidence=evidence,
                                              explanation="Synthetic fixture values.")
    if response_model is documents.DocumentSummaryDraft:
        return documents.DocumentSummaryDraft(points=[documents.DocumentSummaryPoint(
            point="The document lists Riley Example.", page_number=1, quote="Student name: Riley Example"
        )])
    raise ValueError(f"Unexpected test prompt {prompt_name}")


def fixture_report(prompt):
    payload = json.loads(prompt)
    checks = [verification_reports.ReportCheck(
        rule_key=rule["rule_key"], rule_version=rule["version"], result="uncertain",
        explanation="Synthetic fixture requires human review.",
        document_evidence=["Student name: Riley Example"], reference_citations=[0],
    ) for rule in payload["saved_rule_versions"]]
    return verification_reports.ReportDraft(recommendation="needs_review", summary="Human review required.",
                                             checks=checks, limitations=["Test fixture only."])


def fixture_references(query, limit):
    return [{"chunk_id": "test-policy", "score": 1.0, "excerpt": "Synthetic demo policy.",
             "citation": {"source_id": "DEMO-POLICY-001", "title": "Synthetic demo policy",
                          "version": "1", "path": "test", "section": "test", "synthetic": True}}][:limit]


documents.call_ollama = fixture_model
temporary_uploads = tempfile.TemporaryDirectory(prefix="docverify-e2e-")
documents.upload_directory = Path(temporary_uploads.name)
verification_reports.call_ollama = fixture_report
verification_reports.search_reference_chunks = fixture_references

# Idempotent setup in the isolated E2E database. The test registers its applicant through the UI.
users.update_one({"email": "reviewer@example.test"}, {"$set": {
    "email": "reviewer@example.test", "password_hash": password_hash.hash("reviewer-test-password"),
    "role": "reviewer", "created_at": datetime.now(UTC), "role_history": [],
}}, upsert=True)
users.database["verification_rule_versions"].update_one(
    {"rule_key": "transcript-required", "version": 1}, {"$set": {
        "rule_key": "transcript-required", "version": 1, "name": "Transcript required",
        "description": "A transcript is required for this synthetic test.", "active": True,
        "effective_from": datetime(2020, 1, 1, tzinfo=UTC),
        "created_at": datetime(2020, 1, 1, tzinfo=UTC), "created_by": "e2e@example.test",
    }}, upsert=True,
)
