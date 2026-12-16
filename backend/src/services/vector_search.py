from src.services.base import BaseService
from src.utils.db import DBManager
from src.ai.embeddings.base import EmbeddingProvider
from src.ai.rag_trace import search_timer
from src.schemas.vector_search import VectorSearchResultSchema
from src.middleware.ai_capacity import run_model


class VectorSearchService(BaseService):

    def __init__(self, db: DBManager | None = None, embedding: EmbeddingProvider | None = None):
        super().__init__(db)
        self.embedding = embedding

    async def search(self, query: str, top_k: int = 5) -> list[VectorSearchResultSchema]:
        embedding = await self._embed(query, top_k)
        return await self._nearest(embedding, top_k)

    async def search_with_scope(
        self, query: str, top_k: int, *, source_type: str, title_terms: tuple[str, ...], scope_limit: int,
    ) -> tuple[list[VectorSearchResultSchema], list[VectorSearchResultSchema]]:
        """Один вектор для общего поиска и поиска внутри раздела."""
        embedding = await self._embed(query, top_k)
        general = await self._nearest(embedding, top_k)
        with search_timer("process_sql"):
            scoped = await self.db.document_chunks.search_similar(
                embedding, min(scope_limit, top_k), source_type=source_type, title_terms=title_terms,
            )
        return general, scoped

    async def _embed(self, query: str, top_k: int) -> list[float]:
        if top_k <= 0:
            raise ValueError('Количество подходящих строк должно быть положительным')

        with search_timer("embedding_cpu"):
            return await run_model(self.embedding.embed_query, query, resource='cpu')

    async def _nearest(self, query_embedding: list[float], top_k: int) -> list[VectorSearchResultSchema]:
        with search_timer("vector_sql"):
            return await self.db.document_chunks.search_similar(query_embedding, top_k)

