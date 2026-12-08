from alembic import op
import sqlalchemy as sa
from sqlalchemy.dialects import postgresql


revision = "lavr_catalog_data_01"
down_revision = "customer_application_01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column(
        "documents",
        sa.Column(
            "catalog_data",
            postgresql.JSONB(),
            nullable=False,
            server_default=sa.text("'{}'::jsonb"),
        ),
    )


def downgrade():
    op.drop_column("documents", "catalog_data")
