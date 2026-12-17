"""Add QuillPilot UX parity columns (action_mode, track flags, stop_on_open/click).

Revision ID: 20261204_0006
Revises: 20261204_0005
Create Date: 2026-12-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261204_0006"
down_revision: Union[str, None] = "20261204_0005"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column(
        "campaigns",
        sa.Column("action_mode", sa.String(length=16), nullable=False, server_default="send"),
    )
    op.add_column(
        "campaigns",
        sa.Column("track_opens", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "campaigns",
        sa.Column("track_clicks", sa.Boolean(), nullable=False, server_default=sa.true()),
    )
    op.add_column(
        "followup_sequences",
        sa.Column("stop_on_open", sa.Boolean(), nullable=False, server_default=sa.false()),
    )
    op.add_column(
        "followup_sequences",
        sa.Column("stop_on_click", sa.Boolean(), nullable=False, server_default=sa.false()),
    )


def downgrade() -> None:
    op.drop_column("followup_sequences", "stop_on_click")
    op.drop_column("followup_sequences", "stop_on_open")
    op.drop_column("campaigns", "track_clicks")
    op.drop_column("campaigns", "track_opens")
    op.drop_column("campaigns", "action_mode")
