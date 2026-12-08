import json
import os
import re
import urllib.error
import urllib.request
from datetime import UTC, datetime
from typing import Annotated, Literal

from bson import ObjectId
from bson.errors import InvalidId
from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field, ValidationError
from pymongo import ASCENDING, DESCENDING

from audit import record_audit_event
from auth import require_role, users
from prompt_loader import load_prompt
from reference_sources import search_reference_chunks
from verification_rules import get_active_rule_snapshot

router = APIRouter(prefix="/applications", tags=["applications"])
applications = users.database["applications"]
documents = users.database["documents"]

ollama_url = os.getenv("OLLAMA_URL", "http://ollama:11434").rstrip("/")
ollama_model = os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b")


class StatusUpdate(BaseModel):
    status: Literal[
        "under_review",
        "additional_documents_requested",
        "approved",
        "rejected",
    ]
    reason: str | None = Field(default=None, max_length=1000)


class DocumentsRequest(BaseModel):
    message: str = Field(min_length=1, max_length=1000)


class ApplicationQuestion(BaseModel):
    question: str = Field(min_length=3, max_length=500)


class QuestionDraft(BaseModel):
    answer: str = Field(min_length=1, max_length=1500)
    application_evidence: list[str] = Field(default_factory=list, max_length=5)
    document_evidence: list[str] = Field(default_factory=list, max_length=5)
    reference_citations: list[int] = Field(default_factory=list, max_length=4)


def find_student_name_answer(question: str, documents_context: list[dict]):
    """Answer simple student-name questions from an exact extracted document line.

    Small local models sometimes omit evidence fields even when the answer is
    plainly present. For this factual lookup, use the extracted line directly
    and return it as auditable evidence instead of turning it into an unknown.
    """
    question_lower = question.casefold()
    if "student" not in question_lower or "name" not in question_lower:
        return None

    candidates = documents_context
    for document in documents_context:
        filename = document["filename"].casefold()
        filename_stem = re.sub(r"\.pdf$", "", filename)
        filename_words = [
            word for word in re.findall(r"[a-z0-9]+", filename_stem)
            if word not in {"the", "a", "an", "pdf"}
        ]
        if filename_words and all(word in question_lower for word in filename_words):
            candidates = [document]
            break

    for document in candidates:
        for line in document["text"].splitlines():
            match = re.match(r"^\s*(?:student\s+name|student)\s*:\s*(.+?)\s*$", line, re.IGNORECASE)
            if not match:
                continue
            name = match.group(1).strip()
            if not name or "will be written" in name.casefold():
                continue
            quote = line.strip()
            return {
                "answer": f"The student name listed in {document['filename']} is {name}.",
                "document_evidence": [{"filename": document["filename"], "quote": quote}],
            }
    return None


def find_labelled_field_answer(question: str, documents_context: list[dict]):
    """Answer common labelled-field questions with an exact extracted quote."""
    fields = {
        "completion date": ("completion date", "expected completion date"),
        "course period": ("course period",),
        "institution": ("institution",),
        "program": ("program",),
        "subject": ("subject",),
    }
    question_lower = question.casefold()
    requested_field = next(
        (
            field
            for field in fields
            if field in question_lower
        ),
        None,
    )
    if not requested_field:
        return None

    candidates = documents_context
    for document in documents_context:
        filename_stem = re.sub(r"\.pdf$", "", document["filename"].casefold())
        filename_words = [
            word
            for word in re.findall(r"[a-z0-9]+", filename_stem)
            if word not in {"the", "a", "an", "pdf"}
        ]
        if filename_words and all(word in question_lower for word in filename_words):
            candidates = [document]
            break

    labels = fields[requested_field]
    label_pattern = "|".join(re.escape(label) for label in labels)
    pattern = re.compile(
        rf"^\s*({label_pattern})\s*:\s*(.+?)\s*$",
        re.IGNORECASE,
    )
    for document in candidates:
        for line in document["text"].splitlines():
            match = pattern.match(line)
            if not match:
                continue
            value = match.group(2).strip()
            if not value:
                continue
            quote = line.strip()
            return {
                "answer": (
                    f"The {requested_field} listed in {document['filename']} "
                    f"is {value}."
                ),
                "document_evidence": [
                    {"filename": document["filename"], "quote": quote}
                ],
            }
    return None


