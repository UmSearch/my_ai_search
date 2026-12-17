from src.middleware.ai_capacity import run_model, model_deadline
from src.config import settings
import logging
import asyncio
import re
from time import perf_counter

from src.ai.llm.base import LLMProvider
from src.ai.answer_policy import needs_access_review, single_lookup
from src.ai.evidence import (
    collect_evidence, compatible_title, include_referenced_footnotes, prioritize_passages, serialize_evidence,
)
from src.ai.illustrations import evidence_text, illustrate_answer
from src.ai.onec_assets import SOURCE as ONEC_SOURCE
from src.ai.onec_navigation import heading_for, introduction, matching_menu, menu_excerpt, menu_target
from src.ai.onec_process import ProcessScope, identify_process
from src.ai.onec_scope import IncompleteProcedure, keep_exception_conditions, operation_scope, prioritize_interface
from src.ai.rag_trace import begin_stage, record, search_timer
from src.ai.retrieval_policy import (
    SearchHits, consistent_winner, corroborated, merge_hits, preserve_labels, protect_labels,
)
from src.ai.reranking.base import RerankerProvider
from src.core.logging import log_execution_time
from src.schemas.rag import (
    RAGChunkSourceSchema,
    RAGResultSchema,
    RAGStatus,
    SourceSchema,
)
from src.services.base import BaseService
from src.services.vector_search import VectorSearchService
from src.utils.db import DBManager


logger = logging.getLogger(__name__)

# Нижняя граница только для согласованных результатов двух формулировок.
CORROBORATED_MIN_SCORE = 0.005
FIRST_PASS_LIMIT = 48
PROCESS_CANDIDATES = 6


