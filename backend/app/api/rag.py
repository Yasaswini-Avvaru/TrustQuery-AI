import os
import re

from fastapi import APIRouter, HTTPException

from app.schemas.rag import AskResponse, IndexResponse, SearchRequest, SearchResponse
from app.services import storage
from app.services.rag import llm, vector_store
from app.services.rag.chunking import chunk_pdf_pages
from app.services.rag.embeddings import EmbeddingError
from app.services.rag.vector_store import VectorStoreError

router = APIRouter(prefix="/api/rag", tags=["RAG"])
INSUFFICIENT_EVIDENCE = llm.INSUFFICIENT_EVIDENCE


def _document_id(value: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{32}", value):
        raise HTTPException(status_code=404, detail="Document not found")
    return value


def _find_document(document_id: str) -> dict:
    record = storage.get_document(_document_id(document_id))
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return record


def _top_k(request: SearchRequest) -> int:
    return request.top_k if request.top_k is not None else max(1, min(20, int(os.getenv("RAG_TOP_K", "4"))))


def _retrieve(request: SearchRequest) -> list[dict]:
    try:
        threshold = float(os.getenv("RAG_MIN_SIMILARITY", "0.20"))
        if not -1 <= threshold <= 1:
            raise ValueError
        return vector_store.search(request.question, _top_k(request), threshold)
    except (EmbeddingError, VectorStoreError, ValueError) as exc:
        raise HTTPException(status_code=503, detail="Semantic retrieval is temporarily unavailable.") from exc


@router.post("/index/{document_id}", response_model=IndexResponse)
def index_pdf_document(document_id: str) -> dict:
    record = _find_document(document_id)
    metadata = record["metadata"]
    if metadata.get("file_type") != "pdf":
        raise HTTPException(status_code=400, detail="Only uploaded PDF documents can be indexed for RAG.")
    pages = record.get("content", {}).get("pages", [])
    if not pages or not any(str(page.get("text", "")).strip() for page in pages):
        vector_store.set_status(document_id, "Failed", "empty_text")
        raise HTTPException(status_code=422, detail="The PDF has no extractable text to index.")
    try:
        vector_store.set_status(document_id, "Processing")
        chunks = chunk_pdf_pages(document_id, metadata["name"], pages)
        result = vector_store.index_document(document_id, metadata["name"], chunks)
        return {"document_id": document_id, **result}
    except (EmbeddingError, VectorStoreError, ValueError) as exc:
        vector_store.set_status(document_id, "Failed", "indexing_failed")
        raise HTTPException(status_code=503, detail="The PDF could not be indexed. Check the embedding model configuration.") from exc


@router.post("/search", response_model=SearchResponse)
def search_documents(request: SearchRequest) -> dict:
    return {"question": request.question, "matches": _retrieve(request)}


@router.post("/ask", response_model=AskResponse)
def ask_documents(request: SearchRequest) -> dict:
    matches = _retrieve(request)
    if not matches:
        return {"question": request.question, "answer": INSUFFICIENT_EVIDENCE, "evidence": [], "citations": []}
    try:
        answer, citations = llm.answer_question(request.question, matches)
    except llm.LLMProviderError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    return {"question": request.question, "answer": answer, "evidence": matches, "citations": citations}


@router.delete("/index/{document_id}")
def delete_pdf_index(document_id: str) -> dict:
    document_id = _document_id(document_id)
    if not vector_store.delete_index(document_id):
        raise HTTPException(status_code=404, detail="Document index not found")
    return {"deleted": True, "document_id": document_id, "document_preserved": True}
