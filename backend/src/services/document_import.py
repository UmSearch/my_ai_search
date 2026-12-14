from datetime import datetime, timezone

from src.exceptions import (
    DatabaseException,
    DataIntegrityException,
    DocumentImportException,
    DocumentIndexingException,
    ObjectAlreadyExistsException,
)
from src.schemas.documents import DocumentAddSchema
from src.services.base import BaseService
from src.services.document_indexer import DocumentIndexerService
from src.utils.db import DBManager


class DocumentImportService(BaseService):
    """Сохраняет документ и заменяет его индекс в одной транзакции."""

    def __init__(self, db: DBManager, indexer: DocumentIndexerService):
        super().__init__(db)
        self.indexer = indexer

    async def import_document(self, document: DocumentAddSchema, *, force: bool = False) -> int:
        try:
            await self.db.documents.lock_catalog()
            existing = await self.db.documents.get_one_or_none(source_url=document.source_url)
            if existing and existing.source_type != document.source_type:
                raise DocumentImportException(document.source_url)
            if existing and (
                existing.is_archived or (existing.checksum == document.checksum and not force)
            ):
                await self.db.commit()
                return 0

            if existing:
                values = document.model_dump()
                values["updated_at"] = datetime.now(timezone.utc)
                saved = await self.db.documents.edit(values, id=existing.id)
            else:
                saved = await self.db.documents.add(document)

            try:
                count = await self.indexer.index_document(saved)
            except Exception as error:
                raise DocumentIndexingException(document.source_url) from error
            await self.db.commit()
            return count
        except (DatabaseException, DataIntegrityException, ObjectAlreadyExistsException) as error:
            await self.db.rollback()
            raise DocumentImportException(document.source_url) from error
        except Exception:
            await self.db.rollback()
            raise
