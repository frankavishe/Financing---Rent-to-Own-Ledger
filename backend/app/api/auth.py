from fastapi import APIRouter, Depends, HTTPException, status
from sqlalchemy.orm import Session

from app.api.deps import get_current_user, require_roles
from app.core.security import create_access_token
from app.db.session import get_db
from app.domain.roles import Role
from app.models.user import User
from app.schemas.auth import LoginIn, RegisterIn, TokenOut, UserOut
from app.services import users as user_service

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/register", response_model=UserOut, status_code=status.HTTP_201_CREATED)
def register(body: RegisterIn, db: Session = Depends(get_db)) -> User:
    try:
        return user_service.register_user(
            db,
            full_name=body.full_name,
            phone_e164=body.phone,
            password=body.password,
            role=body.role,
        )
    except user_service.DuplicatePhoneError:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT, detail="Phone number already registered"
        ) from None


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)) -> TokenOut:
    user = user_service.authenticate(db, phone=body.phone, password=body.password)
    if user is None:
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Invalid phone number or password",
        )
    token, expires_in = create_access_token(user.id)
    return TokenOut(access_token=token, expires_in=expires_in)


@router.get("/me", response_model=UserOut)
def me(user: User = Depends(get_current_user)) -> User:
    return user


@router.get("/admin-check")
def admin_check(_: User = Depends(require_roles(Role.PLATFORM_ADMIN))) -> dict[str, bool]:
    """Minimal platform_admin-only endpoint proving role-based access control."""
    return {"ok": True}
