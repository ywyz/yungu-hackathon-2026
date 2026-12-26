from fastapi import APIRouter

from app.classroom.routers import attendance, demo, leaves, meta, refunds, reports, settings, sickness

api_router = APIRouter(prefix="/api")
for r in (meta.router, attendance.router, leaves.router, sickness.router,
          refunds.router, reports.router, settings.router, demo.router):
    api_router.include_router(r)
