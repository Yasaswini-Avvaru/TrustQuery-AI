from pydantic import BaseModel, ConfigDict, Field, field_validator


class SearchRequest(BaseModel):
    model_config = ConfigDict(
        json_schema_extra={
            "examples": [
                {
                    "question": "How many individual growing beds are available?",
                    "top_k": 3,
                }
            ]
        }
    )

    question: str = Field(min_length=2, max_length=2000)
    top_k: int | None = Field(default=None, ge=1, le=20)

    @field_validator("question")
    @classmethod
    def question_must_not_be_blank(cls, value: str) -> str:
        value = value.strip()
        if len(value) < 2:
            raise ValueError("Question must contain at least two non-space characters.")
        return value


class EvidenceChunk(BaseModel):
    chunk_id: str
    document_id: str
    filename: str
    page_number: int = Field(ge=1)
    text: str
    similarity: float = Field(ge=-1.0, le=1.0)


class SearchResponse(BaseModel):
    question: str
    matches: list[EvidenceChunk]


class IndexResponse(BaseModel):
    document_id: str
    status: str
    chunk_count: int = Field(ge=0)
    reused: bool


class AskResponse(BaseModel):
    question: str
    answer: str
    evidence: list[EvidenceChunk]
    citations: list[EvidenceChunk]
