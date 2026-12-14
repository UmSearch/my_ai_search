from src.schemas.rag import RAGResultSchema, RAGStatus


class AnsweredFakeRAGService:
    # progress=None — chat.py передаёт progress-callback в rag_service.answer()

    async def answer(self, question: str, progress=None) -> RAGResultSchema:
        return RAGResultSchema(
            status=RAGStatus.ANSWERED,
            answer="Тестовый ответ из документации.",
            sources=[],
            confidence=0.95,
            used_chunks=[]
        )


class NotFoundFakeRAGService:

    async def answer(self, question: str, progress=None) -> RAGResultSchema:
        return RAGResultSchema(
            status=RAGStatus.NOT_FOUND,
            answer=None,
            sources=[],
            confidence=0.10,
            used_chunks=[]
        )