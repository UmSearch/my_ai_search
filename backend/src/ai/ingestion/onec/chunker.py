"""Границы абзацев заданы парсером ИТС. Срезы сохраняют исходный текст для поиска соседей."""

import re

from src.ai.chunking.token import TokenChunker
from src.ai.onec_assets import IMAGE_MARKER


class OneCChunker(TokenChunker):
    def _fits(self, text: str) -> bool:
        return len(self.tokenizer(text, add_special_tokens=False)["input_ids"]) <= self.chunk_size

    def split(self, text: str) -> list[str]:
        if not text:
            return []
        blocks = []
        for paragraph in text.split("\n\n"):
            # Сначала стараемся сохранить подпись со снимком и заголовок с пояснением.
            if blocks and (IMAGE_MARKER.fullmatch(paragraph) or re.fullmatch(r"#{1,6} .+", blocks[-1])):
                joined = blocks[-1] + "\n\n" + paragraph
                if self._fits(joined):
                    blocks[-1] = joined
                    continue
            blocks.append(paragraph)

        chunks = []
        current = ""
        for block in blocks:
            combined = current + "\n\n" + block if current else block
            if self._fits(combined):
                current = combined
                continue
            if current:
                chunks.append(current)
                current = ""
            if self._fits(block):
                current = block
            else:
                # Только длинным абзацам нужно скользящее окно с перекрытием.
                chunks.extend(super().split(block))
        if current:
            chunks.append(current)
        return chunks
