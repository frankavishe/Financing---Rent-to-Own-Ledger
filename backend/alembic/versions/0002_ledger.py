"""double-entry ledger: accounts, journal entries, postings

Revision ID: 0002_ledger
Revises: 0001_users_audit
Create Date: 2026-12-15

Guarantees enforced by PostgreSQL itself (constitution I):
- every journal entry has >= 2 postings and sum(debits) = sum(credits)
  (deferred constraint triggers, checked at COMMIT or when set IMMEDIATE)
- journal_entries and postings are append-only (forbid_mutation() from 0001)
- ledger accounts cannot be deleted and their code/type/currency/owner cannot change
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0002_ledger"
down_revision: str | None = "0001_users_audit"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

ACCOUNT_TYPES = "'asset','liability','equity','income','expense'"
SOURCE_TYPES = "'manual_adjustment','reversal'"


def upgrade() -> None:
    op.create_table(
        "ledger_accounts",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("code", sa.String(32), nullable=False),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("type", sa.String(16), nullable=False),
        sa.Column("currency", sa.CHAR(3), nullable=False, server_default=sa.text("'TZS'")),
        sa.Column(
            "owner_user_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("is_active", sa.Boolean(), nullable=False, server_default=sa.text("true")),
        sa.Column(
            "created_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.UniqueConstraint("code", name="uq_ledger_accounts_code"),
        sa.CheckConstraint(
            "code ~ '^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$'", name="ck_ledger_accounts_code"
        ),
        sa.CheckConstraint("length(trim(name)) >= 2", name="ck_ledger_accounts_name"),
        sa.CheckConstraint(f"type IN ({ACCOUNT_TYPES})", name="ck_ledger_accounts_type"),
        sa.CheckConstraint("currency = 'TZS'", name="ck_ledger_accounts_currency"),
    )
    op.create_index("ix_ledger_accounts_owner", "ledger_accounts", ["owner_user_id"])

    op.create_table(
        "journal_entries",
        sa.Column(
            "id",
            postgresql.UUID(as_uuid=True),
            primary_key=True,
            server_default=sa.text("gen_random_uuid()"),
        ),
        sa.Column("entry_no", sa.BigInteger(), sa.Identity(always=True), nullable=False),
        sa.Column(
            "posted_at", sa.DateTime(timezone=True), nullable=False, server_default=sa.func.now()
        ),
        sa.Column("description", sa.String(200), nullable=False),
        sa.Column("source_type", sa.String(32), nullable=False),
        sa.Column("source_ref", sa.String(64), nullable=False),
        sa.Column(
            "reverses_entry_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journal_entries.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.Column("actor_type", sa.String(16), nullable=False),
        sa.Column(
            "actor_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("users.id", ondelete="RESTRICT"),
            nullable=True,
        ),
        sa.UniqueConstraint("entry_no", name="uq_journal_entries_entry_no"),
        sa.UniqueConstraint("source_type", "source_ref", name="uq_journal_entries_source"),
        sa.UniqueConstraint("reverses_entry_id", name="uq_journal_entries_reverses"),
        sa.CheckConstraint("length(trim(description)) >= 3", name="ck_journal_entries_description"),
        sa.CheckConstraint(
            f"source_type IN ({SOURCE_TYPES})", name="ck_journal_entries_source_type"
        ),
        sa.CheckConstraint("length(source_ref) >= 1", name="ck_journal_entries_source_ref"),
        sa.CheckConstraint(
            "(source_type = 'reversal') = (reverses_entry_id IS NOT NULL)",
            name="ck_journal_entries_reversal_link",
        ),
        sa.CheckConstraint(
            "actor_type IN ('user','operator','system')", name="ck_journal_entries_actor_type"
        ),
    )
    op.create_index("ix_journal_entries_posted_at", "journal_entries", ["posted_at"])

    op.create_table(
        "postings",
        sa.Column("id", sa.BigInteger(), sa.Identity(always=True), primary_key=True),
        sa.Column(
            "entry_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("journal_entries.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column(
            "account_id",
            postgresql.UUID(as_uuid=True),
            sa.ForeignKey("ledger_accounts.id", ondelete="RESTRICT"),
            nullable=False,
        ),
        sa.Column("side", sa.CHAR(1), nullable=False),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.CheckConstraint("side IN ('D','C')", name="ck_postings_side"),
        sa.CheckConstraint("amount > 0", name="ck_postings_amount_positive"),
    )
    op.create_index("ix_postings_entry", "postings", ["entry_id"])
    op.create_index("ix_postings_account", "postings", ["account_id", "entry_id"])

    # --- balance enforcement (deferred so the lines of one entry can be inserted one by one)
    op.execute(
        """
        CREATE FUNCTION check_entry_balanced(p_entry uuid) RETURNS void
        LANGUAGE plpgsql AS $$
        DECLARE
            v_count bigint;
            v_debits numeric;
            v_credits numeric;
            v_no bigint;
        BEGIN
            SELECT count(*),
                   coalesce(sum(amount) FILTER (WHERE side = 'D'), 0),
                   coalesce(sum(amount) FILTER (WHERE side = 'C'), 0)
              INTO v_count, v_debits, v_credits
              FROM postings WHERE entry_id = p_entry;
            IF v_count < 2 OR v_debits <> v_credits THEN
                SELECT entry_no INTO v_no FROM journal_entries WHERE id = p_entry;
                RAISE EXCEPTION 'journal entry % is unbalanced (% postings, debits %, credits %)',
                    coalesce(v_no::text, p_entry::text), v_count, v_debits, v_credits
                    USING ERRCODE = 'check_violation';
            END IF;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE FUNCTION trg_entry_balanced() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_TABLE_NAME = 'postings' THEN
                PERFORM check_entry_balanced(NEW.entry_id);
            ELSE
                PERFORM check_entry_balanced(NEW.id);
            END IF;
            RETURN NULL;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER journal_entries_balanced
        AFTER INSERT ON journal_entries
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION trg_entry_balanced();
        """
    )
    op.execute(
        """
        CREATE CONSTRAINT TRIGGER postings_balanced
        AFTER INSERT ON postings
        DEFERRABLE INITIALLY DEFERRED
        FOR EACH ROW EXECUTE FUNCTION trg_entry_balanced();
        """
    )

    # --- append-only (reuses forbid_mutation() from 0001)
    for table in ("journal_entries", "postings"):
        op.execute(
            f"""
            CREATE TRIGGER {table}_no_update_delete
            BEFORE UPDATE OR DELETE ON {table}
            FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
            """
        )
    for table in ("journal_entries", "postings", "ledger_accounts"):
        op.execute(
            f"""
            CREATE TRIGGER {table}_no_truncate
            BEFORE TRUNCATE ON {table}
            FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
            """
        )

    # --- accounts: only name and is_active may change; rows are never deleted
    op.execute(
        """
        CREATE FUNCTION ledger_accounts_guard() RETURNS trigger
        LANGUAGE plpgsql AS $$
        BEGIN
            IF TG_OP = 'DELETE' THEN
                RAISE EXCEPTION 'ledger_accounts rows cannot be deleted'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.id IS DISTINCT FROM OLD.id THEN
                RAISE EXCEPTION 'ledger_accounts.id is immutable'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.code IS DISTINCT FROM OLD.code THEN
                RAISE EXCEPTION 'ledger_accounts.code is immutable'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.type IS DISTINCT FROM OLD.type THEN
                RAISE EXCEPTION 'ledger_accounts.type is immutable'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.currency IS DISTINCT FROM OLD.currency THEN
                RAISE EXCEPTION 'ledger_accounts.currency is immutable'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.owner_user_id IS DISTINCT FROM OLD.owner_user_id THEN
                RAISE EXCEPTION 'ledger_accounts.owner_user_id is immutable'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            IF NEW.created_at IS DISTINCT FROM OLD.created_at THEN
                RAISE EXCEPTION 'ledger_accounts.created_at is immutable'
                    USING ERRCODE = 'restrict_violation';
            END IF;
            RETURN NEW;
        END;
        $$;
        """
    )
    op.execute(
        """
        CREATE TRIGGER ledger_accounts_guard
        BEFORE UPDATE OR DELETE ON ledger_accounts
        FOR EACH ROW EXECUTE FUNCTION ledger_accounts_guard();
        """
    )

    # --- starter chart of accounts
    op.execute(
        """
        INSERT INTO ledger_accounts (code, name, type) VALUES
            ('1100', 'Mobile money clearing', 'asset'),
            ('3000', 'Opening balances', 'equity');
        """
    )


def downgrade() -> None:
    # Append-only guards must go first, otherwise dropping data/tables is blocked.
    op.execute("DROP TRIGGER IF EXISTS ledger_accounts_guard ON ledger_accounts")
    for table in ("journal_entries", "postings", "ledger_accounts"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table}")
    for table in ("journal_entries", "postings"):
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_update_delete ON {table}")
    op.execute("DROP TRIGGER IF EXISTS postings_balanced ON postings")
    op.execute("DROP TRIGGER IF EXISTS journal_entries_balanced ON journal_entries")

    op.drop_table("postings")
    op.drop_table("journal_entries")
    op.drop_table("ledger_accounts")

    op.execute("DROP FUNCTION IF EXISTS ledger_accounts_guard()")
    op.execute("DROP FUNCTION IF EXISTS trg_entry_balanced()")
    op.execute("DROP FUNCTION IF EXISTS check_entry_balanced(uuid)")
