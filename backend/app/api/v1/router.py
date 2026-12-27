from fastapi import APIRouter

from app.api.v1.audit import router as audit_router
from app.api.v1.dashboard import router as dashboard_router
from app.api.v1.health import router as health_router
from app.inspections.router import router as inspections_router
from app.leases.router import router as leases_router
from app.maintenance.router import router as maintenance_router
from app.vendors.router import router as vendors_router
from app.workers.router import router as workers_router

api_v1_router = APIRouter()
api_v1_router.include_router(health_router)
api_v1_router.include_router(dashboard_router)
api_v1_router.include_router(maintenance_router)
api_v1_router.include_router(vendors_router)
api_v1_router.include_router(leases_router)
api_v1_router.include_router(inspections_router)
api_v1_router.include_router(audit_router)
api_v1_router.include_router(workers_router)
