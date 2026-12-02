"""Add api_keys table and extend jobs for external OpenAI-compatible API tasks."""

from collections.abc import Sequence

import sqlalchemy as sa
from sqlalchemy.dialects import postgresql

from alembic import op

revision: str = "0016_open_api_keys_and_jobs"
down_revision: str | Sequence[str] | None = "0015_asset_scene_views"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

_OLD_JOB_TYPES_SQL = (
    "job_type IN ('script_generate', 'script_regenerate', 'episode_rewrite', "
    "'episode_append', 'assets_extract', 'asset_image', 'storyboard_generate', "
    "'clip_video', 'episode_compose', 'canvas_text', 'canvas_image', 'canvas_video')"
)
_NEW_JOB_TYPES_SQL = (
    "job_type IN ('script_generate', 'script_regenerate', 'episode_rewrite', "
    "'episode_append', 'assets_extract', 'asset_image', 'storyboard_generate', "
    "'clip_video', 'episode_compose', 'canvas_text', 'canvas_image', 'canvas_video', "
    "'api_image', 'api_video')"
)


def upgrade() -> None:
    op.create_table(
        "api_keys",
        sa.Column("id", postgresql.UUID(as_uuid=True), nullable=False),
        sa.Column("user_id", sa.BigInteger(), nullable=False),
        sa.Column("name", sa.String(length=80), nullable=False),
        sa.Column("api_key", sa.String(length=128), nullable=False),
        sa.Column("key_preview", sa.String(length=32), nullable=False),
        sa.Column("status", sa.String(length=16), nullable=False, server_default="active"),
        sa.Column("request_count", sa.BigInteger(), nullable=False, server_default="0"),
        sa.Column("last_used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("last_used_ip", sa.String(length=64), nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.Column(
            "updated_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("now()"),
        ),
        sa.CheckConstraint(
            "status IN ('active', 'disabled')",
            name=op.f("ck_api_keys_api_key_status_allowed"),
        ),
        sa.CheckConstraint(
            "request_count >= 0",
            name=op.f("ck_api_keys_api_key_request_count_nonnegative"),
        ),
        sa.ForeignKeyConstraint(
            ["user_id"],
            ["users.id"],
            name=op.f("fk_api_keys_user_id_users"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_api_keys")),
    )
    op.create_index(op.f("ix_api_keys_user_id"), "api_keys", ["user_id"], unique=False)
    op.create_index(op.f("ix_api_keys_api_key"), "api_keys", ["api_key"], unique=True)
    op.create_index(
        "ix_api_keys_user_created",
        "api_keys",
        ["user_id", "created_at", "id"],
        unique=False,
    )

    op.add_column("jobs", sa.Column("api_key_id", postgresql.UUID(as_uuid=True), nullable=True))
    op.add_column("jobs", sa.Column("media_expires_at", sa.DateTime(timezone=True), nullable=True))
    op.add_column("jobs", sa.Column("media_cleaned_at", sa.DateTime(timezone=True), nullable=True))
    op.create_foreign_key(
        op.f("fk_jobs_api_key_id_api_keys"),
        "jobs",
        "api_keys",
        ["api_key_id"],
        ["id"],
        ondelete="SET NULL",
    )
    op.create_index(op.f("ix_jobs_api_key_id"), "jobs", ["api_key_id"], unique=False)
    op.create_index(
        "ix_jobs_user_api_created",
        "jobs",
        ["user_id", "job_type", "created_at", "id"],
        unique=False,
        postgresql_where=sa.text("job_type IN ('api_image', 'api_video')"),
    )
    op.create_index(
        "ix_jobs_api_media_expire_due",
        "jobs",
        ["media_expires_at"],
        unique=False,
        postgresql_where=sa.text("media_expires_at IS NOT NULL AND media_cleaned_at IS NULL"),
    )
    op.drop_constraint("ck_jobs_job_type_allowed", "jobs", type_="check")
    op.create_check_constraint("ck_jobs_job_type_allowed", "jobs", _NEW_JOB_TYPES_SQL)


def downgrade() -> None:
    op.drop_constraint("ck_jobs_job_type_allowed", "jobs", type_="check")
    op.create_check_constraint("ck_jobs_job_type_allowed", "jobs", _OLD_JOB_TYPES_SQL)
    op.drop_index("ix_jobs_api_media_expire_due", table_name="jobs")
    op.drop_index("ix_jobs_user_api_created", table_name="jobs")
    op.drop_index(op.f("ix_jobs_api_key_id"), table_name="jobs")
    op.drop_constraint(op.f("fk_jobs_api_key_id_api_keys"), "jobs", type_="foreignkey")
    op.drop_column("jobs", "media_cleaned_at")
    op.drop_column("jobs", "media_expires_at")
    op.drop_column("jobs", "api_key_id")

    op.drop_index("ix_api_keys_user_created", table_name="api_keys")
    op.drop_index(op.f("ix_api_keys_api_key"), table_name="api_keys")
    op.drop_index(op.f("ix_api_keys_user_id"), table_name="api_keys")
    op.drop_table("api_keys")
