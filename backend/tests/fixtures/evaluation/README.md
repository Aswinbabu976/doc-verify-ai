# Synthetic evaluation fixtures

All records in this folder are fictional and created only to evaluate DocVerify AI. They do not represent real people, institutions, or requirements and must not be used to make real decisions.

## Contents

- `valid.txt` — required fields are present and internally consistent.
- `invalid.txt` — required program field is missing.
- `expired.txt` — the sample credential's validity ended before the fixed evaluation date.
- `inconsistent.txt` — the completion dates conflict within the document.
- `manipulated.txt` — a deliberately marked test case with conflicting award text and an alteration warning. It is a synthetic detection fixture, not a realistic forgery.
- `manifest.json` — ground-truth labels, expected fields, and expected review findings.

The fixed evaluation date is `2026-12-01` so that expiration labels remain reproducible. Text fixtures let extraction and verification behavior be tested without OCR variability. Add separate generated PDFs later if you need to measure OCR accuracy.
