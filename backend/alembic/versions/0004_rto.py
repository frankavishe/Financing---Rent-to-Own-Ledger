"""rent-to-own: agreements and splits

Revision ID: 0004_rto
Revises: 0003_payments
Create Date: 2026-12-16

Guarantees enforced by PostgreSQL:
- at most one active agreement per tenant (partial unique index)
- agreement terms are immutable: only is_active may change; rows cannot be deleted
- rto_splits is append-only (forbid_mutation() from 0001)
- one split per payment event, one split per journal entry
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0004_rto"
down_revision: str | None = "0003_payments"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

OLD_SOURCE_TYPES = "'manual_adjustment','reversal','mobile_money_receipt','suspense_allocation'"
NEW_SOURCE_TYPES = OLD_SOURCE_TYPES + ",'rto_split'"
ACTORS = "actor_type IN ('user','operator','system')"
MAX_AMOUNT = 9_000_000_000_000_000

UUID = postgresql.UUID(as_uuid=True)


def _fk(name: str, target: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, UUID, sa.ForeignKey(target, ondelete="RESTRICT"), nullable=nullable)


def upgrade() -> None:
    # --- journal source types
    op.drop_constraint("ck_journal_entries_source_type", "journal_entries", type_="check")
    op.create_check_constraint(
        "ck_journal_entries_source_type", "journal_entries", f"source_type IN ({NEW_SOURCE_TYPES})"
    )

    # --- agreements
    op.create_table(
        "rto_agreements",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _fk("tenant_user_id", "users.id"),
        _fk("landlord_user_id", "users.id"),
        sa.Column("property_label", sa.String(120), nullable=False),
        sa.Column("purchase_price", sa.BigInteger(), nullable=False),
        sa.Column("monthly_rent", sa.BigInteger(), nullable=False),
        sa.Column("start_date", sa.Date(), nullable=False),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        _fk("escrow_account_id", "ledger_accounts.id"),
        _fk("rent_payable_account_id", "ledger_accounts.id"),
        sa.Column("created_by_type", sa.String(16), nullable=False),
        _fk("created_by_id", "users.id", nullable=True),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("escrow_account_id", name="uq_rto_agreements_escrow"),
        sa.CheckConstraint(
            "tenant_user_id <> landlord_user_id", name="ck_rto_agreements_distinct_parties"
        ),
        sa.CheckConstraint("length(trim(property_label)) >= 3", name="ck_rto_agreements_label"),
        sa.CheckConstraint(
            f"purchase_price > 0 AND purchase_price <= {MAX_AMOUNT}", name="ck_rto_agreements_price"
        ),
        sa.CheckConstraint(
            "monthly_rent > 0 AND monthly_rent < purchase_price", name="ck_rto_agreements_rent"
        ),
        sa.CheckConstraint(
            "created_by_type IN ('user','operator','system')", name="ck_rto_agreements_actor"
        ),
    )
    op.create_index(
        "uq_rto_agreements_active_tenant",
        "rto_agreements",
        ["tenant_user_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.create_index("ix_rto_agreements_landlord", "rto_agreements", ["landlord_user_id"])
    op.execute(
        """
        CREATE FUNCTION rto_agreements_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'rto_agreements rows cannot be deleted'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.id IS DISTINCT FROM OLD.id
               OR NEW.tenant_user_id IS DISTINCT FROM OLD.tenant_user_id
               OR NEW.landlord_user_id IS DISTINCT FROM OLD.landlord_user_id
               OR NEW.property_label IS DISTINCT FROM OLD.property_label
               OR NEW.purchase_price IS DISTINCT FROM OLD.purchase_price
               OR NEW.monthly_rent IS DISTINCT FROM OLD.monthly_rent
               OR NEW.start_date IS DISTINCT FROM OLD.start_date
               OR NEW.escrow_account_id IS DISTINCT FROM OLD.escrow_account_id
               OR NEW.rent_payable_account_id IS DISTINCT FROM OLD.rent_payable_account_id
               OR NEW.created_by_type IS DISTINCT FROM OLD.created_by_type
               OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id
               OR NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'rto_agreements: only is_active may change'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER rto_agreements_guard
        BEFORE UPDATE OR DELETE ON rto_agreements
        FOR EACH ROW EXECUTE FUNCTION rto_agreements_guard();
        """
    )

    # --- splits (append-only)
    op.create_table(
        "rto_splits",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _fk("agreement_id", "rto_agreements.id"),
        sa.Column("kind", sa.String(16), nullable=False),
        _fk("payment_event_id", "payment_events.id", nullable=True),
        sa.Column("source_amount", sa.BigInteger(), nullable=False),
        _fk("journal_entry_id", "journal_entries.id"),
        sa.Column("actor_type", sa.String(16), nullable=False),
        _fk("actor_id", "users.id", nullable=True),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.UniqueConstraint("payment_event_id", name="uq_rto_splits_event"),
        sa.UniqueConstraint("journal_entry_id", name="uq_rto_splits_entry"),
        sa.CheckConstraint("kind IN ('payment','apply')", name="ck_rto_splits_kind"),
        sa.CheckConstraint(
            "(kind = 'payment') = (payment_event_id IS NOT NULL)", name="ck_rto_splits_event"
        ),
        sa.CheckConstraint("source_amount > 0", name="ck_rto_splits_amount"),
        sa.CheckConstraint(ACTORS, name="ck_rto_splits_actor"),
    )
    op.create_index("ix_rto_splits_agreement", "rto_splits", ["agreement_id", "created_at"])
    op.execute(
        """
        CREATE TRIGGER rto_splits_no_update_delete
        BEFORE UPDATE OR DELETE ON rto_splits
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
        """
    )
    for table in ("rto_splits", "rto_agreements"):
        op.execute(
            f"""
            CREATE TRIGGER {table}_no_truncate
            BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
            """
        )


def downgrade() -> None:
    for table in ("rto_splits", "rto_agreements"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table}")
    op.execute("DROP TRIGGER IF EXISTS rto_splits_no_update_delete ON rto_splits")
    op.execute("DROP TRIGGER IF EXISTS rto_agreements_guard ON rto_agreements")
    op.drop_table("rto_splits")
    op.drop_table("rto_agreements")
    op.execute("DROP FUNCTION IF EXISTS rto_agreements_guard()")

    # Fails if split entries exist - acceptable: downgrades are for empty dev databases.
    op.drop_constraint("ck_journal_entries_source_type", "journal_entries", type_="check")
    op.create_check_constraint(
        "ck_journal_entries_source_type", "journal_entries", f"source_type IN ({OLD_SOURCE_TYPES})"
    )
