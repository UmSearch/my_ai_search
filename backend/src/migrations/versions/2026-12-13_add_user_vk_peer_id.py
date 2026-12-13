"""add users.vk_peer_id for per-specialist escalation notifications

Revision ID: 20261213vkpeer01
Revises: 20261213hnsw01
Create Date: 2026-12-13
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

# revision identifiers, used by Alembic.
revision: str = "20261213vkpeer01"
down_revision: Union[str, Sequence[str], None] = "20261213hnsw01"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Личный VK peer_id специалиста: эскалации рассылаются всем,
    # у кого заполнен ID, а не только дефолтному получатель из .env.
    op.add_column("users", sa.Column("vk_peer_id", sa.BigInteger(), nullable=True))


def downgrade() -> None:
    op.drop_column("users", "vk_peer_id")
