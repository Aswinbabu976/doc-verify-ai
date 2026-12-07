import re
from datetime import date


def analyze_document_findings(
    document_evidence: list[dict],
    evaluation_date: date,
) -> list[dict]:
    """Detect explicit evaluation findings from extracted document text."""
    lines = []

    for document in document_evidence:
        for raw_line in document.get("text", "").splitlines():
            line = re.sub(r"^\s*Page\s+\d+:\s*", "", raw_line).strip()
            if line:
                lines.append(line)

    findings = []

    def add_finding(code: str, explanation: str, quotes: list[str]) -> None:
        findings.append(
            {
                "code": code,
                "explanation": explanation,
                "document_evidence": quotes[:2],
            }
        )

    is_transcript = any(
        re.match(r"^Document type:\s*Academic transcript$", line, re.IGNORECASE)
        for line in lines
    )
    has_program = any(
        re.match(r"^Program:\s*\S", line, re.IGNORECASE)
        for line in lines
    )
    if is_transcript and not has_program:
        add_finding(
            "missing_program",
            "The transcript does not contain a readable program value.",
            [],
        )

    completion_date_lines = [
        line
        for line in lines
        if re.match(
            r"^(?:Registrar summary\s+)?(?:Expected\s+)?Completion date:",
            line,
            re.IGNORECASE,
        )
    ]
    completion_dates = {
        match.group(1)
        for line in completion_date_lines
        if (match := re.search(r":\s*(\d{4}-\d{2}-\d{2})\s*$", line))
    }
    if len(completion_dates) > 1:
        add_finding(
            "conflicting_completion_dates",
            "The document contains different completion dates.",
            completion_date_lines,
        )

    award_status_lines = [
        line
        for line in lines
        if re.match(r"^Award status(?:\s*\([^)]*\))?:", line, re.IGNORECASE)
    ]
    award_status_values = {
        re.sub(
            r"^Award status(?:\s*\([^)]*\))?:\s*",
            "",
            line,
            flags=re.IGNORECASE,
        ).strip().casefold()
        for line in award_status_lines
    }
    if len(award_status_values) > 1:
        add_finding(
            "conflicting_award_status",
            "The document contains different award-status values.",
            award_status_lines,
        )

    for line in lines:
        if not re.match(r"^Valid through:", line, re.IGNORECASE):
            continue

        match = re.search(r":\s*(\d{4}-\d{2}-\d{2})\s*$", line)
        if match and date.fromisoformat(match.group(1)) < evaluation_date:
            add_finding(
                "expired_on_evaluation_date",
                "The stated validity date is before the evaluation date.",
                [line],
            )
            break

    alteration_lines = [
        line for line in lines if "SIMULATED ALTERATION WARNING" in line
    ]
    if alteration_lines:
        add_finding(
            "simulated_alteration_warning",
            "The synthetic fixture contains its simulated alteration test marker.",
            alteration_lines,
        )

    return findings