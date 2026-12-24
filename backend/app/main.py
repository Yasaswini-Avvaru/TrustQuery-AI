import os
import re
import logging
from datetime import datetime, timezone
from pathlib import Path

from dotenv import load_dotenv
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware

from app.services.extraction import DocumentExtractionError, extract_document
from app.services import storage
from app.services.rag import vector_store
from app.api.rag import router as rag_router
from app.api.tabular import router as tabular_router
from app.api.hybrid import router as hybrid_router
from app.api.verification import router as verification_router

logger = logging.getLogger(__name__)

load_dotenv()


def _allowed_origins() -> list[str]:
    raw_origins = os.getenv("CORS_ORIGINS", "http://localhost:5173,http://127.0.0.1:5173")
    return [origin.strip() for origin in raw_origins.split(",") if origin.strip()]


app = FastAPI(title="TrustQuery AI API", version="0.1.0")
app.add_middleware(
    CORSMiddleware,
    allow_origins=_allowed_origins(),
    allow_credentials=True,
    allow_methods=["GET", "POST", "DELETE"],
    allow_headers=["*"],
)
app.include_router(rag_router)
app.include_router(tabular_router)
app.include_router(hybrid_router)
app.include_router(verification_router)
MAX_UPLOAD_SIZE = max(1, int(os.getenv("MAX_UPLOAD_SIZE_MB", "25"))) * 1024 * 1024
ALLOWED_EXTENSIONS = {".pdf", ".xlsx", ".csv"}


@app.get("/api/health")
def health_check() -> dict[str, str]:
    return {"status": "ok", "service": "TrustQuery AI API"}


def _display_filename(filename: str | None) -> str:
    raw = (filename or "").replace("\\", "/").rsplit("/", 1)[-1]
    safe = "".join(character for character in raw if character.isprintable() and character not in "<>:\"|?*").strip(" .")
    return safe[:240] or "unnamed-document"


async def _store_upload(upload: UploadFile) -> dict:
    filename = _display_filename(upload.filename)
    extension = Path(filename).suffix.lower()
    if extension not in ALLOWED_EXTENSIONS:
        raise DocumentExtractionError("Unsupported file type. Upload a PDF, XLSX or CSV file.")

    temp_path = storage.staging_path()
    size = 0
    try:
        with temp_path.open("wb") as destination:
            while chunk := await upload.read(1024 * 1024):
                size += len(chunk)
                if size > MAX_UPLOAD_SIZE:
                    raise DocumentExtractionError(f"File exceeds the {MAX_UPLOAD_SIZE // (1024 * 1024)} MB upload limit.")
                destination.write(chunk)
        if size == 0:
            raise DocumentExtractionError("The uploaded file is empty.")

        with temp_path.open("rb") as source:
            signature = source.read(8)
        if extension == ".pdf" and not signature.startswith(b"%PDF-"):
            raise DocumentExtractionError("The file contents do not match a PDF document.")
        if extension == ".xlsx" and not signature.startswith(b"PK"):
            raise DocumentExtractionError("The file contents do not match an XLSX workbook.")

        extracted = extract_document(temp_path, extension)
        document_id = storage.new_document_id()
        metadata = {
            "id": document_id,
            "name": filename,
            "file_type": extension[1:],
            "size_bytes": size,
            "status": "completed",
            "uploaded_at": datetime.now(timezone.utc).isoformat(),
            "preview": extracted.get("text_preview", ""),
            "page_count": extracted.get("page_count"),
            "worksheet_count": extracted.get("worksheet_count"),
            "row_count": extracted.get("row_count"),
        }
        storage.save_document(metadata, extracted, temp_path)
        return {"success": True, "document": metadata}
    finally:
        temp_path.unlink(missing_ok=True)


@app.post("/api/documents/upload")
async def upload_documents(files: list[UploadFile] = File(...)) -> dict:
    results = []
    for upload in files:
        try:
            results.append(await _store_upload(upload))
        except DocumentExtractionError as exc:
            results.append({"success": False, "filename": _display_filename(upload.filename), "error": str(exc)})
        except Exception:
            logger.exception("Unexpected failure while processing uploaded document")
            results.append({"success": False, "filename": _display_filename(upload.filename), "error": "The file could not be stored or processed."})
        finally:
            await upload.close()
    return {
        "documents": [result["document"] for result in results if result["success"]],
        "results": results,
    }


@app.get("/api/documents")
def get_documents() -> dict:
    documents = [
        {**document, "rag_status": vector_store.get_status(document["id"])}
        for document in storage.list_documents()
    ]
    return {"documents": documents, "count": len(documents)}


def _validated_document_id(document_id: str) -> str:
    if not re.fullmatch(r"[a-f0-9]{32}", document_id):
        raise HTTPException(status_code=404, detail="Document not found")
    return document_id


@app.get("/api/documents/{document_id}")
def get_document(document_id: str) -> dict:
    record = storage.get_document(_validated_document_id(document_id))
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return {
        "document": {**record["metadata"], "rag_status": vector_store.get_status(document_id)},
        "extracted_content": record["content"],
    }


@app.get("/api/documents/{document_id}/status")
def get_document_status(document_id: str) -> dict:
    record = storage.get_document(_validated_document_id(document_id))
    if record is None:
        raise HTTPException(status_code=404, detail="Document not found")
    return {"document_id": document_id, "status": record["metadata"]["status"]}


@app.delete("/api/documents/{document_id}")
def remove_document(document_id: str) -> dict:
    document_id = _validated_document_id(document_id)
    vector_store.delete_index(document_id)
    if not storage.delete_document(document_id):
        raise HTTPException(status_code=404, detail="Document not found")
    return {"deleted": True, "document_id": document_id}
