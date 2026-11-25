"""Add promo_banners table."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0012_promo_banners"
down_revision: str | Sequence[str] | None = "0011_art_styles"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.create_table(
        "promo_banners",
        sa.Column("id", sa.BigInteger(), sa.Identity(), primary_key=True),
        sa.Column("title", sa.String(length=100), nullable=False),
        sa.Column("image_key", sa.String(length=512), nullable=False),
        sa.Column("image_url", sa.Text(), nullable=False),
        sa.Column("link_url", sa.String(length=512), server_default="", nullable=False),
        sa.Column("is_enabled", sa.Boolean(), server_default="true", nullable=False),
        sa.Column("sort_order", sa.Integer(), server_default="100", nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            server_default=sa.func.now(),
            nullable=False,
        ),
    )
    op.create_index("ix_promo_banners_enabled_sort", "promo_banners", ["is_enabled", "sort_order", "id"])


def downgrade() -> None:
    op.drop_index("ix_promo_banners_enabled_sort", table_name="promo_banners")
    op.drop_table("promo_banners")
