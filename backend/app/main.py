from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI, Response
from fastapi.middleware.cors import CORSMiddleware
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.v1.router import api_v1_router
from app.core.config import Settings, get_settings, validate_production_security
from app.core.database import create_engine_and_sessionmaker, get_db, init_db
from app.core.llm import LLMRouter
from app.core.middleware import RateLimitMiddleware, SecurityHeadersMiddleware
from app.core.seed import seed_demo_data
from app.core.telemetry import (
    PROMETHEUS_CONTENT_TYPE,
    PropertyOpsTelemetry,
    TelemetryMiddleware,
)


def create_app(settings_override: Settings | None = None) -> FastAPI:
    """Construct and configure the FastAPI application."""
    cfg = settings_override or get_settings()
    validate_production_security(cfg)

    engine, session_factory = create_engine_and_sessionmaker(cfg.database_url)
    llm_router = LLMRouter(cfg)
    telemetry = PropertyOpsTelemetry()

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        await init_db(engine)
        if cfg.auto_seed_demo_data and cfg.app_env.strip().lower() != "production":
            await seed_demo_data(session_factory, cfg)
        try:
            yield
        finally:
            await engine.dispose()

    application = FastAPI(
        title=cfg.app_name,
        version=cfg.app_version,
        description=(
            "Open-source, self-hosted AI property operations coordinator for maintenance "
            "triage, vendor quote comparison, lease renewals, HITL notice workflows, "
            "scheduled SLA sweeps, and move-in/move-out inspections."
        ),
        lifespan=lifespan,
    )
    application.state.settings = cfg
    application.state.engine = engine
    application.state.session_factory = session_factory
    application.state.llm_router = llm_router
    application.state.telemetry = telemetry

    application.add_middleware(
        CORSMiddleware,
        allow_origins=cfg.cors_origin_list,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )
    application.add_middleware(RateLimitMiddleware, settings=cfg)
    application.add_middleware(TelemetryMiddleware, telemetry=telemetry)
    application.add_middleware(SecurityHeadersMiddleware, settings=cfg)
    application.include_router(api_v1_router, prefix=cfg.api_v1_prefix)

    @application.get("/metrics", include_in_schema=False)
    async def prometheus_metrics(db: AsyncSession = Depends(get_db)) -> Response:
        """Expose live Prometheus 0.0.4 operational, worker, HTTP, and audit-chain metrics."""
        await telemetry.refresh_live_gauges(db)
        return Response(
            content=telemetry.render_prometheus(),
            media_type=PROMETHEUS_CONTENT_TYPE,
        )

    return application


app = create_app()
