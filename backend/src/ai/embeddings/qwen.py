import logging

from sentence_transformers import SentenceTransformer

from src.ai.embeddings.base import EmbeddingProvider
from src.ai.rag_trace import count_inputs
from src.utils.retry import load_with_retry


logger = logging.getLogger(__name__)


class QwenEmbeddingProvider(EmbeddingProvider):
    MODEL_NAME = "Qwen/Qwen3-Embedding-0.6B"

    def __init__(self, *, device: str = "cpu"):
        self.device = device
        if device == "cuda":
            import torch

            if not torch.cuda.is_available():
                raise RuntimeError("CUDA недоступна в контейнере. Проверьте доступ Docker к видеокарте.")

        self.model = load_with_retry(
            loader=lambda: SentenceTransformer(
                self.MODEL_NAME,
                device=self.device,
            ),
            name="Qwen3 Embedding",
            attempts=3,
            delay=5,
        )

        logger.info(
            "Embedding ready | device=%s",
            self.device,
        )

    def embed_query(self, message: str) -> list[float]:
        count_inputs("embedding", self.model.tokenizer, [self.model.prompts["query"] + message])
        embedding = self.model.encode(
            message,
            prompt_name="query",
            show_progress_bar=False,
        )

        return embedding.tolist()

    def embed_document(
        self,
        documents: list[str],
    ) -> list[list[float]]:
        if not documents:
            return []

        embeddings = self.model.encode(
            documents,
            batch_size=8,
            show_progress_bar=False,
        )

        return embeddings.tolist()
