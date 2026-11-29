"""JobRadar Backend API v1 Router Registry."""

from fastapi import APIRouter

from app.api.v1.cv import router as cv_router
from app.api.v1.health import router as health_router
from app.api.v1.internal_jobs import router as internal_jobs_router
from app.api.v1.interviews import router as interviews_router
from app.api.v1.jobs import router as jobs_router
from app.api.v1.matches import router as matches_router
from app.api.v1.profiles import router as profiles_router

api_v1_router = APIRouter(prefix="/api/v1")
api_v1_router.include_router(health_router, tags=["health"])
api_v1_router.include_router(cv_router)
api_v1_router.include_router(jobs_router)
api_v1_router.include_router(profiles_router)
api_v1_router.include_router(matches_router)
api_v1_router.include_router(internal_jobs_router)
api_v1_router.include_router(interviews_router)

__all__ = ["api_v1_router"]
