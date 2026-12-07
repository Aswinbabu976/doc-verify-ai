import json
import time
from pathlib import Path

from documents import read_pdf_pages

EVALUATION_DIR = Path(__file__).parent / "tests" / "fixtures" / "evaluation"
MANIFEST_PATH = EVALUATION_DIR / "manifest.json"


def normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def expected_values(value):
    if isinstance(value, dict):
        for nested_value in value.values():
            yield from expected_values(nested_value)
    elif isinstance(value, list):
        for nested_value in value:
            yield from expected_values(nested_value)
    elif value is not None and not isinstance(value, bool):
        yield str(value)


def main():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    case_results = []

    for case in manifest["cases"]:
        pdf_path = EVALUATION_DIR / case["pdf_file"]
        started_at = time.perf_counter()
        pages, status, page_count = read_pdf_pages(pdf_path.read_bytes())
        elapsed_seconds = time.perf_counter() - started_at

        extracted_text = normalize(" ".join(page["text"] for page in pages))
        values = list(expected_values(case["expected_fields"]))
        matched = [value for value in values if normalize(value) in extracted_text]

        case_results.append(
            {
                "case_id": case["case_id"],
                "label": case["label"],
                "extraction_status": status,
                "pages": page_count,
                "expected_values": len(values),
                "matched_values": len(matched),
                "text_capture_rate_percent": round(
                    len(matched) / len(values) * 100,
                    2,
                ) if values else None,
                "processing_time_seconds": round(elapsed_seconds, 4),
            }
        )

    total_expected = sum(item["expected_values"] for item in case_results)
    total_matched = sum(item["matched_values"] for item in case_results)

    results = {
        "dataset_id": manifest["dataset_id"],
        "dataset_version": manifest["dataset_version"],
        "synthetic_only": manifest["synthetic_only"],
        "metric_note": (
            "Text capture rate measures expected value presence in extracted PDF text. "
            "It is not AI field extraction or verification accuracy."
        ),
        "overall_text_capture_rate_percent": round(
            total_matched / total_expected * 100,
            2,
        ) if total_expected else None,
        "average_processing_time_seconds": round(
            sum(item["processing_time_seconds"] for item in case_results)
            / len(case_results),
            4,
        ) if case_results else None,
        "cost_per_document": None,
        "cases": case_results,
    }

    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()