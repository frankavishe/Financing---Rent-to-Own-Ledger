"""missed-payment rules: late terms, late fees, agreement endings

Revision ID: 0005_late_rules
Revises: 0004_rto
Create Date: 2026-12-16

Guarantees enforced by PostgreSQL:
- the late terms (grace_days, late_fee_bps, default_after_months, fees_from) are immutable,
  like the other agreement terms; only is_active may change
- rto_late_fees is append-only, one fee per (agreement, month)
- rto_agreement_endings is append-only, one per agreement, and its amounts add up
- rto_splits gains fee and effective_at (still append-only)
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0005_late_rules"
down_revision: str | None = "0004_rto"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_SOURCE_TYPES = (
    "'manual_adjustment','reversal','mobile_money_receipt','suspense_allocation','rto_split'"
)
NEW_SOURCE_TYPES = OLD_SOURCE_TYPES + ",'rto_settlement'"
ACTORS = "actor_type IN ('user','operator','system')"
MAX_AMOUNT = 9_000_000_000_000_000

UUID = postgresql.UUID(as_uuid=True)

_GUARD_COLUMNS_004 = [
    "id",
    "tenant_user_id",
    "landlord_user_id",
    "property_label",
    "purchase_price",
    "monthly_rent",
    "start_date",
    "escrow_account_id",
    "rent_payable_account_id",
    "created_by_type",
    "created_by_id",
    "created_at",
]
_GUARD_COLUMNS_005 = _GUARD_COLUMNS_004 + [
    "grace_days",
    "late_fee_bps",
    "default_after_months",
    "fees_from",
]


def _guard_sql(columns: list[str]) -> str:
    checks = "\n               OR ".join(f"NEW.{c} IS DISTINCT FROM OLD.{c}" for c in columns)
    return f"""
        CREATE OR REPLACE FUNCTION rto_agreements_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'rto_agreements rows cannot be deleted'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF {checks} THEN
                RAISE EXCEPTION 'rto_agreements: only is_active may change'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        """


def _fk(name: str, target: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, UUID, sa.ForeignKey(target, ondelete="RESTRICT"), nullable=nullable)


def _append_only(table: str) -> None:
    op.execute(
        f"""
        CREATE TRIGGER {table}_no_update_delete
        BEFORE UPDATE OR DELETE ON {table}
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
        """
    )
    op.execute(
        f"""
        CREATE TRIGGER {table}_no_truncate
        BEFORE TRUNCATE ON {table}
        FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
        """
    )


def upgrade() -> None:
    # --- journal source types
    op.drop_constraint("ck_journal_entries_source_type", "journal_entries", type_="check")
    op.create_check_constraint(
        "ck_journal_entries_source_type", "journal_entries", f"source_type IN ({NEW_SOURCE_TYPES})"
    )

    # --- agreement terms (the 004 guard ignores new columns, so the backfill passes it)
    op.add_column(
        "rto_agreements",
        sa.Column("grace_days", sa.SmallInteger(), nullable=False, server_default="7"),
    )
    op.add_column(
        "rto_agreements",
        sa.Column("late_fee_bps", sa.Integer(), nullable=False, server_default="500"),
    )
    op.add_column(
        "rto_agreements",
        sa.Column("default_after_months", sa.SmallInteger(), nullable=False, server_default="3"),
    )
    op.add_column("rto_agreements", sa.Column("fees_from", sa.Date(), nullable=True))
    # No retroactive fees for agreements that predate this phase (research R7).
    op.execute("UPDATE rto_agreements SET fees_from = (now() AT TIME ZONE '+03:00')::date")
    op.alter_column("rto_agreements", "fees_from", nullable=False)
    op.create_check_constraint(
        "ck_rto_agreements_grace", "rto_agreements", "grace_days BETWEEN 0 AND 28"
    )
    op.create_check_constraint(
        "ck_rto_agreements_fee_bps", "rto_agreements", "late_fee_bps BETWEEN 0 AND 2500"
    )
    op.create_check_constraint(
        "ck_rto_agreements_default_after",
        "rto_agreements",
        "default_after_months BETWEEN 1 AND 12",
    )
    op.execute(_guard_sql(_GUARD_COLUMNS_005))

    # --- splits: fee portion and business time (backfill needs the append-only trigger off)
    op.add_column(
        "rto_splits", sa.Column("fee", sa.BigInteger(), nullable=False, server_default="0")
    )
    op.add_column(
        "rto_splits", sa.Column("effective_at", sa.DateTime(timezone=True), nullable=True)
    )
    op.execute("DROP TRIGGER rto_splits_no_update_delete ON rto_splits")
    op.execute("UPDATE rto_splits SET effective_at = created_at")
    op.execute(
        """
        CREATE TRIGGER rto_splits_no_update_delete
        BEFORE UPDATE OR DELETE ON rto_splits
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
        """
    )
    op.alter_column(
        "rto_splits",
        "effective_at",
        nullable=False,
        server_default=sa.text("clock_timestamp()"),
    )
    op.create_check_constraint("ck_rto_splits_fee", "rto_splits", "fee >= 0")

    # --- late fees
    op.create_table(
        "rto_late_fees",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _fk("agreement_id", "rto_agreements.id"),
        sa.Column("month_index", sa.Integer(), nullable=False),
        sa.Column("due_date", sa.Date(), nullable=False),
        sa.Column("grace_deadline", sa.Date(), nullable=False),
        sa.Column("unpaid_at_deadline", sa.BigInteger(), nullable=False),
        sa.Column("bps", sa.Integer(), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("trigger", sa.String(16), nullable=False),
        sa.Column("actor_type", sa.String(16), nullable=False),
        _fk("actor_id", "users.id", nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.UniqueConstraint("agreement_id", "due_date", name="uq_rto_late_fees_month"),
        sa.UniqueConstraint("agreement_id", "month_index", name="uq_rto_late_fees_index"),
        sa.CheckConstraint("month_index >= 1", name="ck_rto_late_fees_index"),
        sa.CheckConstraint("grace_deadline >= due_date", name="ck_rto_late_fees_deadline"),
        sa.CheckConstraint(
            f"unpaid_at_deadline > 0 AND unpaid_at_deadline <= {MAX_AMOUNT}",
            name="ck_rto_late_fees_unpaid",
        ),
        sa.CheckConstraint("bps BETWEEN 1 AND 2500", name="ck_rto_late_fees_bps"),
        sa.CheckConstraint(
            "amount > 0 AND amount <= unpaid_at_deadline", name="ck_rto_late_fees_amount"
        ),
        sa.CheckConstraint(
            "trigger IN ('payment','apply','check','operator','ending')",
            name="ck_rto_late_fees_trigger",
        ),
        sa.CheckConstraint(ACTORS, name="ck_rto_late_fees_actor"),
    )
    _append_only("rto_late_fees")

    # --- endings
    op.create_table(
        "rto_agreement_endings",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _fk("agreement_id", "rto_agreements.id"),
        sa.Column("outcome", sa.String(16), nullable=False),
        sa.Column("reason", sa.String(500), nullable=False),
        sa.Column("escrow_balance", sa.BigInteger(), nullable=False),
        sa.Column("rent_owed", sa.BigInteger(), nullable=False),
        sa.Column("fees_owed", sa.BigInteger(), nullable=False),
        sa.Column("to_landlord", sa.BigInteger(), nullable=False),
        sa.Column("to_tenant", sa.BigInteger(), nullable=False),
        sa.Column("shortfall", sa.BigInteger(), nullable=False),
        _fk("journal_entry_id", "journal_entries.id", nullable=True),
        sa.Column("actor_type", sa.String(16), nullable=False),
        _fk("actor_id", "users.id", nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.UniqueConstraint("agreement_id", name="uq_rto_endings_agreement"),
        sa.UniqueConstraint("journal_entry_id", name="uq_rto_endings_entry"),
        sa.CheckConstraint("outcome IN ('converted','forfeited')", name="ck_rto_endings_outcome"),
        sa.CheckConstraint("length(trim(reason)) >= 3", name="ck_rto_endings_reason"),
        sa.CheckConstraint(
            "escrow_balance >= 0 AND rent_owed >= 0 AND fees_owed >= 0 AND to_landlord >= 0"
            " AND to_tenant >= 0 AND shortfall >= 0",
            name="ck_rto_endings_non_negative",
        ),
        sa.CheckConstraint(
            "to_landlord = LEAST(escrow_balance, rent_owed + fees_owed)",
            name="ck_rto_endings_to_landlord",
        ),
        sa.CheckConstraint(
            "to_landlord + to_tenant = escrow_balance", name="ck_rto_endings_to_tenant"
        ),
        sa.CheckConstraint(
            "shortfall = rent_owed + fees_owed - to_landlord", name="ck_rto_endings_shortfall"
        ),
        sa.CheckConstraint(
            "(journal_entry_id IS NULL) = (escrow_balance = 0)", name="ck_rto_endings_entry"
        ),
        sa.CheckConstraint(ACTORS, name="ck_rto_endings_actor"),
    )
    _append_only("rto_agreement_endings")


def downgrade() -> None:
    for table in ("rto_agreement_endings", "rto_late_fees"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_update_delete ON {table}")
        op.drop_table(table)

    op.drop_constraint("ck_rto_splits_fee", "rto_splits", type_="check")
    op.drop_column("rto_splits", "effective_at")
    op.drop_column("rto_splits", "fee")

    op.execute(_guard_sql(_GUARD_COLUMNS_004))
    for name in (
        "ck_rto_agreements_grace",
        "ck_rto_agreements_fee_bps",
        "ck_rto_agreements_default_after",
    ):
        op.drop_constraint(name, "rto_agreements", type_="check")
    for column in ("fees_from", "default_after_months", "late_fee_bps", "grace_days"):
        op.drop_column("rto_agreements", column)

    # Fails if settlement entries exist - acceptable: downgrades are for empty dev databases.
    op.drop_constraint("ck_journal_entries_source_type", "journal_entries", type_="check")
    op.create_check_constraint(
        "ck_journal_entries_source_type", "journal_entries", f"source_type IN ({OLD_SOURCE_TYPES})"
    )
