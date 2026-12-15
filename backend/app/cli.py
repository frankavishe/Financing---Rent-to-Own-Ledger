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

When --password is omitted the password is prompted for (not echoed).
Output never includes phone numbers or passwords.
"""

import argparse
import getpass
import sys
from collections.abc import Callable, Sequence

from sqlalchemy.orm import Session

from app.domain.ledger import AccountType, Line, Side
from app.domain.phone import normalize_tz_phone
from app.domain.roles import ALL_ROLES
from app.services import ledger as ledger_service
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
    except ValueError as exc:  # invalid phone, or a ledger rule (LedgerRuleError)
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
    finally:
        if owns_session:  # injected sessions (tests) are closed by their owner
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
