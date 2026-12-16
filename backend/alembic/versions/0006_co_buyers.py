"""co-buying: agreement memberships, split payers, ending returns

Revision ID: 0006_co_buyers
Revises: 0005_late_rules
Create Date: 2026-12-16

Guarantees enforced by PostgreSQL:
- a person has at most one live membership (partial unique index on user_id)
- an agreement has exactly one lead (partial unique index; the backfill and the service
  insert the lead with the agreement)
- memberships are never deleted; the leave columns are set once, from NULL, and nothing else
  changes
- every split records its payer (rto_splits.payer_user_id NOT NULL; still append-only)
- rto_ending_returns is append-only, one row per (ending, user), amount > 0
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0006_co_buyers"
down_revision: str | None = "0005_late_rules"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
ACTOR_TYPES = "('user','operator','system')"

_GUARD = """
CREATE FUNCTION rto_co_buyers_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'rto_co_buyers rows cannot be deleted'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.left_at IS NOT NULL THEN
        RAISE EXCEPTION 'rto_co_buyers: membership has already ended'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.agreement_id IS DISTINCT FROM OLD.agreement_id
       OR NEW.user_id IS DISTINCT FROM OLD.user_id
       OR NEW.is_lead IS DISTINCT FROM OLD.is_lead
       OR NEW.joined_at IS DISTINCT FROM OLD.joined_at
       OR NEW.added_by_type IS DISTINCT FROM OLD.added_by_type
       OR NEW.added_by_id IS DISTINCT FROM OLD.added_by_id THEN
        RAISE EXCEPTION 'rto_co_buyers: only the leave columns may be set, once'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""


def _fk(name: str, target: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, UUID, sa.ForeignKey(target, ondelete="RESTRICT"), nullable=nullable)


def _truncate_guard(table: str) -> None:
    op.execute(
        f"""
        CREATE TRIGGER {table}_no_truncate
        BEFORE TRUNCATE ON {table}
        FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
        """
    )


def _splits_append_only() -> None:
    op.execute(
        """
        CREATE TRIGGER rto_splits_no_update_delete
        BEFORE UPDATE OR DELETE ON rto_splits
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
        """
    )


