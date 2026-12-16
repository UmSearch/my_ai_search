import logging
import asyncio
import uvicorn
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.middleware.cors import CORSMiddleware
from contextlib import asynccontextmanager
from fastapi.openapi.docs import (
    get_swagger_ui_html,
)
import sys
from pathlib import Path


sys.path.append(str(Path(__file__).parent.parent))

from src.api.v1.router import router as main_router
from src.core.logging import setup_logging
from src.middleware.logging import RequestLoggingMiddleware
from src.exceptions import BaseHTTPException
from src.config import settings
from src.middleware.ai_capacity import AICapacityMiddleware
logging.basicConfig(level=logging.INFO)

@asynccontextmanager
async def lifespan(app: FastAPI):
    from src.api.dependencies import (
        get_embedding_provider, get_llm_provider, get_reranker_provider,
    )
    app.state.models = {"status": "loading" if settings.LOAD_SEARCH_MODELS else "disabled"}
    async def prepare():
        from src.database import async_session_maker
        from src.services.rag import RAGService
        from src.services.search_warmup import warm_up
        from src.services.vector_search import VectorSearchService
        from src.utils.db import DBManager

        models = app.state.models
        try:
            for load in (get_llm_provider, get_reranker_provider, get_embedding_provider):
                models["stage"] = load.__name__.removeprefix("get_")
                await asyncio.to_thread(load)
            models["stage"] = "warmup"
            llm, embedding, reranker = get_llm_provider(), get_embedding_provider(), get_reranker_provider()
            async with DBManager(async_session_maker) as db:
                rag = RAGService(db, VectorSearchService(db, embedding), llm, reranker)
                for attempt in range(2):
                    try:
                        timings = await warm_up(rag)
                        break
                    except TimeoutError:
                        if attempt:
                            raise
                        logger.warning("Search warmup timed out, retrying once")
            models.update(status="ready", llm=llm, embedding=embedding, reranker=reranker)
            models.pop("stage", None)
            logger.info("Search models ready | warmup=%s", timings)
        except Exception:
            models["status"] = "failed"
            logger.exception("Search initialization failed | stage=%s", models.get("stage"))

    task = asyncio.create_task(prepare(), name="model-loader") if settings.LOAD_SEARCH_MODELS else None
    try:
        yield
    finally:
        if task:
            task.cancel()
            await asyncio.gather(task, return_exceptions=True)


setup_logging()
logger = logging.getLogger(__name__)
app = FastAPI(docs_url=None, redoc_url=None, lifespan=lifespan,
              openapi_url="/openapi.json" if settings.ENABLE_DOCS else None)

app.add_middleware(CORSMiddleware,
        allow_origins=settings.CORS_ORIGINS,
        allow_credentials=True,
        allow_methods=['*'],
        allow_headers=['*']
    )
app.add_middleware(RequestLoggingMiddleware)
app.add_middleware(AICapacityMiddleware)
app.include_router(main_router)

@app.exception_handler(BaseHTTPException)
async def app_http_exception_handler(
    request: Request,
    exc: BaseHTTPException
):
    return JSONResponse(
        status_code=exc.status_code,
        content={
            'code': exc.code,
            'message': exc.detail,
        }
    )

@app.exception_handler(Exception)
async def unhandled_exception_handler(
    request: Request,
    exc: Exception
):
    logger.exception(
        "Unhandled exception | method=%s | path=%s",
        request.method,
        request.url.path,
        exc_info=exc
    )

    return JSONResponse(
        status_code=500,
        content={
            "code": "INTERNAL_ERROR",
            "message": "Внутренняя ошибка сервера",
        }
    )
async def custom_swagger_ui_html():
    return get_swagger_ui_html(
        openapi_url=app.openapi_url,
        title=app.title + " - Swagger UI",
        oauth2_redirect_url=app.swagger_ui_oauth2_redirect_url,
        swagger_js_url="https://unpkg.com/swagger-ui-dist@5/swagger-ui-bundle.js",
        swagger_css_url="https://unpkg.com/swagger-ui-dist@5/swagger-ui.css",
    )

if settings.ENABLE_DOCS:
    app.add_api_route("/docs", custom_swagger_ui_html, include_in_schema=False)


if __name__ == "__main__":
    uvicorn.run("main:app", host='0.0.0.0', reload=True)
