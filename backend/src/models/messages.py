from datetime import datetime
from uuid import UUID
from sqlalchemy.orm import Mapped, mapped_column
from sqlalchemy import ForeignKey, DateTime, Text, func, text, Index
from sqlalchemy.dialects.postgresql import JSONB
from src.models.enums import Role
from src.database import Base




class MessageORM(Base):
    __tablename__ = "messages"
    __table_args__ = (
        Index("ix_messages_conversation_time", "conversation_id", "created_at"),
        Index("ix_messages_rated_at", "rated_at", postgresql_where=text("rated_at IS NOT NULL")),
    )
    helpful: Mapped[bool | None] = mapped_column()
    rated_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True))
    response_meta: Mapped[dict] = mapped_column(JSONB, nullable=False, server_default=text("'{}'::jsonb"))
    conversation_id: Mapped[UUID] = mapped_column(ForeignKey('conversations.id'))
    role: Mapped[Role] = mapped_column(nullable=False)
    content: Mapped[str] = mapped_column(Text(), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.clock_timestamp(),
        nullable=False
    )
