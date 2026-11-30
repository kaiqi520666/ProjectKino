"""Add source_project_id and source_episode_number to canvases."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0013_canvas_studio_source"
down_revision: str | Sequence[str] | None = "0012_promo_banners"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "canvases",
        sa.Column(
            "source_project_id",
            sa.Uuid(),
            sa.ForeignKey("projects.id", ondelete="SET NULL"),
            nullable=True,
        ),
    )
    op.add_column(
        "canvases",
        sa.Column("source_episode_number", sa.Integer(), nullable=True),
    )
    op.create_check_constraint(
        "ck_canvases_source_episode_positive",
        "canvases",
        "source_episode_number IS NULL OR source_episode_number >= 1",
    )
    op.create_index(
        "ix_canvases_user_source_ep",
        "canvases",
        ["user_id", "source_project_id", "source_episode_number"],
    )


def downgrade() -> None:
    op.drop_index("ix_canvases_user_source_ep", table_name="canvases")
    op.drop_constraint("ck_canvases_source_episode_positive", "canvases", type_="check")
    op.drop_column("canvases", "source_episode_number")
    op.drop_column("canvases", "source_project_id")
