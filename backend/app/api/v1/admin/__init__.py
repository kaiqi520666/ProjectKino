from fastapi import APIRouter

from .jobs import _apply_admin_job_filters
from .jobs import router as jobs_router
from .models import ProviderUpdate, _validate_default_long
from .models import router as models_router
from .overview import _business_window_bounds, _merge_top_model_usage
from .overview import router as overview_router
from .projects import router as projects_router
from .redeem_codes import router as redeem_codes_router
from .settings import OssSettingUpdate
from .settings import router as settings_router
from .users import AdminCreditAdjustRequest
from .users import router as users_router

router = APIRouter(prefix="/admin", tags=["admin"])
router.include_router(overview_router)
router.include_router(users_router)
router.include_router(jobs_router)
router.include_router(models_router)
router.include_router(settings_router)
router.include_router(projects_router)
router.include_router(redeem_codes_router)

__all__ = [
    "AdminCreditAdjustRequest",
    "OssSettingUpdate",
    "ProviderUpdate",
    "_apply_admin_job_filters",
    "_business_window_bounds",
    "_merge_top_model_usage",
    "_validate_default_long",
    "router",
]
