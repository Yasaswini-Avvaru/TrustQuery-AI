import hashlib
import json
import logging
import os
import re
import shutil
import threading
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4

import faiss
import numpy as np

from app.services import storage
from app.services.rag.embeddings import configured_model_name, embed_texts

logger = logging.getLogger(__name__)


class VectorStoreError(RuntimeError):
    pass


INDEX_ROOT = Path(os.getenv("RAG_INDEX_DIR", str(storage.STORAGE_ROOT / "vector_indexes"))).expanduser().resolve()
INDEX_ROOT.mkdir(parents=True, exist_ok=True)
_lock = threading.RLock()
_valid_id = re.compile(r"^[a-f0-9]{32}$")


def _doc_dir(document_id: str) -> Path:
    if not _valid_id.fullmatch(document_id):
        raise VectorStoreError("Invalid document ID.")
    return INDEX_ROOT / document_id


def _status_path(document_id: str) -> Path:
    return INDEX_ROOT / "statuses" / f"{document_id}.json"


def set_status(document_id: str, status: str, error: str | None = None) -> None:
    if status not in {"Pending", "Processing", "Indexed", "Failed"}:
        raise VectorStoreError("Invalid RAG index status.")
    path = _status_path(document_id)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(f".{path.name}.{uuid4().hex}.tmp")
    payload = {"status": status, "error": error, "updated_at": datetime.now(timezone.utc).isoformat()}
    try:
        temporary.write_text(json.dumps(payload), encoding="utf-8")
        os.replace(temporary, path)
    finally:
        temporary.unlink(missing_ok=True)


def get_status(document_id: str) -> str:
    path = _status_path(document_id)
    if not path.is_file():
        try:
            metadata = _metadata_for(document_id)
            return "Indexed" if metadata and metadata.get("model") == configured_model_name() else "Pending"
        except VectorStoreError:
            return "Failed"
    try:
        status = json.loads(path.read_text(encoding="utf-8")).get("status", "Pending")
        if status == "Indexed":
            metadata = _metadata_for(document_id)
            if not metadata or metadata.get("model") != configured_model_name():
                return "Pending"
        return status
    except (OSError, json.JSONDecodeError, VectorStoreError):
        return "Failed"


def _metadata_for(document_id: str) -> dict[str, Any] | None:
    path = _doc_dir(document_id) / "metadata.json"
    if not path.is_file():
        return None
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        raise VectorStoreError("Stored vector metadata is unavailable.") from exc


def index_document(document_id: str, filename: str, chunks: list[dict[str, Any]]) -> dict[str, Any]:
    if not chunks:
        raise VectorStoreError("No non-empty PDF chunks were available for indexing.")
    model_name = configured_model_name()
    digest_source = json.dumps([chunk["text"] for chunk in chunks], ensure_ascii=False, separators=(",", ":"))
    digest = hashlib.sha256(digest_source.encode("utf-8")).hexdigest()
    target = _doc_dir(document_id)
    with _lock:
        old = _metadata_for(document_id)
        if old and old.get("digest") == digest and old.get("model") == model_name and (target / "index.faiss").is_file():
            try:
                existing_index = faiss.read_index(str(target / "index.faiss"))
                if existing_index.ntotal == len(old.get("chunks", [])) and existing_index.d > 0:
                    set_status(document_id, "Indexed")
                    return {"status": "Indexed", "chunk_count": len(old["chunks"]), "reused": True}
            except Exception:
                pass

        try:
            vectors = embed_texts([chunk["text"] for chunk in chunks])
            if vectors.shape[0] != len(chunks) or vectors.shape[1] < 1:
                raise VectorStoreError("Embedding model returned an unexpected vector shape.")
            # Embeddings are L2-normalized, so inner product is cosine similarity.
            index = faiss.IndexFlatIP(int(vectors.shape[1]))
            index.add(vectors)
            temp_dir = INDEX_ROOT / f".{document_id}.{uuid4().hex}.staging"
            backup_dir = INDEX_ROOT / f".{document_id}.{uuid4().hex}.backup"
            temp_dir.mkdir(parents=True)
            try:
                faiss.write_index(index, str(temp_dir / "index.faiss"))
                metadata = {
                    "document_id": document_id,
                    "filename": filename,
                    "model": model_name,
                    "digest": digest,
                    "indexed_at": datetime.now(timezone.utc).isoformat(),
                    "chunks": chunks,
                }
                (temp_dir / "metadata.json").write_text(json.dumps(metadata, ensure_ascii=False), encoding="utf-8")
                if target.exists():
                    target.rename(backup_dir)
                try:
                    temp_dir.rename(target)
                except Exception:
                    if backup_dir.exists() and not target.exists():
                        backup_dir.rename(target)
                    raise
                if backup_dir.exists():
                    shutil.rmtree(backup_dir)
            finally:
                if temp_dir.exists():
                    shutil.rmtree(temp_dir)
                if backup_dir.exists():
                    shutil.rmtree(backup_dir)
            set_status(document_id, "Indexed")
            return {"status": "Indexed", "chunk_count": len(chunks), "reused": False}
        except VectorStoreError:
            raise
        except Exception as exc:
            raise VectorStoreError("The document could not be indexed.") from exc


