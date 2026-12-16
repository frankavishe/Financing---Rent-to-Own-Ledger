"""chama multi-signature escrow: chamas, admins, members, payees, deposits, requests, codes

Revision ID: 0007_chama
Revises: 0006_co_buyers
Create Date: 2026-12-16

Guarantees enforced by PostgreSQL:
- chamas are never deleted; only the quorum may change, and it is at least 2
- one live admin row and one live member row per (chama, person); rows are never deleted and
  the removal columns are set once
- payees are never deleted; name, kind and destination never change; verification and
  revocation are set once, and revocation needs verification first
- chama_deposits and chama_decisions are append-only; one deposit per payment event
- a disbursement request changes only while pending, and only its closing columns; an executed
  request always has exactly one journal entry
- the requester can never record a decision on their own request
- one live one-time code per (request, admin); attempts only increase, up to 5
- a person has at most one active tenant control number and one active number per Chama
"""

from collections.abc import Sequence

import sqlalchemy as sa
from alembic import op
from sqlalchemy.dialects import postgresql

revision: str = "0007_chama"
down_revision: str | None = "0006_co_buyers"
branch_labels: str | Sequence[str] | None = None
depends_on: str | Sequence[str] | None = None

UUID = postgresql.UUID(as_uuid=True)
OLD_SOURCE_TYPES = (
    "'manual_adjustment','reversal','mobile_money_receipt','suspense_allocation','rto_split',"
    "'rto_settlement'"
)
NEW_SOURCE_TYPES = OLD_SOURCE_TYPES + ",'chama_disbursement'"
ACTOR_TYPES = "('user','operator','system')"

NEW_TABLES = (
    "chama_otps",
    "chama_decisions",
    "chama_disbursement_requests",
    "chama_deposits",
    "payees",
    "chama_members",
    "chama_admins",
    "chamas",
)

