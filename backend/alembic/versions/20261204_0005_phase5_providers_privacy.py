"""Create Phase 5 sending_profiles and multi-provider campaign columns.

Revision ID: 20261204_0005
Revises: 20261204_0004
Create Date: 2026-12-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261204_0005"
down_revision: Union[str, None] = "20261204_0004"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.create_table(
        "sending_profiles",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("name", sa.String(length=255), nullable=False),
        sa.Column("provider_type", sa.String(length=32), nullable=False),
        sa.Column("sender_email", sa.String(length=320), nullable=False),
        sa.Column("config", sa.JSON(), nullable=False),
        sa.Column("encrypted_credentials", sa.Text(), nullable=False),
        sa.Column("daily_limit", sa.Integer(), nullable=False, server_default="1000"),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_sending_profiles_user_id", "sending_profiles", ["user_id"], unique=False)
    op.create_index(
        "ix_sending_profiles_provider_type", "sending_profiles", ["provider_type"], unique=False
    )

    with op.batch_alter_table("campaigns") as batch_op:
        batch_op.alter_column("google_account_id", existing_type=sa.String(length=36), nullable=True)
        batch_op.add_column(
            sa.Column("provider_type", sa.String(length=32), nullable=False, server_default="gmail")
        )
        batch_op.add_column(
            sa.Column("sending_profile_id", sa.String(length=36), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_campaigns_sending_profile_id",
            "sending_profiles",
            ["sending_profile_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index("ix_campaigns_sending_profile_id", ["sending_profile_id"], unique=False)

    with op.batch_alter_table("email_jobs") as batch_op:
        batch_op.alter_column("google_account_id", existing_type=sa.String(length=36), nullable=True)
        batch_op.add_column(
            sa.Column("provider_type", sa.String(length=32), nullable=False, server_default="gmail")
        )
        batch_op.add_column(
            sa.Column("sending_profile_id", sa.String(length=36), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_email_jobs_sending_profile_id",
            "sending_profiles",
            ["sending_profile_id"],
            ["id"],
            ondelete="RESTRICT",
        )
        batch_op.create_index("ix_email_jobs_sending_profile_id", ["sending_profile_id"], unique=False)


def downgrade() -> None:
    with op.batch_alter_table("email_jobs") as batch_op:
        batch_op.drop_index("ix_email_jobs_sending_profile_id")
        batch_op.drop_constraint("fk_email_jobs_sending_profile_id", type_="foreignkey")
        batch_op.drop_column("sending_profile_id")
        batch_op.drop_column("provider_type")
        batch_op.alter_column("google_account_id", existing_type=sa.String(length=36), nullable=False)

    with op.batch_alter_table("campaigns") as batch_op:
        batch_op.drop_index("ix_campaigns_sending_profile_id")
        batch_op.drop_constraint("fk_campaigns_sending_profile_id", type_="foreignkey")
        batch_op.drop_column("sending_profile_id")
        batch_op.drop_column("provider_type")
        batch_op.alter_column("google_account_id", existing_type=sa.String(length=36), nullable=False)

    op.drop_index("ix_sending_profiles_provider_type", table_name="sending_profiles")
    op.drop_index("ix_sending_profiles_user_id", table_name="sending_profiles")
    op.drop_table("sending_profiles")
