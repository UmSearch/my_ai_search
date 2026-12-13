"""add hnsw index for document chunk embeddings

Revision ID: 20261213hnsw01
Revises: customer_application_01
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op

# revision identifiers, used by Alembic.
revision: str = "20261213hnsw01"
down_revision: Union[str, Sequence[str], None] = "customer_application_01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # HNSW-индекс по косинусному расстоянию: поиск vector_search перестаёт
    # быть полным seq-scan по document_chunks.embedding.
    # m/ef_construction — разумный дефолт для размерности 1024.
    op.execute(
        """
        CREATE INDEX IF NOT EXISTS ix_document_chunks_embedding_hnsw
        ON document_chunks USING hnsw (embedding vector_cosine_ops)
        WITH (m = 16, ef_construction = 64)
        """
    )


def downgrade() -> None:
    op.execute("DROP INDEX IF EXISTS ix_document_chunks_embedding_hnsw")
