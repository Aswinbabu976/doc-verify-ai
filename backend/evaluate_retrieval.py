import argparse
import json
from pathlib import Path

from reference_sources import search_reference_chunks

MANIFEST_PATH = (
    Path(__file__).parent / "tests" / "fixtures" / "evaluation" / "manifest.json"
)


def source_id_from_chunk(chunk: dict) -> str | None:
    citation = chunk.get("citation")

    if isinstance(citation, dict):
        source_id = citation.get("source_id")
        if source_id:
            return source_id

    return chunk.get("source_id")


def evaluate_retrieval_cases(retrieval_cases: list[dict], top_k: int) -> dict:
    case_results = []
    total_expected_sources = 0
    total_relevant_retrieved = 0
    total_retrieved_sources = 0
    total_query_hits = 0
    reciprocal_ranks = []

    for case in retrieval_cases:
        expected_sources = set(case["expected_source_ids"])

        try:
            chunks = search_reference_chunks(case["query"], limit=top_k)
        except Exception as exc:
            raise RuntimeError(
                f"Reference search failed for query: {case['query']}"
            ) from exc

        chunk_source_ids = [
            source_id
            for chunk in chunks
            if (source_id := source_id_from_chunk(chunk))
        ]

        # Count each source once for precision and recall.
        retrieved_sources = list(dict.fromkeys(chunk_source_ids))
        relevant_sources = sorted(expected_sources.intersection(retrieved_sources))

        first_relevant_rank = next(
            (
                rank
                for rank, source_id in enumerate(chunk_source_ids, start=1)
                if source_id in expected_sources
            ),
            None,
        )

        query_hit = bool(relevant_sources)
        reciprocal_rank = (
            1 / first_relevant_rank if first_relevant_rank else 0.0
        )

        total_expected_sources += len(expected_sources)
        total_relevant_retrieved += len(relevant_sources)
        total_retrieved_sources += len(retrieved_sources)
        total_query_hits += int(query_hit)
        reciprocal_ranks.append(reciprocal_rank)

        case_results.append(
            {
                "query": case["query"],
                "expected_source_ids": sorted(expected_sources),
                "retrieved_source_ids": retrieved_sources,
                "relevant_source_ids_retrieved": relevant_sources,
                "first_relevant_rank": first_relevant_rank,
                "query_hit": query_hit,
            }
        )

    query_count = len(retrieval_cases)
    source_precision = (
        total_relevant_retrieved / total_retrieved_sources
        if total_retrieved_sources
        else 0.0
    )
    source_recall = (
        total_relevant_retrieved / total_expected_sources
        if total_expected_sources
        else 0.0
    )
    query_hit_rate = total_query_hits / query_count if query_count else 0.0
    mean_reciprocal_rank = (
        sum(reciprocal_ranks) / query_count if query_count else 0.0
    )

    return {
        "top_k": top_k,
        "query_count": query_count,
        "query_hit_rate_percent": round(query_hit_rate * 100, 2),
        "source_precision_at_k": round(source_precision, 4),
        "source_recall_at_k": round(source_recall, 4),
        "mean_reciprocal_rank": round(mean_reciprocal_rank, 4),
        "cases": case_results,
        "metric_note": (
            "Measures retrieval of expected synthetic source IDs. It does not "
            "measure generated-answer correctness or hallucination rate."
        ),
    }


def main() -> None:
    parser = argparse.ArgumentParser(
        description="Evaluate synthetic reference retrieval at different top_k values."
    )
    parser.add_argument(
        "--top-k",
        type=int,
        choices=(2, 4, 6),
        default=4,
        help="Number of reference chunks to retrieve: 2, 4, or 6.",
    )
    args = parser.parse_args()

    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    retrieval_cases = manifest.get("retrieval_cases", [])

    if not retrieval_cases:
        parser.error("The manifest has no retrieval_cases.")

    results = {
        "dataset_id": manifest["dataset_id"],
        "dataset_version": manifest["dataset_version"],
        "synthetic_only": manifest["synthetic_only"],
        "top_k": args.top_k,
        "results": evaluate_retrieval_cases(retrieval_cases, args.top_k),
    }

    print(json.dumps(results, indent=2))


if __name__ == "__main__":
    main()