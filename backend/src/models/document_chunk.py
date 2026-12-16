from uuid import UUID

from src.database import Base
from sqlalchemy import Boolean, Computed, ForeignKey, Index, Text, true
from sqlalchemy.dialects.postgresql import TSVECTOR
from sqlalchemy.orm import Mapped, mapped_column
from pgvector.sqlalchemy import VECTOR

class DocumentChunkORM(Base):
    __tablename__ = 'document_chunks'
    document_id: Mapped[UUID] = mapped_column(ForeignKey('documents.id'))
    chunk_index: Mapped[int] = mapped_column()
    content: Mapped[str] = mapped_column(Text())
    search_text: Mapped[str | None] = mapped_column(Text, Computed("lower(content)", persisted=True), deferred=True)
    lexemes: Mapped[str | None] = mapped_column(
        TSVECTOR, Computed("to_tsvector('russian'::regconfig, lower(content))", persisted=True), deferred=True
    )
    embedding: Mapped[list[float]] = mapped_column(VECTOR(1024))
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, server_default=true())
    __table_args__ = (
        Index("ix_document_chunks_lexemes", lexemes, postgresql_using="gin", postgresql_where=is_active.is_(True)),
        Index("ix_document_chunks_trgm", search_text, postgresql_using="gin",
              postgresql_ops={"search_text": "gin_trgm_ops"}, postgresql_where=is_active.is_(True)),
    )
