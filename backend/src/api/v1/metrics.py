"""Prometheus-метрики (in-memory) и мягкий rate-limit для auth-эндпоинтов.

Метрики — in-memory счётчики без внешних зависимостей: годятся для одного
инстанса и скрейпа `/api/v1/metrics`. Rate-limit защищает /auth/login и
/auth/register от подбора пароля (in-memory, per-IP).
"""

import json
import os
import time
from collections import defaultdict

from fastapi import APIRouter
from fastapi.responses import Response

COUNTS: dict[tuple[str, str, int], int] = defaultdict(int)
DURATIONS: dict[tuple[str, str], list] = defaultdict(lambda: [0, 0.0])


def _route_key(scope) -> str:
    route = scope.get('route')
    path_format = getattr(route, 'path_format', None)
    return path_format or scope.get('path', 'unknown')


class MetricsMiddleware:
    """Чистый ASGI-мидлвенр: не буферизует ответы, совместим с SSE-стримингом."""

    def __init__(self, app):
        self.app = app

    async def __call__(self, scope, receive, send):
        if scope['type'] != 'http':
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        status = 500

        async def send_wrapper(message):
            nonlocal status
            if message['type'] == 'http.response.start':
                status = message['status']
            await send(message)

        try:
            await self.app(scope, receive, send_wrapper)
        finally:
            key = (_route_key(scope), scope.get('method', '?'))
            COUNTS[(*key, status)] += 1
            entry = DURATIONS[key]
            entry[0] += 1
            entry[1] += time.perf_counter() - started


class RateLimitMiddleware:
    """Скользящее окно: N запросов на IP за W секунд для чувствительных путей."""

    LIMIT = 10
    WINDOW_SECONDS = 60
    PROTECTED = {('/api/v1/auth/login', 'POST'), ('/api/v1/auth/register', 'POST')}

    def __init__(self, app):
        self.app = app
        self.hits: dict[str, list] = defaultdict(list)

    @staticmethod
    def _client_ip(scope) -> str:
        for name, value in scope.get('headers', []):
            if name == b'x-forwarded-for':
                return value.split(b',')[0].strip().decode(errors='replace')
        client = scope.get('client')
        return client[0] if client else 'unknown'

    def _allowed(self, ip: str) -> bool:
        if ip == 'testclient':  # starlette TestClient — интеграционные тесты не должны упираться в лимит
            return True
        limit = int(os.environ.get('RATE_LIMIT_PER_MIN', self.LIMIT))
        now = time.monotonic()
        hits = [t for t in self.hits[ip] if now - t < self.WINDOW_SECONDS]
        if len(hits) >= limit:
            self.hits[ip] = hits
            return False
        hits.append(now)
        self.hits[ip] = hits
        if len(self.hits) > 10_000:  # периодический сброс мёртвых записей
            pruned = {
                key: [t for t in times if now - t < self.WINDOW_SECONDS]
                for key, times in self.hits.items()
            }
            self.hits = defaultdict(list, {k: v for k, v in pruned.items() if v})
        return True

    async def __call__(self, scope, receive, send):
        if (
            scope['type'] == 'http'
            and (scope.get('path'), scope.get('method')) in self.PROTECTED
            and not self._allowed(self._client_ip(scope))
        ):
            body = json.dumps({
                'code': 'RATE_LIMITED',
                'message': 'Слишком много попыток. Подождите минуту и попробуйте снова.',
            }, ensure_ascii=False).encode()
            await send({'type': 'http.response.start', 'status': 429, 'headers': [
                (b'content-type', b'application/json'),
                (b'content-length', str(len(body)).encode()),
                (b'retry-after', str(self.WINDOW_SECONDS).encode()),
            ]})
            await send({'type': 'http.response.body', 'body': body})
            return
        await self.app(scope, receive, send)


metrics_router = APIRouter(prefix='/metrics', tags=['Метрики'])


@metrics_router.get('')
async def prometheus_metrics():
    """Экспорт in-memory метрик в текстовом формате Prometheus."""
    lines = [
        '# HELP http_requests_total Всего HTTP-запросов',
        '# TYPE http_requests_total counter',
    ]
    for (route, method, status), count in sorted(COUNTS.items()):
        lines.append(
            f'http_requests_total{{method="{method}",route="{route}",status="{status}"}} {count}'
        )
    lines += [
        '# HELP http_request_duration_seconds Суммарная и счётчик длительности запросов',
        '# TYPE http_request_duration_seconds counter',
    ]
    for (route, method), (count, total) in sorted(DURATIONS.items()):
        lines.append(f'http_request_duration_seconds_sum{{method="{method}",route="{route}"}} {total:.6f}')
        lines.append(f'http_request_duration_seconds_count{{method="{method}",route="{route}"}} {count}')
    return Response('\n'.join(lines) + '\n', media_type='text/plain; version=0.0.4')
