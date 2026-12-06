import os
import subprocess
import tempfile
from datetime import UTC, datetime
from io import BytesIO
from pathlib import Path
from typing import Annotated
from uuid import uuid4

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, File, Form, HTTPException, UploadFile
from fastapi.responses import FileResponse
from pypdf import PdfReader

from audit import record_audit_event
from auth import require_role, users

router = APIRouter(prefix="/documents", tags=["documents"])
documents = users.database["documents"]
applications = users.database["applications"]

upload_directory = Path(os.getenv("UPLOAD_DIR", "/app/uploads"))
max_upload_size = 10 * 1024 * 1024
max_extracted_characters = 200_000
ocr_timeout_seconds = 300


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


@router.post("", status_code=201)
async def upload_document(
    application_id: Annotated[str, Form()],
    file: Annotated[UploadFile, File()],
    user: Annotated[dict, Depends(require_role("applicant"))],
):
    try:
        application_object_id = ObjectId(application_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Application not found")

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
                "manual_review_required": extraction_status != "complete",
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
        },
    )

    return {
        "id": str(result.inserted_id),
        "application_id": application_id,
        "filename": original_filename,
        "size_bytes": len(content),
        "uploaded_at": uploaded_at.isoformat(),
        "extraction_status": extraction_status,
        "manual_review_required": extraction_status != "complete",
        "extracted_pages_count": len(extracted_pages),
    }


@router.get("/{document_id}/file")
def view_document_file(
    document_id: str,
    user: Annotated[dict, Depends(require_role("reviewer"))],
):
    try:
        object_id = ObjectId(document_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Document not found")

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