from uuid import UUID
from pydantic import BaseModel, Field, StrictBool
from src.models.enums import Role
from datetime import datetime


class MessageAddRequestSchema(BaseModel):
    conversation_id: UUID
    content: str


class MessageAddSchema(MessageAddRequestSchema):
    role: Role
    response_meta: dict = Field(default_factory=dict)

class MessageSchema(MessageAddSchema):
    id: UUID
    created_at: datetime
    helpful: bool | None = None


class AnswerFeedback(BaseModel, extra="forbid"):
    helpful: StrictBool | None


class MessageSourceAddSchema(BaseModel):
    message_id: UUID
    chunk_id: UUID
    relevance_score: float
    
class MessageSourceSchema(MessageSourceAddSchema):
    id: UUID

