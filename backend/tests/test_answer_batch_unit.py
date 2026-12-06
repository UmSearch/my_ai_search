"""Batch answer isolation and cancellation; no models or database required."""
import asyncio
import unittest
from unittest.mock import Mock, MagicMock, patch
from types import SimpleNamespace

from tests.test_decode_budget_unit import provider_class
from src.ai.llm.base import AnswerRequest
from src.ai.evidence import EvidencePassage, serialize_evidence
from src.core.batching import AsyncBatcher


class AnswerBatchTests(unittest.TestCase):
    def setUp(self):
        self.provider = object.__new__(provider_class())
        self.requests = [
            AnswerRequest('Что означает индикатор?', '', serialize_evidence([
                EvidencePassage('Касса A', 'Индикатор', 'Нет бумаги.')
            ])),
            AnswerRequest('Что означает ошибка?', '', serialize_evidence([
                EvidencePassage('Касса B', 'Ошибка', 'Крышка открыта.')
            ])),
        ]
        self.mode = patch.dict('os.environ', {'LLM_ANSWER_MODE': 'extractive'})
        self.mode.start()
        self.addCleanup(self.mode.stop)

    def test_batch_matches_individual_answers_and_sources(self):
        self.provider._generate_text = Mock(return_value='{"sections":[1]}')
        expected = [self.provider.generate(r.question, r.search_query, r.context)
                    for r in self.requests]
        self.provider._generate_text_batch = Mock(return_value=['{"sections":[1]}'] * 2)
        actual = self.provider.generate_batch(self.requests)
        self.assertEqual(actual, expected)
        self.assertEqual(actual[0].source_titles, ['Касса A'])
        self.assertEqual(actual[1].source_titles, ['Касса B'])
        self.provider._generate_text_batch.assert_called_once()

    def test_empty_context_does_not_shift_other_answer(self):
        self.requests[0] = AnswerRequest('Вопрос', '', serialize_evidence([]))
        self.provider._generate_text_batch = Mock(return_value=['{"sections":[1]}'])
        actual = self.provider.generate_batch(self.requests)
        self.assertFalse(actual[0].answerable)
        self.assertEqual(actual[1].source_titles, ['Касса B'])

    def test_invalid_selection_keeps_single_answer_repair(self):
        self.provider._generate_text_batch = Mock(return_value=['invalid', '{"sections":[1]}'])
        self.provider._generate_text = Mock(return_value='{"sections":[1]}')
        actual = self.provider.generate_batch(self.requests)
        self.assertTrue(all(answer.answerable for answer in actual))
        self.provider._generate_text.assert_called_once()
        self.assertIn('There are exactly', self.provider._generate_text.call_args.args[1])

    def test_empty_selection_remains_unanswered(self):
        self.provider._generate_text_batch = Mock(return_value=['{"sections":[]}', '{"sections":[1]}'])
        actual = self.provider.generate_batch(self.requests)
        self.assertFalse(actual[0].answerable)
        self.assertTrue(actual[1].answerable)

    def test_long_context_falls_back_without_truncating(self):
        tokenizer = Mock()
        tokenizer.apply_chat_template.side_effect = ['long', 'short']
        tokenizer.side_effect = [dict(input_ids=[0] * 3073), dict(input_ids=[0] * 10)]
        self.provider.tokenizer = tokenizer
        self.provider._generate_text = Mock(side_effect=['first', 'second'])
        result = self.provider._generate_text_batch('system', ['q1', 'q2'],
            max_new_tokens=192, max_batch_input_tokens=3072, stage='selection')
        self.assertEqual(result, ['first', 'second'])
        self.assertEqual(self.provider._generate_text.call_args_list[0].args, ('system', 'q1'))

    def test_batch_uses_left_padding_and_restores_tokenizer(self):
        tokenizer = Mock()
        tokenizer.padding_side = 'right'
        tokenizer.pad_token = '<pad>'
        tokenizer.pad_token_id = 0
        tokenizer.apply_chat_template.side_effect = ['one', 'two']
        tensors = {'input_ids': SimpleNamespace(shape=(2, 20))}
        def tokenize(value, **kwargs):
            if isinstance(value, str):
                return {'input_ids': [1] * (10 if value == 'one' else 20)}
            self.assertEqual(tokenizer.padding_side, 'left')
            self.assertTrue(kwargs['padding'])
            return SimpleNamespace(to=lambda device: tensors)
        tokenizer.side_effect = tokenize
        tokenizer.batch_decode.return_value = ['first', 'second']
        self.provider.tokenizer = tokenizer
        self.provider.device = 'cpu'
        self.provider.model = Mock()
        self.provider.model.generate.return_value = MagicMock()
        result = self.provider._generate_text_batch('system', ['q1', 'q2'],
            max_new_tokens=192, max_batch_input_tokens=3072, stage='selection')
        self.assertEqual(result, ['first', 'second'])
        self.assertEqual(tokenizer.padding_side, 'right')
        self.assertEqual(tokenizer.pad_token, '<pad>')

    def test_oom_retries_individually(self):
        class FakeOOM(Exception):
            pass
        fake_torch = SimpleNamespace(OutOfMemoryError=FakeOOM, cuda=Mock())
        self.provider._generate_text_batch = Mock(side_effect=FakeOOM())
        self.provider._generate_text = Mock(side_effect=['first', 'second'])
        with patch.dict(self.provider._select_batch.__func__.__globals__, {'torch': fake_torch}):
            self.assertEqual(self.provider._select_batch(['q1', 'q2']), ['first', 'second'])
        fake_torch.cuda.empty_cache.assert_called_once()


class BatchCancellationTests(unittest.IsolatedAsyncioTestCase):
    async def test_cancelled_client_does_not_cancel_other_answer(self):
        started, release = asyncio.Event(), asyncio.Event()
        async def process(values):
            started.set()
            await release.wait()
            return [value * 10 for value in values]
        batcher = AsyncBatcher(process, name='test', batch_window=0.1)
        batcher.start()
        first = asyncio.create_task(batcher.submit(1))
        second = asyncio.create_task(batcher.submit(2))
        await started.wait()
        first.cancel()
        await asyncio.gather(first, return_exceptions=True)
        release.set()
        self.assertEqual(await asyncio.wait_for(second, 1), 20)
        await batcher.close()

    async def test_processor_failure_reaches_all_clients_and_worker_recovers(self):
        async def process(values):
            if 1 in values:
                raise ValueError('bad batch')
            return values
        batcher = AsyncBatcher(process, batch_window=0.01)
        batcher.start()
        results = await asyncio.gather(batcher.submit(1), batcher.submit(2), return_exceptions=True)
        self.assertTrue(all(isinstance(result, ValueError) for result in results))
        self.assertEqual(await batcher.submit(3), 3)
        await batcher.close()
