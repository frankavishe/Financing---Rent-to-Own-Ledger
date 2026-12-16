"""Operator commands.

Usage (from backend/):
    uv run python -m app.cli create-user --phone 0754000111 --name "Ops Admin" \
        --role platform_admin [--role lender] [--password ...]
    uv run python -m app.cli grant-role --phone 0754000111 --role chama_admin

Ledger (Phase 002):
    uv run python -m app.cli create-account --code 2100-T1 --name "Tenant escrow" \
        --type liability [--owner-phone 0712345678]
    uv run python -m app.cli post-entry --description "Opening deposit" --reference ADJ-0001 \
        --line 1100:D:150000 --line 2100-T1:C:150000
    uv run python -m app.cli reverse-entry --entry-no 7 --reason "Posted to wrong tenant"

Payments (Phase 003):
    uv run python -m app.cli issue-control-number --phone 0712345123
    uv run python -m app.cli simulate-payment --control-number 912345678903 --amount 250000 \
        [--txn-id SIM-1] [--received-at 2027-03-07T10:00:00+03:00]
                                  # development only; disabled when APP_ENV=production

Rent-to-own (Phase 004):
    uv run python -m app.cli create-agreement --tenant-phone 0712345123 \
        --landlord-phone 0754222333 --property "Kigamboni plot 12" --price 60000000 \
        --rent 200000 --start 2027-01-05 [--grace-days 7] [--late-fee-pct 5.00] \
        [--default-after 3]

Missed-payment rules (Phase 005):
    uv run python -m app.cli assess-late   # charge due late fees; safe to run daily

Co-buying (Phase 006):
    uv run python -m app.cli add-co-buyer --agreement <uuid> --phone 0713000444
    uv run python -m app.cli remove-co-buyer --agreement <uuid> --user <uuid> \
        --reason "Added by mistake"

Chama escrow (Phase 007):
    uv run python -m app.cli chama create --name "Kibaha Land Group" --admin 0756000101 \
        --admin 0756000102 --admin 0756000103 --quorum 2
    uv run python -m app.cli chama add-admin --chama <uuid> --phone 0756000104
    uv run python -m app.cli chama remove-admin --chama <uuid> --user <uuid>
    uv run python -m app.cli chama add-member --chama <uuid> --phone 0713000201
    uv run python -m app.cli chama add-payee --name "Mzee Salum Land Sales" --kind land_seller \
        --destination-kind mobile_money --destination 0713000123
    uv run python -m app.cli chama verify-payee --payee <uuid>
    uv run python -m app.cli chama revoke-payee --payee <uuid> --reason "Account closed"
    uv run python -m app.cli chama list-requests --chama <uuid> [--status pending]
    uv run python -m app.cli chama expire-requests   # persist overdue requests; safe to run daily
    Deposits use simulate-payment with the member's Chama control number.

When --password is omitted the password is prompted for (not echoed).
Output never includes phone numbers or passwords.
"""

import argparse
import getpass
import re
import sys
import uuid
from collections.abc import Callable, Sequence
from datetime import UTC, date, datetime

from sqlalchemy.orm import Session

from app.adapters.payments import get_mock_provider
from app.core.config import get_settings
from app.domain import chama as chama_rules
from app.domain import rto as rto_rules
from app.domain.ledger import MAX_AMOUNT, AccountType, Line, Side
from app.domain.phone import normalize_tz_phone
from app.domain.roles import ALL_ROLES
from app.domain.rto import parse_fee_pct
from app.services import chama as chama_service
from app.services import ledger as ledger_service
from app.services import payments as payments_service
from app.services import rto as rto_service
from app.services import users as user_service

SessionFactory = Callable[[], Session]


