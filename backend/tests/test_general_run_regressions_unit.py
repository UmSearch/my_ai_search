import asyncio
import threading
import unittest
from copy import deepcopy
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import Mock, AsyncMock, patch
from uuid import uuid4

from src.ai.evidence import EvidencePassage, render_answer, render_evidence_blocks
from src.middleware import ai_capacity as capacity
from src.services import atol_support_tree as tree
from src.services.atol_semantic_router import advance
from src.services.rag import RAGService
from src.services.chat import ChatService
from src.schemas.chat import ChatRequest
from src.exceptions import AIServiceUnavailableException
from src.schemas.llm import LLMAnswerSchema
from src.schemas.vector_search import VectorSearchResultSchema
from src.schemas.rag import RAGStatus


class RoutingRegressionTests(unittest.IsolatedAsyncioTestCase):
    async def test_qr_descriptions_override_wrong_model_choice(self):
        for node in ('viki_categories', 'viki_paper', 'viki_print', 'viki_empty'):
            for message in ('картинка с квадратиками на чеке пропала', 'На чеке нет QR-кода'):
                with self.subTest(node=node, message=message):
                    state = tree.initial_state()
                    state['_atol_tree']['node'] = node
                    state['_phase'] = 'diagnosing'
                    state['paper_facts'] = {'paper_present': False}
                    state['check_result'] = 'Не помогло'
                    before = deepcopy(state)
                    model = SimpleNamespace(route_support=Mock(return_value='{"choice":"Бумага закончилась"}'))
                    proposed, _ = await advance(state, message, [], model)
                    self.assertEqual(state, before)
                    self.assertEqual(proposed['_atol_tree']['answer_offer']['label'], 'На чеке нет QR-кода')
                    model.route_support.assert_not_called()
                    accepted, _ = await advance(proposed, 'Да, верно', [], model, button=True)
                    self.assertEqual(accepted['_atol_tree']['node'], 'viki_qr')
                    if node != 'viki_print':
                        self.assertNotIn('paper_facts', accepted)
                        self.assertNotIn('check_result', accepted)
                    self.assertEqual(accepted['problem'], message)

    async def test_correction_replaces_pending_wrong_offer_and_can_be_rejected(self):
        state, _ = await advance(tree.initial_state(), 'Вики Принт', [], button=True)
        state, _ = await advance(state, 'Бумага и протяжка', [], button=True)
        state['_atol_tree']['answer_offer'] = {
            'question': 'viki_paper', 'label': 'Бумага закончилась', 'description': 'старое предположение',
        }
        model = SimpleNamespace(route_support=Mock(return_value='{"choice":"Бумага закончилась"}'))
        state, _ = await advance(state, 'На чеке нет QR-кода', [], model)
        state, _ = await advance(state, 'Нет, выбрать снова', [], button=True)
        self.assertEqual(state['_atol_tree']['node'], 'viki_paper')
        self.assertNotIn('answer_offer', state['_atol_tree'])


class EvidenceRegressionTests(unittest.TestCase):
    def test_section_metadata_not_in_answer_but_facts_and_steps_survive(self):
        text = 'Разряжена батарея.\n\n1. Обратитесь в сервис.\n2. Проверьте дату после замены.'
        passage = EvidencePassage('Пирит: руководство', '24. Перечень возможных сообщений об ошибках на', text)
        self.assertEqual(render_evidence_blocks([passage, passage]), text)
        self.assertEqual(render_answer(passage), text)

    def test_complete_section_preserves_component_and_condition(self):
        passage = EvidencePassage('Руководство', 'Питание → Батарея часов', 'Обратитесь в сервис.')
        self.assertIn('Батарея часов', render_evidence_blocks([passage]))


class ModelBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        for name in ('_gpu_lock', '_cpu_lock'):
            lock_patch = patch.object(capacity, name, asyncio.Lock())
            lock_patch.start()
            self.addCleanup(lock_patch.stop)

    async def test_cpu_and_gpu_have_independent_locks(self):
        async with capacity._gpu_lock:
            self.assertEqual(
                await asyncio.wait_for(capacity.run_model(lambda: 'cpu', resource='cpu'), .5),
                'cpu',
            )
        async with capacity._cpu_lock:
            self.assertEqual(
                await asyncio.wait_for(capacity.run_model(lambda: 'gpu', resource='gpu'), .5),
                'gpu',
            )

    async def test_timeout_returns_promptly_and_holds_lock_until_worker_finishes(self):
        release, entered = threading.Event(), threading.Event()
        def slow():
            entered.set()
            release.wait(2)
            return 'late answer'
        token = capacity.model_deadline.set(perf_counter() + .04)
        start = perf_counter()
        try:
            with self.assertRaises(TimeoutError):
                await capacity.run_model(slow)
            self.assertLess(perf_counter() - start, .3)
            self.assertTrue(entered.is_set())
            self.assertTrue(capacity._gpu_lock.locked())
            queued = Mock()
            capacity.model_deadline.set(perf_counter() + .02)
            with self.assertRaises(TimeoutError):
                await capacity.run_model(queued)
            queued.assert_not_called()
        finally:
            capacity.model_deadline.reset(token)
            release.set()
            await asyncio.gather(*list(capacity._rag_jobs), return_exceptions=True)
        self.assertFalse(capacity._gpu_lock.locked())
        self.assertEqual(await capacity.run_model(lambda: 'healthy'), 'healthy')

    async def test_rag_budget_propagates_and_is_reset_on_failure(self):
        llm = SimpleNamespace(rewrite_query=Mock(return_value='question'))
        service = RAGService(None, SimpleNamespace(search=AsyncMock(return_value=[])), llm, None)
        with patch('src.services.rag.settings.RAG_MODEL_BUDGET_SECONDS', .02):
            # A held GPU lock simulates a slow fallback from a preceding request.
            async with capacity._gpu_lock:
                with self.assertRaises(TimeoutError):
                    await service.answer('Что делать, если разряжена батарея Пирит?')
        await asyncio.gather(*list(capacity._rag_jobs), return_exceptions=True)
        llm.rewrite_query.assert_not_called()
        self.assertIsNone(capacity.model_deadline.get())

    async def test_retrieval_also_obeys_total_budget(self):
        service = RAGService(None, None, None, None)
        async def stalled(*args, **kwargs):
            await asyncio.sleep(2)
        with patch.object(service, '_answer', stalled), patch('src.services.rag.settings.RAG_MODEL_BUDGET_SECONDS', .02):
            started = perf_counter()
            with self.assertRaises(TimeoutError):
                await service.answer('Пирит: батарея разряжена')
            self.assertLess(perf_counter() - started, .3)

    async def test_timeout_is_retryable_and_does_not_create_false_not_found_ticket(self):
        db = SimpleNamespace(messages=SimpleNamespace(
            get_messages_by_conversation_id=AsyncMock(return_value=[]), add=AsyncMock(),
        ), conversations=SimpleNamespace(rename_if_default=AsyncMock()), commit=AsyncMock())
        escalation = SimpleNamespace(escalate=AsyncMock())
        service = ChatService(db, SimpleNamespace(answer=AsyncMock(side_effect=TimeoutError)), escalation)
        with patch('src.services.chat.ConversationService.accessible_state', AsyncMock(return_value={})), patch('src.services.chat.conversation_diagnosis.is_problem', return_value=False):
            with self.assertRaises(AIServiceUnavailableException):
                await service.send_message(ChatRequest(conversation_id=uuid4(), message='Батарея Пирит'))
        escalation.escalate.assert_not_called()
        db.commit.assert_not_called()

    async def test_success_keeps_grounded_answer_and_source(self):
        text = '## Разряжена батарея\n\nДля замены батареи обратитесь в сервисный центр.'
        chunk = VectorSearchResultSchema(
            document_title='Пирит 2Ф: руководство', document_url='https://example.com/manual',
            chunk_id=uuid4(), document_id=uuid4(), chunk_index=0, content=text, similarity=.9,
        )
        question = 'Что делать, если разряжена батарея Пирит?'
        llm = SimpleNamespace(
            rewrite_query=Mock(return_value=question),
            generate=Mock(return_value=LLMAnswerSchema(answerable=True,
                answer='Для замены батареи обратитесь в сервисный центр.', source_titles=[chunk.document_title])),
        )
        db = SimpleNamespace(document_chunks=SimpleNamespace(
            search_lexical=AsyncMock(return_value=[]), get_neigbors=AsyncMock(return_value=[]),
        ), documents=SimpleNamespace(get_one=AsyncMock(return_value=SimpleNamespace(content=text, title=chunk.document_title))))
        service = RAGService(db, SimpleNamespace(search=AsyncMock(return_value=[chunk])), llm,
                             SimpleNamespace(rerank=lambda query, texts: [.9] * len(texts)))
        result = await service.answer(question)
        self.assertEqual(result.status, RAGStatus.ANSWERED)
        self.assertEqual(result.answer, llm.generate.return_value.answer)
        self.assertEqual(result.sources[0].title, chunk.document_title)
        self.assertIn('сервисный центр', llm.generate.call_args.args[2])
        self.assertIsNone(capacity.model_deadline.get())
