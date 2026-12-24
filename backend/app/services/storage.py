import json
import os
import shutil
from pathlib import Path
from typing import Any
from uuid import uuid4

from dotenv import load_dotenv

load_dotenv()
DEFAULT_ROOT = Path(__file__).resolve().parents[2] / "storage"
STORAGE_ROOT = Path(os.getenv("DOCUMENT_STORAGE_DIR", str(DEFAULT_ROOT))).expanduser().resolve()
ORIGINALS_DIR = STORAGE_ROOT / "originals"
EXTRACTED_DIR = STORAGE_ROOT / "extracted"
STAGING_DIR = STORAGE_ROOT / "staging"
for directory in (ORIGINALS_DIR, EXTRACTED_DIR, STAGING_DIR):
    directory.mkdir(parents=True, exist_ok=True)


def new_document_id() -> str:
    return uuid4().hex


def original_path(document_id: str, extension: str) -> Path:
    return ORIGINALS_DIR / f"{document_id}{extension}"


def staging_path() -> Path:
    return STAGING_DIR / f"{uuid4().hex}.upload"


def save_document(metadata: dict[str, Any], extracted: dict[str, Any], source: Path) -> None:
    document_id = metadata["id"]
    target = original_path(document_id, f".{metadata['file_type']}")
    metadata_target = EXTRACTED_DIR / f"{document_id}.json"
    temporary_metadata = EXTRACTED_DIR / f".{document_id}.tmp"
    shutil.move(str(source), target)
    try:
        with temporary_metadata.open("w", encoding="utf-8") as output:
            json.dump({"metadata": metadata, "content": extracted}, output, ensure_ascii=False, default=str)
        os.replace(temporary_metadata, metadata_target)
    except Exception:
        target.unlink(missing_ok=True)
        temporary_metadata.unlink(missing_ok=True)
        raise


def _read(document_id: str) -> dict[str, Any] | None:
    path = EXTRACTED_DIR / f"{document_id}.json"
    if not path.is_file():
        return None
    try:
        with path.open(encoding="utf-8") as source:
            return json.load(source)
    except (OSError, json.JSONDecodeError):
        return None


def get_document(document_id: str) -> dict[str, Any] | None:
    return _read(document_id)


def list_documents() -> list[dict[str, Any]]:
    documents = []
    for path in EXTRACTED_DIR.glob("*.json"):
        record = _read(path.stem)
        if record:
            documents.append(record["metadata"])
    return sorted(documents, key=lambda item: item.get("uploaded_at", ""), reverse=True)


def delete_document(document_id: str) -> bool:
    record = _read(document_id)
    if record is None:
        return False
    (EXTRACTED_DIR / f"{document_id}.json").unlink(missing_ok=True)
    (ORIGINALS_DIR / f"{document_id}.{record['metadata']['file_type']}").unlink(missing_ok=True)
    return True
