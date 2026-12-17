import re
from uuid import UUID

from sqlalchemy import delete, or_, select, update

from sqlalchemy.orm import load_only

from src.models.documents import DocumentORM
from src.repositories.base import BaseRepository
from src.repositories.lexical_search import lexical_hits
from src.repositories.mappers.mappers import DocumentChunkMapper
from src.models.document_chunk import DocumentChunkORM
from src.models.message_sources import MessageSourceORM
from src.schemas.document_chunks import DocumentChunkSchema
from src.schemas.vector_search import VectorSearchResultSchema


class DocumentChunkRepository(BaseRepository):

    mapper = DocumentChunkMapper
    model = DocumentChunkORM

    LEXICAL_STOP_WORDS = {
        "в",
        "во",
        "на",
        "по",
        "из",
        "от",
        "до",
        "при",
        "с",
        "со",
        "к",
        "у",
        "о",
        "об",
        "и",
        "или",
        "а",

        "для",
        "что",
        "чего",
        "как",
        "где",
        "когда",
        "зачем",
        "почему",

        "какой",
        "какая",
        "какое",
        "какие",

        "можно",
        "ли",
        "нужно",
        "надо",
        "нужен",
        "нужна",
        "нужны",

        "используется",
        "используются",

        "это",
        "такое",
        "такая",
        "такие",

        "setretail",
        "setretail10",
    }

    def _hit_columns(self):
        return load_only(self.model.id, self.model.document_id, self.model.chunk_index, self.model.content)

    async def active_texts(self):
        """Для сверки индекса достаточно текста и метаданных, без векторов."""
        query = (
            select(DocumentORM.source_url, DocumentORM.title, DocumentORM.checksum, DocumentORM.is_archived,
                   self.model.chunk_index, self.model.content)
            .join_from(self.model, DocumentORM, self.model.document_id == DocumentORM.id)
            .where(self.model.is_active.is_(True))
            .order_by(DocumentORM.source_url, self.model.chunk_index)
        )
        return await self._execute(query)

    async def search_similar(
        self,
        query_embedding: list[float],
        top_k: int,
        *,
        source_type: str | None = None,
        title_terms: tuple[str, ...] = (),
    ) -> list[VectorSearchResultSchema]:

        distance = (
            self.model.embedding
            .cosine_distance(query_embedding)
            .label("distance")
        )

        query = (
            select(
                self.model,
                distance,
                DocumentORM.title,
                DocumentORM.source_url,
            )
            .join(
                DocumentORM,
                self.model.document_id
                == DocumentORM.id,
            )
            .where(self.model.is_active.is_(True))
            .options(self._hit_columns())
            .order_by(distance)
            .limit(top_k)
        )
        if source_type is not None:
            query = query.where(DocumentORM.source_type == source_type, DocumentORM.is_archived.is_(False))
        if title_terms:
            query = query.where(or_(*(
                DocumentORM.search_text.contains(term, autoescape=True) for term in title_terms
            )))

        result_query = (
            await self.session.execute(query)
        ).all()

        result_list = [
            VectorSearchResultSchema(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                similarity=1 - distance_value,
                document_title=document_title,
                document_url=document_url,
            )
            for (
                chunk,
                distance_value,
                document_title,
                document_url,
            )
            in result_query
        ]

        return result_list

    # ================================================================
    # LEXICAL SEARCH
    #
    # Нужен для точных терминов:
    # "товарные полки"
    # "ОПЛАТЫ"
    # PLU
    # названия параметров
    # ================================================================

    def _extract_lexical_terms(
        self,
        query_text: str,
    ) -> list[str]:

        words = re.findall(
            r"[0-9a-zа-яё_][0-9a-zа-яё_.-]*",
            query_text.lower(),
        )

        terms = []

        for word in words:

            if len(word) < 2:
                continue

            if word in self.LEXICAL_STOP_WORDS:
                continue

            if word in terms:
                continue

            terms.append(word)

        return terms[:10]

    async def search_lexical(
        self,
        query_text: str,
        top_k: int = 20,
    ) -> list[VectorSearchResultSchema]:

        terms = self._extract_lexical_terms(
            query_text
        )

        if not terms:
            return []

        hits, max_score = lexical_hits(terms, query_text, top_k)
        query = (
            select(self.model, hits.c.lexical_score, DocumentORM.title, DocumentORM.source_url)
            .join_from(self.model, hits, hits.c.id == self.model.id)
            .join_from(self.model, DocumentORM, self.model.document_id == DocumentORM.id)
            .options(self._hit_columns())
            .order_by(hits.c.lexical_score.desc(), self.model.chunk_index, self.model.id)
        )
        rows = (await self.session.execute(query)).all()
        return [
            VectorSearchResultSchema(
                chunk_id=chunk.id,
                document_id=chunk.document_id,
                chunk_index=chunk.chunk_index,
                content=chunk.content,
                similarity=min(1.0, float(score) / max_score),
                document_title=title,
                document_url=url,
            )
            for chunk, score, title, url in rows
        ]

    async def get_neigbors(
        self,
        document_id: UUID,
        chunk_index: int,
        radius: int = 1,
    ) -> list[DocumentChunkSchema]:

        indexes = list(
            range(
                max(
                    0,
                    chunk_index - radius,
                ),
                chunk_index + radius + 1,
            )
        )

        query = (
            select(self.model)
            .filter_by(
                document_id=document_id, is_active=True
            )
            .filter(
                self.model.chunk_index.in_(
                    indexes
                )
            )
            .order_by(
                self.model.chunk_index
            )
        )

        result_query = (
            await self.session.execute(query)
        ).scalars().all()

        return [
            self.mapper.map_to_domain_entity(
                obj
            )
            for obj in result_query
        ]

    async def get_neighbors_bulk(
        self,
        positions: list[tuple[UUID, int]],
        radius: int = 1,
    ) -> dict[tuple[UUID, int], list[DocumentChunkSchema]]:
        if not positions:
            return {}
        indexes_by_document = {}
        for document_id, index in positions:
            indexes_by_document.setdefault(document_id, set()).update(
                range(max(0, index - radius), index + radius + 1)
            )
        query = select(self.model).where(self.model.is_active.is_(True)).where(or_(*[
            (self.model.document_id == document_id)
            & self.model.chunk_index.in_(indexes)
            for document_id, indexes in indexes_by_document.items()
        ]))
        rows = (await self.session.execute(query)).scalars().all()
        chunks = {
            (row.document_id, row.chunk_index): self.mapper.map_to_domain_entity(row)
            for row in rows
        }
        return {
            (document_id, index): [
                chunks[(document_id, neighbor)]
                for neighbor in range(max(0, index - radius), index + radius + 1)
                if (document_id, neighbor) in chunks
            ]
            for document_id, index in positions
        }

    async def search_headings(self, pattern: str, top_k: int = 10) -> list[VectorSearchResultSchema]:
        query = (
            select(self.model, DocumentORM.title, DocumentORM.source_url)
            .join(DocumentORM, self.model.document_id == DocumentORM.id)
            .where(self.model.is_active.is_(True), self.model.content.op("~")(pattern))
            .options(self._hit_columns())
            .order_by(self.model.document_id, self.model.chunk_index)
            .limit(top_k)
        )
        rows = (await self.session.execute(query)).all()
        return [
            VectorSearchResultSchema(
                chunk_id=chunk.id, document_id=chunk.document_id,
                chunk_index=chunk.chunk_index, content=chunk.content,
                similarity=0.0, document_title=title, document_url=url,
            )
            for chunk, title, url in rows
        ]

    async def get_by_document_id(
        self,
        document_id: UUID,
    ) -> list[DocumentChunkSchema]:

        query = (
            select(self.model)
            .filter_by(
                document_id=document_id, is_active=True
            )
            .order_by(
                self.model.chunk_index
            )
        )

        result_query = (
            await self.session.execute(query)
        ).scalars().all()

        return [
            self.mapper.map_to_domain_entity(
                obj
            )
            for obj in result_query
        ]

    async def retire_by_document_id(
        self,
        document_id: UUID,
    ) -> None:

        await self.session.execute(
            update(self.model).where(self.model.document_id == document_id).values(is_active=False)
        )
        query = (
            delete(self.model)
            .where(
                self.model.document_id
                == document_id,
                self.model.id.not_in(select(MessageSourceORM.chunk_id)),
            )
        )

        await self.session.execute(query)


    async def deactivate_document(self, document_id):
        await self._execute(update(self.model).where(self.model.document_id == document_id).values(is_active=False))