def _build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(prog="app.cli", description="Ledger operator commands")
    sub = parser.add_subparsers(dest="command", required=True)

    create = sub.add_parser("create-user", help="Create a user with any roles")
    create.add_argument("--phone", required=True)
    create.add_argument("--name", required=True)
    create.add_argument("--role", action="append", required=True, help=", ".join(ALL_ROLES))
    create.add_argument("--password", help="Prompted for if omitted")

    grant = sub.add_parser("grant-role", help="Grant a role to an existing user")
    grant.add_argument("--phone", required=True)
    grant.add_argument("--role", required=True, help=", ".join(ALL_ROLES))

    account = sub.add_parser("create-account", help="Create a ledger account")
    account.add_argument("--code", required=True)
    account.add_argument("--name", required=True)
    account.add_argument("--type", required=True, help=", ".join(t.value for t in AccountType))
    account.add_argument("--owner-phone", help="Phone of the user who owns the account")

    entry = sub.add_parser("post-entry", help="Post a balanced manual adjusting entry")
    entry.add_argument("--description", required=True)
    entry.add_argument("--reference", required=True, help="Idempotency key, e.g. ADJ-0001")
    entry.add_argument(
        "--line", action="append", required=True, help="ACCOUNT_CODE:D|C:AMOUNT (repeat)"
    )

    reverse = sub.add_parser("reverse-entry", help="Reverse a posted entry")
    reverse.add_argument("--entry-no", required=True, type=int)
    reverse.add_argument("--reason", required=True)

    issue = sub.add_parser("issue-control-number", help="Issue a tenant's payment control number")
    issue.add_argument("--phone", required=True, help="The tenant's phone number")

    simulate = sub.add_parser(
        "simulate-payment", help="Simulate a mobile-money payment (development only)"
    )
    simulate.add_argument("--control-number", required=True)
    simulate.add_argument("--amount", required=True, help="Whole shillings")
    simulate.add_argument("--txn-id", help="Provider transaction id (default: random SIM-...)")
    simulate.add_argument(
        "--received-at",
        help="Back-date the receipt (ISO time with timezone; development only, not future)",
    )

    agreement = sub.add_parser("create-agreement", help="Create a rent-to-own agreement")
    agreement.add_argument("--tenant-phone", required=True)
    agreement.add_argument("--landlord-phone", required=True)
    agreement.add_argument("--property", required=True, help="Property label, 3-120 characters")
    agreement.add_argument("--price", required=True, help="Purchase price, whole shillings")
    agreement.add_argument("--rent", required=True, help="Monthly rent, whole shillings")
    agreement.add_argument("--start", required=True, help="Start date, YYYY-MM-DD")
    agreement.add_argument("--grace-days", default="7", help="Grace period in days, 0-28")
    agreement.add_argument("--late-fee-pct", default="5.00", help="Late fee %%, 0.00-25.00")
    agreement.add_argument("--default-after", default="3", help="Late months to default, 1-12")

    sub.add_parser("assess-late", help="Charge due late fees on all active agreements")

    add = sub.add_parser("add-co-buyer", help="Add a co-buyer to an active agreement")
    add.add_argument("--agreement", required=True, help="Agreement id (uuid)")
    add.add_argument("--phone", required=True, help="The co-buyer's phone number")

    remove = sub.add_parser("remove-co-buyer", help="Remove a co-buyer who has not contributed")
    remove.add_argument("--agreement", required=True, help="Agreement id (uuid)")
    remove.add_argument("--user", required=True, help="The co-buyer's user id (uuid)")
    remove.add_argument("--reason", required=True, help="Why, 3-500 characters")

    chama = sub.add_parser("chama", help="Chama escrow commands")
    csub = chama.add_subparsers(dest="chama_command", required=True)
    c = csub.add_parser("create", help="Create a Chama with its admins and quorum")
    c.add_argument("--name", required=True)
    c.add_argument("--admin", action="append", required=True, help="Admin phone (repeat)")
    c.add_argument("--quorum", required=True)
    c = csub.add_parser("add-admin", help="Add an admin to a Chama")
    c.add_argument("--chama", required=True, help="Chama id (uuid)")
    c.add_argument("--phone", required=True)
    c = csub.add_parser("remove-admin", help="Remove an admin from a Chama")
    c.add_argument("--chama", required=True, help="Chama id (uuid)")
    c.add_argument("--user", required=True, help="The admin's user id (uuid)")
    c = csub.add_parser("add-member", help="Add a member and issue their control number")
    c.add_argument("--chama", required=True, help="Chama id (uuid)")
    c.add_argument("--phone", required=True)
    c = csub.add_parser("add-payee", help="Add a payee (unverified)")
    c.add_argument("--name", required=True)
    c.add_argument("--kind", required=True, help="land_seller or surveyor")
    c.add_argument("--destination-kind", required=True, help="mobile_money or bank_account")
    c.add_argument("--destination", required=True)
    c = csub.add_parser("verify-payee", help="Verify a payee")
    c.add_argument("--payee", required=True, help="Payee id (uuid)")
    c = csub.add_parser("revoke-payee", help="Revoke a verified payee")
    c.add_argument("--payee", required=True, help="Payee id (uuid)")
    c.add_argument("--reason", required=True, help="Why, 3-500 characters")
    c = csub.add_parser("list-requests", help="List a Chama's disbursement requests")
    c.add_argument("--chama", required=True, help="Chama id (uuid)")
    c.add_argument("--status", choices=["pending", "executed", "rejected", "expired", "cancelled"])
    csub.add_parser("expire-requests", help="Persist expiry of overdue pending requests")
    return parser


