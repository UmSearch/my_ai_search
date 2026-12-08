"""Load the official LAVR XML catalog and index each product."""
import argparse
import asyncio


async def run(limit: int | None) -> int:
    from src.ai.chunking.token import TokenChunker
    from src.ai.embeddings.qwen import QwenEmbeddingProvider
    from src.ai.ingestion.lavr import LavrCatalogSource
    from src.services.document_indexer import DocumentIndexerService
    from src.utils.db import DBManager
    from src.database import async_session_maker

    documents = await LavrCatalogSource().fetch()
    if limit is not None:
        documents = documents[:limit]
    chunker = TokenChunker("Qwen/Qwen3-Embedding-0.6B", 120, 30)
    embeddings = QwenEmbeddingProvider()
    failed = 0
    async with DBManager(async_session_maker) as db:
        indexer = DocumentIndexerService(db, chunker, embeddings)
        for position, document in enumerate(documents, 1):
            try:
                existing = await db.documents.get_one_or_none(source_url=document.source_url)
                if existing and existing.checksum == document.checksum:
                    print(f"[{position}/{len(documents)}] unchanged: {document.title}", flush=True)
                    continue
                saved = (
                    await db.documents.update_by_id(existing.id, document)
                    if existing
                    else await db.documents.add(document)
                )
                await indexer.index_document(saved)
                await db.commit()
                print(f"[{position}/{len(documents)}] indexed: {document.title}", flush=True)
            except Exception as error:
                await db.rollback()
                failed += 1
                print(
                    f"[{position}/{len(documents)}] FAILED {document.title}: "
                    f"{type(error).__name__}: {error}",
                    flush=True,
                )
    print(f"Finished: {len(documents)} products, {failed} failures.")
    return 1 if failed else 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, help="Import only the first N products for a smoke check")
    args = parser.parse_args()
    if args.limit is not None and args.limit < 1:
        parser.error("--limit must be positive")
    raise SystemExit(asyncio.run(run(args.limit)))


if __name__ == "__main__":
    main()
