"""Track the current vote per answer and index conversation history."""

import sqlalchemy as sa
from alembic import op

revision = "answer_feedback_01"
down_revision = "support_ticket_photos_01"
branch_labels = None
depends_on = None


def upgrade():
    op.add_column("messages", sa.Column("helpful", sa.Boolean(), nullable=True))
    op.add_column(
        "messages", sa.Column("rated_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.create_index(
        "ix_messages_conversation_time", "messages", ["conversation_id", "created_at"]
    )
    op.create_index(
        "ix_messages_rated_at",
        "messages",
        ["rated_at"],
        postgresql_where=sa.text("rated_at IS NOT NULL"),
    )


def downgrade():
    op.drop_index("ix_messages_rated_at", table_name="messages")
    op.drop_index("ix_messages_conversation_time", table_name="messages")
    op.drop_column("messages", "rated_at")
    op.drop_column("messages", "helpful")
