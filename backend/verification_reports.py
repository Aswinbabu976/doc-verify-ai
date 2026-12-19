import json
import os
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Annotated, Literal

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError

from audit import record_audit_event
from auth import require_role, users
from document_findings import analyze_document_findings
from prompt_loader import load_prompt
from reference_sources import search_reference_chunks

router = APIRouter(prefix="/applications", tags=["verification reports"])

database = users.database
applications = database["applications"]
documents = database["documents"]
rules = database["verification_rule_versions"]
reports = database["verification_reports"]

ollama_url = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")
# The synthetic retrieval comparison found equal recall at k=2, 4 and 6.
# k=2 had the highest source precision on those five queries.
REFERENCE_TOP_K = 2


class ReportCheck(BaseModel):
    rule_key: str
    rule_version: int | None
    result: Literal["passed", "failed", "uncertain"]
    explanation: str = Field(min_length=1, max_length=500)
    document_evidence: list[Annotated[str, Field(max_length=250)]] = Field(
        default_factory=list,
        max_length=4,
    )
    reference_citations: list[int] = Field(default_factory=list, max_length=4)


class ReportDraft(BaseModel):
    recommendation: Literal["verified", "needs_review", "rejected"]
    summary: str = Field(min_length=1, max_length=500)
    checks: list[ReportCheck] = Field(min_length=1, max_length=10)
    limitations: list[Annotated[str, Field(max_length=300)]] = Field(
        default_factory=list,
        max_length=3,
    )


def calculate_confidence_score(
    checks: list[ReportCheck],
    document_evidence: list[dict],
) -> int:
    """Percentage of checks with a validated document quote.

    This measures quote coverage, not authenticity or the chance of approval.
    """
    if not checks:
        return 0
    supported = sum(bool(check.document_evidence) for check in checks)
    return round(supported / len(checks) * 100)


def get_rule_details(rule_snapshot: list[dict]) -> list[dict]:
    """Load the exact saved rule versions attached to this application."""
    result = []

    for snapshot in rule_snapshot:
        rule = rules.find_one(
            {
                "rule_key": snapshot["rule_key"],
                "version": snapshot["version"],
            }
        )
        if rule:
            result.append(
                {
                    "rule_key": rule["rule_key"],
                    "version": rule["version"],
                    "name": rule["name"],
                    "description": rule["description"],
                }
            )

    return result


def expected_document_type(rule_key: str) -> str | None:
    """Return the configured document type required by known rule families."""
    normalized_key = rule_key.casefold().replace("_", "-")
    if "transcript" in normalized_key:
        return "academic_transcript"
    if "language" in normalized_key and ("test" in normalized_key or "score" in normalized_key):
        return "language_test_result"
    return None


def document_type_mismatch(
    rule_details: list[dict],
    document_evidence: list[dict],
) -> tuple[list[dict], list[str]]:
    """Find saved rules whose required document type is not present."""
    mismatches = []
    detected_types = sorted(
        {
            item.get("document_type", "unknown")
            for item in document_evidence
        }
    )
    for rule in rule_details:
        required_type = expected_document_type(rule["rule_key"])
        if required_type and not any(
            item.get("document_type") == required_type
            for item in document_evidence
        ):
            mismatches.append({**rule, "expected_document_type": required_type})
    return mismatches, detected_types


def allowed_demo_source_ids(rule_details: list[dict]) -> set[str]:
    """Limit synthetic citations to demo sources that match the saved rules."""
    rule_text = " ".join(
        f"{rule.get('rule_key', '')} {rule.get('description', '')}"
        for rule in rule_details
    ).casefold()
    allowed = set()
    if "transcript" in rule_text:
        allowed.update({"DEMO-POLICY-001", "DEMO-TEMPLATE-001"})
    if "language" in rule_text or "test score" in rule_text:
        allowed.add("DEMO-LANGUAGE-001")
    if "grade" in rule_text:
        allowed.add("DEMO-GRADES-001")
    if "institution" in rule_text:
        allowed.add("DEMO-INSTITUTIONS-001")
    return allowed


def find_transcript_evidence(document_evidence: list[dict]) -> list[str]:
    """Find exact transcript-related lines, starting with the newest upload."""
    relevant_terms = (
        "not an official transcript",
        "student:",
        "student name:",
        "institution:",
        "program:",
        "completion date:",
    )
    evidence = []

    for document in reversed(document_evidence):
        for line in document["text"].splitlines():
            quote = line.strip()
            if (
                quote
                and len(quote) <= 250
                and any(term in quote.casefold() for term in relevant_terms)
                and quote not in evidence
            ):
                evidence.append(quote)

    return evidence[:2]


