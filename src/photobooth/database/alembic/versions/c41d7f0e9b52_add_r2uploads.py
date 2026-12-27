"""add r2uploads to remember the public names of uploaded photos"""

import sqlalchemy as sa
from alembic import op

import photobooth.database.types

revision = "c41d7f0e9b52"
down_revision = "a832b2cdf290"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "r2uploads",
        sa.Column("mediaitem_id", sa.UUID(), primary_key=True),
        sa.Column("revision", sa.Integer(), primary_key=True),
        sa.Column("object_name", sa.String(), nullable=True),
        sa.Column("status", sa.String(), nullable=False),
        sa.Column("created_at", photobooth.database.types.UtcDateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("confirmed_at", photobooth.database.types.UtcDateTime(timezone=True), nullable=True),
        sa.Column("size", sa.Integer(), nullable=True),
        sa.UniqueConstraint("object_name"),
    )
    op.create_index(op.f("ix_r2uploads_status"), "r2uploads", ["status"])


def downgrade() -> None:
    op.drop_table("r2uploads")