def find_reference_sentence(question: str, references: list[dict]):
    """Find a reference sentence with strong keyword overlap for safe fallback."""
    stop_words = {
        "a", "an", "and", "are", "according", "demo", "do", "does", "for", "if",
        "in", "is", "it", "of", "on", "or", "should", "the", "to", "what",
        "policy", "reviewer", "when", "where", "which", "who", "why", "with",
    }
    question_terms = {
        word
        for word in re.findall(r"[a-z0-9]+", question.casefold())
        if word not in stop_words and len(word) > 2
    }
    if not question_terms:
        return None

    best_match = None
    for index, reference in enumerate(references):
        excerpt = reference.get("excerpt", "")
        sentences = re.split(r"(?<=[.!?])\s+|\n+", excerpt)
        for sentence in sentences:
            sentence = sentence.strip()
            sentence_terms = set(re.findall(r"[a-z0-9]+", sentence.casefold()))
            matched_terms = question_terms & sentence_terms
            if len(matched_terms) < 2:
                continue
            score = len(matched_terms) / len(question_terms)
            if score >= 0.6 and (best_match is None or score > best_match[0]):
                best_match = (score, index, sentence)

    if best_match is None:
        return None
    return best_match[1], best_match[2]


def answer_with_ollama(prompt_data: dict) -> QuestionDraft:
    request_body = {
        "model": ollama_model,
        "stream": False,
        "format": QuestionDraft.model_json_schema(),
        "messages": [
            {
                "role": "system",
                "content": load_prompt("application_question_v1.txt"),
            },
            {"role": "user", "content": json.dumps(prompt_data, ensure_ascii=False)},
        ],
        "options": {"temperature": 0, "num_predict": 600},
    }

    request = urllib.request.Request(
        f"{ollama_url}/api/chat",
        data=json.dumps(request_body).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )

    try:
        with urllib.request.urlopen(request, timeout=240) as response:
            result = json.loads(response.read().decode("utf-8"))
        return QuestionDraft.model_validate_json(result["message"]["content"])
    except (TimeoutError, urllib.error.URLError) as exc:
        raise HTTPException(
            status_code=503,
            detail="The language model is unavailable. Check the Ollama service.",
        ) from exc
    except (json.JSONDecodeError, KeyError, ValidationError) as exc:
        raise HTTPException(
            status_code=502,
            detail="The language model returned an invalid answer.",
        ) from exc


def format_application(application):
    decided_at = application.get("decided_at")
    documents_requested_at = application.get("documents_requested_at")

    return {
        "id": str(application["_id"]),
        "applicant_email": application["applicant_email"],
        "status": application["status"],
        "reason": application.get("decision_reason"),
        "decided_by": application.get("decided_by"),
        "decided_at": decided_at.isoformat() if decided_at else None,
        "document_request_message": application.get(
            "document_request_message"
        ),
        "documents_requested_by": application.get("documents_requested_by"),
        "documents_requested_at": (
            documents_requested_at.isoformat()
            if documents_requested_at
            else None
        ),
        "verification_rule_versions": application.get(
            "verification_rule_versions", []
        ),
        "created_at": application["created_at"].isoformat(),
        "updated_at": application["updated_at"].isoformat(),
    }


