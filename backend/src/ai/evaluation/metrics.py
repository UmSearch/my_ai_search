"""Отдельные проверки поиска, передачи в LLM и содержимого ответа."""

from collections import Counter, defaultdict
from statistics import median

from .dataset import Case, GROUPS, normalize, rank


def _ranks(case: Case, texts) -> dict:
    if not case.facts:
        return {}
    normalized = [normalize(t) for t in texts]
    return {f: rank(normalized, f) for f in case.facts}


def _scored(case: Case, items, text) -> dict:
    ranks = _ranks(case, (text(obj) for obj, _ in items))
    return {"size": len(items), "max": items[0][1] if items else None, "ranks": ranks,
            "scores": {f: items[i - 1][1] if i else None for f, i in ranks.items()}}


def _loss(fact, stages, blocked):
    # Соседи и восстановление абзацев могут вернуть текст, пропущенный при отборе.
    if blocked:
        return blocked
    if not stages["evidence"].get(fact) or stages["evidence"][fact] > 8:
        for name in ("passages", "passage_pool", "context", "neighbors", "selected", "strong",
                     "process_ranked", "ranked", "candidates", "pool", "index"):
            if stages[name][fact]:
                return {"passages": "evidence_top8", "context": "passage_split",
                        "neighbors": "context_crop", "selected": "context_crop",
                        "strong": "selection", "process_ranked": "relative_threshold", "ranked": "process_filter",
                        "candidates": "title_filter", "index": "retrieval", "pool": "candidate_limit",
                        "passage_pool": "passage_limit"}[name]
        return "chunk_split"
    if "model_input" in stages and not stages["model_input"][fact]:
        return "prompt_filter"
    if "model_selection" in stages and not stages["model_selection"][fact]:
        return "model_selection"
    if not stages["answer"][fact]:
        return "answer"
    return None


def valid_sources(case, sources, answer):
    # Дополнительная ссылка допустима только с её проверенной цитатой и основным документом.
    cited = set(sources)
    if cited.isdisjoint(case.urls):
        return False
    text = normalize(answer or "")
    extra = {url for url, paragraph in case.supporting if paragraph in text}
    return not cited.difference(case.urls, extra)


def evaluate(case: Case, trace: dict, index: list[str], result, error=None) -> dict:
    # Чужие фрагменты занимают место в выдаче, но не подтверждают эталон.
    def chunk_text(chunk):
        return chunk.content if chunk.document_url in case.urls else ""

    def passage_text(passage):
        return passage.text if not case.titles or passage.title in case.titles else ""

    stages = {"index": _ranks(case, index)}
    searches = {}
    candidates = trace.get("candidates", [])
    stages["pool"] = _ranks(case, map(chunk_text, trace.get("pool", [])))
    stages["candidates"] = _ranks(case, map(chunk_text, candidates))
    for pos, variant in enumerate(("original", "rewrite")):
        if variant not in trace:
            continue
        search = {}
        for channel, chunks in vars(trace[variant]).items():
            search[channel] = {"size": len(chunks), "ranks": _ranks(case, map(chunk_text, chunks)),
                               "top_urls": [c.document_url for c in chunks[:3]],
                               "top_indices": [c.chunk_index for c in chunks[:3]]}
        if "chunk_scores" in trace:
            scores = trace["chunk_scores"][pos]
            ranked = sorted(zip(candidates, scores, strict=True), key=lambda x: -x[1])
            search["rerank"] = _scored(case, ranked, chunk_text)
            search["rerank"]["top_urls"] = [c.document_url for c, _ in ranked[:3]]
            search["rerank"]["top_indices"] = [c.chunk_index for c, _ in ranked[:3]]
        if "evidence_scores" in trace:
            passage_scores = trace["evidence_scores"][pos]
            passages = sorted(zip(trace["passages"], passage_scores, strict=True), key=lambda x: -x[1])
            search["evidence"] = _scored(case, passages, passage_text)
        searches[variant] = search

    for stage in ("ranked", "strong", "selected"):
        stages[stage] = _ranks(case, (chunk_text(c) for c, _ in trace.get(stage, [])))
    stages["process_ranked"] = stages["ranked"]
    if "process_ranked" in trace:
        stages["process_ranked"] = _ranks(case, (chunk_text(c) for c, _ in trace["process_ranked"]))
    stages["neighbors"] = _ranks(case, (
        v if not case.titles or title in case.titles else ""
        for title, chunks in trace.get("neighbors", {}).values() for v in chunks.values()))
    stages["context"] = _ranks(case, (
        block if not case.titles or block.partition("\n")[0].removeprefix("Документ: ") in case.titles else ""
        for block in trace.get("context", [])))
    stages["passage_pool"] = _ranks(case, map(passage_text, trace.get("passage_pool", [])))
    stages["passages"] = _ranks(case, map(passage_text, trace.get("passages", [])))
    stages["evidence"] = _ranks(case, (passage_text(p) for p, _ in trace.get("evidence", [])))
    for stage in ("model_input", "model_selection"):
        if stage in trace:
            stages[stage] = _ranks(case, map(passage_text, trace[stage]))
    answer = result.answer if result else None
    stages["answer"] = _ranks(case, [answer or ""])
    blocked = None
    if error:
        blocked = "technical_error"
    elif trace.get("route") in {"OFF_TOPIC", "NOT_FOUND"}:
        blocked = "intent"
    elif not candidates:
        blocked = "retrieval"
    elif not trace.get("ranked"):
        blocked = "title_filter"
    elif trace.get("process_ranked") == []:
        blocked = "process_filter"
    elif trace["confidence"] < trace["threshold"] and not trace.get("corroborated"):
        blocked = "threshold"
    elif trace.get("action_verdict", "VALID") != "VALID":
        blocked = "action_verification"
    missing = {f: loss for f in case.facts if (loss := _loss(f, stages, blocked))}
    actual = result.status.value if result else "error"
    sources = [s.url for s in result.sources] if result else []
    issues = set(missing.values())
    if error:
        issues.add("technical_error")
    elif case.facts and actual == "answered" and not valid_sources(case, sources, answer):
        issues.add("source")
    elif not case.facts and actual != case.expected:
        issues.add("unsupported_answer" if actual == "answered" else "classification")
    elif case.facts and actual != "answered" and not issues:
        issues.add("classification")

    return dict(id=case.id, group=case.group, question=case.question, expected=case.expected,
                actual=actual, error=error, issues=sorted(issues), missing=missing,
                search=searches, ranks=stages, answer=answer, sources=sources,
                expected_sources=list(case.urls) if case.facts else [],
                selected_urls=[c.document_url for c, _ in trace.get("selected", [])],
                evidence_size=len(trace.get("evidence", [])),
                index_split=[f for f in case.facts if stages["index"][f] is None],
                illustrations=len(result.illustrations) if result else 0,
                selected=[c.chunk_index for c, _ in trace.get("selected", [])],
                **{k: trace[k] for k in ("operations", "decodes", "token_counts", "selection", "retrieved", "search_steps",
                                         "selection_ids", "answer_ids", "context_chars", "passage_count", "operation_title", "intent", "topic_confirmation",
                                         "route", "proposed_rewrite", "search_query", "rerank_query",
                                         "process_scope", "process_hits", "process_matches", "process_restricted",
                                         "confidence", "threshold", "corroborated", "action_verdict") if k in trace})


