import documents as documents_module
from documents import (
    ClassificationDraft,
    EvidenceQuote,
    ExtractedFields,
    FieldExtractionDraft,
)


def test_classification_uses_prompt_and_filters_unmatched_quotes(monkeypatch):
    pages = [
        {
            "page_number": 1,
            "text": "Student name: Riley Example\nProgram: Sample Computing Program",
        }
    ]
    draft = ClassificationDraft(
        document_type="academic_transcript",
        explanation="The text contains transcript details.",
        evidence=[
            EvidenceQuote(
                page_number=1,
                quote="Student name: Riley Example",
            ),
            EvidenceQuote(
                page_number=1,
                quote="This quote is not in the document.",
            ),
        ],
    )
    calls = []

    def fake_call_ollama(prompt_name, payload, response_model):
        calls.append((prompt_name, payload, response_model))
        return draft

    monkeypatch.setattr(
        documents_module,
        "configured_document_types",
        ["academic_transcript"],
    )
    monkeypatch.setattr(documents_module, "call_ollama", fake_call_ollama)

    result = documents_module.classify_document(
        "valid.pdf",
        pages,
        "complete",
    )

    assert calls[0][0] == "document_classification_v1.txt"
    assert result["document_type"] == "academic_transcript"
    assert len(result["evidence"]) == 1
    assert result["evidence"][0]["quote"] == "Student name: Riley Example"
    assert result["uncertain"] is False


def test_field_extraction_uses_prompt_and_rejects_unsupported_value(monkeypatch):
    pages = [
        {
            "page_number": 1,
            "text": (
                "Student name: Riley Example\n"
                "Institution: Example University\n"
                "Program: Sample Computing Program"
            ),
        }
    ]
    draft = FieldExtractionDraft(
        fields=ExtractedFields(
            student_name="Riley Example",
            institution="Example University",
            program="Invented Program",
        ),
        evidence=[
            EvidenceQuote(
                field="student_name",
                page_number=1,
                quote="Student name: Riley Example",
            ),
            EvidenceQuote(
                field="institution",
                page_number=1,
                quote="Institution: Example University",
            ),
        ],
        explanation="Values were checked against quoted document text.",
    )
    calls = []

    def fake_call_ollama(prompt_name, payload, response_model):
        calls.append((prompt_name, payload, response_model))
        return draft

    monkeypatch.setattr(documents_module, "call_ollama", fake_call_ollama)

    result = documents_module.extract_document_fields(
        "valid.pdf",
        "academic_transcript",
        pages,
        "complete",
    )

    assert calls[0][0] == "field_extraction_v1.txt"
    assert result["fields"]["student_name"] == "Riley Example"
    assert result["fields"]["institution"] == "Example University"
    assert result["fields"]["program"] is None
    assert "program" in result["needs_review"]
    assert result["uncertain"] is True