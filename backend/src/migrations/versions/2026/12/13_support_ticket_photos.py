"""Store photos submitted with diagnostic tickets."""

import sqlalchemy as sa
from alembic import op

revision = "support_ticket_photos_01"
down_revision = "customer_application_01"
branch_labels = None
depends_on = None


def upgrade():
    op.create_table(
        "support_ticket_photos",
        sa.Column("id", sa.Uuid(), primary_key=True),
        sa.Column(
            "ticket_id", sa.Uuid(),
            sa.ForeignKey("support_tickets.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("media_type", sa.Text(), nullable=False),
        sa.Column("content", sa.LargeBinary(), nullable=False),
    )
    op.create_index("ix_support_ticket_photos_ticket_id", "support_ticket_photos", ["ticket_id"])


def downgrade():
    op.drop_table("support_ticket_photos")