@router.post("", status_code=201)
def create_application(
    user: Annotated[dict, Depends(require_role("applicant"))],
):
    now = datetime.now(UTC)
    rule_versions = get_active_rule_snapshot()

    application = {
        "applicant_email": user["email"],
        "status": "submitted",
        "decision_reason": None,
        "decided_by": None,
        "decided_at": None,
        "document_request_message": None,
        "documents_requested_by": None,
        "documents_requested_at": None,
        "verification_rule_versions": rule_versions,
        "created_at": now,
        "updated_at": now,
    }

    result = applications.insert_one(application)
    application["_id"] = result.inserted_id

    record_audit_event(
        actor_email=user["email"],
        event_type="application.created",
        target_type="application",
        target_id=str(result.inserted_id),
        details={"rule_versions": rule_versions},
    )

    return format_application(application)


@router.get("/mine")
def list_my_applications(
    user: Annotated[dict, Depends(require_role("applicant"))],
):
    records = applications.find(
        {"applicant_email": user["email"]}
    ).sort("created_at", DESCENDING)

    return [format_application(record) for record in records]


@router.get("/reviewer/queue")
def reviewer_queue(
    user: Annotated[dict, Depends(require_role("reviewer"))],
):
    pending_statuses = [
        "submitted",
        "under_review",
        "additional_documents_requested",
    ]
    records = applications.find(
        {"status": {"$in": pending_statuses}}
    ).sort("created_at", ASCENDING)

    return {
        "reviewer": user["email"],
        "items": [format_application(record) for record in records],
    }


