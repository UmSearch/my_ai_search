from pydantic import BaseModel, Field
from src.models.enums import Role
from uuid import UUID
from datetime import datetime

class ConversationAddSchema(BaseModel):
    pass

class ConversationSchema(BaseModel):
    id: UUID
    created_at: datetime
    title: str = "Новый диалог"


class ConversationSummary(ConversationSchema):
    updated_at: datetime
    preview: str | None
    last_message_id: UUID | None


class HistorySearch(BaseModel, str_strip_whitespace=True):
    query: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00]+$")
    guest_ids: list[UUID] = Field(default_factory=list, max_length=10000)
    offset: int = Field(default=0, ge=0)
    limit: int = Field(default=25, ge=1, le=100)


class HistoryMatch(BaseModel):
    conversation_id: UUID
    message_id: UUID
    created_at: datetime
    role: Role
    excerpt: str


class HistoryResults(BaseModel):
    items: list[HistoryMatch]
    has_more: bool
