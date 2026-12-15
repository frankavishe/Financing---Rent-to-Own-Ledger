"""User account operations. Every state change writes an audit row in the same transaction."""

from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.core.security import hash_password, verify_password
from app.domain.phone import normalize_tz_phone
from app.domain.roles import ALL_ROLES, SELF_SERVICE_ROLES
from app.models.user import User
from app.services.audit import record_audit


class DuplicatePhoneError(Exception):
    pass


class UserNotFoundError(Exception):
    pass


class InvalidRoleError(Exception):
    pass


def get_by_phone(db: Session, phone_e164: str) -> User | None:
    return db.scalars(select(User).where(User.phone_e164 == phone_e164)).one_or_none()


def _insert_user(db: Session, *, full_name: str, phone_e164: str, password: str, roles: list[str]):
    user = User(
        full_name=full_name,
        phone_e164=phone_e164,
        password_hash=hash_password(password),
        roles=roles,
    )
    try:
        with db.begin_nested():  # savepoint, so a duplicate doesn't poison the session
            db.add(user)
            db.flush()
    except IntegrityError as exc:
        raise DuplicatePhoneError from exc
    return user


def register_user(
    db: Session, *, full_name: str, phone_e164: str, password: str, role: str
) -> User:
    """Self-service registration (one self-service role)."""
    if role not in SELF_SERVICE_ROLES:
        raise InvalidRoleError(role)
    user = _insert_user(
        db, full_name=full_name, phone_e164=phone_e164, password=password, roles=[role]
    )
    record_audit(
        db,
        actor_type="user",
        actor_id=user.id,
        action="user.registered",
        entity_type="user",
        entity_id=str(user.id),
        details={"roles": [role], "source": "self"},
    )
    db.commit()
    db.refresh(user)
    return user


def authenticate(db: Session, *, phone: str, password: str) -> User | None:
    """Return the active user for these credentials, else None (no reason is revealed)."""
    try:
        phone_e164 = normalize_tz_phone(phone)
    except ValueError:
        verify_password(password, None)
        return None
    user = get_by_phone(db, phone_e164)
    if user is None:
        verify_password(password, None)
        return None
    if not verify_password(password, user.password_hash) or not user.is_active:
        return None
    return user


def _validate_roles(roles: list[str]) -> list[str]:
    unknown = [r for r in roles if r not in ALL_ROLES]
    if unknown or not roles:
        raise InvalidRoleError(", ".join(unknown) or "no role given")
    return sorted(set(roles), key=ALL_ROLES.index)


def create_user_by_operator(
    db: Session, *, full_name: str, phone: str, password: str, roles: list[str]
) -> User:
    """Operator-created account; may hold any role, including elevated ones."""
    phone_e164 = normalize_tz_phone(phone)
    clean_roles = _validate_roles(roles)
    user = _insert_user(
        db, full_name=full_name, phone_e164=phone_e164, password=password, roles=clean_roles
    )
    record_audit(
        db,
        actor_type="operator",
        actor_id=None,
        action="user.created_by_operator",
        entity_type="user",
        entity_id=str(user.id),
        details={"roles": clean_roles, "source": "operator"},
    )
    db.commit()
    db.refresh(user)
    return user


def grant_role(db: Session, *, phone: str, role: str) -> tuple[User, bool]:
    """Add a role to an existing user. Returns (user, changed). No audit row if unchanged."""
    _validate_roles([role])
    user = get_by_phone(db, normalize_tz_phone(phone))
    if user is None:
        raise UserNotFoundError
    if role in user.roles:
        return user, False
    user.roles = _validate_roles([*user.roles, role])
    record_audit(
        db,
        actor_type="operator",
        actor_id=None,
        action="user.role_granted",
        entity_type="user",
        entity_id=str(user.id),
        details={"role": role},
    )
    db.commit()
    db.refresh(user)
    return user, True
