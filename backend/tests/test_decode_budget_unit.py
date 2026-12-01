"""Exercise real decoder control flow with a tiny model double, without CUDA."""
import importlib.util
import sys
import unittest
from contextlib import nullcontext
from pathlib import Path
from time import perf_counter
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from src.middleware import ai_capacity as capacity
from src.ai.evidence import EvidencePassage, serialize_evidence, render_evidence_blocks


def provider_class():
    spec = importlib.util.spec_from_file_location(
        'budget_test_qwen', Path(__file__).parents[1] / 'src/ai/llm/qwen.py')
    module = importlib.util.module_from_spec(spec)
    transformers = SimpleNamespace(**{name: Mock() for name in (
        'AutoConfig', 'AutoTokenizer', 'AutoModelForCausalLM', 'BitsAndBytesConfig')})
    with patch.dict(sys.modules, {
        'torch': SimpleNamespace(inference_mode=nullcontext), 'transformers': transformers,
    }):
        spec.loader.exec_module(module)
    return module.QwenLLMProvider


class DecodeBudgetTests(unittest.IsolatedAsyncioTestCase):
    async def test_worker_receives_deadline_and_stops_fallback_chain(self):
        token = capacity.model_deadline.set(perf_counter() + 1)
        try:
            expected = capacity.model_deadline.get()
            self.assertEqual(await capacity.run_model(capacity.model_deadline.get), expected)
        finally:
            capacity.model_deadline.reset(token)

    async def test_expired_generation_never_starts_or_retries(self):
        cls = provider_class()
        provider = object.__new__(cls)
        provider.tokenizer = Mock()
        provider.model = Mock()
        provider.device = 'cpu'
        token = capacity.model_deadline.set(perf_counter() - 1)
        try:
            with self.assertRaises(TimeoutError):
                provider.generate('Батарея Пирит', '', serialize_evidence([
                    EvidencePassage('Пирит', 'Батарея', 'Обратитесь в сервис.')]))
        finally:
            capacity.model_deadline.reset(token)
        provider.tokenizer.apply_chat_template.assert_not_called()
        provider.model.generate.assert_not_called()

    async def test_decode_uses_remaining_budget_and_rejects_late_result(self):
        cls = provider_class()
        provider = object.__new__(cls)
        provider.device = 'cpu'
        tokens = {'input_ids': SimpleNamespace(shape=(1, 3))}
        provider.tokenizer = Mock(return_value=SimpleNamespace(to=lambda device: tokens))
        provider.tokenizer.decode.return_value = 'VALID'
        def decode(**kwargs):
            self.assertGreater(kwargs['max_time'], 0)
            self.assertLessEqual(kwargs['max_time'], 1)
            capacity.model_deadline.set(perf_counter() - 1)
            return SimpleNamespace(shape=(1, 4))
        provider.model = SimpleNamespace(generate=Mock(side_effect=decode))
        token = capacity.model_deadline.set(perf_counter() + 1)
        try:
            with self.assertRaises(TimeoutError):
                provider._generate_text('verify', 'question')
        finally:
            capacity.model_deadline.reset(token)
        provider.tokenizer.decode.assert_not_called()
        self.assertEqual(provider.model.generate.call_count, 1)

    async def test_unexpired_decode_preserves_answer(self):
        cls = provider_class()
        provider = object.__new__(cls)
        provider.device = 'cpu'
        tokens = {'input_ids': SimpleNamespace(shape=(1, 3))}
        provider.tokenizer = Mock(return_value=SimpleNamespace(to=lambda device: tokens))
        output = MagicMock()
        output.shape = (1, 4)
        provider.model = SimpleNamespace(generate=Mock(return_value=output))
        provider.tokenizer.decode.return_value = 'VALID'
        self.assertEqual(provider._generate_text('verify', 'question'), 'VALID')

    async def test_grounded_generation_keeps_verification_and_sources(self):
        cls = provider_class()
        provider = object.__new__(cls)
        provider._generate_text = Mock(side_effect=[
            '{"answer":"Обратитесь в сервис.","fragments":[1]}', 'VALID'])
        clipped = '24. Перечень возможных сообщений об ошибках на'
        passage = EvidencePassage('Пирит', clipped, f'## {clipped}\n\nОбратитесь в сервис.')
        with patch.dict('os.environ', {'LLM_ANSWER_MODE': 'grounded'}):
            result = provider.generate('Что делать, если батарея Пирит разряжена?', '',
                                       serialize_evidence([passage]))
        self.assertTrue(result.answerable)
        self.assertEqual(result.answer, 'Обратитесь в сервис.')
        self.assertEqual(result.source_titles, ['Пирит'])
        self.assertEqual(provider._generate_text.call_count, 2)
        for call in provider._generate_text.call_args_list:
            self.assertNotIn(clipped, call.args[1])

    async def test_per_decode_timeout_is_not_parsed_as_missing_evidence(self):
        cls = provider_class()
        provider = object.__new__(cls)
        provider.device = 'cpu'
        provider.tokenizer = Mock(return_value=SimpleNamespace(to=lambda device: {
            'input_ids': SimpleNamespace(shape=(1, 3))}))
        output = MagicMock()
        output.shape = (1, 4)
        provider.model = SimpleNamespace(generate=Mock(return_value=output))
        # Tokenization takes no time; the model exceeds its own decode limit.
        with patch.dict(provider._generate_text.__globals__,
                        perf_counter=Mock(side_effect=[0, 0, 13, 13])):
            with self.assertRaises(TimeoutError):
                provider._generate_text('verify', 'question', max_time=12)
        provider.tokenizer.decode.assert_not_called()


class HeadingTests(unittest.TestCase):
    def test_clipped_heading_removed_from_generation_but_retained_for_ranking(self):
        clipped = '24. Перечень возможных сообщений об ошибках на'
        text = f'## {clipped}\n\nБатарея разряжена.\n\nОбратитесь в сервис.'
        passage = EvidencePassage('Пирит', clipped, text)
        self.assertIn(clipped, passage.ranking_text)
        self.assertNotIn(clipped, passage.answering_text)
        self.assertNotIn(clipped, render_evidence_blocks([passage]))
        self.assertIn('Обратитесь в сервис.', passage.answering_text)

    def test_complete_heading_and_instruction_survive(self):
        text = '## Батарея часов\n\nОбратитесь в сервис.\nПодключите кабель к'
        passage = EvidencePassage('Пирит', 'Батарея часов', text)
        self.assertIn(text, passage.answering_text)