def hit(ranks, k=8):
    return bool(ranks) and all(r and r <= k for r in ranks.values())


def compare_rewrites(positives):
    """Сравниваем каналы на одних и тех же вопросах, для которых был второй поиск."""
    pairs = [r["search"] for r in positives if "rewrite" in r["search"]]
    comparison = {}
    for channel in ("vector", "lexical", "rerank", "evidence"):
        counts = Counter()
        for pair in pairs:
            if not all(channel in s for s in pair.values()):
                continue
            before = hit(pair["original"][channel]["ranks"])
            after = hit(pair["rewrite"][channel]["ranks"])
            counts["gained" if after > before else "lost" if before > after else "same"] += 1
        comparison[channel] = counts
    return comparison


def search_timings(rows):
    """Медианы по вопросам. Оригинал и переформулировка входят в один замер."""
    samples = defaultdict(list)
    for row in rows:
        if row.get("error"):
            continue
        totals = Counter()
        for event in row.get("search_steps", ()):
            totals[event["step"]] += event["seconds"]
        if "retrieval" in row.get("stage_seconds", {}):
            totals["retrieval"] = row["stage_seconds"]["retrieval"]
        for name, seconds in totals.items():
            samples[name].append(seconds)
    return {name: {"questions": len(times), "median_seconds": round(median(times), 4)}
            for name, times in samples.items()}


def summarize(rows: list[dict]) -> dict:
    groups = {}
    for group in GROUPS:
        items = [r for r in rows if r["group"] == group]
        groups[group] = dict(total=len(items), passed=sum(not r["issues"] for r in items))
        if group in GROUPS[:3]:
            groups[group]["evidence_at_8"] = sum(hit(r["ranks"]["evidence"]) for r in items)
    positives = [r for r in rows if r["expected"] == "answered"]
    scored = [r for r in rows if "confidence" in r and not r["error"]]
    # Это проход через фильтр, а не прогноз правильности генерации.
    thresholds = {}
    for value in (0.005, 0.01, 0.02, 0.03, 0.05, 0.1):
        thresholds[str(value)] = dict(
            rejected_positive=sum(r["expected"] == "answered" and r["confidence"] < value for r in scored),
            admitted_negative=sum(r["expected"] != "answered" and r["confidence"] >= value for r in scored),
        )
    retrieval = {}
    for variant in ("original", "rewrite"):
        part = [r["search"][variant] for r in positives if variant in r["search"]]
        retrieval[variant] = {"total": len(part), **{
            f"{channel}_at_8": sum(hit(s[channel]["ranks"]) for s in part if channel in s)
            for channel in ("vector", "lexical", "rerank")}}
    targets = {"direct": 1.0, "conversational": 0.9, "typo": 0.9}
    checks = {g: bool(s["total"]) and s["passed"] >= targets.get(g, 1) * s["total"]
              for g, s in groups.items()}
    checks["no_errors"] = all(not r["error"] for r in rows)
    evidence_hits = sum(hit(r["ranks"]["evidence"]) for r in positives)
    checks["recall"] = bool(positives) and evidence_hits >= 0.95 * len(positives)
    checks["answer_conditions"] = all(not r["issues"] for r in positives if r["actual"] == "answered")
    return dict(groups=groups, checks=checks, positives=len(positives),
                index_complete=sum(not r["index_split"] for r in positives),
                evidence_at_8=evidence_hits, rewrite_comparison=compare_rewrites(positives),
                prompt_hits=sum(hit(r["ranks"].get("model_input"), float("inf")) for r in positives),
                issues=Counter(reason for row in rows for reason in row["issues"]),
                retrieval=retrieval, search_timings=search_timings(rows), scored=len(scored), thresholds=thresholds)