_FUNCTIONS = """
CREATE FUNCTION chamas_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'chamas rows cannot be deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.name IS DISTINCT FROM OLD.name
       OR NEW.pool_account_id IS DISTINCT FROM OLD.pool_account_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.created_by_type IS DISTINCT FROM OLD.created_by_type
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id THEN
        RAISE EXCEPTION 'chamas: only the quorum may change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION chama_people_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION '% rows cannot be deleted', TG_TABLE_NAME
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.removed_at IS NOT NULL THEN
        RAISE EXCEPTION '%: already removed', TG_TABLE_NAME
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.removed_at IS NULL
       OR NEW.id IS DISTINCT FROM OLD.id
       OR NEW.chama_id IS DISTINCT FROM OLD.chama_id
       OR NEW.user_id IS DISTINCT FROM OLD.user_id
       OR NEW.added_at IS DISTINCT FROM OLD.added_at
       OR NEW.added_by_type IS DISTINCT FROM OLD.added_by_type
       OR NEW.added_by_id IS DISTINCT FROM OLD.added_by_id THEN
        RAISE EXCEPTION '%: only the removal columns may be set, once', TG_TABLE_NAME
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION payees_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'payees rows cannot be deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.name IS DISTINCT FROM OLD.name
       OR NEW.kind IS DISTINCT FROM OLD.kind
       OR NEW.destination_kind IS DISTINCT FROM OLD.destination_kind
       OR NEW.destination IS DISTINCT FROM OLD.destination
       OR NEW.destination_masked IS DISTINCT FROM OLD.destination_masked
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.created_by_type IS DISTINCT FROM OLD.created_by_type
       OR NEW.created_by_id IS DISTINCT FROM OLD.created_by_id THEN
        RAISE EXCEPTION 'payees: name, kind and destination never change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.verified_at IS NOT NULL AND (
           NEW.verified_at IS DISTINCT FROM OLD.verified_at
           OR NEW.verified_by_type IS DISTINCT FROM OLD.verified_by_type
           OR NEW.verified_by_id IS DISTINCT FROM OLD.verified_by_id
           OR NEW.payable_account_id IS DISTINCT FROM OLD.payable_account_id) THEN
        RAISE EXCEPTION 'payees: verification is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.revoked_at IS NOT NULL AND (
           NEW.revoked_at IS DISTINCT FROM OLD.revoked_at
           OR NEW.revoked_by_type IS DISTINCT FROM OLD.revoked_by_type
           OR NEW.revoked_by_id IS DISTINCT FROM OLD.revoked_by_id
           OR NEW.revoke_reason IS DISTINCT FROM OLD.revoke_reason) THEN
        RAISE EXCEPTION 'payees: revocation is set once' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.revoked_at IS NOT NULL AND OLD.verified_at IS NULL THEN
        RAISE EXCEPTION 'payees: only a verified payee can be revoked'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION chama_requests_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'chama_disbursement_requests rows cannot be deleted'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF OLD.status <> 'pending' THEN
        RAISE EXCEPTION 'chama_disbursement_requests: a closed request never changes'
            USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.chama_id IS DISTINCT FROM OLD.chama_id
       OR NEW.payee_id IS DISTINCT FROM OLD.payee_id
       OR NEW.amount IS DISTINCT FROM OLD.amount
       OR NEW.purpose IS DISTINCT FROM OLD.purpose
       OR NEW.requested_by_id IS DISTINCT FROM OLD.requested_by_id
       OR NEW.created_at IS DISTINCT FROM OLD.created_at
       OR NEW.expires_at IS DISTINCT FROM OLD.expires_at THEN
        RAISE EXCEPTION 'chama_disbursement_requests: only the closing columns may change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION chama_decisions_not_requester() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF EXISTS (SELECT 1 FROM chama_disbursement_requests r
               WHERE r.id = NEW.request_id AND r.requested_by_id = NEW.admin_user_id) THEN
        RAISE EXCEPTION 'chama_decisions: the requester cannot decide their own request'
            USING ERRCODE = 'check_violation';
    END IF;
    RETURN NEW;
END;
$$;

CREATE FUNCTION chama_otps_guard() RETURNS trigger
LANGUAGE plpgsql AS $$
BEGIN
    IF TG_OP = 'DELETE' THEN
        RAISE EXCEPTION 'chama_otps rows cannot be deleted' USING ERRCODE = 'restrict_violation';
    END IF;
    IF NEW.id IS DISTINCT FROM OLD.id
       OR NEW.request_id IS DISTINCT FROM OLD.request_id
       OR NEW.admin_user_id IS DISTINCT FROM OLD.admin_user_id
       OR NEW.code_hmac IS DISTINCT FROM OLD.code_hmac
       OR NEW.issued_at IS DISTINCT FROM OLD.issued_at
       OR NEW.expires_at IS DISTINCT FROM OLD.expires_at
       OR NEW.attempts < OLD.attempts
       OR (OLD.used_at IS NOT NULL AND NEW.used_at IS DISTINCT FROM OLD.used_at)
       OR (OLD.superseded_at IS NOT NULL
           AND NEW.superseded_at IS DISTINCT FROM OLD.superseded_at) THEN
        RAISE EXCEPTION 'chama_otps: only attempts (upwards), used_at and superseded_at change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""

# 0003's guard, extended so the new chama_id is immutable too.
_CONTROL_GUARD = """
CREATE OR REPLACE FUNCTION control_numbers_guard() RETURNS trigger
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
       OR NEW.created_at IS DISTINCT FROM OLD.created_at{extra} THEN
        RAISE EXCEPTION 'control_numbers: only is_active may change'
            USING ERRCODE = 'restrict_violation';
    END IF;
    RETURN NEW;
