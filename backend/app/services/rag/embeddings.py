import os
import threading

import numpy as np


class EmbeddingError(RuntimeError):
    pass


_model = None
_model_name = None
_model_lock = threading.Lock()


def configured_model_name() -> str:
    return os.getenv("RAG_EMBEDDING_MODEL", "sentence-transformers/all-MiniLM-L6-v2")


def _get_model():
    global _model, _model_name
    model_name = configured_model_name()
    if _model is None or _model_name != model_name:
        with _model_lock:
            if _model is None or _model_name != model_name:
                try:
                    from sentence_transformers import SentenceTransformer

                    _model = SentenceTransformer(model_name, device="cpu")
                    _model_name = model_name
                except Exception as exc:
                    raise EmbeddingError("The configured sentence embedding model could not be loaded.") from exc
    return _model


def embed_texts(texts: list[str]) -> np.ndarray:
    if not texts:
        return np.empty((0, 0), dtype=np.float32)
    try:
        vectors = _get_model().encode(
            texts,
            convert_to_numpy=True,
            normalize_embeddings=True,
            show_progress_bar=False,
        )
        result = np.asarray(vectors, dtype=np.float32)
        if result.ndim != 2 or result.shape[0] != len(texts) or not np.isfinite(result).all():
            raise ValueError("Embedding model returned invalid vectors.")
        return result
    except EmbeddingError:
        raise
    except Exception as exc:
        raise EmbeddingError("Text embedding generation failed.") from exc