class _UsageError(Exception):
    pass


def _parse_line(db: Session, raw: str) -> Line:
    parts = raw.split(":")
    if len(parts) != 3:
        raise _UsageError(f"bad --line {raw!r}; expected ACCOUNT_CODE:D|C:AMOUNT")
    code, side, amount = parts
    if side.upper() not in ("D", "C"):
        raise _UsageError(f"bad side in --line {raw!r}; use D or C")
    if not amount.isdigit():
        raise _UsageError(f"bad amount in --line {raw!r}; use whole shillings")
    account = ledger_service.get_account_by_code(db, code)
    if account is None:
        raise _UsageError(f"no account with code {code}")
    return Line(account.id, Side(side.upper()), int(amount))


def _check_text(value: str, label: str, low: int, high: int) -> str:
    value = value.strip()
    if not low <= len(value) <= high:
        raise _UsageError(f"{label} must be {low}-{high} characters")
    return value


def _ledger_command(db: Session, args: argparse.Namespace) -> int:
    if args.command == "create-account":
        try:
            account_type = AccountType(args.type)
        except ValueError:
            allowed = ", ".join(t.value for t in AccountType)
            raise _UsageError(f"unknown type {args.type}. Allowed: {allowed}") from None
        owner_id = None
        if args.owner_phone:
            owner = user_service.get_by_phone(db, normalize_tz_phone(args.owner_phone))
            if owner is None:
                raise _UsageError("no user with that phone number")
            owner_id = owner.id
        account = ledger_service.create_account(
            db,
            code=args.code.strip(),
            name=_check_text(args.name, "name", 2, 120),
            type_=account_type,
            owner_user_id=owner_id,
            actor_type="operator",
            actor_id=None,
        )
        print(f"created account {account.code} ({account.type}) id {account.id}")
        return 0

    if args.command == "post-entry":
        lines = [_parse_line(db, raw) for raw in args.line]
        entry, created = ledger_service.post_entry(
            db,
            lines=lines,
            description=_check_text(args.description, "description", 3, 200),
            source_ref=_check_text(args.reference, "reference", 1, 64),
            actor_type="operator",
            actor_id=None,
        )
        verb = "posted" if created else "already posted (replay)"
        print(f"{verb} entry #{entry.entry_no} id {entry.id}")
        return 0

    original = ledger_service.get_entry_by_no(db, args.entry_no)
    if original is None:
        raise _UsageError(f"no entry #{args.entry_no}")
    reversal = ledger_service.reverse_entry(
        db,
        entry_id=original.id,
        reason=_check_text(args.reason, "reason", 3, 200),
        actor_type="operator",
        actor_id=None,
    )
    print(f"reversed entry #{original.entry_no} with entry #{reversal.entry_no}")
    return 0


