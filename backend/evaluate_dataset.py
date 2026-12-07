import argparse
import json
import os
import time
from datetime import date
from pathlib import Path

from document_findings import analyze_document_findings
from documents import (
    classify_document,
    extract_document_fields,
    read_pdf_pages,
)

EVALUATION_DIR = Path(__file__).parent / "tests" / "fixtures" / "evaluation"
MANIFEST_PATH = EVALUATION_DIR / "manifest.json"

FIELD_ALIASES = {
    "expected_completion_date": "completion_date",
    "completion_dates": "completion_date",
    "award_status_values": "award_status",
}


def normalize(value: str) -> str:
    return " ".join(value.casefold().split())


def expected_field_entries(expected_fields: dict) -> dict:
    entries = {}

    for name, value in expected_fields.items():
        field_name = FIELD_ALIASES.get(name, name)

        if isinstance(value, list):
            entries[field_name] = [str(item) for item in value]
        elif value is None:
            entries[field_name] = None
        else:
            entries[field_name] = [str(value)]

    return entries


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument(
        "--ai",
        action="store_true",
        help="Run classification and field-extraction prompts via Ollama.",
    )
    parser.add_argument(
        "--case",
        help="Evaluate only one case ID, for example valid-001.",
    )
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    cases = manifest["cases"]
    evaluation_date = date.fromisoformat(manifest["evaluation_date"])

    if args.case:
        cases = [case for case in cases if case["case_id"] == args.case]
        if not cases:
            parser.error(f"Unknown evaluation case: {args.case}")

    case_results = []
    total_expected_text_values = 0
    total_matched_text_values = 0

    verification_tp = 0
    verification_fp = 0
    verification_fn = 0

    classification_correct = 0
    field_exact_correct = 0
    field_exact_total = 0
    field_true_positive = 0
    field_false_positive = 0
    field_false_negative = 0

    for case in cases:
        pdf_path = EVALUATION_DIR / case["pdf_file"]

        started_at = time.perf_counter()
        pages, status, page_count = read_pdf_pages(pdf_path.read_bytes())
        extraction_seconds = time.perf_counter() - started_at

        extracted_text = " ".join(page["text"] for page in pages)
        normalized_text = normalize(extracted_text)

        expected_text = []
        for value in case["expected_fields"].values():
            values = value if isinstance(value, list) else [value]
            expected_text.extend(
                str(item) for item in values if item is not None
            )

        matched_text = [
            value
            for value in expected_text
            if normalize(value) in normalized_text
        ]
        total_expected_text_values += len(expected_text)
        total_matched_text_values += len(matched_text)

        verification_findings = analyze_document_findings(
            [{"text": "\n".join(page["text"] for page in pages)}],
            evaluation_date,
        )
        expected_findings = set(case.get("expected_findings", []))
        predicted_findings = {
            finding["code"] for finding in verification_findings
        }

        case_verification_tp = len(predicted_findings & expected_findings)
        case_verification_fp = len(predicted_findings - expected_findings)
        case_verification_fn = len(expected_findings - predicted_findings)

        verification_tp += case_verification_tp
        verification_fp += case_verification_fp
        verification_fn += case_verification_fn

        result = {
            "case_id": case["case_id"],
            "label": case["label"],
            "extraction_status": status,
            "pages": page_count,
            "text_capture_rate_percent": round(
                len(matched_text) / len(expected_text) * 100,
                2,
            ) if expected_text else None,
            "pdf_parsing_seconds": round(extraction_seconds, 4),
            "expected_findings": sorted(expected_findings),
            "predicted_findings": sorted(predicted_findings),
            "verification_findings": verification_findings,
            "verification_true_positives": case_verification_tp,
            "verification_false_positives": case_verification_fp,
            "verification_false_negatives": case_verification_fn,
        }

        if args.ai:
            ai_started_at = time.perf_counter()
            classification = classify_document(
                pdf_path.name,
                pages,
                status,
            )
            field_extraction = extract_document_fields(
                pdf_path.name,
                classification["document_type"],
                pages,
                status,
            )
            ai_seconds = time.perf_counter() - ai_started_at

            expected_type = case["expected_document_type"]
            predicted_type = classification["document_type"]
            classification_is_correct = predicted_type == expected_type
            classification_correct += int(classification_is_correct)

            expected_fields = expected_field_entries(case["expected_fields"])
            predicted_fields = field_extraction["fields"]
            case_field_correct = 0

            for field_name, expected in expected_fields.items():
                predicted = predicted_fields.get(field_name)
                predicted_value = (
                    normalize(str(predicted))
                    if predicted is not None
                    else None
                )

                if expected is None:
                    field_exact_total += 1
                    if predicted_value is None:
                        case_field_correct += 1
                    else:
                        field_false_positive += 1
                    continue

                expected_values = {normalize(value) for value in expected}
                field_exact_total += 1

                if (
                    len(expected_values) == 1
                    and predicted_value in expected_values
                ):
                    case_field_correct += 1

                if predicted_value in expected_values:
                    field_true_positive += 1
                    field_false_negative += len(expected_values) - 1
                else:
                    field_false_negative += len(expected_values)
                    if predicted_value is not None:
                        field_false_positive += 1

            field_exact_correct += case_field_correct
            result.update(
                {
                    "expected_document_type": expected_type,
                    "predicted_document_type": predicted_type,
                    "classification_correct": classification_is_correct,
                    "classification_uncertain": classification["uncertain"],
                    "predicted_fields": predicted_fields,
                    "field_extraction_explanation": field_extraction[
                        "explanation"
                    ],
                    "model_evidence_count": field_extraction[
                        "model_evidence_count"
                    ],
                    "verified_evidence_count": field_extraction[
                        "verified_evidence_count"
                    ],
                    "fields_needing_review": field_extraction["needs_review"],
                    "field_exact_matches": case_field_correct,
                    "field_exact_total": len(expected_fields),
                    "field_extraction_uncertain": field_extraction["uncertain"],
                    "ai_processing_seconds": round(ai_seconds, 4),
                }
            )

        case_results.append(result)

    verification_precision = (
        verification_tp / (verification_tp + verification_fp)
        if verification_tp + verification_fp
        else 0.0
    )
    verification_recall = (
        verification_tp / (verification_tp + verification_fn)
        if verification_tp + verification_fn
        else 0.0
    )
    verification_f1 = (
        2 * verification_precision * verification_recall
        / (verification_precision + verification_recall)
        if verification_precision + verification_recall
        else 0.0
    )

    results = {
        "dataset_id": manifest["dataset_id"],
        "dataset_version": manifest["dataset_version"],
        "synthetic_only": manifest["synthetic_only"],
        "evaluation_date": manifest["evaluation_date"],
        "text_capture_rate_percent": round(
            total_matched_text_values / total_expected_text_values * 100,
            2,
        ) if total_expected_text_values else None,
        "average_pdf_parsing_seconds": round(
            sum(item["pdf_parsing_seconds"] for item in case_results)
            / len(case_results),
            4,
        ) if case_results else None,
        "verification_finding_true_positives": verification_tp,
        "verification_finding_false_positives": verification_fp,
        "verification_finding_false_negatives": verification_fn,
        "verification_finding_precision": round(verification_precision, 4),
        "verification_finding_recall": round(verification_recall, 4),
        "verification_finding_f1": round(verification_f1, 4),
        "cost_per_document": None,
        "cases": case_results,
    }

    if args.ai:
        field_precision = (
            field_true_positive
            / (field_true_positive + field_false_positive)
            if field_true_positive + field_false_positive
            else 0.0
        )
        field_recall = (
            field_true_positive
            / (field_true_positive + field_false_negative)
            if field_true_positive + field_false_negative
            else 0.0
        )

        results.update(
            {
                "ai_model": os.getenv("OLLAMA_MODEL", "qwen2.5:1.5b"),
                "classification_accuracy_percent": round(
                    classification_correct / len(case_results) * 100,
                    2,
                ) if case_results else None,
                "field_exact_match_accuracy_percent": round(
                    field_exact_correct / field_exact_total * 100,
                    2,
                ) if field_exact_total else None,
                "field_precision": round(field_precision, 4),
                "field_recall": round(field_recall, 4),
                "field_f1": round(
                    2 * field_precision * field_recall
                    / (field_precision + field_recall),
                    4,
                ) if field_precision + field_recall else 0.0,
                "average_ai_processing_seconds": round(
                    sum(item["ai_processing_seconds"] for item in case_results)
                    / len(case_results),
                    4,
                ) if case_results else None,
            }
        )

    results["metric_note"] = (
        "Text capture measures PDF text parsing. Verification finding metrics "
        "measure deterministic date and text checks, not LLM finding detection. "
        "AI metrics are included only when run with --ai. The five synthetic "
        "cases are a smoke-test sample, not sufficient for broad performance "
        "claims. Cost is not measured."
    )

    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()