@router.get("/{application_id}/documents")
def list_application_documents(
    application_id: str,
    user: Annotated[dict, Depends(require_role("reviewer"))],
):
    try:
        object_id = ObjectId(application_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Application not found")

    application = applications.find_one({"_id": object_id})
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")

    records = documents.find(
        {"application_id": object_id}
    ).sort("uploaded_at", ASCENDING)

    return [
        {
            "id": str(document["_id"]),
            "filename": document["original_filename"],
            "size_bytes": document["size_bytes"],
            "uploaded_at": document["uploaded_at"].isoformat(),
            "file_url": f"/documents/{document['_id']}/file",
        }
        for document in records
    ]


@router.post("/{application_id}/questions")
def ask_application_question(
    application_id: str,
    request: ApplicationQuestion,
    reviewer: Annotated[dict, Depends(require_role("reviewer"))],
):
    try:
        object_id = ObjectId(application_id)
    except InvalidId as exc:
        raise HTTPException(status_code=404, detail="Application not found") from exc

    application = applications.find_one({"_id": object_id})
    if not application:
        raise HTTPException(status_code=404, detail="Application not found")

    question = request.question.strip()
    if not question:
        raise HTTPException(status_code=422, detail="Enter a question.")

    application_facts = [
        f"applicant_email: {application.get('applicant_email', 'unknown')}",
        f"status: {application.get('status', 'unknown')}",
    ]

    created_at = application.get("created_at")
    if created_at:
        application_facts.append(f"created_at: {created_at.isoformat()}")

    if application.get("document_request_message"):
        application_facts.append(
            f"document_request_message: {application['document_request_message']}"
        )

    if application.get("decision_reason"):
        application_facts.append(
            f"decision_reason: {application['decision_reason']}"
        )

    document_context = []
    remaining_characters = 12000
    records = documents.find(
        {"application_id": object_id}
    ).sort("uploaded_at", ASCENDING)

    for document in records:
        if remaining_characters <= 0:
            break

        pages = document.get("extracted_pages", [])
        text = "\n".join(page.get("text", "") for page in pages)
        text = text[: min(4000, remaining_characters)]
        remaining_characters -= len(text)

        document_context.append(
            {
                "filename": document.get("original_filename", "unknown"),
                "extraction_status": document.get("extraction_status", "unknown"),
                "text": text,
            }
        )

    direct_answer = find_student_name_answer(question, document_context)
    if direct_answer is None:
        direct_answer = find_labelled_field_answer(question, document_context)
    if direct_answer:
        return {
            "application_id": str(object_id),
            "question": question,
            "answer": direct_answer["answer"],
            "application_evidence": [],
            "document_evidence": direct_answer["document_evidence"],
            "citations": [],
            "model": "direct-extraction",
            "answered_by": reviewer["email"],
        }

    references = search_reference_chunks(question, limit=4)
    prompt_data = {
        "question": question,
        "application_facts": application_facts,
        "documents": document_context,
        "reference_sources": [
            {
                "citation_number": index,
                "citation": item["citation"],
                "excerpt": item["excerpt"],
            }
            for index, item in enumerate(references)
        ],
    }

    draft = answer_with_ollama(prompt_data)

    valid_application_evidence = [
        item for item in draft.application_evidence if item in application_facts
    ]

    valid_document_evidence = []
    for quote in draft.document_evidence:
        quote = quote.strip()
        if not quote:
            continue
        for document in document_context:
            if quote in document["text"]:
                valid_document_evidence.append(
                    {"filename": document["filename"], "quote": quote}
                )
                break

    citation_indexes = [
        index
        for index in draft.reference_citations
        if 0 <= index < len(references)
    ]

    has_support = bool(
        valid_application_evidence
        or valid_document_evidence
        or citation_indexes
    )
    answer = draft.answer
    if not has_support:
        reference_match = find_reference_sentence(question, references)
        if reference_match:
            citation_index, sentence = reference_match
            citation_indexes = [citation_index]
            answer = f"According to the retrieved reference: {sentence}"
        else:
            answer = (
                "I don't know based on the available application data "
                "and approved reference sources."
            )

    return {
        "application_id": str(object_id),
        "question": question,
        "answer": answer,
        "application_evidence": valid_application_evidence,
        "document_evidence": valid_document_evidence,
        "citations": [references[index] for index in citation_indexes],
        "model": ollama_model,
        "answered_by": reviewer["email"],
    }


@router.post("/{application_id}/request-documents")
def request_additional_documents(
    application_id: str,
    request: DocumentsRequest,
    user: Annotated[dict, Depends(require_role("reviewer"))],
):
    try:
        object_id = ObjectId(application_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Application not found")

    message = request.message.strip()
    if not message:
        raise HTTPException(
            status_code=422,
            detail="Explain which additional documents are needed",
        )

    now = datetime.now(UTC)
    result = applications.update_one(
        {"_id": object_id},
        {
            "$set": {
                "status": "additional_documents_requested",
                "document_request_message": message,
                "documents_requested_by": user["email"],
                "documents_requested_at": now,
                "updated_at": now,
            }
        },
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Application not found")

    record_audit_event(
        actor_email=user["email"],
        event_type="application.documents_requested",
        target_type="application",
        target_id=str(object_id),
        details={"message": message},
    )

    application = applications.find_one({"_id": object_id})
    return format_application(application)


@router.patch("/{application_id}/status")
def update_application_status(
    application_id: str,
    update: StatusUpdate,
    user: Annotated[dict, Depends(require_role("reviewer"))],
):
    try:
        object_id = ObjectId(application_id)
    except InvalidId:
        raise HTTPException(status_code=404, detail="Application not found")

    is_final_decision = update.status in {"approved", "rejected"}
    reason = (update.reason or "").strip()

    if is_final_decision and not reason:
        raise HTTPException(
            status_code=422,
            detail="A reason is required to approve or reject an application",
        )

    now = datetime.now(UTC)
    fields_to_update = {
        "status": update.status,
        "updated_at": now,
    }

    if is_final_decision:
        fields_to_update.update(
            {
                "decision_reason": reason,
                "decided_by": user["email"],
                "decided_at": now,
            }
        )
    else:
        fields_to_update.update(
            {
                "decision_reason": None,
                "decided_by": None,
                "decided_at": None,
            }
        )

    result = applications.update_one(
        {"_id": object_id},
        {"$set": fields_to_update},
    )

    if result.matched_count == 0:
        raise HTTPException(status_code=404, detail="Application not found")

    if is_final_decision:
        record_audit_event(
            actor_email=user["email"],
            event_type="application.final_decision",
            target_type="application",
            target_id=str(object_id),
            details={"status": update.status, "reason": reason},
        )

    application = applications.find_one({"_id": object_id})
    return format_application(application)
