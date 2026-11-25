from app.modules.catalog.validation import (
    check_video_ref_limits as _check_video_ref_limits,
)
from app.modules.catalog.validation import (
    validate_image_model_and_infra as _validate_image_model_and_infra,
)
from app.modules.catalog.validation import (
    validate_video_model_and_infra as _validate_video_model_and_infra,
)

from .assets import generate_asset_image
from .assets import router as assets_router
from .common import (
    _assert_no_active_episode_board_or_compose_job,
    _resolve_clip_references,
)
from .core import create_and_generate_project
from .core import router as router
from .storyboard import (
    generate_clip_storyboard_grid,
    generate_clip_video,
)
from .storyboard import router as storyboard_router

router.include_router(assets_router)
router.include_router(storyboard_router)

__all__ = [
    "_assert_no_active_episode_board_or_compose_job",
    "_check_video_ref_limits",
    "_resolve_clip_references",
    "_validate_image_model_and_infra",
    "_validate_video_model_and_infra",
    "create_and_generate_project",
    "generate_asset_image",
    "generate_clip_storyboard_grid",
    "generate_clip_video",
    "router",
]
