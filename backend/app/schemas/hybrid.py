from typing import Literal

from pydantic import BaseModel, Field, field_validator


class HybridAskRequest(BaseModel):
    question: str = Field(min_length=2, max_length=2000)
    document_ids: list[str] = Field(min_length=1, max_length=20)
    conversation_context: str | None = Field(default=None, max_length=4000)

    @field_validator("question")
    @classmethod
    def clean_question(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Question must contain at least two non-space characters.")
        return value

    @field_validator("document_ids")
    @classmethod
    def unique_valid_ids(cls, value: list[str]) -> list[str]:
        if any(len(item) != 32 or any(character not in "0123456789abcdef" for character in item) for item in value):
            raise ValueError("Document IDs must be 32 lowercase hexadecimal characters.")
        if len(set(value)) != len(value):
            raise ValueError("Selected document IDs must be unique.")
        return value


class HybridEvidence(BaseModel):
    document_id: str
    filename: str
    document_type: str
    page_number: int | None = None
    text: str | None = None
    worksheet: str | None = None
    row_number: int | None = None
    column_names: list[str] = Field(default_factory=list)
    cells: dict[str, str] = Field(default_factory=dict)
    chunk_id: str | None = None
    similarity: float | None = None


class HybridCalculation(BaseModel):
    document_id: str
    document_name: str
    document_type: str
    worksheet: str | None = None
    operation: str
    formula: str
    result: object
    explanation: str
    source_references: list[HybridEvidence]


class HybridAskResponse(BaseModel):
    question: str
    classification: Literal["pdf", "tabular", "both", "clarification"]
    answer: str
    pdf_evidence: list[HybridEvidence]
    tabular_evidence: list[HybridCalculation]
    calculations: list[HybridCalculation]
    limitations: list[str]
