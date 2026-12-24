from fastapi import APIRouter

from app.schemas.verification import VerificationCheckRequest, VerificationCheckResponse
from app.services.verification import check

router = APIRouter(prefix="/api/verification", tags=["verification"])


@router.post("/check", response_model=VerificationCheckResponse)
def check_answer(request: VerificationCheckRequest):
    return check(request)
