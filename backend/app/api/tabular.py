from fastapi import APIRouter, HTTPException

from app.schemas.tabular import TabularAnalysisResponse, TabularQueryRequest, TabularQueryResponse, TabularSchemaResponse
from app.services.tabular import TabularQueryError, analyze_document, query_document

router = APIRouter(prefix="/api/tabular", tags=["tabular"])


@router.get("/schema/{document_id}", response_model=TabularSchemaResponse)
def get_schema(document_id: str):
    try:
        return analyze_document(document_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TabularQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/analyze/{document_id}", response_model=TabularAnalysisResponse)
def analyze(document_id: str):
    try:
        return analyze_document(document_id)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TabularQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.post("/query", response_model=TabularQueryResponse)
def query(request: TabularQueryRequest):
    try:
        return query_document(request.document_id, request.question, request.worksheet)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except TabularQueryError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
