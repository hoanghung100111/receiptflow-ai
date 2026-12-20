"""FastAPI application factory assembling async lifespan, routers, CORS, static UI."""

import inspect
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI, HTTPException
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse, JSONResponse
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
    expose_openapi_docs: bool = True,
) -> FastAPI:
    """Construct configured FastAPI instance with JSONResponse without global state."""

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
        default_response_class=JSONResponse,
        docs_url="/docs" if expose_openapi_docs else None,
        redoc_url="/redoc" if expose_openapi_docs else None,
        openapi_url="/openapi.json" if expose_openapi_docs else None,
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
        spa_dir = web_dir.parent / "frontend" / "dist"
        if (spa_dir / "index.html").is_file():
            spa_index = spa_dir / "index.html"
            if (spa_dir / "assets").is_dir():
                app.mount(
                    "/assets",
                    StaticFiles(directory=str(spa_dir / "assets")),
                    name="spa-assets",
                )
            if (spa_dir / "images").is_dir():
                app.mount(
                    "/images",
                    StaticFiles(directory=str(spa_dir / "images")),
                    name="spa-images",
                )

            @app.get("/", include_in_schema=False)
            def serve_spa_root() -> FileResponse:
                return FileResponse(spa_index)

            @app.get("/{full_path:path}", include_in_schema=False)
            def serve_spa_fallback(full_path: str) -> FileResponse:
                if full_path.startswith(
                    ("v1/", "health", "ready", "metrics", "ops/", "docs", "redoc", "openapi.json")
                ):
                    raise HTTPException(status_code=404, detail="API endpoint not found")
                candidate = (spa_dir / full_path).resolve()
                if str(candidate).startswith(str(spa_dir.resolve())) and candidate.is_file():
                    return FileResponse(candidate)
                return FileResponse(spa_index)
        else:
            index_path = web_dir / "index.html"
            if index_path.is_file():

                @app.get("/", include_in_schema=False)
                def serve_index() -> FileResponse:
                    return FileResponse(index_path)

            app.mount("/static", StaticFiles(directory=str(web_dir)), name="static")

    return app