def _payments_command(db: Session, args: argparse.Namespace) -> int:
    if args.command == "issue-control-number":
        tenant = user_service.get_by_phone(db, normalize_tz_phone(args.phone))
        if tenant is None:
            raise _UsageError("no user with that phone number")
        control, created = payments_service.issue_control_number(
            db, tenant=tenant, actor_type="operator", actor_id=None
        )
        print(control.number if created else f"already issued: {control.number}")
        return 0

    amount = args.amount.strip()
    if not amount.isdigit() or not 0 < int(amount) <= MAX_AMOUNT:
        raise _UsageError("amount must be a positive whole number of shillings")
    txn_id = args.txn_id.strip() if args.txn_id else None
    if txn_id is not None and not re.fullmatch(r"[A-Za-z0-9._-]{1,50}", txn_id):
        raise _UsageError("txn-id must be 1-50 letters, digits, '.', '_' or '-'")
    received_at = None
    if args.received_at:
        try:
            received_at = datetime.fromisoformat(args.received_at.strip())
        except ValueError:
            raise _UsageError("received-at must be an ISO date-time with a timezone") from None
        if received_at.tzinfo is None:
            raise _UsageError("received-at must include a timezone, e.g. +03:00")
        if received_at > datetime.now(UTC):
            raise _UsageError("received-at cannot be in the future")
    result = payments_service.simulate(
        db,
        get_mock_provider(),
        enabled=get_settings().simulator_enabled,
        control_number=args.control_number.strip(),
        amount=int(amount),
        txn_id=txn_id,
        received_at=received_at,
    )
    prefix = "duplicate " if result.duplicate else ""
    entry = f" entry #{result.entry_no}" if result.entry_no is not None else ""
    print(f"{prefix}{result.outcome.value}{entry} ({result.event.provider_txn_id})")
    return 0


def _whole_shillings(raw: str, label: str) -> int:
    raw = raw.strip()
    if not raw.isdigit() or not 0 < int(raw) <= MAX_AMOUNT:
        raise _UsageError(f"{label} must be a positive whole number of shillings")
    return int(raw)


def _small_int(raw: str, label: str) -> int:
    raw = raw.strip()
    if not raw.isdigit() or len(raw) > 3:
        raise _UsageError(f"{label} must be a whole number")
    return int(raw)


def _assess_late_command(db: Session) -> int:
    result = rto_service.assess_all(db, trigger="operator", actor_type="operator", actor_id=None)
    print(
        f"checked {result.agreements_checked} agreements, charged {result.fees_charged} fees,"
        f" total TZS {result.fee_total:,}"
    )
    return 0


def _rto_command(db: Session, args: argparse.Namespace) -> int:
    tenant = user_service.get_by_phone(db, normalize_tz_phone(args.tenant_phone))
    if tenant is None:
        raise _UsageError("tenant not found")
    landlord = user_service.get_by_phone(db, normalize_tz_phone(args.landlord_phone))
    if landlord is None:
        raise _UsageError("landlord not found")
    try:
        start = date.fromisoformat(args.start.strip())
    except ValueError:
        raise _UsageError("start must be a date in YYYY-MM-DD form") from None
    agreement = rto_service.create_agreement(
        db,
        tenant=tenant,
        landlord=landlord,
        property_label=args.property,
        purchase_price=_whole_shillings(args.price, "price"),
        monthly_rent=_whole_shillings(args.rent, "rent"),
        start_date=start,
        actor_type="operator",
        actor_id=None,
        grace_days=_small_int(args.grace_days, "grace-days"),
        late_fee_bps=parse_fee_pct(args.late_fee_pct),
        default_after_months=_small_int(args.default_after, "default-after"),
    )
    print(f"agreement {agreement.id} escrow {agreement.escrow_account.code}")
    return 0


def _uuid(raw: str, label: str) -> uuid.UUID:
    try:
        return uuid.UUID(raw.strip())
    except ValueError:
        raise _UsageError(f"{label} must be a uuid") from None


# Refusals carry the API's messages (contracts/api.md); none of them names a phone number.
_CO_BUYER_ERRORS: dict[type[Exception], str] = {
    rto_service.AgreementNotFoundError: "Agreement not found",
    rto_service.AgreementInactiveError: "Agreement is not active",
    rto_service.SamePartyError: "The landlord cannot be a co-buyer",
    rto_service.NotATenantError: "Co-buyer must have the tenant role",
    rto_service.AlreadyCoBuyerError: "Already a co-buyer on an active agreement",
    rto_service.CoBuyerLimitError: (
        f"An agreement can have at most {rto_rules.MAX_CO_BUYERS} co-buyers"
    ),
    rto_service.NotCoBuyerError: "Not a co-buyer of this agreement",
    rto_service.LeadRemovalError: "The lead co-buyer cannot be removed",
    rto_service.ContributedError: "Co-buyer has contributed equity",
}


