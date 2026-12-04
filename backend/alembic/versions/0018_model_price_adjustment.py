"""Add price_adjustment to image/video model prices and allow price_changed sync logs."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0018_model_price_adjustment"
down_revision: str | Sequence[str] | None = "0017_project_examples"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "image_model_prices",
        sa.Column(
            "price_adjustment",
            sa.Numeric(20, 4),
            nullable=False,
            server_default="0",
        ),
    )
    op.add_column(
        "video_model_prices",
        sa.Column(
            "price_adjustment",
            sa.Numeric(20, 4),
            nullable=False,
            server_default="0",
        ),
    )
    op.drop_constraint(
        op.f("ck_ai_model_sync_logs_sync_event_type_allowed"),
        "ai_model_sync_logs",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_ai_model_sync_logs_sync_event_type_allowed"),
        "ai_model_sync_logs",
        "event_type IN ('offline', 'restored', 'price_changed')",
    )


def downgrade() -> None:
    op.drop_constraint(
        op.f("ck_ai_model_sync_logs_sync_event_type_allowed"),
        "ai_model_sync_logs",
        type_="check",
    )
    op.create_check_constraint(
        op.f("ck_ai_model_sync_logs_sync_event_type_allowed"),
        "ai_model_sync_logs",
        "event_type IN ('offline', 'restored')",
    )
    op.drop_column("video_model_prices", "price_adjustment")
    op.drop_column("image_model_prices", "price_adjustment")
