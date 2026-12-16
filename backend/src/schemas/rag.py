from uuid import UUID

from pydantic import BaseModel, Field
from enum import StrEnum

class RAGStatus(StrEnum):
    ANSWERED = 'answered'
    NOT_FOUND = 'not_found'
    OFF_TOPIC = 'off_topic'

class RAGChunkSourceSchema(BaseModel):
    chunk_id: UUID
    score: float

class SourceSchema(BaseModel):
    document_id: UUID
    chunk_id: UUID
    title: str
    url: str
    score: float


class AnswerIllustration(BaseModel):
    """Номер строки и позиция значка в тексте ответа отсчитываются от нуля."""

    filename: str
    caption: str
    line_index: int = Field(ge=0)
    inline_offset: int | None = Field(default=None, ge=0)


class RAGResultSchema(BaseModel):
    status: RAGStatus
    answer: str | None
    escalation_reason: str | None = None
    sources: list[SourceSchema] = Field(default_factory=list)
    confidence: float | None = None
    used_chunks: list[RAGChunkSourceSchema] = Field(default_factory=list)
    illustrations: list[AnswerIllustration] = Field(default_factory=list)


