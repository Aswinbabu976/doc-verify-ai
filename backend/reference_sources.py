import os
import re
from pathlib import Path
from typing import Annotated
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from qdrant_client import QdrantClient, models

from audit import record_audit_event
from auth import require_role

router = APIRouter(
    prefix="/reference-sources",
    tags=["reference sources"],
)

qdrant_url = os.getenv("QDRANT_URL", "http://qdrant:6333")
collection_name = "approved_reference_chunks"
embedding_model = "BAAI/bge-small-en-v1.5"
reference_directory = Path(__file__).parent / "reference_materials"

client = QdrantClient(url=qdrant_url)


class ReferenceSearch(BaseModel):
    query: str = Field(min_length=3, max_length=1000)
    limit: int = Field(default=3, ge=1, le=10)


def read_metadata(text: str, key: str, default: str) -> str:
    match = re.search(
        rf"^{re.escape(key)}:\s*(.+)$",
        text,
        flags=re.IGNORECASE | re.MULTILINE,
    )
    return match.group(1).strip() if match else default


def split_sections(text: str) -> list[tuple[str, str]]:
    sections = []
    heading = "Overview"
    lines = []

    for line in text.splitlines():
        if line.startswith("#"):
            if lines:
                sections.append((heading, "\n".join(lines).strip()))
                lines = []
            heading = line.lstrip("#").strip() or "Untitled section"
        else:
            lines.append(line)

    if lines:
        sections.append((heading, "\n".join(lines).strip()))

    return [(title, body) for title, body in sections if body]


def load_reference_chunks() -> list[dict]:
    if not reference_directory.is_dir():
        return []

    chunks = []

    for path in sorted(reference_directory.rglob("*.md")):
        text = path.read_text(encoding="utf-8").strip()
        if not text:
            continue

        source_path = path.relative_to(reference_directory).as_posix()
        source_id = read_metadata(text, "Source ID", path.stem)
        source_version = read_metadata(text, "Version", "1")
        source_title = next(
            (
                line.lstrip("#").strip()
                for line in text.splitlines()
                if line.startswith("#")
            ),
            path.stem,
        )
        is_synthetic = "SYNTHETIC" in text[:500].upper()

        chunk_index = 0
        for section, body in split_sections(text):
            start = 0
            while start < len(body):
                excerpt = body[start : start + 900].strip()

                if excerpt:
                    chunk_text = f"{section}\n{excerpt}"
                    point_id = str(
                        uuid5(
                            NAMESPACE_URL,
                            f"{source_path}:{source_version}:{chunk_index}",
                        )
                    )
                    chunks.append(
                        {
                            "id": point_id,
                            "text": chunk_text,
                            "metadata": {
                                "source_id": source_id,
                                "source_title": source_title,
                                "source_version": source_version,
                                "source_path": source_path,
                                "section": section,
                                "chunk_index": chunk_index,
                                "synthetic": is_synthetic,
                            },
                        }
                    )
                    chunk_index += 1

                if start + 900 >= len(body):
                    break
                start += 800

    return chunks


def ensure_collection() -> None:
    if client.collection_exists(collection_name):
        return

    client.create_collection(
        collection_name=collection_name,
        vectors_config=models.VectorParams(
            size=client.get_embedding_size(embedding_model),
            distance=models.Distance.COSINE,
        ),
    )


def search_reference_chunks(query: str, limit: int = 3) -> list[dict]:
    if not client.collection_exists(collection_name):
        return []

    response = client.query_points(
        collection_name=collection_name,
        query=models.Document(text=query, model=embedding_model),
        limit=limit,
        with_payload=True,
    )

    results = []
    for point in response.points:
        payload = point.payload or {}
        results.append(
            {
                "chunk_id": str(point.id),
                "score": point.score,
                "excerpt": payload.get("document", ""),
                "citation": {
                    "source_id": payload.get("source_id"),
                    "title": payload.get("source_title"),
                    "version": payload.get("source_version"),
                    "path": payload.get("source_path"),
                    "section": payload.get("section"),
                    "synthetic": payload.get("synthetic", False),
                },
            }
        )

    return results


@router.post("/reindex")
def reindex_reference_sources(
    admin: Annotated[dict, Depends(require_role("admin"))],
):
    chunks = load_reference_chunks()
    if not chunks:
        raise HTTPException(
            status_code=409,
            detail="No Markdown reference files were found to index.",
        )

    try:
        ensure_collection()
        client.upload_collection(
            collection_name=collection_name,
            vectors=[
                models.Document(text=chunk["text"], model=embedding_model)
                for chunk in chunks
            ],
            payload=[
                {"document": chunk["text"], **chunk["metadata"]}
                for chunk in chunks
            ],
            ids=[chunk["id"] for chunk in chunks],
        )
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not index reference material in Qdrant.",
        ) from exc

    record_audit_event(
        actor_email=admin["email"],
        event_type="reference_sources.indexed",
        target_type="reference_collection",
        target_id=collection_name,
        details={
            "chunk_count": len(chunks),
            "synthetic_sources_included": any(
                chunk["metadata"]["synthetic"] for chunk in chunks
            ),
        },
    )

    return {
        "collection": collection_name,
        "indexed_chunks": len(chunks),
        "message": "Reference material indexed.",
    }


@router.post("/search")
def search_references(
    request: ReferenceSearch,
    reviewer: Annotated[dict, Depends(require_role("reviewer"))],
):
    try:
        results = search_reference_chunks(request.query, request.limit)
    except Exception as exc:
        raise HTTPException(
            status_code=503,
            detail="Could not search reference material in Qdrant.",
        ) from exc

    if not results:
        raise HTTPException(
            status_code=409,
            detail="No reference material is indexed yet. Ask an administrator to index it.",
        )

    return {"query": request.query, "results": results}