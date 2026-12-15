"""payments intake: control numbers, payment events, suspense allocations

Revision ID: 0003_payments
Revises: 0002_ledger
Create Date: 2026-12-15

Guarantees enforced by PostgreSQL:
- payment_events and suspense_allocations are append-only (forbid_mutation() from 0001)
- one event per (provider, provider_txn_id) -> idempotent intake
- a suspense payment is allocated at most once
- at most one active control number per tenant; only is_active may change on a control number
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0003_payments"
down_revision: str | None = "0002_ledger"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_SOURCE_TYPES = "'manual_adjustment','reversal'"
NEW_SOURCE_TYPES = "'manual_adjustment','reversal','mobile_money_receipt','suspense_allocation'"

UUID = postgresql.UUID(as_uuid=True)


def _id() -> sa.Column:
    return sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _now(name: str) -> sa.Column:
    # clock_timestamp(), not now(): events in one transaction still get their real arrival order
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("clock_timestamp()"),
    )


def upgrade() -> None:
    # --- journal source types
    op.drop_constraint("ck_journal_entries_source_type", "journal_entries", type_="check")
    op.create_check_constraint(
        "ck_journal_entries_source_type", "journal_entries", f"source_type IN ({NEW_SOURCE_TYPES})"
    )

    # --- control numbers
    op.create_table(
        "control_numbers",
        _id(),
        sa.Column("number", sa.CHAR(12), nullable=False),
        sa.Column(
            "tenant_user_id",
            UUID,
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "receipts_account_id",
            UUID,
            sa.ForeignKey("ledger_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        _now("created_at"),
        sa.UniqueConstraint("number", name="uq_control_numbers_number"),
        sa.CheckConstraint("number ~ '^[0-9]{12}$'", name="ck_control_numbers_number"),
    )
    op.create_index(
        "uq_control_numbers_active_tenant",
        "control_numbers",
        ["tenant_user_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.execute(
        """
        CREATE FUNCTION control_numbers_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'control_numbers rows cannot be deleted'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.id IS DISTINCT FROM OLD.id
               OR NEW.number IS DISTINCT FROM OLD.number
               OR NEW.tenant_user_id IS DISTINCT FROM OLD.tenant_user_id
               OR NEW.receipts_account_id IS DISTINCT FROM OLD.receipts_account_id
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'control_numbers: only is_active may change'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER control_numbers_guard
        BEFORE UPDATE OR DELETE ON control_numbers
        FOR EACH ROW EXECUTE FUNCTION control_numbers_guard();
        """
    )

    # --- payment events (append-only)
    op.create_table(
        "payment_events",
        _id(),
        sa.Column("provider", sa.String(32), nullable=False),
        sa.Column("provider_txn_id", sa.String(64), nullable=False),
        sa.Column("control_number_raw", sa.String(64), nullable=True),
        sa.Column("amount", sa.BigInteger(), nullable=True),
        sa.Column("currency", sa.CHAR(3), nullable=True),
        sa.Column("payer_masked", sa.String(32), nullable=False),
        sa.Column("provider_paid_at", sa.DateTime(timezone=True), nullable=True),
        _now("received_at"),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("reject_reason", sa.String(200), nullable=True),
        sa.Column(
            "control_number_id",
            UUID,
            sa.ForeignKey("control_numbers.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column(
            "journal_entry_id",
            UUID,
            sa.ForeignKey("journal_entries.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("payload_sha256", sa.CHAR(64), nullable=False),
        sa.UniqueConstraint("provider", "provider_txn_id", name="uq_payment_events_provider_txn"),
        sa.UniqueConstraint("journal_entry_id", name="uq_payment_events_entry"),
        sa.CheckConstraint("length(provider_txn_id) >= 1", name="ck_payment_events_txn_id"),
        sa.CheckConstraint(
            "outcome IN ('matched','suspense','rejected')", name="ck_payment_events_outcome"
        ),
        sa.CheckConstraint("amount IS NULL OR amount > 0", name="ck_payment_events_amount"),
        sa.CheckConstraint(
            "(outcome = 'rejected') = (journal_entry_id IS NULL)", name="ck_payment_events_entry"
        ),
        sa.CheckConstraint(
            "(outcome = 'rejected') = (reject_reason IS NOT NULL)",
            name="ck_payment_events_reject_reason",
        ),
        sa.CheckConstraint(
            "(outcome = 'matched') = (control_number_id IS NOT NULL)",
            name="ck_payment_events_match",
        ),
        sa.CheckConstraint(
            "outcome = 'rejected' OR (amount IS NOT NULL AND currency = 'TZS')",
            name="ck_payment_events_money",
        ),
    )
    op.create_index("ix_payment_events_received_at", "payment_events", ["received_at"])
    op.create_index("ix_payment_events_control_number", "payment_events", ["control_number_id"])

    # --- suspense allocations (append-only)
    op.create_table(
        "suspense_allocations",
        _id(),
        sa.Column(
            "payment_event_id",
            UUID,
            sa.ForeignKey("payment_events.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "tenant_user_id", UUID, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=False
        ),
        sa.Column("note", sa.String(200), nullable=False),
        sa.Column(
            "journal_entry_id",
            UUID,
            sa.ForeignKey("journal_entries.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column("actor_id", UUID, sa.ForeignKey("users.id", ondelete="RESTRICT"), nullable=True),
        _now("created_at"),
        sa.UniqueConstraint("payment_event_id", name="uq_suspense_allocations_event"),
        sa.UniqueConstraint("journal_entry_id", name="uq_suspense_allocations_entry"),
        sa.CheckConstraint("length(trim(note)) >= 3", name="ck_suspense_allocations_note"),
        sa.CheckConstraint(
            "actor_type IN ('user','operator','system')", name="ck_suspense_allocations_actor"
        ),
    )
    op.create_index("ix_suspense_allocations_tenant", "suspense_allocations", ["tenant_user_id"])

    for table in ("payment_events", "suspense_allocations"):
        op.execute(
            f"""
            CREATE TRIGGER {table}_no_update_delete
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
            """
        )
    for table in ("payment_events", "suspense_allocations", "control_numbers"):
        op.execute(
            f"""
            CREATE TRIGGER {table}_no_truncate
            BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
            """
        )

    # --- suspense account
    op.execute(
        "INSERT INTO ledger_accounts (code, name, type) "
        "VALUES ('2900', 'Unallocated receipts', 'liability')"
    )


def downgrade() -> None:
    for table in ("payment_events", "suspense_allocations", "control_numbers"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table}")
    for table in ("payment_events", "suspense_allocations"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_update_delete ON {table}")
    op.execute("DROP TRIGGER IF EXISTS control_numbers_guard ON control_numbers")

    op.drop_table("suspense_allocations")
    op.drop_table("payment_events")
    op.drop_table("control_numbers")
    op.execute("DROP FUNCTION IF EXISTS control_numbers_guard()")

    # Remove the seeded suspense account if it was never used (accounts are otherwise
    # undeletable, so the guard is lifted just for this statement).
    op.execute("ALTER TABLE ledger_accounts DISABLE TRIGGER ledger_accounts_guard")
    op.execute(
        "DELETE FROM ledger_accounts a WHERE a.code = '2900' "
        "AND NOT EXISTS (SELECT 1 FROM postings p WHERE p.account_id = a.id)"
    )
    op.execute("ALTER TABLE ledger_accounts ENABLE TRIGGER ledger_accounts_guard")

    # Fails if payment entries exist - acceptable: downgrades are for empty dev databases.
    op.drop_constraint("ck_journal_entries_source_type", "journal_entries", type_="check")
    op.create_check_constraint(
        "ck_journal_entries_source_type", "journal_entries", f"source_type IN ({OLD_SOURCE_TYPES})"
    )
