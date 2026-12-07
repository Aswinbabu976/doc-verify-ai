import json
from pathlib import Path

from documents import read_pdf_pages

EVALUATION_DIR = Path(__file__).parent / "fixtures" / "evaluation"
MANIFEST_PATH = EVALUATION_DIR / "manifest.json"
SYNTHETIC_MARKER = "SYNTHETIC EVALUATION DOCUMENT — FICTIONAL TEST DATA"


def load_manifest():
    return json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))


def expected_values(value):
    if isinstance(value, dict):
        for nested_value in value.values():
            yield from expected_values(nested_value)
    elif isinstance(value, list):
        for nested_value in value:
            yield from expected_values(nested_value)
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def test_manifest_contains_all_five_evaluation_labels():
    manifest = load_manifest()
    labels = {case["label"] for case in manifest["cases"]}

    assert manifest["synthetic_only"] is True
    assert labels == {
        "valid",
        "invalid",
        "expired",
        "inconsistent",
        "manipulated",
    }


def test_every_manifest_case_has_synthetic_text_and_pdf_fixtures():
    manifest = load_manifest()

    for case in manifest["cases"]:
        text_path = EVALUATION_DIR / case["file"]
        pdf_path = EVALUATION_DIR / case["pdf_file"]

        assert text_path.is_file(), f"Missing text fixture: {case['file']}"
        assert pdf_path.is_file(), f"Missing PDF fixture: {case['pdf_file']}"

        first_line = text_path.read_text(encoding="utf-8").splitlines()[0]
        assert first_line == SYNTHETIC_MARKER
        assert pdf_path.read_bytes().startswith(b"%PDF-")


def test_pdf_extraction_contains_expected_field_values():
    manifest = load_manifest()

    for case in manifest["cases"]:
        pdf_path = EVALUATION_DIR / case["pdf_file"]
        pages, status, _page_count = read_pdf_pages(pdf_path.read_bytes())

        assert status == "complete", f"Extraction failed for {case['pdf_file']}"

        extracted_text = " ".join(
            page["text"] for page in pages
        ).casefold()

        for expected in expected_values(case["expected_fields"]):
            assert expected.casefold() in extracted_text, (
                f"{expected!r} was not extracted from {case['pdf_file']}"
            )


def test_evaluation_case_ids_are_unique():
    manifest = load_manifest()
    case_ids = [case["case_id"] for case in manifest["cases"]]

    assert len(case_ids) == len(set(case_ids))