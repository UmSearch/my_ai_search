from alembic import op
import sqlalchemy as sa


revision = "knowledge_domains_01"
down_revision = "lavr_catalog_data_01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "documents",
        sa.Column(
            "knowledge_domain",
            sa.String(length=50),
            nullable=False,
            server_default=sa.text("'cashdesk'"),
        ),
    )
    op.create_index(
        "ix_documents_knowledge_domain",
        "documents",
        ["knowledge_domain"],
    )


def downgrade():
    op.drop_index("ix_documents_knowledge_domain", table_name="documents")
    op.drop_column("documents", "knowledge_domain")
