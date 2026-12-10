from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.api.v1 import (
    auth,
    bank_transactions,
    dashboard,
    detection,
    health,
    imports,
    invoices,
    parties,
    payments,
)
from app.core.config import get_settings
from app.core.security import signing_key


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    signing_key()  # fail at startup, not at the first login, if JWT_SECRET is missing
    yield


app = FastAPI(title="Financial Eye API", version="0.1.0", lifespan=lifespan)

app.add_middleware(
    CORSMiddleware,
    allow_origins=get_settings().cors_origin_list,
    allow_methods=["*"],
    allow_headers=["Authorization", "Content-Type"],
    expose_headers=["Content-Disposition"],  # lets the page read a download's file name
)

app.include_router(health.router, prefix="/api/v1")
app.include_router(auth.router, prefix="/api/v1")
app.include_router(parties.router, prefix="/api/v1")
app.include_router(imports.router, prefix="/api/v1")
app.include_router(invoices.router, prefix="/api/v1")
app.include_router(payments.router, prefix="/api/v1")
app.include_router(bank_transactions.router, prefix="/api/v1")
app.include_router(dashboard.router, prefix="/api/v1")
app.include_router(detection.router, prefix="/api/v1")