class RAGService(BaseService):
    def __init__(
        self,
        db: DBManager,
        search_service: VectorSearchService,
        llm: LLMProvider,
        reranker: RerankerProvider,
    ):
        super().__init__(db)
        self.vector_search = search_service
        self.llm = llm
        self.reranker = reranker

    @log_execution_time("RAG")
    async def answer(
        self, question: str, candidate_k: int = 40, lexical_k: int = 20,
        top_k: int = 8, threshold: float = 0.03,
    ) -> RAGResultSchema:
        token = model_deadline.set(perf_counter() + settings.RAG_MODEL_BUDGET_SECONDS)
        try:
            return await asyncio.wait_for(
                self._answer(question, candidate_k, lexical_k, top_k, threshold),
                timeout=settings.RAG_MODEL_BUDGET_SECONDS,
            )
        finally:
            model_deadline.reset(token)

    async def _answer(
        self,
        question: str,
        candidate_k: int = 40,
        lexical_k: int = 20,
        top_k: int = 8,
        threshold: float = 0.03,
    ) -> RAGResultSchema:
        started = perf_counter()
        question = question.strip()

        begin_stage("rewrite")
        search_query = await run_model(
            self.llm.rewrite_query,
            question,
        )

        search_query = search_query.strip() or question
        route = search_query.upper()
        if route not in {"OFF_TOPIC", "NOT_FOUND"}:
            route = "ORIGINAL" if search_query == question else "REWRITTEN"
        record(route=route, search_query=search_query, threshold=threshold)
        logger.info("RAG rewrite | route=%s | duration=%.2fs", route, perf_counter() - started)

        if route == "OFF_TOPIC":
            return RAGResultSchema(
                status=RAGStatus.OFF_TOPIC,
                answer=(
                    "Я могу помочь с вопросами по базе знаний компании. "
                    "Попробуйте задать вопрос по рабочим инструкциям, "
                    "процессам или оборудованию."
                ),
                sources=[],
                confidence=None,
                used_chunks=[],
            )

        if needs_access_review(question):
            record(action_verdict="ACCESS_REVIEW")
            return RAGResultSchema(
                status=RAGStatus.NOT_FOUND, answer=None,
                escalation_reason="Требуется проверить права пользователя на операцию в 1С.",
            )

        if route == "NOT_FOUND":
            return RAGResultSchema(status=RAGStatus.NOT_FOUND, answer=None,
                                   sources=[], confidence=None, used_chunks=[])

        heading = heading_for(question)
        target = None if heading else menu_target(question)
        heading = heading or target
        if heading:
            direct = await self._manual_introduction(heading, target)
            if direct:
                return direct

        started = perf_counter()
        begin_stage("retrieval")
        scope = identify_process(question)
        original = await self._retrieve(question, candidate_k, lexical_k, scope)
        if scope:
            record(process_scope=scope.name, process_hits=len(original.scoped))
        hits = [original]
        queries = (question,)
        record(original=original)
        if route == "REWRITTEN":
            search_query = preserve_labels(question, search_query, original)
            record(search_query=search_query)
            if search_query != question:
                queries = (question, search_query)
                hits.append(await self._retrieve(search_query, candidate_k, lexical_k))
                record(rewrite=hits[-1])
            else:
                record(route="ORIGINAL")
        retrieved = merge_hits(hits)
        record(pool=retrieved)
        if len(queries) == 2:
            search_query, retrieved = protect_labels(question, search_query, retrieved)
            queries = (question, search_query)
            record(rerank_query=search_query)
        documents = retrieved[:FIRST_PASS_LIMIT]
        record(candidates=documents, retrieved=len(retrieved))

        logger.info(
            "RAG retrieval | candidates=%s | same_query=%s | duration=%.2fs",
            len(documents),
            len(queries) == 1,
            perf_counter() - started,
        )

        if not documents:
            return await self._unanswered(question)

        started = perf_counter()

        begin_stage("rerank")
        scores, by_query = await self._rank_chunks(queries, documents)
        if len(retrieved) > len(documents) and max(scores) < threshold:
            # Слабая выдача: оцениваем только оставшиеся пары, без повторного расчёта.
            extra, extra_by_query = await self._rank_chunks(queries, retrieved[len(documents):])
            documents = retrieved
            scores.extend(extra)
            for existing, more in zip(by_query, extra_by_query, strict=True):
                existing.extend(more)
            record(candidates=documents)
        record(chunk_scores=by_query)

        chunks_with_scores = sorted(
            ((chunk, score) for chunk, score in zip(documents, scores, strict=True)
             if compatible_title(chunk.document_title, question)),
            key=lambda item: item[1],
            reverse=True,
        )
        record(ranked=chunks_with_scores)

        if scope and original.scoped:
            # Уточнение модели не может перенести явную операцию в другой раздел.
            matches = [(c, score) for c, score in chunks_with_scores if scope.matches(c.document_title)]
            record(process_matches=len(matches), process_restricted=scope.restrict)
            if scope.restrict:
                chunks_with_scores = matches
                record(process_ranked=matches)
            logger.info("RAG process | scope=%s | matches=%d | restricted=%s",
                        scope.name, len(matches), scope.restrict)

        if not chunks_with_scores:
            return await self._unanswered(question)

        confidence = chunks_with_scores[0][1]
        record(confidence=confidence)

        logger.info(
            "RAG rerank | passes=%s | confidence=%.4f | duration=%.2fs",
            len(queries),
            confidence,
            perf_counter() - started,
        )

        if confidence < threshold:
            winner = chunks_with_scores[0][0]
            if confidence < CORROBORATED_MIN_SCORE or not (
                corroborated(winner, documents, original.vector, by_query)
                or consistent_winner(winner, documents, by_query, question)
            ):
                return await self._unanswered(question, confidence=confidence)
            record(corroborated=True)
            logger.info("RAG rerank | corroborated by original and rewritten query")

        relative_threshold = confidence * 0.20
        # Удачная оценка перефразировки не должна вытеснить исходный смысл.
        protected = set()
        if len(queries) == 2:
            protected = {c.chunk_id for c in original.vector[:3]}
            best_original = max(range(len(documents)), key=by_query[0].__getitem__)
            if by_query[0][best_original] >= threshold:
                protected.add(documents[best_original].chunk_id)

        strong_chunks = [
            (chunk, score)
            for chunk, score in chunks_with_scores
            if score >= relative_threshold or (score >= threshold and chunk.chunk_id in protected)
        ]

        best_chunks = self._select_chunks(strong_chunks, top_k)

        if not best_chunks:
            best_chunks = [chunks_with_scores[0]]

        best_chunks = self._extend_context_chunks(best_chunks, strong_chunks)
        record(strong=strong_chunks, selected=best_chunks)

        used_chunks = []
        sources = []
        seen_documents = set()

        for chunk, score in best_chunks:
            used_chunks.append(
                RAGChunkSourceSchema(
                    chunk_id=chunk.chunk_id,
                    score=score,
                )
            )

            if chunk.document_id in seen_documents:
                continue

            seen_documents.add(chunk.document_id)

            sources.append(
                SourceSchema(
                    document_id=chunk.document_id,
                    chunk_id=chunk.chunk_id,
                    title=chunk.document_title,
                    url=chunk.document_url,
                    score=score,
                )
            )

        started = perf_counter()
        begin_stage("context")
        context_documents = {}
        for best_chunk, _ in best_chunks:
            neighbors = await self.db.document_chunks.get_neigbors(
                best_chunk.document_id, best_chunk.chunk_index,
            )
            title, chunks = context_documents.setdefault(
                best_chunk.document_id, (best_chunk.document_title, {}),
            )
            for chunk in [best_chunk, *neighbors]:
                chunks[chunk.chunk_index] = chunk.content

        bounded_chunks, size = [], 0
        bounded_sources = {}
        for document_id, (title, chunks) in context_documents.items():
            document = await self.db.documents.get_one(id=document_id)
            if not document.content:
                body = self._join_chunks(chunks)
            elif len(document.content) <= 3000:
                title, body = document.title, document.content
            else:
                anchors = [chunk.content for chunk, _ in best_chunks if chunk.document_id == document_id]
                overview = bool(re.match(r'^(?:какие|какой список|перечисли|что (?:находится|входит|доступно))\b',
                                         question.strip(), re.IGNORECASE))
                names = re.findall(r'\b[A-Z][A-Za-z0-9-]*(?:[ \t]+[A-Z][A-Za-z0-9-]*){1,2}\b', question)
                body = self._context_excerpt(document.content, chunks, anchors, overview=overview, names=names)
            text = f"Документ: {title}\n{body}"
            if bounded_chunks and size + len(text) > 18000:
                continue
            if getattr(document, "source_type", None) == ONEC_SOURCE:
                text = evidence_text(text)
            bounded_chunks.append(text)
            bounded_sources[document_id] = document
            size += len(text)
        context = "\n\n---\n\n".join(bounded_chunks)
        record(neighbors=context_documents, context=bounded_chunks, context_chars=len(context))

        logger.info(
            "RAG context | chunks=%s | chars=%s | duration=%.2fs",
            len(bounded_chunks),
            len(context),
            perf_counter() - started,
        )

        started = perf_counter()

        begin_stage("evidence")
        paragraph_titles = {d.title for d in bounded_sources.values()
                            if getattr(d, "source_type", None) == ONEC_SOURCE}
        try:
            operation = operation_scope(question, bounded_sources.values())
        except IncompleteProcedure as exc:
            record(action_verdict="INCOMPLETE_PROCEDURE")
            logger.info("Incomplete procedure | operation=%s", exc)
            return RAGResultSchema(
                status=RAGStatus.NOT_FOUND, answer=None, confidence=confidence,
                escalation_reason="Не удалось подтвердить все обязательные шаги в руководстве.",
            )
        if operation:
            passages = [operation]
            record(operation_title=operation.title)
        else:
            passages = collect_evidence(context, question, paragraph_titles=paragraph_titles)
            passages = keep_exception_conditions(passages, bounded_sources.values())
        record(passage_count=len(passages), passage_pool=passages)
        all_passages = passages
        if paragraph_titles:
            anchors = [(c.document_title, evidence_text(c.content)) for c, _ in best_chunks]
            passages = prioritize_passages(passages, anchors)
        record(passages=passages)
        if not passages:
            return await self._unanswered(question, confidence=confidence)
        passage_scores, by_query = await self._rerank(queries, [p.ranking_text for p in passages])
        record(evidence_scores=by_query)
        ranked_passages = sorted(zip(passages, passage_scores, strict=True),
                                 key=lambda item: item[1], reverse=True)
        if paragraph_titles:
            ranked_passages = prioritize_interface(ranked_passages, question, search_query)
        shortlist = [p for p, _ in ranked_passages[:8]]
        if paragraph_titles:
            shortlist = include_referenced_footnotes(shortlist, all_passages)
        context = serialize_evidence(shortlist)
        record(evidence=ranked_passages)

        logger.info("RAG evidence | passages=%s | duration=%.2fs", len(passages), perf_counter() - started)
        started = perf_counter()

        begin_stage("generation")
        answer_llm = await run_model(
            self.llm.generate,
            question,
            search_query,
            context,
        )

        logger.info(
            "RAG generation | duration=%.2fs",
            perf_counter() - started,
        )

        if answer_llm.answerable:
            answer_text = answer_llm.answer or ""
            titles = getattr(answer_llm, "source_titles", None)
        else:
            manual = [
                (passage, score) for passage, score in ranked_passages
                if any(getattr(d, "source_type", None) == ONEC_SOURCE and d.title == passage.title
                       for d in bounded_sources.values())
            ]
            path = matching_menu(question, manual)
            if not path:
                return await self._unanswered(question, confidence=confidence)
            title, answer_text = path
            titles = [title]

        if titles:
            sources = [source for source in sources if source.title in titles]
            selected_documents = {source.document_id for source in sources}
            selected_chunks = {chunk.chunk_id for chunk, _ in best_chunks if chunk.document_id in selected_documents}
            used_chunks = [chunk for chunk in used_chunks if chunk.chunk_id in selected_chunks]

        begin_stage("illustrations")
        answer, illustrations = illustrate_answer(
            answer_text,
            [bounded_sources[s.document_id] for s in sources if s.document_id in bounded_sources],
            picture_limit=1 if single_lookup(question) else None,
        )
        if not answer.strip():
            return await self._unanswered(question, confidence=confidence)

        logger.info("RAG answer | sources=%s | illustrations=%s", len(sources), len(illustrations))
        return RAGResultSchema(
            status=RAGStatus.ANSWERED,
            answer=answer,
            illustrations=illustrations,
            sources=sources,
            confidence=confidence,
            used_chunks=used_chunks,
        )

    async def _manual_introduction(self, heading, target=None):
        repository = getattr(self.db, "documents", None)
        if not hasattr(repository, "manual_section"):
            return None
        doc = await repository.manual_section(heading)
        if not doc:
            return None
        excerpt = menu_excerpt(doc.content, target) if target else introduction(doc.content)
        if not excerpt:
            return None
        chunks = await self.db.document_chunks.get_by_document_id(doc.id)
        matching = [
            c for c in chunks if c.content.strip()[:50] in excerpt or excerpt[:50] in c.content
        ]
        if not matching:
            return None
        answer, illustrations = illustrate_answer(excerpt, [doc])
        return RAGResultSchema(
            status=RAGStatus.ANSWERED, answer=answer, illustrations=illustrations,
            sources=[SourceSchema(document_id=doc.id, chunk_id=matching[0].id,
                                  title=doc.title, url=doc.source_url, score=1.0)],
            used_chunks=[RAGChunkSourceSchema(chunk_id=c.id, score=1.0) for c in matching],
        )

    async def _retrieve(
        self, query: str, candidate_k: int, lexical_k: int, scope: ProcessScope | None = None,
    ) -> SearchHits:
        # Поиски используют одну сессию БД.
        scoped = []
        if scope:
            vector, scoped = await self.vector_search.search_with_scope(
                query, candidate_k, source_type=ONEC_SOURCE, title_terms=scope.titles,
                scope_limit=PROCESS_CANDIDATES,
            )
        else:
            vector = await self.vector_search.search(query, candidate_k)
        with search_timer("lexical_sql"):
            lexical = await self.db.document_chunks.search_lexical(query, lexical_k)
        pattern = self._definition_pattern(query)
        headings = []
        if pattern:
            with search_timer("headings_sql"):
                headings = await self.db.document_chunks.search_headings(pattern, top_k=10)
        return SearchHits(vector, lexical, headings, scoped)

    async def _rank_chunks(self, queries, chunks):
        texts = [f"Документ: {c.document_title}\n{c.content}" for c in chunks]
        return await self._rerank(queries, texts)

    async def _rerank(self, queries: tuple[str, ...], texts: list[str]) -> tuple[list[float], list[list[float]]]:
        # Одинаковое правило для фрагментов индекса и абзацев перед генерацией.
        scores = [await run_model(self.reranker.rerank, query, texts) for query in queries]
        return [max(pair) for pair in zip(*scores, strict=True)], scores

    async def _unanswered(self, question, confidence=None):
        begin_stage("fallback")
        classify = getattr(self.llm, 'classify_unanswered', None)
        off_topic = callable(classify) and await run_model(classify, question) == 'OFF_TOPIC'
        return RAGResultSchema(
            status=RAGStatus.OFF_TOPIC if off_topic else RAGStatus.NOT_FOUND,
            answer='Я могу помочь с вопросами по базе знаний компании.' if off_topic else None,
            sources=[], confidence=confidence, used_chunks=[],
        )

    @staticmethod
    def _definition_pattern(question):
        match = re.fullmatch(
            r"(?:что такое|что означает термин|дай определение(?: термина)?)\s+(.+?)[?!.]*",
            question.strip(), re.IGNORECASE,
        )
        if not match:
            return None
        term = re.sub(r"\s+в\s+(?:SetRetail10|SetRetail|Set10)$", "", match[1], flags=re.IGNORECASE)
        term = term.strip(' \t«»\"')
        if not 2 <= len(term) <= 160:
            return None
        return rf"(?i)(^|\n)[ \t]*(?:#{{1,6}}[ \t]+|[-*][ \t]+)?{re.escape(term)}([[:space:][:punct:]]|$)"

    @staticmethod
    def _extend_context_chunks(selected, ranked_chunks, per_document=3):
        result = list(selected)
        selected_ids = {chunk.chunk_id for chunk, _ in selected}
        counts = {}
        for chunk, _ in selected:
            counts[chunk.document_id] = counts.get(chunk.document_id, 0) + 1
        for chunk, score in ranked_chunks:
            if (chunk.document_id not in counts or chunk.chunk_id in selected_ids
                    or counts[chunk.document_id] >= per_document):
                continue
            result.append((chunk, score))
            selected_ids.add(chunk.chunk_id)
            counts[chunk.document_id] += 1
        return result

    @staticmethod
    def _select_chunks(ranked_chunks, limit):
        selected = []
        documents = set()
        for chunk, score in ranked_chunks:
            if chunk.document_id not in documents:
                selected.append((chunk, score))
                documents.add(chunk.document_id)
                if len(selected) == limit:
                    return selected
        selected_ids = {chunk.chunk_id for chunk, _ in selected}
        for chunk, score in ranked_chunks:
            if chunk.chunk_id not in selected_ids:
                selected.append((chunk, score))
                selected_ids.add(chunk.chunk_id)
                if len(selected) == limit:
                    break
        return selected

    @staticmethod
    def _context_excerpt(content: str, chunks: dict[int, str], anchors: list[str] | None = None,
                         overview: bool = False, names: list[str] | None = None) -> str:
        headings = [heading for heading in re.finditer(r"(?m)^(#{1,6})\s+([^\n]+)$", content)
                    if content[:heading.start()].count("```") % 2 == 0]
        intervals = []
        for text in chunks.values():
            start = content.find(text)
            if start < 0 or content.find(text, start + 1) >= 0:
                continue
            end = start + len(text)
            line_start = content.rfind("\n", 0, start) + 1
            line_end = content.find("\n", end)
            if line_end < 0:
                line_end = len(content)
            if start - line_start <= 300:
                start = line_start
            if line_end - end <= 300:
                end = line_end
            intervals.append((start, end))
        if not intervals:
            return RAGService._join_chunks(chunks)
        for name in dict.fromkeys(names or []):
            for match in list(re.finditer(re.escape(name), content, re.IGNORECASE))[:8]:
                if content[:match.start()].count('```') % 2:
                    continue
                boundary = content.rfind('\n\n', 0, match.start())
                start = boundary + 2 if boundary >= 0 else 0
                end = content.find('\n\n', match.end())
                end = len(content) if end < 0 else end
                boundary = content.rfind('\n\n', 0, max(0, start - 2))
                previous = boundary + 2 if boundary >= 0 else 0
                label = content[previous:max(0, start - 2)].strip()
                if label.endswith(':') and len(label) < 150:
                    start = max(0, previous)
                if end - start <= 1200:
                    intervals.append((start, end))
        outlines = {}
        for anchor in anchors or []:
            anchor_start = content.find(anchor)
            if anchor_start < 0 or content.find(anchor, anchor_start + 1) >= 0:
                continue
            midpoint = anchor_start + len(anchor) // 2
            if overview:
                ancestors = []
                for index, heading in enumerate(headings):
                    if heading.start() > midpoint:
                        break
                    section_end = next((following.start() for following in headings[index + 1:]
                                        if len(following[1]) <= len(heading[1])), len(content))
                    if midpoint < section_end and section_end - heading.start() > 4000:
                        ancestors.append((heading, section_end))
                if ancestors:
                    parent, section_end = ancestors[-1]
                    children = [h for h in headings if parent.end() < h.start() < section_end]
                    if children:
                        first_level = min(len(h[1]) for h in children)
                        for depth in (first_level + 1, first_level):
                            labels = [h[2] for h in children if len(h[1]) <= depth]
                            outline = '\n'.join('- ' + label for label in labels)
                            if 1 < len(labels) <= 50 and len(outline) <= 2500:
                                outlines[parent.start()] = (
                                    f'# {parent[2]}\n\nПодразделы документации:\n{outline}'
                                )
                                break
            for index, heading in enumerate(headings):
                if heading.start() > midpoint:
                    break
                section_end = next((following.start() for following in headings[index + 1:]
                                    if len(following[1]) <= len(heading[1])), len(content))
                if midpoint < section_end and section_end - heading.start() <= 4000:
                    intervals.append((heading.start(), section_end))
                    break
        introduction_end = content.rfind("\n\n", 0, 800) if len(content) > 800 else -1
        if introduction_end > 0:
            introduction = content[:introduction_end]
            if introduction.count("```") % 2:
                introduction_end = introduction.find("```")
            if introduction_end > 0:
                intervals.append((0, introduction_end))
        merged = []
        for start, end in sorted(intervals):
            if merged and start <= merged[-1][1] + 2:
                merged[-1] = (merged[-1][0], max(end, merged[-1][1]))
            else:
                merged.append((start, end))
        excerpts = []
        for start, end in merged:
            parents = []
            for heading in headings:
                if heading.start() > start:
                    break
                level = len(heading[1])
                while parents and parents[-1][0] >= level:
                    parents.pop()
                parents.append((level, heading[2]))
            path = " → ".join(title for _, title in parents)
            prefix = f"Раздел документа: {path}\n" if path else ""
            excerpts.append(prefix + content[start:end].strip())
        return "\n[… ]\n".join([*excerpts, *outlines.values()])

    @staticmethod
    def _join_chunks(chunks: dict[int, str]) -> str:
        parts = []
        previous_index = None
        for index, text in sorted(chunks.items()):
            if parts and previous_index == index - 1:
                previous = parts[-1]
                overlap = next((size for size in range(min(len(previous), len(text)), 19, -1)
                                if previous.endswith(text[:size])), 0)
                if overlap:
                    parts[-1] += text[overlap:]
                else:
                    parts.append(text)
            else:
                parts.append(text)
            previous_index = index
        return "\n[… ]\n".join(parts)