def search(question: str, top_k: int, min_similarity: float, document_ids: set[str] | None = None) -> list[dict[str, Any]]:
    with _lock:
        try:
            query = embed_texts([question], task_type="RETRIEVAL_QUERY")
            if query.shape[0] != 1 or query.shape[1] < 1:
                raise VectorStoreError("The question embedding is empty.")
            results = []
            indexed_vectors = 0
            searched_indexes = 0
            index_dimensions = []
            raw_result_count = 0
            threshold_result_count = 0
            raw_scores_by_index = []
            if not INDEX_ROOT.exists():
                return results
            for directory in INDEX_ROOT.iterdir():
                if not directory.is_dir() or not _valid_id.fullmatch(directory.name):
                    continue
                if document_ids is not None and directory.name not in document_ids:
                    continue
                try:
                    metadata = _metadata_for(directory.name)
                    index_path = directory / "index.faiss"
                    if not metadata or metadata.get("model") != configured_model_name() or not index_path.is_file():
                        continue
                    index = faiss.read_index(str(index_path))
                except (VectorStoreError, RuntimeError, OSError):
                    set_status(directory.name, "Failed", "index_unavailable")
                    continue
                if index.d != query.shape[1] or index.ntotal == 0:
                    logger.warning(
                        "Skipping RAG index with incompatible dimensions or no vectors: document_id=%s query_dimension=%d index_dimension=%d vectors=%d",
                        directory.name,
                        query.shape[1],
                        index.d,
                        index.ntotal,
                    )
                    continue
                indexed_vectors += index.ntotal
                searched_indexes += 1
                index_dimensions.append((directory.name, index.d))
                scores, positions = index.search(query, min(top_k, index.ntotal))
                raw_result_count += len(positions[0])
                if len(scores[0]):
                    raw_scores_by_index.append(
                        (directory.name, [round(float(score), 4) for score in scores[0]])
                    )
                for score, position in zip(scores[0], positions[0]):
                    if position < 0 or float(score) < min_similarity:
                        continue
                    threshold_result_count += 1
                    chunk = metadata["chunks"][int(position)]
                    similarity = max(-1.0, min(1.0, float(score)))
                    results.append({
                        "chunk_id": chunk["chunk_id"],
                        "document_id": chunk["document_id"],
                        "filename": chunk["filename"],
                        "page_number": chunk["page_number"],
                        "text": chunk["text"],
                        "similarity": similarity,
                    })
            results.sort(key=lambda item: item["similarity"], reverse=True)
            logger.debug(
                "RAG search diagnostics: selected_document_count=%s searched_indexes=%d indexed_vectors=%d query_dimension=%d index_dimensions=%s top_k=%d min_similarity=%.4f raw_scores_by_index=%s raw_results=%d after_threshold=%d returned=%d",
                len(document_ids) if document_ids is not None else "all",
                searched_indexes,
                indexed_vectors,
                query.shape[1],
                index_dimensions,
                top_k,
                min_similarity,
                raw_scores_by_index,
                raw_result_count,
                threshold_result_count,
                min(len(results), top_k),
            )
            return results[:top_k]
        except VectorStoreError:
            raise
        except Exception as exc:
            raise VectorStoreError("Vector retrieval failed.") from exc


def delete_index(document_id: str) -> bool:
    directory = _doc_dir(document_id)
    with _lock:
        existed = directory.exists()
        if existed:
            shutil.rmtree(directory)
        _status_path(document_id).unlink(missing_ok=True)
        return existed
