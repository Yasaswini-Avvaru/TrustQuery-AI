from decimal import Decimal
from typing import Any, Literal

from pydantic import BaseModel, Field, field_validator, model_validator


VerificationStatus = Literal["SUPPORTED", "PARTIALLY_SUPPORTED", "CONFLICTING_EVIDENCE", "INSUFFICIENT_EVIDENCE"]


class CalculationEvidence(BaseModel):
    operation: Literal["sum", "average", "count", "min", "max", "difference", "percentage"]
    operands: list[Decimal] = Field(min_length=1, max_length=10000)
    result: Decimal
    unit: str | None = Field(default=None, max_length=32)
    period: str | None = Field(default=None, max_length=64)


class EvidenceRecord(BaseModel):
    document_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    filename: str = Field(min_length=1, max_length=240)
    document_type: Literal["pdf", "xlsx", "csv", "calculation"]
    text: str | None = Field(default=None, max_length=20000)
    page_number: int | None = Field(default=None, ge=1)
    worksheet: str | None = Field(default=None, max_length=128)
    row_number: int | None = Field(default=None, ge=1)
    column_names: list[str] = Field(default_factory=list, max_length=100)
    cells: dict[str, str] = Field(default_factory=dict, max_length=100)
    metric: str | None = Field(default=None, max_length=128)
    period: str | None = Field(default=None, max_length=64)
    unit: str | None = Field(default=None, max_length=32)
    value: Decimal | None = None
    calculation: CalculationEvidence | None = None
    source_references: list[dict[str, Any]] = Field(default_factory=list, max_length=200)

    @model_validator(mode="after")
    def require_source_locator(self):
        if self.document_type == "pdf" and self.page_number is None:
            raise ValueError("PDF evidence must include a page number.")
        if self.document_type == "xlsx" and not self.worksheet:
            raise ValueError("Excel evidence must include a worksheet name.")
        if self.document_type == "csv" and self.row_number is None and not self.source_references:
            raise ValueError("CSV evidence must include a row number or source references.")
        if self.document_type == "calculation" and self.value is None and self.calculation is None:
            raise ValueError("Calculation evidence must include a value or calculation metadata.")
        if self.value is None and self.text is None and self.calculation is None:
            raise ValueError("Evidence must include text, a numeric value, or a calculation.")
        return self


class VerificationCheckRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    generated_answer: str = Field(min_length=1, max_length=12000)
    evidence: list[EvidenceRecord] = Field(default_factory=list, max_length=200)
    document_ids: list[str] = Field(default_factory=list, max_length=30)

    @field_validator("question", "generated_answer")
    @classmethod
    def trim_text(cls, value: str) -> str:
        value = value.strip()
        if not value:
            raise ValueError("Text must not be blank.")
        return value

    @field_validator("document_ids")
    @classmethod
    def validate_document_ids(cls, value: list[str]) -> list[str]:
        if any(len(item) != 32 or any(character not in "0123456789abcdef" for character in item) for item in value):
            raise ValueError("Document IDs must be 32 lowercase hexadecimal characters.")
        if len(set(value)) != len(value):
            raise ValueError("Document IDs must be unique.")
        return value

    @model_validator(mode="after")
    def evidence_must_belong_to_selected_documents(self):
        allowed = set(self.document_ids)
        if any(item.document_id not in allowed for item in self.evidence):
            raise ValueError("Every evidence record must refer to a selected document ID.")
        return self


class ClaimResult(BaseModel):
    claim_text: str
    claim_type: Literal["factual", "opinion"]
    claim_categories: list[Literal["numerical", "date", "name", "comparison", "descriptive"]]
    status: VerificationStatus
    citation_present: bool
    supporting_evidence: list[EvidenceRecord]
    contradicting_evidence: list[EvidenceRecord]
    explanation: str


class VerificationCheckResponse(BaseModel):
    overall_status: VerificationStatus
    original_answer: str
    claims: list[ClaimResult]
    contradictions: list[str]
    suggested_corrected_answer: str
    explanation: str