END;
$$;
"""


_CHAMA_ID_IMMUTABLE = "\n       OR NEW.chama_id IS DISTINCT FROM OLD.chama_id"


def _fk(name: str, target: str, *, nullable: bool = False) -> sa.Column:
    return sa.Column(name, UUID, sa.ForeignKey(target, ondelete="RESTRICT"), nullable=nullable)


def _id() -> sa.Column:
    return sa.Column("id", UUID, primary_key=True, server_default=sa.text("gen_random_uuid()"))


def _now(name: str) -> sa.Column:
    return sa.Column(
        name,
        sa.DateTime(timezone=True),
        nullable=False,
        server_default=sa.text("clock_timestamp()"),
    )


def _actor(prefix: str, table: str, *, nullable: bool = False) -> list:
    type_check = f"{prefix}_type IN {ACTOR_TYPES}"
    if nullable:
        type_check = f"{prefix}_type IS NULL OR {type_check}"
    return [
        sa.Column(f"{prefix}_type", sa.String(16), nullable=nullable),
        _fk(f"{prefix}_id", "users.id", nullable=True),
        sa.CheckConstraint(type_check, name=f"ck_{table}_{prefix}_type"),
    ]


def _trigger(table: str, function: str, events: str = "UPDATE OR DELETE") -> None:
    op.execute(
        f"""
        CREATE TRIGGER {table}_guard
        BEFORE {events} ON {table}
        FOR EACH ROW EXECUTE FUNCTION {function}();
        """
    )


def _append_only(table: str) -> None:
    op.execute(
        f"""
        CREATE TRIGGER {table}_no_update_delete
        BEFORE UPDATE OR DELETE ON {table}
        FOR EACH ROW EXECUTE FUNCTION forbid_mutation();
        """
    )


def _truncate_guard(table: str) -> None:
    op.execute(
        f"""
        CREATE TRIGGER {table}_no_truncate
        BEFORE TRUNCATE ON {table}
        FOR EACH STATEMENT EXECUTE FUNCTION forbid_mutation();
        """
    )


def _people_table(table: str) -> None:
    op.create_table(
        table,
        _id(),
        _fk("chama_id", "chamas.id"),
        _fk("user_id", "users.id"),
        _now("added_at"),
        *_actor("added_by", table),
        sa.Column("removed_at", sa.DateTime(timezone=True), nullable=True),
        *_actor("removed_by", table, nullable=True),
        sa.CheckConstraint(
            "(removed_at IS NULL) = (removed_by_type IS NULL)", name=f"ck_{table}_removed"
        ),
    )
    op.create_index(
        f"uq_{table}_live",
        table,
        ["chama_id", "user_id"],
        unique=True,
        postgresql_where=sa.text("removed_at IS NULL"),
    )
    op.create_index(f"ix_{table}_user", table, ["user_id"])
    _trigger(table, "chama_people_guard")


def _source_types(values: str) -> None:
    op.drop_constraint("ck_journal_entries_source_type", "journal_entries", type_="check")
    op.create_check_constraint(
        "ck_journal_entries_source_type", "journal_entries", f"source_type IN ({values})"
    )


def upgrade() -> None:
    _source_types(NEW_SOURCE_TYPES)
    op.execute(_FUNCTIONS)

    # --- chamas
    op.create_table(
        "chamas",
        _id(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("quorum", sa.SmallInteger(), nullable=False),
        _fk("pool_account_id", "ledger_accounts.id"),
        _now("created_at"),
        *_actor("created_by", "chamas"),
        sa.UniqueConstraint("pool_account_id", name="uq_chamas_pool_account"),
        sa.CheckConstraint("quorum >= 2", name="ck_chamas_quorum"),
        sa.CheckConstraint(
            "length(name) BETWEEN 3 AND 120 AND name = trim(name)", name="ck_chamas_name"
        ),
    )
    op.execute("CREATE UNIQUE INDEX uq_chamas_name ON chamas (lower(name))")
    _trigger("chamas", "chamas_guard")

    # --- admins and members
    _people_table("chama_admins")
    _people_table("chama_members")

    # --- payees
    op.create_table(
        "payees",
        _id(),
        sa.Column("name", sa.String(120), nullable=False),
        sa.Column("kind", sa.String(16), nullable=False),
        sa.Column("destination_kind", sa.String(16), nullable=False),
        sa.Column("destination", sa.String(64), nullable=False),
        sa.Column("destination_masked", sa.String(32), nullable=False),
        sa.Column("verified_at", sa.DateTime(timezone=True), nullable=True),
        *_actor("verified_by", "payees", nullable=True),
        sa.Column("revoked_at", sa.DateTime(timezone=True), nullable=True),
        *_actor("revoked_by", "payees", nullable=True),
        sa.Column("revoke_reason", sa.String(500), nullable=True),
        _fk("payable_account_id", "ledger_accounts.id", nullable=True),
        _now("created_at"),
        *_actor("created_by", "payees"),
        sa.UniqueConstraint("payable_account_id", name="uq_payees_payable_account"),
        sa.CheckConstraint("length(trim(name)) BETWEEN 3 AND 120", name="ck_payees_name"),
        sa.CheckConstraint("kind IN ('land_seller','surveyor')", name="ck_payees_kind"),
        sa.CheckConstraint(
            "destination_kind IN ('mobile_money','bank_account')",
            name="ck_payees_destination_kind",
        ),
        sa.CheckConstraint(
            "(verified_at IS NULL) = (verified_by_type IS NULL)"
            " AND (verified_at IS NULL) = (payable_account_id IS NULL)",
            name="ck_payees_verified",
        ),
        sa.CheckConstraint(
            "(revoked_at IS NULL) = (revoked_by_type IS NULL)"
            " AND (revoked_at IS NULL) = (revoke_reason IS NULL)",
            name="ck_payees_revoked",
        ),
        sa.CheckConstraint(
            "revoked_at IS NULL OR verified_at IS NOT NULL", name="ck_payees_revoked_after"
        ),
        sa.CheckConstraint(
            "revoke_reason IS NULL OR length(trim(revoke_reason)) BETWEEN 3 AND 500",
            name="ck_payees_revoke_reason",
        ),
    )
    _trigger("payees", "payees_guard")

    # --- deposits (append-only)
    op.create_table(
        "chama_deposits",
        _id(),
        _fk("chama_id", "chamas.id"),
        _fk("member_user_id", "users.id"),
        _fk("payment_event_id", "payment_events.id"),
        _fk("journal_entry_id", "journal_entries.id"),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("via", sa.String(16), nullable=False),
        _now("created_at"),
        sa.UniqueConstraint("payment_event_id", name="uq_chama_deposits_event"),
        sa.UniqueConstraint("journal_entry_id", name="uq_chama_deposits_entry"),
        sa.CheckConstraint("amount > 0", name="ck_chama_deposits_amount"),
        sa.CheckConstraint("via IN ('receipt','allocation')", name="ck_chama_deposits_via"),
    )
    op.create_index("ix_chama_deposits_member", "chama_deposits", ["chama_id", "member_user_id"])
    _append_only("chama_deposits")

    # --- disbursement requests
    op.create_table(
        "chama_disbursement_requests",
        _id(),
        _fk("chama_id", "chamas.id"),
        _fk("payee_id", "payees.id"),
        sa.Column("amount", sa.BigInteger(), nullable=False),
        sa.Column("purpose", sa.String(500), nullable=False),
        _fk("requested_by_id", "users.id"),
        _now("created_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("status", sa.String(16), nullable=False, server_default="pending"),
        sa.Column("closed_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("close_reason", sa.String(32), nullable=True),
        _fk("journal_entry_id", "journal_entries.id", nullable=True),
        sa.UniqueConstraint("journal_entry_id", name="uq_chama_requests_entry"),
        sa.CheckConstraint("amount > 0", name="ck_chama_requests_amount"),
        sa.CheckConstraint(
            "length(trim(purpose)) BETWEEN 3 AND 500", name="ck_chama_requests_purpose"
        ),
        sa.CheckConstraint(
            "expires_at = created_at + interval '7 days'", name="ck_chama_requests_expiry"
        ),
        sa.CheckConstraint(
            "status IN ('pending','executed','rejected','expired','cancelled')",
            name="ck_chama_requests_status",
        ),
        sa.CheckConstraint(
            "close_reason IS NULL OR close_reason IN ('quorum_reached','quorum_unreachable',"
            "'expired','requester_cancelled','admin_removed','payee_revoked')",
            name="ck_chama_requests_close_reason",
        ),
        sa.CheckConstraint(
            "(status = 'pending') = (closed_at IS NULL)"
            " AND (status = 'pending') = (close_reason IS NULL)",
            name="ck_chama_requests_closed",
        ),
        sa.CheckConstraint(
            "(status = 'executed') = (journal_entry_id IS NOT NULL)",
            name="ck_chama_requests_executed",
        ),
    )
    op.create_index(
        "ix_chama_requests_status", "chama_disbursement_requests", ["chama_id", "status"]
    )
    _trigger("chama_disbursement_requests", "chama_requests_guard")

    # --- decisions (append-only)
    op.create_table(
        "chama_decisions",
        _id(),
        _fk("request_id", "chama_disbursement_requests.id"),
        _fk("admin_user_id", "users.id"),
        sa.Column("decision", sa.String(8), nullable=False),
        sa.Column("reason", sa.String(500), nullable=True),
        _now("decided_at"),
        sa.UniqueConstraint("request_id", "admin_user_id", name="uq_chama_decisions_admin"),
        sa.CheckConstraint("decision IN ('approve','reject')", name="ck_chama_decisions_decision"),
        sa.CheckConstraint(
            "decision = 'approve' OR length(trim(coalesce(reason, ''))) BETWEEN 3 AND 500",
            name="ck_chama_decisions_reason",
        ),
    )
    _append_only("chama_decisions")
    op.execute(
        """
        CREATE TRIGGER chama_decisions_not_requester
        BEFORE INSERT ON chama_decisions
        FOR EACH ROW EXECUTE FUNCTION chama_decisions_not_requester();
        """
    )

    # --- one-time codes
    op.create_table(
        "chama_otps",
        _id(),
        _fk("request_id", "chama_disbursement_requests.id"),
        _fk("admin_user_id", "users.id"),
        sa.Column("code_hmac", sa.CHAR(64), nullable=False),
        _now("issued_at"),
        sa.Column("expires_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("attempts", sa.SmallInteger(), nullable=False, server_default="0"),
        sa.Column("used_at", sa.DateTime(timezone=True), nullable=True),
        sa.Column("superseded_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint("attempts BETWEEN 0 AND 5", name="ck_chama_otps_attempts"),
        sa.CheckConstraint("expires_at > issued_at", name="ck_chama_otps_expiry"),
    )
    op.create_index(
        "uq_chama_otps_live",
        "chama_otps",
        ["request_id", "admin_user_id"],
        unique=True,
        postgresql_where=sa.text("used_at IS NULL AND superseded_at IS NULL"),
    )
    _trigger("chama_otps", "chama_otps_guard")

    for table in NEW_TABLES:
        _truncate_guard(table)

    # --- control numbers: one active tenant number, plus one active number per Chama
    op.add_column("control_numbers", _fk("chama_id", "chamas.id", nullable=True))
    op.execute(_CONTROL_GUARD.format(extra=_CHAMA_ID_IMMUTABLE))
    op.drop_index("uq_control_numbers_active_tenant", table_name="control_numbers")
    op.create_index(
        "uq_control_numbers_active_tenant",
        "control_numbers",
        ["tenant_user_id"],
        unique=True,
        postgresql_where=sa.text("is_active AND chama_id IS NULL"),
    )
    op.create_index(
        "uq_control_numbers_active_chama_member",
        "control_numbers",
        ["tenant_user_id", "chama_id"],
        unique=True,
        postgresql_where=sa.text("is_active AND chama_id IS NOT NULL"),
    )

    # --- suspense allocations may credit a Chama (ADD COLUMN fires no row trigger)
    op.add_column("suspense_allocations", _fk("chama_id", "chamas.id", nullable=True))


def downgrade() -> None:
    op.execute(
        """
        DO $$
        BEGIN
            IF EXISTS (SELECT 1 FROM control_numbers WHERE chama_id IS NOT NULL)
               OR EXISTS (SELECT 1 FROM suspense_allocations WHERE chama_id IS NOT NULL)
               OR EXISTS (SELECT 1 FROM journal_entries
                          WHERE source_type = 'chama_disbursement') THEN
                RAISE EXCEPTION 'cannot downgrade 0007_chama: Chama control numbers,'
                    ' allocations or disbursements exist';
            END IF;
        END;
        $$;
        """
    )
    op.drop_column("suspense_allocations", "chama_id")

    op.drop_index("uq_control_numbers_active_chama_member", table_name="control_numbers")
    op.drop_index("uq_control_numbers_active_tenant", table_name="control_numbers")
    op.create_index(
        "uq_control_numbers_active_tenant",
        "control_numbers",
        ["tenant_user_id"],
        unique=True,
        postgresql_where=sa.text("is_active"),
    )
    op.execute(_CONTROL_GUARD.format(extra=""))
    op.drop_column("control_numbers", "chama_id")

    for table in NEW_TABLES:
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_truncate ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_guard ON {table}")
        op.execute(f"DROP TRIGGER IF EXISTS {table}_no_update_delete ON {table}")
    op.execute("DROP TRIGGER IF EXISTS chama_decisions_not_requester ON chama_decisions")
    for table in NEW_TABLES:
        op.drop_table(table)
    _source_types(OLD_SOURCE_TYPES)
    for function in (
        "chama_otps_guard",
        "chama_decisions_not_requester",
        "chama_requests_guard",
        "payees_guard",
        "chama_people_guard",
        "chamas_guard",
    ):
        op.execute(f"DROP FUNCTION IF EXISTS {function}()")
