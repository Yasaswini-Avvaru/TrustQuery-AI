import hashlib
import os
import re
from typing import Any


def chunk_pdf_pages(
    document_id: str,
    filename: str,
    pages: list[dict[str, Any]],
    chunk_size: int | None = None,
    overlap: int | None = None,
) -> list[dict[str, Any]]:
    size = chunk_size if chunk_size is not None else int(os.getenv("RAG_CHUNK_SIZE", "180"))
    shared = overlap if overlap is not None else int(os.getenv("RAG_CHUNK_OVERLAP", "35"))
    if size < 1 or shared < 0 or shared >= size:
        raise ValueError("RAG chunk size must be positive and overlap must be smaller than chunk size.")

    chunks = []
    seen_page_chunks: set[tuple[int, str]] = set()
    step = size - shared
    for page in pages:
        page_number = page.get("page_number")
        text = re.sub(r"\s+", " ", str(page.get("text", ""))).strip()
        words = text.split()
        if not words or not isinstance(page_number, int) or page_number < 1:
            continue
        start = 0
        sequence = 0
        while start < len(words):
            end = min(start + size, len(words))
            chunk_text = " ".join(words[start:end]).strip()
            canonical = (page_number, chunk_text.casefold())
            if chunk_text and canonical not in seen_page_chunks:
                seen_page_chunks.add(canonical)
                digest = hashlib.sha256(chunk_text.encode("utf-8")).hexdigest()[:12]
                chunks.append({
                    "chunk_id": f"{document_id}-{page_number}-{sequence}-{digest}",
                    "document_id": document_id,
                    "filename": filename,
                    "page_number": page_number,
                    "start_word": start,
                    "text": chunk_text,
                })
            if end == len(words):
                break
            start += step
            sequence += 1
    return chunks
