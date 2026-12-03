"""Initialize the isolated stand, then run the unmodified product ASGI app."""
import asyncio
import os
from pathlib import Path
import subprocess
import sys


def configure():
    expected = {"DB_HOST": "presentation-db", "DB_NAME": "presentation_knowledge",
                "DB_USER": "presentation", "LOAD_SEARCH_MODELS": "true"}
    if any(os.environ.get(key) != value for key, value in expected.items()):
        raise RuntimeError("The presentation launcher requires its own database and AI stack.")
    os.environ["DB_PASS"] = Path("/secrets/db/password").read_text().strip()
    os.environ["JWT_SECRET_KEY"] = Path("/secrets/signing/key").read_text().strip()


async def prepare(sync_knowledge):
    from sqlalchemy import text
    from src.database import async_session_maker, engine
    from src.utils.db import DBManager
    from seed import seed_examples, seed_knowledge

    try:
        async with DBManager(async_session_maker) as db:
            # This marker is installed by the presentation DB container, never by migrations.
            installation = (await db.session.execute(text(
                "SELECT knowledge_seeded, examples_seeded FROM presentation.installation WHERE id"
            ))).mappings().one()
            await db.commit()
            subprocess.run(["alembic", "upgrade", "head"], check=True)
            if not installation["examples_seeded"]:
                await seed_examples(db)
                await db.session.execute(text("UPDATE presentation.installation SET examples_seeded = true WHERE id"))
                await db.commit()
            if not installation["knowledge_seeded"] or sync_knowledge:
                await seed_knowledge(db)
                await db.session.execute(text("UPDATE presentation.installation SET knowledge_seeded = true WHERE id"))
                await db.commit()
    finally:
        await engine.dispose()


if __name__ == "__main__":
    configure()
    sync_only = sys.argv[1:] == ["sync-knowledge"]
    asyncio.run(prepare(sync_only))
    if not sync_only:
        os.execvp("uvicorn", ["uvicorn", "src.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "1"])
