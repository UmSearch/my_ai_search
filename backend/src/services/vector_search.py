from httpx import request

from src.services.base import BaseService
from src.utils.db import DBManager
from src.ai.embeddings.base import EmbeddingProvider
from src.schemas.vector_search import VectorSearchResultSchema
from src.middleware.ai_capacity import remaining_model_time, run_model
from src.core.batching import AsyncBatcher
from src.core.logging import request_id_context
class VectorSearchService(BaseService):

    def __init__(self, db: DBManager | None = None, embedding: EmbeddingProvider | None =  None, embedding_batcher: AsyncBatcher[str, list[float]] | None = None):
        super().__init__(db)
        self.embedding = embedding
        self.embedding_batcher = embedding_batcher

    async def search(self, query: str, top_k: int=5) ->list[VectorSearchResultSchema]:
        if top_k <= 0:
            raise ValueError('Количество подходящих строк должно быть положительным')

        if self.embedding_batcher is None:
            query_embedding = await run_model(self.embedding.embed_query, query, resource='cpu')
        else:
            query_embedding = await self.embedding_batcher.submit(
                query,
                timeout=remaining_model_time(),
                request_id=request_id_context.get()
            )
        return await self.db.document_chunks.search_similar(query_embedding, top_k)

