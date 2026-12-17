"""Add QuillPilot Settings Box parity columns on campaigns and followup_sequences.

Revision ID: 20261207_0007
Revises: 20261204_0006
Create Date: 2026-12-07
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261207_0007"
down_revision: Union[str, None] = "20261204_0006"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("campaigns", sa.Column("reply_to", sa.String(length=320), nullable=True))
    op.add_column("campaigns", sa.Column("preview_text", sa.Text(), nullable=True))
    op.add_column(
        "campaigns",
        sa.Column("send_as_replies", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "campaigns",
        sa.Column("verify_emails", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "campaigns",
        sa.Column("advanced_settings", sa.JSON(), nullable=False, server_default=sa.text("'{}'")),
    )
    op.add_column(
        "followup_sequences",
        sa.Column("send_to_everyone", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "followup_sequences",
        sa.Column("new_thread", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("followup_sequences", "new_thread")
    op.drop_column("followup_sequences", "send_to_everyone")
    op.drop_column("campaigns", "advanced_settings")
    op.drop_column("campaigns", "verify_emails")
    op.drop_column("campaigns", "send_as_replies")
    op.drop_column("campaigns", "preview_text")
    op.drop_column("campaigns", "reply_to")
