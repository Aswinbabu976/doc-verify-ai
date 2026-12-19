"""Collect raw summary claims and score manually annotated synthetic claims.

Run `python evaluate_grounding.py generate --output claims.json`, annotate each
claim's support and rationale, then run `python evaluate_grounding.py score claims.json`.
This measures claim support for the sampled summaries, not document authenticity.
"""

import argparse
import json
from pathlib import Path

from documents import DocumentSummaryDraft, call_ollama, read_pdf_pages
from evaluate_dataset import EVALUATION_DIR, MANIFEST_PATH, normalize


def collect_claims() -> dict:
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    if not manifest.get("synthetic_only"):
        raise ValueError("Only synthetic evaluation fixtures may be used.")
    cases = []
    for case in manifest["cases"]:
        pdf = EVALUATION_DIR / case["pdf_file"]
        pages, status, _ = read_pdf_pages(pdf.read_bytes())
        draft = call_ollama(
            "document_summary_v1.txt",
            {"filename": pdf.name, "extraction_status": status,
             "input_truncated": False, "pages": pages},
            DocumentSummaryDraft,
        )
        claims = []
        for point in draft.points if draft else []:
            claims.append({
                "point": point.point, "page_number": point.page_number,
                "quote": point.quote, "support": None, "rationale": "",
            })
        cases.append({"case_id": case["case_id"], "pages": pages,
                      "generation_succeeded": draft is not None, "claims": claims})
    return {"dataset_id": manifest["dataset_id"], "synthetic_only": True,
            "scope": "Raw summary points before application evidence filtering", "cases": cases}


def score_claims(data: dict) -> dict:
    if not data.get("synthetic_only"):
        raise ValueError("Only synthetic evaluation annotations may be scored.")
    counts = {"supported": 0, "unsupported": 0, "unclear": 0, "unreviewed": 0}
    for case in data["cases"]:
        for claim in case["claims"]:
            label = claim.get("support")
            if label is None:
                counts["unreviewed"] += 1
            elif label not in ("supported", "unsupported", "unclear"):
                raise ValueError(f"Invalid support label in {case['case_id']}: {label}")
            else:
                if not claim.get("rationale", "").strip():
                    raise ValueError("Every reviewed claim needs a rationale.")
                counts[label] += 1
    adjudicated = counts["supported"] + counts["unsupported"]
    total = sum(counts.values())
    return {"dataset_id": data["dataset_id"], "claim_counts": counts,
            "hallucination_rate": counts["unsupported"] / adjudicated if adjudicated else None,
            "adjudicated_fraction": adjudicated / total if total else None,
            "definition": "Unsupported / (supported + unsupported); unclear and unreviewed excluded.",
            "failed_generations": sum(not c["generation_succeeded"] for c in data["cases"])}


def score_field_values(evaluation: dict, manifest: dict) -> dict:
    """Measure source-text presence of returned field values after app validation.

    This is a narrow hallucination proxy. A value present in text can still be
    assigned to the wrong field or contradict another value.
    """
    if not evaluation.get("synthetic_only") or not manifest.get("synthetic_only"):
        raise ValueError("Only synthetic evaluations may be scored.")
    if evaluation["dataset_id"] != manifest["dataset_id"]:
        raise ValueError("Evaluation and manifest dataset IDs differ.")
    fixtures = {case["case_id"]: case for case in manifest["cases"]}
    results = []
    for case in evaluation["cases"]:
        fixture = fixtures[case["case_id"]]
        pages, status, _ = read_pdf_pages((EVALUATION_DIR / fixture["pdf_file"]).read_bytes())
        if status != "complete":
            raise ValueError(f"Incomplete source text: {case['case_id']}")
        source = normalize(" ".join(page["text"] for page in pages))
        for field, value in case["predicted_fields"].items():
            if value is not None:
                results.append({"case_id": case["case_id"], "field": field, "value": value,
                                "present_in_source": normalize(str(value)) in source})
    unsupported = sum(not item["present_in_source"] for item in results)
    return {"dataset_id": evaluation["dataset_id"], "model": evaluation.get("ai_model"),
            "returned_values": len(results), "unsupported_values": unsupported,
            "unsupported_value_rate": unsupported / len(results) if results else None,
            "scope": "Post-validation field-value text presence proxy; does not detect wrong field assignment, conflicts or unsupported prose.",
            "values": results}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("generate").add_argument("--output", type=Path, required=True)
    sub.add_parser("score").add_argument("annotations", type=Path)
    sub.add_parser("score-fields").add_argument("evaluation", type=Path)
    args = parser.parse_args()
    if args.command == "generate":
        args.output.write_text(json.dumps(collect_claims(), indent=2, ensure_ascii=False), encoding="utf-8")
    elif args.command == "score":
        data = json.loads(args.annotations.read_text(encoding="utf-8-sig"))
        print(json.dumps(score_claims(data), indent=2))
    else:
        data = json.loads(args.evaluation.read_text(encoding="utf-8-sig"))
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        print(json.dumps(score_field_values(data, manifest), indent=2))


if __name__ == "__main__":
    main()
