"""Compute Russian search terms once when a document or chunk changes."""
from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TSVECTOR

revision = "lavr_search_terms_01"
down_revision = "answer_feedback_01"
branch_labels = None
depends_on = None


def upgrade():
    for table, column in (("documents", "title"), ("document_chunks", "content")):
        op.add_column(table, sa.Column(
            column + "_terms", TSVECTOR,
            sa.Computed(f"to_tsvector('russian', lower({column}))", persisted=True),
        ))


def downgrade():
    op.drop_column("document_chunks", "content_terms")
    op.drop_column("documents", "title_terms")
