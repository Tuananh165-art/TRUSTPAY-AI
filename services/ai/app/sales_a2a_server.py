"""Standalone FastAPI + A2A ASGI server for the remote TrustPay Sales Agent (:8002)."""

from __future__ import annotations

import argparse
import os
import uuid

import uvicorn
from a2a.server.context import ServerCallContext
from a2a.server.request_handlers import DefaultRequestHandler
from a2a.server.routes import (
    add_a2a_routes_to_fastapi,
    create_agent_card_routes,
    create_jsonrpc_routes,
    create_rest_routes,
)
from a2a.server.routes.common import DefaultServerCallContextBuilder
from a2a.server.tasks import InMemoryTaskStore
from a2a.utils.constants import AGENT_CARD_WELL_KNOWN_PATH
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.a2a.auth import extract_bearer_token, verify_a2a_service_token
from app.a2a.sales_executor import SalesAgentExecutor, create_sales_agent_card
from app.core.config import Settings, get_settings
from app.core.errors import AppError
from app.core.redaction import redact_value
from app.storage.base import RepositoryPort
from app.storage.memory_repo import MemoryRepository

_PUBLIC_PATHS = frozenset({"/healthz", AGENT_CARD_WELL_KNOWN_PATH})


class AuthenticatedA2AContextBuilder(DefaultServerCallContextBuilder):
    """Propagates middleware-verified A2AServiceClaims into `ServerCallContext.state`."""

    def build(self, request: Request) -> ServerCallContext:
        ctx = super().build(request)
        claims = getattr(request.state, "a2a_claims", None)
        if claims is not None:
            ctx.state["a2a_claims"] = claims
        return ctx


def create_sales_a2a_app(
    *,
    base_url: str | None = None,
    settings: Settings | None = None,
    repo: RepositoryPort | None = None,
) -> FastAPI:
    """Create the standalone FastAPI + A2A Sales Agent ASGI application."""
    cfg = settings or get_settings()
    cfg.assert_safe_startup()

    resolved_base_url = (base_url or cfg.A2A_SALES_URL).rstrip("/")
    repository = repo or MemoryRepository()

    app = FastAPI(
        title="TrustPay Sales Agent (A2A v1.0)",
        version="1.0.0",
        description="Remote merchant catalog & versioned integer-VND quote A2A server.",
    )
    app.state.settings = cfg
    app.state.repo = repository

    @app.middleware("http")
    async def a2a_auth_middleware(request: Request, call_next):  # type: ignore[no-untyped-def]
        path = request.url.path
        if request.method == "OPTIONS" or path in _PUBLIC_PATHS:
            return await call_next(request)

        request_id = request.headers.get("X-Request-Id") or f"req-{uuid.uuid4().hex[:12]}"
        try:
            raw_token = extract_bearer_token(request.headers.get("Authorization"))
            claims = verify_a2a_service_token(
                raw_token,
                secret=cfg.A2A_SHARED_SECRET,
            )
            request.state.a2a_claims = claims
            request.state.request_id = claims.request_id
        except AppError as exc:
            return JSONResponse(
                status_code=exc.status_code,
                content={
                    "code": exc.code,
                    "message": str(redact_value(exc.message)),
                    "request_id": request_id,
                    "details": redact_value(exc.details),
                },
            )
        return await call_next(request)

    @app.get("/healthz")
    async def healthz() -> dict[str, object]:
        return {
            "status": "ok",
            "service": "sales-a2a",
            "protocol": "a2a-1.0",
            "sdk": "a2a-sdk==1.3.1",
            "base_url": resolved_base_url,
            "payment_mode": cfg.PAYMENT_MODE,
        }

    agent_card = create_sales_agent_card(resolved_base_url)
    executor = SalesAgentExecutor(repo=repository)
    task_store = InMemoryTaskStore()
    request_handler = DefaultRequestHandler(
        agent_executor=executor,
        task_store=task_store,
        agent_card=agent_card,
    )
    context_builder = AuthenticatedA2AContextBuilder()

    add_a2a_routes_to_fastapi(
        app,
        agent_card_routes=create_agent_card_routes(
            agent_card,
            card_url=AGENT_CARD_WELL_KNOWN_PATH,
        ),
        jsonrpc_routes=create_jsonrpc_routes(
            request_handler,
            rpc_url="/",
            context_builder=context_builder,
        ),
        rest_routes=create_rest_routes(
            request_handler,
            context_builder=context_builder,
        ),
    )
    return app


app = create_sales_a2a_app()


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Run TrustPay Sales A2A server")
    parser.add_argument("--host", default=os.getenv("A2A_SALES_HOST", "127.0.0.1"))
    parser.add_argument("--port", type=int, default=int(os.getenv("A2A_SALES_PORT", "8002")))
    args = parser.parse_args(argv)

    base_url = f"http://{args.host}:{args.port}"
    server_app = create_sales_a2a_app(base_url=base_url)
    uvicorn.run(server_app, host=args.host, port=args.port, log_level="info")


if __name__ == "__main__":
    main()
