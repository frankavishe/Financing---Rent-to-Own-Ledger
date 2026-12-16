"""Chama escrow tables (migration 0007).

Chamas, memberships, payees and requests change only through guarded one-way updates;
deposits and decisions are append-only (enforced by triggers).
"""

import uuid
from datetime import datetime

from sqlalchemy import CHAR, BigInteger, DateTime, ForeignKey, SmallInteger, String, and_, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.ledger import JournalEntry, LedgerAccount
from app.models.payments import PaymentEvent
from app.models.user import User


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


def _user_fk(nullable: bool = False) -> Mapped:
    return mapped_column(UUID(as_uuid=True), ForeignKey("users.id"), nullable=nullable)


def _now() -> Mapped[datetime]:
    return mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )


class Chama(Base):
    __tablename__ = "chamas"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    quorum: Mapped[int] = mapped_column(SmallInteger, nullable=False)
    pool_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ledger_accounts.id"), nullable=False, unique=True
    )
    created_at: Mapped[datetime] = _now()
    created_by_type: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by_id: Mapped[uuid.UUID | None] = _user_fk(nullable=True)

    pool_account: Mapped[LedgerAccount] = relationship(lazy="joined")
    admins: Mapped[list["ChamaAdmin"]] = relationship(
        primaryjoin=lambda: and_(ChamaAdmin.chama_id == Chama.id, ChamaAdmin.removed_at.is_(None)),
        lazy="selectin",
        viewonly=True,
        order_by=lambda: ChamaAdmin.added_at,
    )
    members: Mapped[list["ChamaMember"]] = relationship(
        primaryjoin=lambda: and_(
            ChamaMember.chama_id == Chama.id, ChamaMember.removed_at.is_(None)
        ),
        lazy="selectin",
        viewonly=True,
        order_by=lambda: ChamaMember.added_at,
    )


class _Person:
    id: Mapped[uuid.UUID] = _uuid_pk()
    chama_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chamas.id"), nullable=False
    )
    user_id: Mapped[uuid.UUID] = _user_fk()
    added_at: Mapped[datetime] = _now()
    added_by_type: Mapped[str] = mapped_column(String(16), nullable=False)
    added_by_id: Mapped[uuid.UUID | None] = _user_fk(nullable=True)
    removed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    removed_by_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    removed_by_id: Mapped[uuid.UUID | None] = _user_fk(nullable=True)


class ChamaAdmin(_Person, Base):
    __tablename__ = "chama_admins"

    user: Mapped[User] = relationship(foreign_keys="ChamaAdmin.user_id", lazy="joined")


class ChamaMember(_Person, Base):
    __tablename__ = "chama_members"

    user: Mapped[User] = relationship(foreign_keys="ChamaMember.user_id", lazy="joined")


class Payee(Base):
    __tablename__ = "payees"

    id: Mapped[uuid.UUID] = _uuid_pk()
    name: Mapped[str] = mapped_column(String(120), nullable=False)
    kind: Mapped[str] = mapped_column(String(16), nullable=False)
    destination_kind: Mapped[str] = mapped_column(String(16), nullable=False)
    destination: Mapped[str] = mapped_column(String(64), nullable=False)
    destination_masked: Mapped[str] = mapped_column(String(32), nullable=False)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    verified_by_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    verified_by_id: Mapped[uuid.UUID | None] = _user_fk(nullable=True)
    revoked_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    revoked_by_type: Mapped[str | None] = mapped_column(String(16), nullable=True)
    revoked_by_id: Mapped[uuid.UUID | None] = _user_fk(nullable=True)
    revoke_reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    payable_account_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ledger_accounts.id"), nullable=True, unique=True
    )
    created_at: Mapped[datetime] = _now()
    created_by_type: Mapped[str] = mapped_column(String(16), nullable=False)
    created_by_id: Mapped[uuid.UUID | None] = _user_fk(nullable=True)

    @property
    def status(self) -> str:
        if self.revoked_at is not None:
            return "revoked"
        if self.verified_at is not None:
            return "verified"
        return "unverified"


class ChamaDeposit(Base):
    __tablename__ = "chama_deposits"

    id: Mapped[uuid.UUID] = _uuid_pk()
    chama_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chamas.id"), nullable=False
    )
    member_user_id: Mapped[uuid.UUID] = _user_fk()
    payment_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_events.id"), nullable=False, unique=True
    )
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journal_entries.id"), nullable=False, unique=True
    )
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    via: Mapped[str] = mapped_column(String(16), nullable=False)
    created_at: Mapped[datetime] = _now()

    payment_event: Mapped[PaymentEvent] = relationship(lazy="joined")
    journal_entry: Mapped[JournalEntry] = relationship(lazy="joined")


class DisbursementRequest(Base):
    __tablename__ = "chama_disbursement_requests"

    id: Mapped[uuid.UUID] = _uuid_pk()
    chama_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chamas.id"), nullable=False
    )
    payee_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payees.id"), nullable=False
    )
    amount: Mapped[int] = mapped_column(BigInteger, nullable=False)
    purpose: Mapped[str] = mapped_column(String(500), nullable=False)
    requested_by_id: Mapped[uuid.UUID] = _user_fk()
    created_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False, server_default="pending")
    closed_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    close_reason: Mapped[str | None] = mapped_column(String(32), nullable=True)
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journal_entries.id"), nullable=True, unique=True
    )

    payee: Mapped[Payee] = relationship(lazy="joined")
    requested_by: Mapped[User] = relationship(lazy="joined")
    journal_entry: Mapped[JournalEntry | None] = relationship(lazy="joined")
    decisions: Mapped[list["ChamaDecision"]] = relationship(
        lazy="selectin", viewonly=True, order_by=lambda: ChamaDecision.decided_at
    )


class ChamaDecision(Base):
    __tablename__ = "chama_decisions"

    id: Mapped[uuid.UUID] = _uuid_pk()
    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chama_disbursement_requests.id"), nullable=False
    )
    admin_user_id: Mapped[uuid.UUID] = _user_fk()
    decision: Mapped[str] = mapped_column(String(8), nullable=False)
    reason: Mapped[str | None] = mapped_column(String(500), nullable=True)
    decided_at: Mapped[datetime] = _now()

    admin: Mapped[User] = relationship(lazy="joined")


class ChamaOtp(Base):
    __tablename__ = "chama_otps"

    id: Mapped[uuid.UUID] = _uuid_pk()
    request_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chama_disbursement_requests.id"), nullable=False
    )
    admin_user_id: Mapped[uuid.UUID] = _user_fk()
    code_hmac: Mapped[str] = mapped_column(CHAR(64), nullable=False)
    issued_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    expires_at: Mapped[datetime] = mapped_column(DateTime(timezone=True), nullable=False)
    attempts: Mapped[int] = mapped_column(SmallInteger, nullable=False, server_default="0")
    used_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
    superseded_at: Mapped[datetime | None] = mapped_column(DateTime(timezone=True), nullable=True)
