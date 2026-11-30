"""Add grid_plan to storyboard_clips."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0014_clip_grid_plan"
down_revision: str | Sequence[str] | None = "0013_canvas_studio_source"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "storyboard_clips",
        sa.Column("grid_plan", postgresql.JSONB(astext_type=sa.Text()), nullable=True),
    )


def downgrade() -> None:
    op.drop_column("storyboard_clips", "grid_plan")
