"""Payments tables (migration 0003). Events and allocations are append-only at the DB level."""

import uuid
from datetime import datetime

from sqlalchemy import CHAR, BigInteger, Boolean, DateTime, ForeignKey, String, text
from sqlalchemy.dialects.postgresql import UUID
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.db.base import Base
from app.models.ledger import JournalEntry, LedgerAccount
from app.models.user import User


def _uuid_pk() -> Mapped[uuid.UUID]:
    return mapped_column(
        UUID(as_uuid=True), primary_key=True, server_default=text("gen_random_uuid()")
    )


class ControlNumber(Base):
    __tablename__ = "control_numbers"

    id: Mapped[uuid.UUID] = _uuid_pk()
    number: Mapped[str] = mapped_column(CHAR(12), nullable=False, unique=True)
    tenant_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    receipts_account_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("ledger_accounts.id"), nullable=False
    )
    is_active: Mapped[bool] = mapped_column(Boolean, nullable=False, server_default=text("true"))
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )
    # Phase 007: set for a Chama member's number (tenant_user_id is then the member).
    chama_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chamas.id"), nullable=True
    )

    tenant: Mapped[User] = relationship(lazy="joined")
    receipts_account: Mapped[LedgerAccount] = relationship(lazy="joined")


class PaymentEvent(Base):
    __tablename__ = "payment_events"

    id: Mapped[uuid.UUID] = _uuid_pk()
    provider: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_txn_id: Mapped[str] = mapped_column(String(64), nullable=False)
    control_number_raw: Mapped[str | None] = mapped_column(String(64), nullable=True)
    amount: Mapped[int | None] = mapped_column(BigInteger, nullable=True)
    currency: Mapped[str | None] = mapped_column(CHAR(3), nullable=True)
    payer_masked: Mapped[str] = mapped_column(String(32), nullable=False)
    provider_paid_at: Mapped[datetime | None] = mapped_column(
        DateTime(timezone=True), nullable=True
    )
    received_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )
    outcome: Mapped[str] = mapped_column(String(16), nullable=False)
    reject_reason: Mapped[str | None] = mapped_column(String(200), nullable=True)
    control_number_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("control_numbers.id"), nullable=True
    )
    journal_entry_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journal_entries.id"), nullable=True, unique=True
    )
    payload_sha256: Mapped[str] = mapped_column(CHAR(64), nullable=False)

    control_number: Mapped[ControlNumber | None] = relationship(lazy="joined")
    journal_entry: Mapped[JournalEntry | None] = relationship(lazy="joined")
    allocation: Mapped["SuspenseAllocation | None"] = relationship(
        back_populates="payment_event", lazy="joined", uselist=False
    )


class SuspenseAllocation(Base):
    __tablename__ = "suspense_allocations"

    id: Mapped[uuid.UUID] = _uuid_pk()
    payment_event_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("payment_events.id"), nullable=False, unique=True
    )
    tenant_user_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=False
    )
    note: Mapped[str] = mapped_column(String(200), nullable=False)
    journal_entry_id: Mapped[uuid.UUID] = mapped_column(
        UUID(as_uuid=True), ForeignKey("journal_entries.id"), nullable=False, unique=True
    )
    actor_type: Mapped[str] = mapped_column(String(16), nullable=False)
    actor_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("users.id"), nullable=True
    )
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), nullable=False, server_default=text("clock_timestamp()")
    )
    # Phase 007: set when the event was allocated to a Chama (tenant_user_id is the member).
    chama_id: Mapped[uuid.UUID | None] = mapped_column(
        UUID(as_uuid=True), ForeignKey("chamas.id"), nullable=True
    )

    payment_event: Mapped[PaymentEvent] = relationship(back_populates="allocation")
    journal_entry: Mapped[JournalEntry] = relationship(lazy="joined")
