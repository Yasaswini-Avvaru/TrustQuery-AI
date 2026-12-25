import os
import logging
import threading
import json
import urllib.error
import urllib.request
from time import perf_counter

import numpy as np


class EmbeddingError(RuntimeError):
    pass


logger = logging.getLogger(__name__)
_model = None
_model_name = None
_model_lock = threading.Lock()


def configured_model_name() -> str:
    provider = os.getenv("RAG_EMBEDDING_PROVIDER", "sentence-transformers").strip().lower()
    if provider == "gemini":
        model = os.getenv("RAG_EMBEDDING_MODEL", "gemini-embedding-001").strip()
        try:
            dimensions = int(os.getenv("RAG_EMBEDDING_DIMENSION", "768"))
        except ValueError:
            return f"gemini:{model}:invalid-dimension"
        return f"gemini:{model}:{dimensions}"
    return os.getenv("RAG_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")


def _gemini_embed_texts(texts: list[str], task_type: str) -> np.ndarray:
    api_key = os.getenv("GEMINI_API_KEY", "").strip()
    if not api_key:
        raise EmbeddingError("Gemini embeddings are selected but GEMINI_API_KEY is not configured on the backend.")

    model_name = os.getenv("RAG_EMBEDDING_MODEL", "gemini-embedding-001").strip()
    try:
        dimensions = int(os.getenv("RAG_EMBEDDING_DIMENSION", "768"))
    except ValueError as exc:
        raise EmbeddingError("Gemini embedding dimension must be an integer.") from exc
    if not model_name or not 128 <= dimensions <= 3072 or dimensions % 128:
        raise EmbeddingError("Gemini embedding model or dimension configuration is invalid.")

    endpoint = f"https://generativelanguage.googleapis.com/v1beta/models/{model_name}:batchEmbedContents"
    batches: list[np.ndarray] = []
    # Keep each request comfortably within the provider's documented input limits.
    for offset in range(0, len(texts), 32):
        batch = texts[offset : offset + 32]
        payload = {
            "requests": [
                {
                    "model": f"models/{model_name}",
                    "content": {"parts": [{"text": text}]},
                    "taskType": task_type,
                    "outputDimensionality": dimensions,
                }
                for text in batch
            ]
        }
        request = urllib.request.Request(
            endpoint,
            data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
            headers={"Content-Type": "application/json", "x-goog-api-key": api_key},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=60) as response:
                body = json.loads(response.read().decode("utf-8"))
            vectors = [entry["values"] for entry in body["embeddings"]]
            if len(vectors) != len(batch):
                raise ValueError("Gemini returned a different number of embeddings than requested.")
            batches.append(np.asarray(vectors, dtype=np.float32))
        except urllib.error.HTTPError as exc:
            # Do not include the request object or headers in errors: they contain the API key.
            raise EmbeddingError(f"Gemini embedding request failed with HTTP {exc.code}.") from None
        except (urllib.error.URLError, TimeoutError, OSError, json.JSONDecodeError, KeyError, TypeError, ValueError):
            raise EmbeddingError("Gemini did not return a valid embedding response.") from None

    result = np.vstack(batches)
    if result.ndim != 2 or result.shape != (len(texts), dimensions) or not np.isfinite(result).all():
        raise EmbeddingError("Gemini returned embedding vectors with an unexpected shape or values.")
    norms = np.linalg.norm(result, axis=1, keepdims=True)
    if np.any(norms == 0):
        raise EmbeddingError("Gemini returned an empty embedding vector.")
    return result / norms


def _get_model():
    global _model, _model_name
    model_name = configured_model_name()
    if _model is None or _model_name != model_name:
        with _model_lock:
            if _model is None or _model_name != model_name:
                try:
                    from sentence_transformers import SentenceTransformer

                    started_at = perf_counter()
                    logger.info("Loading sentence embedding model model=%s device=cpu", model_name)
                    _model = SentenceTransformer(model_name, device="cpu")
                    _model_name = model_name
                    logger.info("Sentence embedding model loaded model=%s elapsed_seconds=%.2f", model_name, perf_counter() - started_at)
                except Exception as exc:
                    logger.exception("Sentence embedding model load failed model=%s", model_name)
                    raise EmbeddingError("The configured sentence embedding model could not be loaded.") from exc
    return _model


def embed_texts(texts: list[str], task_type: str = "RETRIEVAL_DOCUMENT") -> np.ndarray:
    if not texts:
        return np.empty((0, 0), dtype=np.float32)
    started_at = perf_counter()
    try:
        provider = os.getenv("RAG_EMBEDDING_PROVIDER", "sentence-transformers").strip().lower()
        if provider == "gemini":
            vectors = _gemini_embed_texts(texts, task_type)
        elif provider == "sentence-transformers":
            vectors = _get_model().encode(
                texts,
                convert_to_numpy=True,
                normalize_embeddings=True,
                show_progress_bar=False,
            )
        else:
            raise EmbeddingError("Unsupported RAG_EMBEDDING_PROVIDER. Choose sentence-transformers or gemini.")
        result = np.asarray(vectors, dtype=np.float32)
        if result.ndim != 2 or result.shape[0] != len(texts) or not np.isfinite(result).all():
            raise ValueError("Embedding model returned invalid vectors.")
        logger.info(
            "Text embeddings generated provider=%s count=%d dimension=%d elapsed_seconds=%.2f",
            os.getenv("RAG_EMBEDDING_PROVIDER", "sentence-transformers").strip().lower(),
            result.shape[0],
            result.shape[1],
            perf_counter() - started_at,
        )
        return result
    except EmbeddingError:
        raise
    except Exception as exc:
        logger.exception(
            "Text embedding generation failed provider=%s input_count=%d",
            os.getenv("RAG_EMBEDDING_PROVIDER", "sentence-transformers").strip().lower(),
            len(texts),
        )
        raise EmbeddingError("Text embedding generation failed.") from exc
