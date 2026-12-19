import json
import os
import subprocess
import tempfile
import urllib.error
import urllib.request
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel, Field, ValidationError
from pypdf import PdfReader

from audit import record_audit_event
from auth import require_role, users
from document_findings import analyze_document_findings
from prompt_loader import load_prompt

router = APIRouter(prefix="/documents", tags=["documents"])
documents = users.database["documents"]
applications = users.database["applications"]

upload_directory = Path(os.getenv("UPLOAD_DIR", "/app/uploads"))
max_upload_size = 10 * 1024 * 1024
max_extracted_characters = 200_000
ocr_timeout_seconds = 300

ollama_url = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")
configured_document_types = [
    item.strip()
    for item in os.getenv(
        "DOCUMENT_TYPES",
        "academic_transcript,language_test_result",
    ).split(",")
    if item.strip()
]

FIELD_NAMES = (
    "student_name",
    "institution",
    "program",
    "award_status",
    "completion_date",
    "test_name",
    "test_date",
    "score",
    "valid_through",
)

FIELDS_BY_DOCUMENT_TYPE = {
    "academic_transcript": (
        "student_name",
        "institution",
        "program",
        "award_status",
        "completion_date",
    ),
    "language_test_result": (
        "student_name",
        "test_name",
        "test_date",
        "score",
        "valid_through",
    ),
}


class EvidenceQuote(BaseModel):
    field: str | None = None
    page_number: int | None = None
    quote: str = Field(min_length=1, max_length=250)


class ClassificationDraft(BaseModel):
    document_type: str
    explanation: str = Field(min_length=1, max_length=500)
    evidence: list[EvidenceQuote] = Field(default_factory=list, max_length=3)
    uncertain: bool = False


class ExtractedFields(BaseModel):
    student_name: str | None = None
    institution: str | None = None
    program: str | None = None
    award_status: str | None = None
    completion_date: str | None = None
    test_name: str | None = None
    test_date: str | None = None
    score: str | None = None
    valid_through: str | None = None


class FieldExtractionDraft(BaseModel):
    fields: ExtractedFields
    evidence: list[EvidenceQuote] = Field(default_factory=list, max_length=9)
    needs_review: list[str] = Field(default_factory=list, max_length=9)
    explanation: str = Field(min_length=1, max_length=500)
    uncertain: bool = False


class DocumentSummaryPoint(BaseModel):
    point: str = Field(min_length=1, max_length=300)
    page_number: int = Field(ge=1)
    quote: str = Field(min_length=1, max_length=250)


class DocumentSummaryDraft(BaseModel):
    points: list[DocumentSummaryPoint] = Field(default_factory=list, max_length=8)
    uncertain: bool = False


def read_pdf_pages(content: bytes) -> tuple[list[dict], str, int]:
    """Extract bounded text with page numbers from a PDF."""
    try:
        reader = PdfReader(BytesIO(content), strict=False)

        if reader.is_encrypted:
            return [], "encrypted", 0

        page_count = len(reader.pages)
        extracted_pages = []
        remaining_characters = max_extracted_characters
        page_extraction_failed = False
        text_was_truncated = False

        for page_number, page in enumerate(reader.pages, start=1):
            try:
                page_text = (page.extract_text() or "").strip()
            except Exception:  # noqa: BLE001 - skip malformed PDF pages
                page_extraction_failed = True
                continue

            if not page_text:
                continue

            if len(page_text) > remaining_characters:
                page_text = page_text[:remaining_characters]
                text_was_truncated = True

            if page_text:
                extracted_pages.append(
                    {
                        "page_number": page_number,
                        "text": page_text,
                    }
                )
                remaining_characters -= len(page_text)

            if remaining_characters <= 0:
                text_was_truncated = True
                break

        if text_was_truncated:
            return extracted_pages, "truncated", page_count
        if page_extraction_failed:
            return extracted_pages, "partial", page_count
        if len(extracted_pages) == page_count:
            return extracted_pages, "complete", page_count
        if extracted_pages:
            return extracted_pages, "partial", page_count
        return [], "no_text", page_count

    except Exception:  # noqa: BLE001 - return status for unreadable PDFs
        return [], "failed", 0


