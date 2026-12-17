"""Create Phase 4 tracking, suppression, followups, and mailbox sync schema.

Revision ID: 20261204_0004
Revises: 20261204_0003
Create Date: 2026-12-04
"""

from typing import Sequence, Union

from alembic import op
import sqlalchemy as sa

revision: str = "20261204_0004"
down_revision: Union[str, None] = "20261204_0003"
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    op.add_column("google_accounts", sa.Column("last_history_id", sa.String(length=64), nullable=True))
    op.add_column(
        "google_accounts",
        sa.Column("watch_expiration", sa.DateTime(timezone=True), nullable=True),
    )

    op.add_column(
        "campaign_recipients",
        sa.Column("replied_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaign_recipients",
        sa.Column("bounced_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaign_recipients",
        sa.Column("unsubscribed_at", sa.DateTime(timezone=True), nullable=True),
    )
    op.add_column(
        "campaign_recipients",
        sa.Column("open_count", sa.Integer(), nullable=False, server_default="0"),
    )
    op.add_column(
        "campaign_recipients",
        sa.Column("click_count", sa.Integer(), nullable=False, server_default="0"),
    )

    op.create_table(
        "followup_sequences",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "campaign_id",
            sa.String(length=36),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("step_number", sa.Integer(), nullable=False),
        sa.Column("delay_hours", sa.Integer(), nullable=False, server_default="48"),
        sa.Column("subject_template", sa.Text(), nullable=True),
        sa.Column("html_body_template", sa.Text(), nullable=False),
        sa.Column("text_body_template", sa.Text(), nullable=True),
        sa.Column("stop_on_reply", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("stop_on_bounce", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("stop_on_unsubscribe", sa.Boolean(), nullable=False, server_default=sa.true()),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("campaign_id", "step_number", name="uq_followup_campaign_step"),
    )
    op.create_index("ix_followup_sequences_campaign_id", "followup_sequences", ["campaign_id"], unique=False)

    op.create_table(
        "suppression_list",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("reason", sa.String(length=32), nullable=False),
        sa.Column("source", sa.String(length=128), nullable=False, server_default="system"),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.UniqueConstraint("user_id", "email", name="uq_suppression_user_email"),
    )
    op.create_index("ix_suppression_list_user_id", "suppression_list", ["user_id"], unique=False)
    op.create_index("ix_suppression_list_email", "suppression_list", ["email"], unique=False)

    op.create_table(
        "email_events",
        sa.Column("id", sa.String(length=36), primary_key=True),
        sa.Column(
            "user_id",
            sa.String(length=36),
            sa.ForeignKey("users.id", ondelete="CASCADE"),
            nullable=False,
        ),
        sa.Column(
            "campaign_id",
            sa.String(length=36),
            sa.ForeignKey("campaigns.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column(
            "campaign_recipient_id",
            sa.String(length=36),
            sa.ForeignKey("campaign_recipients.id", ondelete="CASCADE"),
            nullable=True,
        ),
        sa.Column("email", sa.String(length=320), nullable=False),
        sa.Column("event_type", sa.String(length=32), nullable=False),
        sa.Column("provider_message_id", sa.String(length=255), nullable=True),
        sa.Column("thread_id", sa.String(length=255), nullable=True),
        sa.Column("event_metadata", sa.JSON(), nullable=False),
        sa.Column("occurred_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
    )
    op.create_index("ix_email_events_user_id", "email_events", ["user_id"], unique=False)
    op.create_index("ix_email_events_campaign_id", "email_events", ["campaign_id"], unique=False)
    op.create_index(
        "ix_email_events_campaign_recipient_id",
        "email_events",
        ["campaign_recipient_id"],
        unique=False,
    )
    op.create_index("ix_email_events_email", "email_events", ["email"], unique=False)
    op.create_index("ix_email_events_event_type", "email_events", ["event_type"], unique=False)
    op.create_index(
        "ix_email_events_provider_message_id",
        "email_events",
        ["provider_message_id"],
        unique=False,
    )
    op.create_index("ix_email_events_thread_id", "email_events", ["thread_id"], unique=False)
    op.create_index("ix_email_events_occurred_at", "email_events", ["occurred_at"], unique=False)

    # Allow multiple follow-up jobs per recipient keyed by (campaign_recipient_id, step_number).
    bind = op.get_bind()
    inspector = sa.inspect(bind)
    existing_uqs = [
        uq["name"]
        for uq in inspector.get_unique_constraints("email_jobs")
        if uq.get("column_names") == ["campaign_recipient_id"] and uq.get("name")
    ]
    with op.batch_alter_table("email_jobs") as batch_op:
        for uq_name in existing_uqs:
            batch_op.drop_constraint(uq_name, type_="unique")
        batch_op.add_column(
            sa.Column("step_number", sa.Integer(), nullable=False, server_default="0")
        )
        batch_op.add_column(
            sa.Column("followup_sequence_id", sa.String(length=36), nullable=True)
        )
        batch_op.create_foreign_key(
            "fk_email_jobs_followup_sequence_id",
            "followup_sequences",
            ["followup_sequence_id"],
            ["id"],
            ondelete="SET NULL",
        )
        batch_op.create_index(
            "ix_email_jobs_campaign_recipient_id", ["campaign_recipient_id"], unique=False
        )
        batch_op.create_unique_constraint(
            "uq_email_jobs_recipient_step", ["campaign_recipient_id", "step_number"]
        )


def downgrade() -> None:
    with op.batch_alter_table("email_jobs") as batch_op:
        batch_op.drop_constraint("uq_email_jobs_recipient_step", type_="unique")
        batch_op.drop_index("ix_email_jobs_campaign_recipient_id")
        batch_op.drop_constraint("fk_email_jobs_followup_sequence_id", type_="foreignkey")
        batch_op.drop_column("followup_sequence_id")
        batch_op.drop_column("step_number")
        batch_op.create_unique_constraint(
            "uq_email_jobs_campaign_recipient_id", ["campaign_recipient_id"]
        )

    op.drop_index("ix_email_events_occurred_at", table_name="email_events")
    op.drop_index("ix_email_events_thread_id", table_name="email_events")
    op.drop_index("ix_email_events_provider_message_id", table_name="email_events")
    op.drop_index("ix_email_events_event_type", table_name="email_events")
    op.drop_index("ix_email_events_email", table_name="email_events")
    op.drop_index("ix_email_events_campaign_recipient_id", table_name="email_events")
    op.drop_index("ix_email_events_campaign_id", table_name="email_events")
    op.drop_index("ix_email_events_user_id", table_name="email_events")
    op.drop_table("email_events")

    op.drop_index("ix_suppression_list_email", table_name="suppression_list")
    op.drop_index("ix_suppression_list_user_id", table_name="suppression_list")
    op.drop_table("suppression_list")

    op.drop_index("ix_followup_sequences_campaign_id", table_name="followup_sequences")
    op.drop_table("followup_sequences")

    op.drop_column("campaign_recipients", "click_count")
    op.drop_column("campaign_recipients", "open_count")
    op.drop_column("campaign_recipients", "unsubscribed_at")
    op.drop_column("campaign_recipients", "bounced_at")
    op.drop_column("campaign_recipients", "replied_at")

    op.drop_column("google_accounts", "watch_expiration")
    op.drop_column("google_accounts", "last_history_id")
