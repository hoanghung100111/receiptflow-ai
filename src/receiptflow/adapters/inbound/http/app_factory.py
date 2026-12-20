"""FastAPI application factory assembling ORJSON, async lifespan, routers, static UI."""

import inspect
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, ORJSONResponse
from fastapi.staticfiles import StaticFiles

from receiptflow.adapters.inbound.http.middleware import register_middleware_and_handlers

LifecycleHook = Callable[[], None] | Callable[[], Awaitable[None]]


async def _run_hook(hook: LifecycleHook | None) -> None:
    if hook is None:
        return
    res = hook()
    if inspect.isawaitable(res):
        await res


def create_http_app(
    *,
    title: str,
    cors_origins: tuple[str, ...],
    routers: tuple[APIRouter, ...],
    web_dir: Path | None = None,
    on_startup: LifecycleHook | None = None,
    on_shutdown: LifecycleHook | None = None,
    problem_type_base_uri: str = "https://receiptflow.internal/errors",
    rate_limit_retry_after_seconds: int = 60,
) -> FastAPI:
    """Construct configured FastAPI instance with ORJSONResponse without global state."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await _run_hook(on_startup)
        try:
            yield
        finally:
            await _run_hook(on_shutdown)

    app = FastAPI(
        title=title,
        version="0.2.0",
        lifespan=lifespan,
        default_response_class=ORJSONResponse,
    )
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_origins),
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_middleware_and_handlers(
        app,
        problem_type_base_uri=problem_type_base_uri,
        rate_limit_retry_after_seconds=rate_limit_retry_after_seconds,
    )
    for router in routers:
        app.include_router(router)

    if web_dir is not None and web_dir.is_dir():
        index_path = web_dir / "index.html"
        if index_path.is_file():

            @app.get("/", include_in_schema=False)
            def serve_index() -> FileResponse:
                return FileResponse(index_path)

        app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")

    return app
