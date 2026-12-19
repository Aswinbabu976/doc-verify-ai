from documents import mark_conflicting_fields
from verification_reports import (
    ReportCheck,
    calculate_confidence_score,
    document_type_mismatch,
)


def test_quote_coverage_counts_supported_checks():
    checks = [
        ReportCheck(rule_key='one', rule_version=1, result='uncertain',
                    explanation='Conflict', document_evidence=['Award status: Completed']),
        ReportCheck(rule_key='two', rule_version=1, result='uncertain',
                    explanation='No evidence'),
    ]
    assert calculate_confidence_score(checks, []) == 50
    assert calculate_confidence_score([], []) == 0


def test_conflicting_award_status_is_removed_from_extracted_fields():
    result = {
        'fields': {'award_status': 'Completed', 'student_name': 'Jordan Test'},
        'evidence': [{'field': 'award_status'}, {'field': 'student_name'}],
        'needs_review': [],
    }
    pages = [{'page_number': 1, 'text': 'Award status: Completed\nAward status (duplicate field): Not awarded'}]
    updated = mark_conflicting_fields(result, pages)
    assert updated['fields']['award_status'] is None
    assert updated['fields']['student_name'] == 'Jordan Test'
    assert updated['needs_review'] == ['award_status']
    assert updated['evidence'] == [{'field': 'student_name'}]
    assert updated['uncertain'] is True


def test_speech_does_not_satisfy_transcript_rule():
    mismatches, detected = document_type_mismatch(
        [{'rule_key': 'transcript-required', 'version': 1}],
        [{'document_type': 'other'}],
    )
    assert mismatches[0]['expected_document_type'] == 'academic_transcript'
    assert detected == ['other']
