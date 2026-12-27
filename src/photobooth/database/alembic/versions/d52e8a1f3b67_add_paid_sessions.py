"""add paidorders and staffcodes to unlock the booth after a payment"""

import sqlalchemy as sa
from alembic import op

import photobooth.database.types

revision = "d52e8a1f3b67"
down_revision = "c41d7f0e9b52"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.create_table(
        "paidorders",
        sa.Column("key", sa.String(), primary_key=True),
        sa.Column("receipt", sa.String(), nullable=True),
        sa.Column("standard", sa.Integer(), nullable=False),
        sa.Column("large", sa.Integer(), nullable=False),
        sa.Column("extra", sa.Integer(), nullable=False),
        sa.Column("standard_printed", sa.Integer(), nullable=False),
        sa.Column("large_printed", sa.Integer(), nullable=False),
        sa.Column("extra_printed", sa.Integer(), nullable=False),
        sa.Column("standard_taken", sa.Integer(), nullable=False),
        sa.Column("large_taken", sa.Integer(), nullable=False),
        sa.Column("photos", sa.JSON(), nullable=False),
        sa.Column("created_at", photobooth.database.types.UtcDateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("opened_at", photobooth.database.types.UtcDateTime(timezone=True), nullable=True),
    )
    op.create_index(op.f("ix_paidorders_receipt"), "paidorders", ["receipt"])
    op.create_index(op.f("ix_paidorders_opened_at"), "paidorders", ["opened_at"])
    op.create_table(
        "staffcodes",
        sa.Column("code", sa.String(length=8), primary_key=True),
        sa.Column("kind", sa.String(), nullable=False),
        sa.Column("created_at", photobooth.database.types.UtcDateTime(timezone=True), server_default=sa.func.now(), nullable=False),
        sa.Column("used_at", photobooth.database.types.UtcDateTime(timezone=True), nullable=True),
    )


def downgrade() -> None:
    op.drop_table("staffcodes")
    op.drop_table("paidorders")