def extract_pdf_pages(content: bytes) -> tuple[list[dict], str]:
    """Extract text directly, then OCR pages that have no embedded text."""
    pages, status, _page_count = read_pdf_pages(content)

    if status in {"complete", "truncated", "encrypted", "failed"}:
        return pages, status

    try:
        with tempfile.TemporaryDirectory() as temp_directory:
            input_path = Path(temp_directory) / "input.pdf"
            output_path = Path(temp_directory) / "searchable.pdf"
            input_path.write_bytes(content)

            subprocess.run(
                [
                    "ocrmypdf",
                    "--skip-text",
                    "--deskew",
                    "--jobs",
                    "1",
                    "--tesseract-timeout",
                    "30",
                    str(input_path),
                    str(output_path),
                ],
                check=True,
                capture_output=True,
                text=True,
                timeout=ocr_timeout_seconds,
            )

            if not output_path.is_file():
                return pages, "ocr_failed"

            ocr_pages, ocr_status, _ = read_pdf_pages(output_path.read_bytes())

            if ocr_status == "complete":
                return ocr_pages, "complete"
            if ocr_pages:
                return ocr_pages, ocr_status
            return pages, "no_text"

    except FileNotFoundError:
        return pages, "ocr_unavailable"
    except subprocess.TimeoutExpired:
        return pages, "ocr_timeout"
    except subprocess.CalledProcessError:
        return pages, "ocr_failed"
    except Exception:  # noqa: BLE001 - return an OCR failure status
        return pages, "ocr_failed"


