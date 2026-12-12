from fastapi import APIRouter, HTTPException, Request, status

from app.api.deps import CurrentUser, DbSession, member_companies
from app.core.ratelimit import login_limiter
from app.core.security import create_access_token, verify_password
from app.schemas.auth import LoginRequest, TokenResponse, UserOut
from app.schemas.company import MyCompany
from app.services.users import find_by_email

router = APIRouter(prefix="/auth", tags=["auth"])


@router.post("/login")
def login(body: LoginRequest, request: Request, db: DbSession) -> TokenResponse:
    client = request.client.host if request.client else "unknown"
    wait = login_limiter.retry_after(client, body.email)
    if wait:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail=f"Too many failed sign-in attempts. Try again in {-(-wait // 60)} minute(s).",
            headers={"Retry-After": str(wait)},
        )
    user = find_by_email(db, body.email)
    # one message for every failure, so the response does not reveal which emails exist
    valid = verify_password(body.password, user.password_hash if user else None)
    if user is None or not valid or not user.is_active:
        login_limiter.failed(client, body.email)
        raise HTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED, detail="Incorrect email or password"
        )
    login_limiter.succeeded(client, body.email)
    token, expires_in = create_access_token(user.id)
    return TokenResponse(access_token=token, expires_in=expires_in)


@router.get("/me")
def me(user: CurrentUser, db: DbSession) -> UserOut:
    """The signed-in user and the companies they belong to, with their role in each."""
    return UserOut(
        id=user.id,
        email=user.email,
        is_superuser=user.is_superuser,
        companies=[
            MyCompany(id=c.id, code=c.code, name=c.name, role=role)
            for c, role in member_companies(user, db)
        ],
    )
