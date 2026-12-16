from datetime import datetime

from sqlalchemy import Computed, DateTime, Index, String, Text, func, Boolean, text
from sqlalchemy.dialects.postgresql import JSONB, TSVECTOR

from src.database import Base
from sqlalchemy.orm import Mapped, mapped_column


class DocumentORM(Base):
    __tablename__ = "documents"
    is_archived: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("false"))
    source_type: Mapped[str] = mapped_column(String(50), nullable=False)
    source_url: Mapped[str] = mapped_column(Text(), nullable=False)
    title: Mapped[str] = mapped_column(String(512), nullable=False)
    search_text: Mapped[str | None] = mapped_column(Text, Computed("lower(title)", persisted=True), deferred=True)
    lexemes: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed("to_tsvector('russian'::regconfig, lower(title))", persisted=True), deferred=True
    )
    __table_args__ = (
        Index("ix_documents_lexemes", lexemes, postgresql_using="gin"),
        Index("ix_documents_trgm", search_text, postgresql_using="gin",
              postgresql_ops={"search_text": "gin_trgm_ops"}),
    )
    content: Mapped[str] = mapped_column(Text(), nullable=False)
    checksum: Mapped[str] = mapped_column(String(64), nullable=False)
    manufacturer: Mapped[str | None] = mapped_column(String(100))
    equipment_models: Mapped[list[str]] = mapped_column(JSONB, default=list, server_default="[]")
    software_version: Mapped[str | None] = mapped_column(String(100))
    page_number: Mapped[int | None] = mapped_column()
    images: Mapped[list[dict]] = mapped_column(JSONB, default=list, server_default="[]")
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        server_default=func.now(),
        nullable=False
    )
