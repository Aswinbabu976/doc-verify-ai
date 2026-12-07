import json
from pathlib import Path

EVALUATION_DIR = Path(__file__).parent / "fixtures" / "evaluation"
MANIFEST_PATH = EVALUATION_DIR / "manifest.json"


def test_manifest_contains_all_five_evaluation_labels():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    labels = {case["label"] for case in manifest["cases"]}

    assert manifest["synthetic_only"] is True
    assert labels == {
        "valid",
        "invalid",
        "expired",
        "inconsistent",
        "manipulated",
    }


def test_every_manifest_case_has_a_synthetic_fixture():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))

    for case in manifest["cases"]:
        fixture_path = EVALUATION_DIR / case["file"]

        assert fixture_path.is_file(), f"Missing fixture: {case['file']}"

        first_line = fixture_path.read_text(encoding="utf-8").splitlines()[0]
        assert first_line == "SYNTHETIC EVALUATION DOCUMENT — FICTIONAL TEST DATA"


def test_evaluation_case_ids_are_unique():
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    case_ids = [case["case_id"] for case in manifest["cases"]]

    assert len(case_ids) == len(set(case_ids))