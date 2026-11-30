"""FastAPI application factory assembling routers, CORS, static UI, lifecycle hooks."""

from collections.abc import AsyncIterator, Callable
from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import APIRouter, FastAPI
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles

from receiptflow.adapters.inbound.http.middleware import register_middleware_and_handlers


def create_http_app(
    *,
    title: str,
    cors_origins: tuple[str, ...],
    routers: tuple[APIRouter, ...],
    web_dir: Path | None = None,
    on_startup: Callable[[], None] | None = None,
    on_shutdown: Callable[[], None] | None = None,
) -> FastAPI:
    """Construct configured FastAPI instance without leaking global state."""

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        if on_startup is not None:
            on_startup()
        try:
            yield
        finally:
            if on_shutdown is not None:
                on_shutdown()

    app = FastAPI(title=title, version="0.1.0", lifespan=lifespan)
    if cors_origins:
        app.add_middleware(
            CORSMiddleware,
            allow_origins=list(cors_origins),
            allow_credentials=True,
            allow_methods=["*"],
            allow_headers=["*"],
        )

    register_middleware_and_handlers(app)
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
