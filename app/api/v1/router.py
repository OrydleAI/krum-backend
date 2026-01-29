"""
API v1 router aggregator.
"""

from fastapi import APIRouter

from app.api.v1.auth import router as auth_router
from app.api.v1.health import router as health_router
from app.api.v1.projects import router as projects_router
from app.api.v1.sandboxes import router as sandboxes_router
from app.api.v1.tools import router as tools_router

router = APIRouter(prefix="/v1")

router.include_router(auth_router)
router.include_router(projects_router)
router.include_router(sandboxes_router, prefix="/sandboxes", tags=["sandboxes"])
router.include_router(tools_router, prefix="/tools", tags=["tools"])
router.include_router(health_router)
