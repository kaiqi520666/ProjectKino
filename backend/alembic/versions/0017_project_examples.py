"""Add is_example and example_sort to projects for curated read-only/cloneable showcases."""

from collections.abc import Sequence

import sqlalchemy as sa

from alembic import op

revision: str = "0017_project_examples"
down_revision: str | Sequence[str] | None = "0016_open_api_keys_and_jobs"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None


def upgrade() -> None:
    op.add_column(
        "projects",
        sa.Column("is_example", sa.Boolean(), nullable=False, server_default=sa.text("false")),
    )
    op.add_column(
        "projects",
        sa.Column("example_sort", sa.Integer(), nullable=False, server_default="0"),
    )
    op.create_index(
        "ix_projects_example_active",
        "projects",
        ["example_sort", "updated_at", "id"],
        postgresql_where=sa.text("is_example AND status = 'active'"),
    )


def downgrade() -> None:
    op.drop_index("ix_projects_example_active", table_name="projects")
    op.drop_column("projects", "example_sort")
    op.drop_column("projects", "is_example")
