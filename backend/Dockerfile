FROM python:3.12-slim

WORKDIR /app

RUN apt-get update \
    && apt-get install -y --no-install-recommends \
        ocrmypdf \
        tesseract-ocr-eng \
    && rm -rf /var/lib/apt/lists/*

COPY requirements.txt ./
RUN pip install --no-cache-dir -r requirements.txt

COPY main.py auth.py documents.py applications.py admin.py verification_rules.py audit.py reference_sources.py verification_reports.py document_findings.py ./
COPY reference_materials ./reference_materials
COPY prompt_loader.py ./
COPY prompts ./prompts
COPY evaluate_dataset.py evaluate_retrieval.py ./
COPY tests/fixtures/evaluation ./tests/fixtures/evaluation

CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]