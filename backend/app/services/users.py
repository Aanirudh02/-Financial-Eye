from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.security import hash_password
from app.models import User

MIN_PASSWORD_LENGTH = 12


def normalize_email(email: str) -> str:
    return email.strip().lower()


def find_by_email(db: Session, email: str) -> User | None:
    return db.scalar(select(User).where(User.email == normalize_email(email)))


def set_password(user: User, password: str) -> None:
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"password must be at least {MIN_PASSWORD_LENGTH} characters")
    user.password_hash = hash_password(password)


def create_user(db: Session, email: str, password: str, is_superuser: bool = False) -> User:
    """A user with no company yet; roles are given per company (services.companies)."""
    user = User(email=normalize_email(email), is_superuser=is_superuser)
    set_password(user, password)
    db.add(user)
    db.flush()
    return user