def call_ollama(prompt_name: str, payload: dict, response_model):
    """Call Ollama for a schema-constrained JSON response."""
    request_body = {
        "model": ollama_model,
        "stream": False,
        "format": response_model.model_json_schema(),
        "messages": [
            {
                "role": "system",
                "content": load_prompt(prompt_name),
            },
            {
                "role": "user",
                "content": json.dumps(payload, ensure_ascii=False),
            },
        ],
        "options": {
            "temperature": 0,
            "num_predict": 1000,
        },
    }

    request = urllib.request.Request(
        f"{ollama_url}/api/chat",
        data=json.dumps(request_body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=180) as response:
            result = json.loads(response.read().decode("utf-8"))

        return response_model.model_validate_json(result["message"]["content"])
    except (
        TimeoutError,
        urllib.error.URLError,
        json.JSONDecodeError,
        KeyError,
        ValidationError,
    ):
        return None


def valid_evidence(
    evidence: list[EvidenceQuote],
    pages: list[dict],
) -> list[EvidenceQuote]:
    """Keep verbatim quotes and infer a page only when the match is unique."""
    valid = []

    for item in evidence:
        quote = item.quote.strip()
        if not quote:
            continue

        candidates = pages
        if item.page_number is not None:
            candidates = [
                page
                for page in pages
                if page["page_number"] == item.page_number
            ]

        matches = [
            page
            for page in candidates
            if quote.casefold() in page["text"].casefold()
        ]

        if len(matches) == 1:
            valid.append(
                item.model_copy(
                    update={
                        "page_number": matches[0]["page_number"],
                        "quote": quote,
                    }
                )
            )

    return valid


def find_source_quote(value: str, page: dict) -> str | None:
    """Find a source excerpt while allowing PDF line breaks between words."""
    normalized_value = " ".join(value.casefold().split())
    if not normalized_value:
        return None

    lines = page["text"].splitlines()

    # Try short consecutive line groups so wrapped PDF text can still match.
    for start in range(len(lines)):
        for end in range(start, min(start + 5, len(lines))):
            quote = "\n".join(lines[start : end + 1]).strip()
            normalized_quote = " ".join(quote.casefold().split())

            if len(quote) <= 250 and normalized_value in normalized_quote:
                return quote

    return None


def classify_document(
    filename: str,
    pages: list[dict],
    extraction_status: str,
) -> dict:
    text = "\n".join(
        f"Page {page['page_number']}: {page['text']}"
        for page in pages
    )

    if not text.strip():
        return {
            "document_type": "unknown",
            "explanation": "No readable text is available for classification.",
            "evidence": [],
            "uncertain": True,
            "model": ollama_model,
        }

    draft = call_ollama(
        "document_classification_v1.txt",
        {
            "filename": filename,
            "extracted_text": text[:12000],
            "configured_document_types": configured_document_types,
            "response_schema": ClassificationDraft.model_json_schema(),
        },
        ClassificationDraft,
    )

    if draft is None:
        return {
            "document_type": "unknown",
            "explanation": (
                "Document classification is unavailable; reviewer attention is required."
            ),
            "evidence": [],
            "uncertain": True,
            "model": ollama_model,
        }

    evidence = valid_evidence(draft.evidence, pages)
    document_type = draft.document_type.strip()

    if document_type not in configured_document_types:
        document_type = "unknown"

    uncertain = (
        draft.uncertain
        or extraction_status != "complete"
        or document_type == "unknown"
        or not evidence
    )

    return {
        "document_type": document_type,
        "explanation": draft.explanation,
        "evidence": [item.model_dump() for item in evidence],
        "uncertain": uncertain,
        "model": ollama_model,
    }


def mark_conflicting_fields(result: dict | None, pages: list[dict]) -> dict | None:
    """Keep conflicting values for human review, including on older uploads."""
    if not result:
        return result
    # This projection only needs award and completion lines.
    text = "\n".join(
        line
        for page in pages
        for line in page.get("text", "").splitlines()
        if line.strip().casefold().startswith(
            ("award status", "completion date:", "expected completion date:", "registrar summary ")
        )
    )
    findings = analyze_document_findings([{"text": text}], datetime.now(UTC).date())
    conflict_fields = {
        "conflicting_award_status": "award_status",
        "conflicting_completion_dates": "completion_date",
    }
    fields_to_review = {
        conflict_fields[finding["code"]]
        for finding in findings
        if finding["code"] in conflict_fields
    }
    if not fields_to_review:
        return result
    fields = dict(result.get("fields") or {})
    for field in fields_to_review:
        fields[field] = None
    evidence = [
        item for item in result.get("evidence", [])
        if item.get("field") not in fields_to_review
    ]
    return {
        **result,
        "fields": fields,
        "evidence": evidence,
        "verified_evidence_count": len(evidence),
        "needs_review": sorted(set(result.get("needs_review", [])) | fields_to_review),
        "uncertain": True,
        "explanation": "Conflicting values were found. Review the extracted PDF text.",
    }


def extract_document_fields(
    filename: str,
    document_type: str,
    pages: list[dict],
    extraction_status: str,
) -> dict:
    text = "\n".join(
        f"Page {page['page_number']}: {page['text']}"
        for page in pages
    )

    if not text.strip():
        return {
            "fields": {name: None for name in FIELD_NAMES},
            "evidence": [],
            "model_evidence_count": 0,
            "verified_evidence_count": 0,
            "needs_review": list(FIELD_NAMES),
            "explanation": "No readable text is available for field extraction.",
            "uncertain": True,
            "model": ollama_model,
        }

    requested_fields = FIELDS_BY_DOCUMENT_TYPE.get(
        document_type,
        FIELD_NAMES,
    )

    draft = call_ollama(
        "field_extraction_v1.txt",
        {
            "filename": filename,
            "document_type": document_type,
            "extracted_text": text[:12000],
            "requested_fields": list(requested_fields),
            "response_schema": FieldExtractionDraft.model_json_schema(),
        },
        FieldExtractionDraft,
    )

    if draft is None:
        return {
            "fields": {name: None for name in FIELD_NAMES},
            "evidence": [],
            "model_evidence_count": 0,
            "verified_evidence_count": 0,
            "needs_review": list(requested_fields),
            "explanation": (
                "Field extraction is unavailable; reviewer attention is required."
            ),
            "uncertain": True,
            "model": ollama_model,
        }

    evidence_by_field = {
        item.field: item
        for item in valid_evidence(draft.evidence, pages)
        if item.field in requested_fields
    }
    fields = draft.fields.model_dump()
    needs_review = set(draft.needs_review)

    for field_name in requested_fields:
        value = fields[field_name]
        evidence_item = evidence_by_field.get(field_name)

        # If Ollama omitted a quote, find the value in the extracted PDF text.
        if value is not None and evidence_item is None:
            for page in pages:
                quote = find_source_quote(value, page)
                if quote is not None:
                    evidence_by_field[field_name] = EvidenceQuote(
                        field=field_name,
                        page_number=page["page_number"],
                        quote=quote,
                    )
                    evidence_item = evidence_by_field[field_name]
                    break

        if value is None or field_name in needs_review:
            fields[field_name] = None
            needs_review.add(field_name)
            continue

        if (
            evidence_item is None
            or " ".join(value.casefold().split())
            not in " ".join(evidence_item.quote.casefold().split())
        ):
            fields[field_name] = None
            needs_review.add(field_name)

    evidence = list(evidence_by_field.values())
    uncertain = (
        draft.uncertain
        or extraction_status != "complete"
        or bool(needs_review)
    )

    return mark_conflicting_fields({
        "fields": fields,
        "evidence": [item.model_dump() for item in evidence],
        "model_evidence_count": len(draft.evidence),
        "verified_evidence_count": len(evidence),
        "needs_review": sorted(needs_review),
        "explanation": draft.explanation,
        "uncertain": uncertain,
        "model": ollama_model,
    }, pages)


@router.post("", status_code=201)
async def upload_document(
    application_id: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    user: Annotated[dict, Depends(require_role("applicant"))],
):
    try:
        application_object_id = ObjectId(application_id)
    except InvalidId as exc:
        raise HTTPException(
            status_code=404,
            detail="Application not found",
        ) from exc

    application = applications.find_one(
        {
            "_id": application_object_id,
            "applicant_email": user["email"],
        }
    )
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")

    original_filename = (
        (file.filename or "document.pdf")
        .replace("\\", "/")
        .rsplit("/", 1)[-1]
    )

    if Path(original_filename).suffix.lower() != ".pdf":
        raise HTTPException(status_code=415, detail="Only PDF files are allowed")

    content = await file.read(max_upload_size + 1)

    if len(content) > max_upload_size:
        raise HTTPException(
            status_code=413,
            detail="File size must not exceed 10 MB",
        )

    if not content.startswith(b"%PDF-"):
        raise HTTPException(
            status_code=415,
            detail="The uploaded file is not a valid PDF",
        )

    extracted_pages, extraction_status = extract_pdf_pages(content)
    classification = classify_document(
        original_filename,
        extracted_pages,
        extraction_status,
    )
    field_extraction = extract_document_fields(
        original_filename,
        classification["document_type"],
        extracted_pages,
        extraction_status,
    )

    upload_directory.mkdir(parents=True, exist_ok=True)
    stored_filename = f"{uuid4().hex}.pdf"
    stored_path = upload_directory / stored_filename
    stored_path.write_bytes(content)
    uploaded_at = datetime.now(UTC)

    try:
        result = documents.insert_one(
            {
                "application_id": application_object_id,
                "original_filename": original_filename,
                "stored_filename": stored_filename,
                "size_bytes": len(content),
                "content_type": "application/pdf",
                "uploaded_by": user["email"],
                "uploaded_at": uploaded_at,
                "extracted_pages": extracted_pages,
                "extraction_status": extraction_status,
                "manual_review_required": (
                    extraction_status != "complete"
                    or classification["uncertain"]
                    or field_extraction["uncertain"]
                ),
                "document_classification": classification,
                "field_extraction": field_extraction,
            }
        )
    except Exception:
        stored_path.unlink(missing_ok=True)
        raise

    record_audit_event(
        actor_email=user["email"],
        event_type="document.uploaded",
        target_type="document",
        target_id=str(result.inserted_id),
        details={
            "application_id": application_id,
            "filename": original_filename,
            "size_bytes": len(content),
            "extraction_status": extraction_status,
            "classification_uncertain": classification["uncertain"],
            "field_extraction_uncertain": field_extraction["uncertain"],
        },
    )

    return {
        "id": str(result.inserted_id),
        "application_id": application_id,
        "filename": original_filename,
        "size_bytes": len(content),
        "uploaded_at": uploaded_at.isoformat(),
        "extraction_status": extraction_status,
        "manual_review_required": (
            extraction_status != "complete"
            or classification["uncertain"]
            or field_extraction["uncertain"]
        ),
        "extracted_pages_count": len(extracted_pages),
        "document_classification": classification,
        "field_extraction": field_extraction,
    }


@router.get("/{document_id}/file")
def view_document_file(
    document_id: str,
    user: Annotated[dict, Depends(require_role("reviewer"))],
):
    try:
        object_id = ObjectId(document_id)
    except InvalidId as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc

    document = documents.find_one({"_id": object_id})
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    stored_filename = document.get("stored_filename", "")
    if not stored_filename or Path(stored_filename).name != stored_filename:
        raise HTTPException(status_code=404, detail="Document not found")

    file_path = upload_directory / stored_filename
    if not file_path.is_file():
        raise HTTPException(status_code=404, detail="Document file not found")

    return FileResponse(
        path=file_path,
        media_type="application/pdf",
        filename=document["original_filename"],
    )


@router.post("/{document_id}/analysis")
def get_document_analysis(
    document_id: str,
    user: Annotated[dict, Depends(require_role("reviewer"))],
):
    """Return the stored extraction and AI analysis for reviewer inspection."""
    try:
        object_id = ObjectId(document_id)
    except InvalidId as exc:
        raise HTTPException(status_code=404, detail="Document not found") from exc

    document = documents.find_one({"_id": object_id})
    if not document:
        raise HTTPException(status_code=404, detail="Document not found")

    pages = document.get("extracted_pages", [])
    extraction_status = document.get("extraction_status", "unknown")
    summary_input_limit = 30_000
    remaining_characters = summary_input_limit
    summary_pages = []
    for page in pages:
        page_text = page.get("text", "")
        if remaining_characters <= 0:
            break
        summary_pages.append(
            {
                "page_number": page.get("page_number"),
                "text": page_text[:remaining_characters],
            }
        )
        remaining_characters -= len(page_text[:remaining_characters])

    input_truncated = (
        sum(len(page.get("text", "")) for page in pages)
        > summary_input_limit
    )
    summary = "No readable text was extracted, so an AI summary is unavailable."
    summary_points = []
    summary_uncertain = True

    if any(page.get("text", "").strip() for page in summary_pages):
        draft = call_ollama(
            "document_summary_v1.txt",
            {
                "filename": document.get("original_filename", "unknown"),
                "extraction_status": extraction_status,
                "input_truncated": input_truncated,
                "pages": summary_pages,
            },
            DocumentSummaryDraft,
        )
        if draft is not None:
            seen_quotes = set()
            seen_points = set()
            for point in draft.points:
                verified = valid_evidence(
                    [
                        EvidenceQuote(
                            page_number=point.page_number,
                            quote=point.quote,
                        )
                    ],
                    pages,
                )
                if verified:
                    quote_key = " ".join(verified[0].quote.casefold().split())
                    point_key = " ".join(point.point.casefold().split()).rstrip(".!?")
                    if quote_key in seen_quotes or point_key in seen_points:
                        continue
                    seen_quotes.add(quote_key)
                    seen_points.add(point_key)
                    summary_points.append(
                        {
                            "point": point.point,
                            "page_number": verified[0].page_number,
                            "quote": verified[0].quote,
                        }
                    )
            summary_uncertain = (
                draft.uncertain
                or extraction_status != "complete"
                or input_truncated
                or not summary_points
            )
            if summary_points:
                summary = " ".join(item["point"] for item in summary_points)
            else:
                summary = (
                    "The AI could not provide a summary with quotes verified "
                    "against the extracted PDF text. Review the extracted text below."
                )
        else:
            summary = (
                "The AI summary is unavailable. The extracted PDF text is still "
                "available below for review."
            )

    return {
        "id": str(document["_id"]),
        "filename": document.get("original_filename", "unknown"),
        "extraction_status": extraction_status,
        "manual_review_required": document.get("manual_review_required", True),
        "pages_with_text": len(pages),
        "summary": summary,
        "summary_points": summary_points,
        "summary_uncertain": summary_uncertain,
        "summary_input_truncated": input_truncated,
        "document_classification": document.get("document_classification"),
        "field_extraction": mark_conflicting_fields(document.get("field_extraction"), pages),
        "pages": pages,
    }