def call_ollama(prompt: str) -> ReportDraft:
    request_body = {
        "model": ollama_model,
        "stream": False,
        "format": ReportDraft.model_json_schema(),
        "messages": [
            {
                "role": "system",
                "content": load_prompt("verification_report_v1.txt"),
            },
            {"role": "user", "content": prompt},
        ],
        "options": {
            "temperature": 0,
            "num_predict": 1500,
        },
    }

    request = urllib.request.Request(
        f"{ollama_url}/api/chat",
        data=json.dumps(request_body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=600) as response:
            result = json.loads(response.read().decode("utf-8"))

        content = result["message"]["content"]
        return ReportDraft.model_validate_json(content)

    except (TimeoutError, urllib.error.URLError) as exc:
        raise HTTPException(
            status_code=503,
            detail="The local language model is unavailable. Check the Ollama service.",
        ) from exc
    except ValidationError as exc:
        issues = [
            {
                "field": ".".join(str(part) for part in error["loc"]),
                "message": error["msg"],
            }
            for error in exc.errors(include_input=False)
        ]
        raise HTTPException(
            status_code=502,
            detail={
                "message": "The model response did not match the report format.",
                "issues": issues,
            },
        ) from exc
    except json.JSONDecodeError as exc:
        raise HTTPException(
            status_code=502,
            detail="Ollama returned an invalid JSON response.",
        ) from exc
    except KeyError as exc:
        raise HTTPException(
            status_code=502,
            detail="The Ollama response did not contain message content.",
        ) from exc


@router.post("/{application_id}/verification-report")
def create_verification_report(
    application_id: str,
    reviewer: Annotated[dict, Depends(require_role("reviewer"))],
):
    try:
        object_id = ObjectId(application_id)
    except InvalidId as exc:
        raise HTTPException(status_code=404, detail="Application not found") from exc

    application = applications.find_one({"_id": object_id})
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")

    rule_snapshot = application.get("verification_rule_versions", [])
    rule_details = get_rule_details(rule_snapshot)

    if not rule_details:
        raise HTTPException(
            status_code=409,
            detail="This application has no available saved verification rules.",
        )

    document_records = list(
        documents.find({"application_id": object_id}).sort("uploaded_at", 1)
    )
    document_evidence = []

    for document in document_records:
        pages = document.get("extracted_pages", [])
        full_text = "\n".join(
            f"Page {page.get('page_number', '?')}: {page.get('text', '')}"
            for page in pages
        )
        report_text_limit = 30_000
        document_evidence.append(
            {
                "filename": document.get("original_filename", "unknown"),
                "extraction_status": document.get("extraction_status", "unknown"),
                "manual_review_required": document.get(
                    "manual_review_required", True
                ),
                "document_type": (
                    document.get("document_classification") or {}
                ).get("document_type", "unknown"),
                "classification_explanation": (
                    document.get("document_classification") or {}
                ).get("explanation", "No document type explanation is available."),
                "text_truncated": len(full_text) > report_text_limit,
                "text": full_text[:report_text_limit],
            }
        )

    if not document_records:
        raise HTTPException(
            status_code=409,
            detail="Upload a PDF before generating a verification report.",
        )

    generated_at = datetime.now(UTC)
    mismatched_rules, detected_types = document_type_mismatch(
        rule_details,
        document_evidence,
    )
    has_rule_mismatch = bool(mismatched_rules)
    findings = (
        []
        if has_rule_mismatch or any(
            item["text_truncated"] for item in document_evidence
        )
        else analyze_document_findings(document_evidence, generated_at.date())
    )

    search_query = ""
    if not has_rule_mismatch:
        search_query = " ".join(
            [rule.get("description", "") for rule in rule_details]
            + [item["text"][:1500] for item in document_evidence]
        ).strip()

    citations = []
    if search_query:
        try:
            citations = search_reference_chunks(search_query, limit=REFERENCE_TOP_K)
        except Exception as exc:
            raise HTTPException(
                status_code=503,
                detail="Could not retrieve reference material from Qdrant.",
            ) from exc

    extracted_text_for_synthetic_check = "\n".join(
        item["text"] for item in document_evidence
    ).casefold()
    synthetic_document = any(
        marker in extracted_text_for_synthetic_check
        for marker in (
            "synthetic evaluation document",
            "synthetic demo document",
            "not an official transcript",
        )
    )
    if synthetic_document:
        allowed_sources = allowed_demo_source_ids(rule_details)
        citations = [
            item
            for item in citations
            if (item.get("citation") or {}).get("source_id") in allowed_sources
        ]
    else:
        citations = [
            item
            for item in citations
            if not (item.get("citation") or {}).get("synthetic", False)
        ]

    prompt_data = {
        "application_id": application_id,
        "saved_rule_versions": rule_details,
        "documents": document_evidence,
        "reference_sources": [
            {
                "citation_number": index,
                "excerpt": citation["excerpt"],
                "citation": citation["citation"],
            }
            for index, citation in enumerate(citations)
        ],
        "document_text_truncated": any(
            item["text_truncated"] for item in document_evidence
        ),
    }

    has_readable_text = any(
        item["text"].strip() and item["extraction_status"] == "complete"
        for item in document_evidence
    )

    if has_rule_mismatch:
        detected_label = ", ".join(
            " ".join(part.capitalize() for part in item.split("_"))
            for item in detected_types
        ) or "unknown"
        expected_label = ", ".join(
            " ".join(part.capitalize() for part in item["expected_document_type"].split("_"))
            for item in mismatched_rules
        )
        draft = ReportDraft(
            recommendation="needs_review",
            summary=(
                f"The uploaded PDF appears to be {detected_label}, while this "
                f"application rule expects {expected_label}. The rule check was "
                "not applied to this document."
            ),
            checks=[
                ReportCheck(
                    rule_key=rule["rule_key"],
                    rule_version=rule["version"],
                    result="uncertain",
                    explanation=(
                        f"This rule expects an {rule['expected_document_type']} document. "
                        f"The uploaded document type was classified as "
                        f"{', '.join(detected_types) or 'unknown'}; no rule finding was made."
                    ),
                )
                for rule in mismatched_rules
            ]
            + [
                ReportCheck(
                    rule_key=rule["rule_key"],
                    rule_version=rule["version"],
                    result="uncertain",
                    explanation=(
                        "The selected rule was not applied because the uploaded "
                        "document type does not match the rule."
                    ),
                )
                for rule in rule_details
                if rule["rule_key"] not in {item["rule_key"] for item in mismatched_rules}
            ],
            limitations=[
                "No verification result was produced for a document type that does not match the saved rule.",
                "Synthetic demo references were excluded because they are not evidence from the uploaded PDF.",
            ],
        )
    elif not has_readable_text:
        draft = ReportDraft(
            recommendation="needs_review",
            summary=(
                "The document text could not be verified because no complete, "
                "readable text was extracted. A human reviewer must inspect the document."
            ),
            checks=[
                ReportCheck(
                    rule_key=rule["rule_key"],
                    rule_version=rule["version"],
                    result="uncertain",
                    explanation=(
                        "There is not enough complete extracted text to assess this rule."
                    ),
                )
                for rule in rule_details
            ],
            limitations=[
                "Document extraction was empty or incomplete; inspect the original file."
            ],
        )
    else:
        draft = call_ollama(json.dumps(prompt_data, ensure_ascii=False))

        extracted_text = "\n".join(
            item["text"] for item in document_evidence
        ).casefold()
        generated_checks = {check.rule_key: check for check in draft.checks}
        validated_checks = []

        synthetic_notice_present = (
            "not an official transcript" in extracted_text
            or "synthetic demo document" in extracted_text
        )

        demo_policy_citations = [
            index
            for index, citation in enumerate(citations)
            if (citation.get("citation") or {}).get("source_id")
            == "DEMO-POLICY-001"
        ][:4]

        for rule in rule_details:
            generated = generated_checks.get(rule["rule_key"])

            # A synthetic document cannot establish that a transcript is official.
            if (
                rule["rule_key"] == "transcript-required"
                and synthetic_notice_present
            ):
                validated_checks.append(
                    ReportCheck(
                        rule_key=rule["rule_key"],
                        rule_version=rule["version"],
                        result="uncertain",
                        explanation=(
                            "The document labels itself as a synthetic, non-official "
                            "transcript. A reviewer must verify the official document."
                        ),
                        document_evidence=find_transcript_evidence(document_evidence),
                        reference_citations=demo_policy_citations,
                    )
                )
                continue

            if rule["rule_key"] == "transcript-required":
                relevant_codes = {
                    "conflicting_completion_dates",
                    "conflicting_award_status",
                    "simulated_alteration_warning",
                }
                relevant_findings = [
                    finding
                    for finding in findings
                    if finding["code"] in relevant_codes
                ]

                if relevant_findings:
                    quotes = []
                    for finding in relevant_findings:
                        for quote in finding.get("document_evidence", []):
                            quote = quote.strip()
                            if (
                                quote
                                and len(quote) <= 250
                                and quote.casefold() in extracted_text
                                and quote not in quotes
                            ):
                                quotes.append(quote)

                    explanation = " ".join(
                        finding["explanation"] for finding in relevant_findings
                    )
                    validated_checks.append(
                        ReportCheck(
                            rule_key=rule["rule_key"],
                            rule_version=rule["version"],
                            result="uncertain",
                            explanation=(
                                explanation
                                + " A human reviewer must assess the evidence."
                            )[:500],
                            document_evidence=quotes[:4],
                        )
                    )
                    continue

            valid_quotes = []
            if generated and generated.rule_version == rule["version"]:
                valid_quotes = [
                    quote.strip()
                    for quote in generated.document_evidence
                    if quote.strip() and quote.strip().casefold() in extracted_text
                ]

            if generated and generated.rule_version == rule["version"] and valid_quotes:
                generated.document_evidence = valid_quotes
                generated.reference_citations = [
                    index
                    for index in generated.reference_citations
                    if 0 <= index < len(citations)
                ]
                validated_checks.append(generated)
            else:
                validated_checks.append(
                    ReportCheck(
                        rule_key=rule["rule_key"],
                        rule_version=rule["version"],
                        result="uncertain",
                        explanation=(
                            "No matching document quote was provided. "
                            "A reviewer must verify this rule manually."
                        ),
                    )
                )

        draft.checks = validated_checks

        if any(check.result == "uncertain" for check in validated_checks):
            draft.recommendation = "needs_review"

            if synthetic_notice_present:
                draft.summary = (
                    "The document is labeled as a synthetic, non-official transcript. "
                    "A human reviewer must verify an official document."
                )
                draft.limitations = (
                    draft.limitations
                    + [
                        "Synthetic test data cannot establish document authenticity."
                    ]
                )[:3]
            else:
                draft.summary = (
                    "At least one finding could not be verified with a matching "
                    "document quote. A human reviewer must assess the evidence."
                )

        if any(item["text_truncated"] for item in document_evidence):
            draft.recommendation = "needs_review"
            draft.summary = (
                "The uploaded PDF is longer than the text processed for this report. "
                "Review the extracted pages before relying on any automated result."
            )
            draft.limitations = (
                draft.limitations
                + [
                    "Only the first 30,000 extracted characters per PDF were included in verification."
                ]
            )[:3]

        if not citations and not synthetic_document:
            draft.limitations = (
                draft.limitations
                + [
                    "No approved non-synthetic reference source was available; synthetic demo sources were excluded."
                ]
            )[:3]

    if findings:
        finding_codes = ", ".join(finding["code"] for finding in findings)
        draft.recommendation = "needs_review"
        draft.summary = (
            f"Automated document checks require human review: {finding_codes}. "
            "A reviewer must assess the supporting evidence."
        )

    confidence_score = calculate_confidence_score(draft.checks, document_evidence)
    report = {
        "application_id": object_id,
        "recommendation": draft.recommendation,
        "summary": draft.summary,
        "checks": [check.model_dump() for check in draft.checks],
        "findings": findings,
        "limitations": draft.limitations,
        "confidence_score": confidence_score,
        "confidence_method": "document_quote_coverage_v1",
        "rule_versions": rule_snapshot,
        "citations": citations,
        "document_assessments": [
            {
                "filename": item["filename"],
                "extraction_status": item["extraction_status"],
                "document_type": item["document_type"],
                "classification_explanation": item["classification_explanation"],
                "text_truncated": item["text_truncated"],
            }
            for item in document_evidence
        ],
        "model": ollama_model,
        "generated_by": reviewer["email"],
        "generated_at": generated_at,
        "human_review_required": True,
    }

    result = reports.insert_one(report)
    report.pop("_id", None)

    record_audit_event(
        actor_email=reviewer["email"],
        event_type="verification_report.created",
        target_type="application",
        target_id=application_id,
        details={
            "report_id": str(result.inserted_id),
            "recommendation": draft.recommendation,
            "finding_codes": [finding["code"] for finding in findings],
            "model": ollama_model,
        },
    )

    report["id"] = str(result.inserted_id)
    report["application_id"] = application_id
    report["generated_at"] = generated_at.isoformat()
    return report


