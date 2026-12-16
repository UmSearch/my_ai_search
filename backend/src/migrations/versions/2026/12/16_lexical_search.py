"""Store Russian lexemes and index both word and substring matches."""

from alembic import op

revision = "lexical_search_01"
down_revision = "support_ticket_photos_01"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.execute("CREATE EXTENSION IF NOT EXISTS pg_trgm")
    for table, field in (("documents", "title"), ("document_chunks", "content")):
        # Add both stored columns in one table rewrite. PostgreSQL maintains them on writes.
        op.execute(
            f"ALTER TABLE {table} "
            f"ADD COLUMN search_text text GENERATED ALWAYS AS (lower({field})) STORED, "
            f"ADD COLUMN lexemes tsvector GENERATED ALWAYS AS "
            f"(to_tsvector('russian'::regconfig, lower({field}))) STORED"
        )
        condition = " WHERE is_active IS TRUE" if table == "document_chunks" else ""
        op.execute(f"CREATE INDEX ix_{table}_lexemes ON {table} USING gin (lexemes){condition}")
        op.execute(f"CREATE INDEX ix_{table}_trgm ON {table} USING gin (search_text gin_trgm_ops){condition}")
        op.execute(f"ANALYZE {table}")


def downgrade() -> None:
    for table in ("document_chunks", "documents"):
        op.drop_index(f"ix_{table}_trgm", table_name=table)
        op.drop_index(f"ix_{table}_lexemes", table_name=table)
        op.drop_column(table, "lexemes")
        op.drop_column(table, "search_text")
    # pg_trgm can be shared by other indexes in this database.
