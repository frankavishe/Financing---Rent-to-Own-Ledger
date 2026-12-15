"""Operator commands.

Usage (from backend/):
    uv run python -m app.cli create-user --phone 0754000111 --name "Ops Admin" \
        --role platform_admin [--role lender] [--password ...]
    uv run python -m app.cli grant-role --phone 0754000111 --role chama_admin

When --password is omitted the password is prompted for (not echoed).
Output never includes phone numbers or passwords.
"""

import argparse
import getpass
import sys
from collections.abc import Callable, Sequence

from sqlalchemy.orm import Session

from app.domain.roles import ALL_ROLES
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
    return parser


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
    except ValueError as exc:  # invalid phone
        return _fail(str(exc))
    except user_service.InvalidRoleError as exc:
        return _fail(f"unknown role: {exc}. Allowed: {', '.join(ALL_ROLES)}")
    except user_service.UserNotFoundError:
        return _fail("no user with that phone number")
    except user_service.DuplicatePhoneError:
        return _fail("phone number already registered")
    finally:
        if owns_session:  # injected sessions (tests) are closed by their owner
            db.close()


if __name__ == "__main__":
    raise SystemExit(main())
