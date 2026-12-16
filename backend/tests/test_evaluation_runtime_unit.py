import asyncio
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

from src.ai.evaluation import resources, warmup
from src.ai.evidence import deserialize_evidence
from src.repositories.lexical_search import lexical_hits


@pytest.mark.asyncio
async def test_warmup_visits_both_searches_and_all_models_even_if_classified_off_topic():
    rag = Mock()
    rag.vector_search.search = AsyncMock(return_value=[SimpleNamespace(content="пробный фрагмент")])
    rag.db.document_chunks.search_lexical = AsyncMock(return_value=[])
    rag.llm.rewrite_query = Mock(return_value="OFF_TOPIC")
    rows = []
    await warmup.prepare_models(rag, rows.append)
    rag.llm.rewrite_query.assert_called_once()
    question = rag.llm.rewrite_query.call_args.args[0]
    rag.vector_search.search.assert_awaited_once_with(question, 40)
    rag.db.document_chunks.search_lexical.assert_awaited_once_with(question, 20)
    rag.reranker.rerank.assert_called_once_with(question, ["пробный фрагмент"])
    rag.llm.generate.assert_called_once()
    assert deserialize_evidence(rag.llm.generate.call_args.args[2])
    assert [row["type"] for row in rows] == ["warmup"]
    assert rows[0]["status"] == "ok"
    assert set(rows[0]["stage_seconds"]) == {"intent", "vector", "lexical", "rerank", "generation"}


@pytest.mark.asyncio
async def test_warmup_has_one_retry_and_does_not_hide_repeated_failure(monkeypatch):
    run = AsyncMock(side_effect=[TimeoutError(), {}, TimeoutError(), TimeoutError()])
    monkeypatch.setattr(warmup, "warm_up", run)
    rows = []
    await warmup.prepare_models(None, rows.append)
    assert [row["status"] for row in rows] == ["timeout", "ok"]
    with pytest.raises(RuntimeError, match="прогреве"):
        await warmup.prepare_models(None, rows.append)
    assert run.await_count == 4


def test_smi_reports_each_gpu_and_missing_fields(monkeypatch):
    output = "0, 100, 5012, 6144, 76, 1580, 52.3, 65, P0\n1, 0, 0, 4096, [N/A], 360, N/A, 120, P8\n"
    monkeypatch.setattr(resources.subprocess, "run", Mock(return_value=SimpleNamespace(stdout=output)))
    first, second = resources.read_gpus()
    assert first["sm_mhz"] == 1580 and first["temperature_c"] == 76
    assert first["used_mib"] == 5012 and first["pstate"] == "P0"
    assert second["power_w"] is None and second["temperature_c"] is None


@pytest.mark.asyncio
async def test_monitor_continues_after_missing_gpu_sample_and_stops(monkeypatch):
    samples = []
    collected = asyncio.Event()
    monkeypatch.setattr(resources, "memory_usage", lambda: {"rss_mib": 100})
    monkeypatch.setattr(resources, "read_gpus", Mock(side_effect=[FileNotFoundError(), [{"sm_mhz": 800}]]))

    def write(row):
        samples.append(row)
        if len(samples) == 2:
            collected.set()

    async with resources.ResourceMonitor(write, interval=0.01) as monitor:
        monitor.case_id = "case.03"
        await asyncio.wait_for(collected.wait(), timeout=2)
    assert samples[0]["monitor_error"] == "FileNotFoundError"
    assert samples[1]["gpus"] == [{"sm_mhz": 800}]
    assert all(s["case_id"] == "case.03" and s["rss_mib"] == 100 for s in samples)
    assert monitor._task.done()


@pytest.mark.parametrize("terms, query, expected", [
    (["заказ"], "заказ", 3),
    (["заказ", "клиента"], "заказ клиента", 16),
    (["не", "проводить"], "не проводить не проводить", 20),
])
def test_lexical_normalization_preserves_weights(terms, query, expected):
    _, max_score = lexical_hits(terms, query, 20)
    assert max_score == expected
