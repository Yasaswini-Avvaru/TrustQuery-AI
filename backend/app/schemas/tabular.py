from typing import Any

from pydantic import BaseModel, Field, field_validator


class TabularQueryRequest(BaseModel):
    document_id: str = Field(pattern=r"^[a-f0-9]{32}$")
    question: str = Field(min_length=2, max_length=2000)
    worksheet: str | None = Field(default=None, min_length=1, max_length=128)

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Question must contain at least two non-space characters.")
        return value


class TabularColumnSchema(BaseModel):
    name: str
    data_type: str
    semantic_type: str
    missing_values: int
    distinct_values: int


class TabularDatasetSchema(BaseModel):
    worksheet: str | None = None
    columns: list[TabularColumnSchema]
    row_count: int
    duplicate_rows: int


class TabularSchemaResponse(BaseModel):
    document_id: str
    document_name: str
    file_type: str
    datasets: list[TabularDatasetSchema]


class TabularAnalysisResponse(TabularSchemaResponse):
    assumptions: list[str]


class TabularQueryResponse(BaseModel):
    document_id: str
    document_name: str
    worksheet: str | None = None
    question: str
    operation: str
    formula: str
    result: Any
    explanation: str
    source_references: list[dict[str, Any]]
    assumptions: list[str]
