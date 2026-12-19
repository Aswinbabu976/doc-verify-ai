import pytest

from evaluate_grounding import score_claims, score_field_values


def test_grounding_rate_excludes_unclear_and_unreviewed():
    claims = [
        {"support": "supported", "rationale": "Stated on page 1."},
        {"support": "unsupported", "rationale": "Contradicts the source."},
        {"support": "unclear", "rationale": "Ambiguous wording."},
        {"support": None, "rationale": ""},
    ]
    result = score_claims({"dataset_id": "synthetic", "synthetic_only": True,
                           "cases": [{"generation_succeeded": True, "claims": claims}]})
    assert result["hallucination_rate"] == 0.5
    assert result["adjudicated_fraction"] == 0.5


def test_grounding_rejects_unexplained_labels():
    with pytest.raises(ValueError, match="rationale"):
        score_claims({"dataset_id": "synthetic", "synthetic_only": True,
                      "cases": [{"generation_succeeded": True,
                                 "claims": [{"support": "supported", "rationale": ""}]}]})


def test_field_grounding_counts_absent_values():
    manifest = {"dataset_id": "test", "synthetic_only": True,
                "cases": [{"case_id": "valid-001", "pdf_file": "valid.pdf"}]}
    evaluation = {"dataset_id": "test", "synthetic_only": True,
                  "cases": [{"case_id": "valid-001", "predicted_fields": {
                      "student_name": "Riley Example", "program": "Invented Program", "score": None,
                  }}]}
    result = score_field_values(evaluation, manifest)
    assert result["returned_values"] == 2
    assert result["unsupported_values"] == 1
    assert result["unsupported_value_rate"] == 0.5
