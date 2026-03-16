"""
API v1 router aggregator.
"""

from fastapi import APIRouter, Depends

from app.api.deps import verify_service_key
from app.api.v1.auth import router as auth_router
from app.api.v1.github import router as github_router
from app.api.v1.health import router as health_router
from app.api.v1.internal import router as internal_router
from app.api.v1.projects import router as projects_router
from app.api.v1.sandboxes import router as sandboxes_router
from app.api.v1.terminals import router as terminals_router
from app.api.v1.tools import router as tools_router

router = APIRouter(prefix="/v1")

router.include_router(auth_router)
router.include_router(projects_router)
router.include_router(sandboxes_router, prefix="/sandboxes", tags=["sandboxes"])
router.include_router(terminals_router, prefix="/terminals", tags=["terminals"])
router.include_router(
    tools_router,
    prefix="/tools",
    tags=["tools"],
    dependencies=[Depends(verify_service_key)],
)
router.include_router(internal_router)
router.include_router(github_router)
router.include_router(health_router)