def _co_buyer_command(db: Session, args: argparse.Namespace) -> int:
    agreement_id = _uuid(args.agreement, "agreement")
    try:
        if args.command == "add-co-buyer":
            person = user_service.get_by_phone(db, normalize_tz_phone(args.phone))
            if person is None:
                raise _UsageError("No user with that phone")
            rto_service.add_co_buyer(
                db, agreement_id=agreement_id, user=person, actor_type="operator", actor_id=None
            )
            verb = "added"
        else:
            rto_service.remove_co_buyer(
                db,
                agreement_id=agreement_id,
                user_id=_uuid(args.user, "user"),
                reason=args.reason,
                actor_type="operator",
                actor_id=None,
            )
            verb = "removed"
    except tuple(_CO_BUYER_ERRORS) as exc:
        return _fail(_CO_BUYER_ERRORS[type(exc)])
    count = rto_service.live_co_buyer_count(db, agreement_id)
    print(f"{verb} co-buyer; agreement {agreement_id} now has {count} co-buyers")
    return 0


# Refusals carry the API's messages (contracts/api.md); none names a phone or destination.
_CHAMA_ERRORS: dict[type[Exception], str] = {
    chama_service.ChamaNotFound: "Chama not found",
    chama_service.DuplicateChamaName: "A Chama with that name already exists",
    chama_service.DuplicateAdmin: "Each admin phone must be a different person",
    chama_service.NotChamaAdmin: "Not an admin of this Chama",
    chama_service.AlreadyAdmin: "Already an admin",
    chama_service.AdminRemovalBlocked: "Removing this admin would make the quorum unreachable",
    chama_service.AlreadyMember: "Already a member",
    chama_service.PayeeNotFound: "Payee not found",
    chama_service.PayeeNotVerified: "Payee is not verified",
    chama_service.PayeeRevoked: "Payee is revoked",
}


def _chama_user(db: Session, raw_phone: str):
    person = user_service.get_by_phone(db, normalize_tz_phone(raw_phone))
    if person is None:
        raise _UsageError("No user with that phone")
    return person


def _chama_command(db: Session, args: argparse.Namespace) -> int:  # noqa: PLR0911
    op = args.chama_command
    actor = {"actor_type": "operator", "actor_id": None}
    try:
        if op == "create":
            admins = [_chama_user(db, phone) for phone in args.admin]
            chama = chama_service.create_chama(
                db,
                name=args.name,
                admins=admins,
                quorum=_small_int(args.quorum, "quorum"),
                **actor,
            )
            print(f"created chama {chama.id} ({chama.quorum} of {len(chama.admins)})")
            return 0
        if op in ("add-admin", "remove-admin"):
            chama_id = _uuid(args.chama, "chama")
            if op == "add-admin":
                chama = chama_service.add_admin(
                    db, chama_id=chama_id, user=_chama_user(db, args.phone), **actor
                )
            else:
                chama = chama_service.remove_admin(
                    db, chama_id=chama_id, user_id=_uuid(args.user, "user"), **actor
                )
            print(f"chama {chama.id} now has {len(chama.admins)} admins (quorum {chama.quorum})")
            return 0
        if op == "add-member":
            _, control = chama_service.add_member(
                db,
                chama_id=_uuid(args.chama, "chama"),
                user=_chama_user(db, args.phone),
                **actor,
            )
            print(f"added member; control number {control.number}")
            return 0
        if op == "add-payee":
            if args.kind not in chama_rules.PAYEE_KINDS:
                raise _UsageError("kind must be land_seller or surveyor")
            payee = chama_service.add_payee(
                db,
                name=args.name,
                kind=args.kind,
                destination_kind=args.destination_kind,
                destination=args.destination,
                **actor,
            )
            print(f"added payee {payee.id} (unverified)")
            return 0
        if op == "verify-payee":
            payee = chama_service.verify_payee(db, payee_id=_uuid(args.payee, "payee"), **actor)
            print(f"payee {payee.id} verified")
            return 0
        if op == "revoke-payee":
            payee, cancelled = chama_service.revoke_payee(
                db, payee_id=_uuid(args.payee, "payee"), reason=args.reason, **actor
            )
            print(f"payee {payee.id} revoked; {cancelled} pending requests cancelled")
            return 0
        if op == "list-requests":
            chama = chama_service.get_chama(db, _uuid(args.chama, "chama"))
            if chama is None:
                raise chama_service.ChamaNotFound
            requests = chama_service.list_requests(db, chama.id, args.status)
            admin_ids = chama_service.live_admin_ids(db, chama.id)
            for r in requests:
                eligible = admin_ids - {r.requested_by_id}
                approvals = sum(
                    1
                    for d in r.decisions
                    if d.decision == "approve" and d.admin_user_id in eligible
                )
                status = chama_service.effective_status(r).value
                print(f"{r.id} {status} TZS {r.amount:,} {approvals}/{chama.quorum} {r.payee.name}")
            if not requests:
                print("no requests")
            return 0
        count = chama_service.expire_requests(db)
        print(f"expired {count} requests")
        return 0
    except tuple(_CHAMA_ERRORS) as exc:
        return _fail(_CHAMA_ERRORS[type(exc)])
    except chama_service.RoleMissing as exc:
        return _fail(exc.message)


