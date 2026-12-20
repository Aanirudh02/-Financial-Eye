import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import (
    alerts,
    assistant,
    auth,
    bank_transactions,
    companies,
    dashboard,
    detection,
    forecast,
    health,
    imports,
    invoices,
    parties,
    payments,
    reports,
    settings,
)
from app.core.config import get_settings
from app.core.security import signing_key
from app.db.roles import bypasses_isolation
from app.db.session import engine

log = logging.getLogger(__name__)


def _warn_if_isolation_is_off() -> None:
    try:
        with engine.connect() as connection:
            if bypasses_isolation(connection):
                log.warning(
                    "DATABASE_URL connects as a superuser or the table owner, so the database "
                    "does not enforce company isolation. Use the app role (see README)."
                )
    except Exception:  # the database may still be starting; /health/db reports it
        log.warning("could not check the database role at startup")


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    signing_key()  # fail at startup, not at the first login, if JWT_SECRET is missing
    _warn_if_isolation_is_off()
    yield


app = FastAPI(title="Financial Eye API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["*"],
    # X-Company-Id: the company each request works in (app/api/deps.py)
    allow_headers=["Authorization", "Content-Type", "X-Company-Id"],
    expose_headers=["Content-Disposition"],  # lets the page read a download's file name
)

app.include_router(health.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(companies.me_router, prefix="/api/v1")
app.include_router(companies.router, prefix="/api/v1")
app.include_router(parties.router, prefix="/api/v1")
app.include_router(settings.router, prefix="/api/v1")
app.include_router(imports.router, prefix="/api/v1")
app.include_router(invoices.router, prefix="/api/v1")
app.include_router(payments.router, prefix="/api/v1")
app.include_router(bank_transactions.router, prefix="/api/v1")
app.include_router(dashboard.router, prefix="/api/v1")
app.include_router(detection.router, prefix="/api/v1")
app.include_router(alerts.router, prefix="/api/v1")
app.include_router(assistant.router, prefix="/api/v1")
app.include_router(forecast.router, prefix="/api/v1")
app.include_router(reports.router, prefix="/api/v1")
