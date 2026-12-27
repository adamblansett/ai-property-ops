"""FastAPI endpoints for inspecting Celery Beat schedules and triggering worker sweeps."""

from __future__ import annotations

import hmac
import time
from typing import Any, Literal

from fastapi import APIRouter, Depends, Header, HTTPException, Request, status
from pydantic import BaseModel
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.database import get_app_settings, get_db
from app.core.telemetry import PropertyOpsTelemetry
from app.workers.celery_app import SCHEDULE_SPECS, celery_app
from app.workers.tasks import ASYNC_TASK_RUNNERS, CELERY_TASK_HANDLES

router = APIRouter(prefix="/workers", tags=["workers"])

ALLOWED_WORKER_ROLES = frozenset({"admin", "ops_admin", "property_manager"})


class WorkerScheduleOut(BaseModel):
    task_key: str
    celery_task_name: str
    cron: str
    schedule_description: str
    description: str
    execution_mode: str
    task_always_eager: bool


class WorkerRunIn(BaseModel):
    mode: Literal["auto", "inline", "celery"] = "auto"


class WorkerRunOut(BaseModel):
    task_key: str
    execution_mode: str
    status: str
    task_id: str | None = None
    triggered_by_role: str
    result: dict[str, Any] | None = None


def require_worker_operator(
    request: Request,
    x_user_role: str | None = Header(default=None, alias="X-User-Role"),
    x_worker_token: str | None = Header(default=None, alias="X-Worker-Token"),
    authorization: str | None = Header(default=None, alias="Authorization"),
) -> str:
    """Enforce RBAC (and optional bearer/worker token) before allowing manual worker execution."""
    settings: Settings = request.app.state.settings
    expected_token = settings.worker_admin_token.strip()
    if expected_token:
        provided = (x_worker_token or "").strip()
        if not provided and authorization and authorization.lower().startswith("bearer "):
            provided = authorization[7:].strip()
        if not provided or not hmac.compare_digest(expected_token, provided):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid or missing worker operator token.",
            )

    normalized_role = (x_user_role or "").strip().lower()
    if not normalized_role:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                "Missing X-User-Role header. Authorized roles: admin, ops_admin, property_manager."
            ),
        )
    if normalized_role not in ALLOWED_WORKER_ROLES:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=(
                f"Role '{normalized_role}' is not authorized to execute worker tasks. "
                "Required roles: admin, ops_admin, property_manager."
            ),
        )
    return normalized_role


@router.get("/schedules", response_model=list[WorkerScheduleOut])
async def list_worker_schedules(
    settings: Settings = Depends(get_app_settings),
) -> list[WorkerScheduleOut]:
    """List all configured Celery Beat periodic operational sweeps."""
    eager = bool(settings.celery_task_always_eager or celery_app.conf.task_always_eager)
    return [
        WorkerScheduleOut(
            task_key=spec.task_key,
            celery_task_name=spec.celery_task_name,
            cron=spec.cron,
            schedule_description=spec.schedule_description,
            description=spec.description,
            execution_mode=settings.task_execution_mode,
            task_always_eager=eager,
        )
        for spec in SCHEDULE_SPECS
    ]


@router.post("/tasks/{task_key}/run", response_model=WorkerRunOut)
async def run_worker_task(
    task_key: str,
    request: Request,
    payload: WorkerRunIn | None = None,
    operator_role: str = Depends(require_worker_operator),
    db: AsyncSession = Depends(get_db),
) -> WorkerRunOut:
    """Trigger a scheduled property-ops sweep inline or via Celery (RBAC-protected)."""
    if task_key not in ASYNC_TASK_RUNNERS:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=f"Unknown worker task '{task_key}'.",
        )

    settings: Settings = request.app.state.settings
    telemetry: PropertyOpsTelemetry | None = getattr(request.app.state, "telemetry", None)
    requested_mode = payload.mode if payload is not None else "auto"
    effective_mode = settings.task_execution_mode if requested_mode == "auto" else requested_mode

    start = time.perf_counter()
    try:
        if effective_mode == "celery":
            celery_task = CELERY_TASK_HANDLES[task_key]
            eager = bool(settings.celery_task_always_eager or celery_app.conf.task_always_eager)
            if eager:
                prev_eager = bool(celery_app.conf.task_always_eager)
                celery_app.conf.task_always_eager = True
                try:
                    async_res = celery_task.delay(database_url=settings.database_url)
                    result = async_res.get()
                finally:
                    celery_app.conf.task_always_eager = prev_eager

                duration = time.perf_counter() - start
                if telemetry is not None:
                    telemetry.record_worker_run(
                        task_key=task_key,
                        status=str(result.get("status", "ok")),
                        duration_seconds=duration,
                        flagged_items=int(result.get("flagged_items", 0)),
                    )
                    await telemetry.refresh_live_gauges(db)
                return WorkerRunOut(
                    task_key=task_key,
                    execution_mode="celery_eager",
                    status=str(result.get("status", "ok")),
                    task_id=str(async_res.id),
                    triggered_by_role=operator_role,
                    result=result,
                )

            async_res = celery_task.delay(database_url=settings.database_url)
            duration = time.perf_counter() - start
            if telemetry is not None:
                telemetry.record_worker_run(
                    task_key=task_key,
                    status="queued",
                    duration_seconds=duration,
                )
            return WorkerRunOut(
                task_key=task_key,
                execution_mode="celery",
                status="queued",
                task_id=str(async_res.id),
                triggered_by_role=operator_role,
                result=None,
            )

        runner = ASYNC_TASK_RUNNERS[task_key]
        result = await runner(db, telemetry=telemetry)
        duration = time.perf_counter() - start
        if telemetry is not None:
            telemetry.record_worker_run(
                task_key=task_key,
                status=str(result.get("status", "ok")),
                duration_seconds=duration,
                flagged_items=int(result.get("flagged_items", 0)),
            )
        return WorkerRunOut(
            task_key=task_key,
            execution_mode="inline",
            status=str(result.get("status", "ok")),
            task_id=None,
            triggered_by_role=operator_role,
            result=result,
        )
    except HTTPException:
        raise
    except Exception:
        duration = time.perf_counter() - start
        if telemetry is not None:
            telemetry.record_worker_run(
                task_key=task_key,
                status="error",
                duration_seconds=duration,
            )
        raise