def _fail(message: str) -> int:
    print(f"error: {message}", file=sys.stderr)
    return 1


def main(argv: Sequence[str] | None = None, session_factory: SessionFactory | None = None) -> int:
    args = _build_parser().parse_args(argv)
    owns_session = session_factory is None
    if session_factory is None:
        from app.db.session import SessionLocal

        session_factory = SessionLocal

    db = session_factory()
    try:
        if args.command in ("create-account", "post-entry", "reverse-entry"):
            return _ledger_command(db, args)
        if args.command in ("issue-control-number", "simulate-payment"):
            return _payments_command(db, args)
        if args.command == "create-agreement":
            return _rto_command(db, args)
        if args.command == "assess-late":
            return _assess_late_command(db)
        if args.command in ("add-co-buyer", "remove-co-buyer"):
            return _co_buyer_command(db, args)
        if args.command == "chama":
            return _chama_command(db, args)
        if args.command == "create-user":
            name = args.name.strip()
            if not 2 <= len(name) <= 120:
                return _fail("name must be 2-120 characters")
            password = args.password or getpass.getpass("Password: ")
            if not 8 <= len(password) <= 128:
                return _fail("password must be 8-128 characters")
            user = user_service.create_user_by_operator(
                db, full_name=name, phone=args.phone, password=password, roles=args.role
            )
            print(f"created user {user.id} with roles {', '.join(user.roles)}")
            return 0

        user, changed = user_service.grant_role(db, phone=args.phone, role=args.role)
        if changed:
            print(f"granted {args.role} to user {user.id}; roles: {', '.join(user.roles)}")
        else:
            print(f"user {user.id} already has {args.role}; nothing changed")
        return 0
    except ValueError as exc:  # invalid phone, a ledger rule or agreement terms (InvalidTerms)
        return _fail(str(exc))
    except user_service.InvalidRoleError as exc:
        return _fail(f"unknown role: {exc}. Allowed: {', '.join(ALL_ROLES)}")
    except user_service.UserNotFoundError:
        return _fail("no user with that phone number")
    except user_service.DuplicatePhoneError:
        return _fail("phone number already registered")
    except _UsageError as exc:
        return _fail(str(exc))
    except ledger_service.DuplicateAccountCodeError:
        return _fail("account code already exists")
    except ledger_service.IdempotencyConflictError:
        return _fail("reference already used for a different entry")
    except ledger_service.AlreadyReversedError:
        return _fail("entry already reversed")
    except ledger_service.CannotReverseReversalError:
        return _fail("a reversal cannot be reversed")
    except payments_service.NotATenantError:
        return _fail("user is not a tenant")
    except rto_service.SamePartyError:
        return _fail("tenant and landlord must differ")
    except rto_service.NotATenantError:
        return _fail("user is not a tenant")
    except rto_service.NotALandlordError:
        return _fail("user is not a landlord")
    except rto_service.AgreementExistsError:
        return _fail("tenant already has an active agreement")
    except payments_service.SimulatorDisabledError:
        return _fail("payment simulator is disabled (APP_ENV=production?)")
    finally:
        if owns_session:  # injected sessions (tests) are closed by their owner
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
