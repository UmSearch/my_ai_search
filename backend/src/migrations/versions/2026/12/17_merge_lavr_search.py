"""Keep the indexed lexemes from lexical_search_01 on both upgrade paths."""

from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects.postgresql import TSVECTOR

revision = "merge_lavr_search_01"
down_revision = ("lexical_search_01", "lavr_search_terms_01")
branch_labels = None
depends_on = None


def upgrade():
    # Both columns are derived from the original text, which stays intact.
    op.drop_column("documents", "title_terms")
    op.drop_column("document_chunks", "content_terms")


def downgrade():
    for table, column in (("documents", "title"), ("document_chunks", "content")):
        op.add_column(table, sa.Column(
            column + "_terms", TSVECTOR,
            sa.Computed(f"to_tsvector('russian', lower({column}))", persisted=True),
        ))