def upgrade() -> None:
    # --- memberships
    op.create_table(
        "rto_co_buyers",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _fk("agreement_id", "rto_agreements.id"),
        _fk("user_id", "users.id"),
        sa.Column("is_lead", sa.Boolean(), nullable=False, server_default=sa.text("false")),
        sa.Column(
            "joined_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.Column("added_by_type", sa.String(16), nullable=False),
        _fk("added_by_id", "users.id", nullable=True),
        sa.Column("left_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("left_reason", sa.String(16), nullable=True),
        sa.Column("removed_by_type", sa.String(16), nullable=True),
        _fk("removed_by_id", "users.id", nullable=True),
        sa.Column("remove_reason", sa.String(500), nullable=True),
        sa.CheckConstraint(
            "(left_at IS NULL) = (left_reason IS NULL)", name="ck_rto_co_buyers_left"
        ),
        sa.CheckConstraint(
            "left_reason IS NULL OR left_reason IN ('removed','ended')",
            name="ck_rto_co_buyers_left_reason",
        ),
        sa.CheckConstraint(
            "CASE WHEN left_reason = 'removed'"
            " THEN removed_by_type IS NOT NULL AND remove_reason IS NOT NULL"
            " ELSE removed_by_type IS NULL AND removed_by_id IS NULL AND remove_reason IS NULL"
            " END",
            name="ck_rto_co_buyers_removed",
        ),
        sa.CheckConstraint(
            "remove_reason IS NULL OR length(trim(remove_reason)) BETWEEN 3 AND 500",
            name="ck_rto_co_buyers_remove_reason",
        ),
        sa.CheckConstraint(
            "NOT (is_lead AND left_reason = 'removed')", name="ck_rto_co_buyers_lead_stays"
        ),
        sa.CheckConstraint(f"added_by_type IN {ACTOR_TYPES}", name="ck_rto_co_buyers_added_by"),
        sa.CheckConstraint(
            f"removed_by_type IS NULL OR removed_by_type IN {ACTOR_TYPES}",
            name="ck_rto_co_buyers_removed_by_type",
        ),
    )
    op.create_index(
        "uq_rto_co_buyers_live_user",
        "rto_co_buyers",
        ["user_id"],
        unique=True,
        postgresql_where=sa.text("left_at IS NULL"),
    )
    op.create_index(
        "uq_rto_co_buyers_live_member",
        "rto_co_buyers",
        ["agreement_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("left_at IS NULL"),
    )
    op.create_index(
        "uq_rto_co_buyers_lead",
        "rto_co_buyers",
        ["agreement_id"],
        unique=True,
        postgresql_where=sa.text("is_lead"),
    )
    op.create_index("ix_rto_co_buyers_agreement", "rto_co_buyers", ["agreement_id", "joined_at"])
    op.execute(_GUARD)
    op.execute(
        """
        CREATE TRIGGER rto_co_buyers_guard
        BEFORE UPDATE OR DELETE ON rto_co_buyers
        FOR EACH ROW EXECUTE FUNCTION rto_co_buyers_guard();
        """
    )
    _truncate_guard("rto_co_buyers")

    # Backfill: the tenant of each agreement is its lead; ended agreements' leads have left.
    op.execute(
        """
        INSERT INTO rto_co_buyers
            (agreement_id, user_id, is_lead, joined_at, added_by_type, added_by_id,
             left_at, left_reason)
        SELECT a.id, a.tenant_user_id, true, a.created_at, a.created_by_type, a.created_by_id,
               e.created_at, CASE WHEN e.id IS NULL THEN NULL ELSE 'ended' END
        FROM rto_agreements a
        LEFT JOIN rto_agreement_endings e ON e.agreement_id = a.id
        """
    )

    # --- split payers (the backfill needs the append-only trigger off)
    op.add_column("rto_splits", _fk("payer_user_id", "users.id", nullable=True))
    op.execute("DROP TRIGGER rto_splits_no_update_delete ON rto_splits")
    op.execute(
        """
        UPDATE rto_splits s SET payer_user_id = a.tenant_user_id
        FROM rto_agreements a WHERE a.id = s.agreement_id
        """
    )
    _splits_append_only()
    op.alter_column("rto_splits", "payer_user_id", nullable=False)
    op.create_index("ix_rto_splits_payer", "rto_splits", ["agreement_id", "payer_user_id"])

    # --- ending returns
    op.create_table(
        "rto_ending_returns",
        sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()")),
        _fk("ending_id", "rto_agreement_endings.id"),
        _fk("user_id", "users.id"),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column(
            "created_at",
            sa.DateTime(timezone=True),
            nullable=False,
            server_default=sa.text("clock_timestamp()"),
        ),
        sa.UniqueConstraint("ending_id", "user_id", name="uq_rto_ending_returns_user"),
        sa.CheckConstraint("amount > 0", name="ck_rto_ending_returns_amount"),
    )
    op.execute(
        """
        CREATE TRIGGER rto_ending_returns_no_update_delete
        BEFORE UPDATE OR DELETE ON rto_ending_returns
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
        """
    )
    _truncate_guard("rto_ending_returns")
    op.execute(
        """
        INSERT INTO rto_ending_returns (ending_id, user_id, amount, created_at)
        SELECT e.id, a.tenant_user_id, e.to_tenant, e.created_at
        FROM rto_agreement_endings e JOIN rto_agreements a ON a.id = e.agreement_id
        WHERE e.to_tenant > 0
        """
    )


def downgrade() -> None:
    op.execute("DROP TRIGGER IF EXISTS rto_ending_returns_no_truncate ON rto_ending_returns")
    op.execute("DROP TRIGGER IF EXISTS rto_ending_returns_no_update_delete ON rto_ending_returns")
    op.drop_table("rto_ending_returns")

    op.drop_index("ix_rto_splits_payer", table_name="rto_splits")
    op.drop_column("rto_splits", "payer_user_id")

    op.execute("DROP TRIGGER IF EXISTS rto_co_buyers_no_truncate ON rto_co_buyers")
    op.execute("DROP TRIGGER IF EXISTS rto_co_buyers_guard ON rto_co_buyers")
    op.drop_table("rto_co_buyers")
    op.execute("DROP FUNCTION IF EXISTS rto_co_buyers_guard()")
