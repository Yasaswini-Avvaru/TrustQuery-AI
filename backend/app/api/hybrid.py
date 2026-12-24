from fastapi import APIRouter, HTTPException

from app.schemas.hybrid import HybridAskRequest, HybridAskResponse
from app.services.hybrid import HybridServiceError, ask

router = APIRouter(prefix="/api/hybrid", tags=["hybrid"])


@router.post("/ask", response_model=HybridAskResponse)
def ask_hybrid(request: HybridAskRequest):
    try:
        return ask(request.question, request.document_ids, request.conversation_context)
    except FileNotFoundError as exc:
        raise HTTPException(status_code=404, detail="One or more selected documents were not found.") from exc
    except HybridServiceError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc
    except RuntimeError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
