"""What the API says when something goes wrong.

A response never carries a stack trace, SQL or the value a client sent. Validation errors keep
the field and the reason (the page shows them next to the field) but not the input: a request
that failed on its password field must not be answered with the password. Anything unexpected is
logged in full on the server and answered with a plain message and a request id the user can
quote.
"""

import logging

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DataError

from app.core.middleware import SECURITY_HEADERS

log = logging.getLogger("app.errors")


def request_id_of(request: Request) -> str | None:
    return request.scope.get("request_id")


async def validation_error(_: Request, error: RequestValidationError) -> JSONResponse:
    problems = [
        {"type": item.get("type"), "loc": item.get("loc"), "msg": item.get("msg")}
        for item in error.errors()
    ]
    return JSONResponse(status_code=422, content={"detail": problems})


async def data_error(request: Request, error: DataError) -> JSONResponse:
    """A number too large for the database, text with a NUL byte, and the like: the client's
    fault, not a server fault. The detail is logged, not returned."""
    log.warning(
        "rejected value on %s %s: %s", request.method, request.url.path, type(error.orig).__name__
    )
    return JSONResponse(
        status_code=422,
        content={"detail": "A value is out of range or has characters that are not allowed"},
    )


async def unexpected_error(request: Request, error: Exception) -> JSONResponse:
    request_id = request_id_of(request)
    log.error(
        "unhandled error on %s %s (request %s)",
        request.method,
        request.url.path,
        request_id,
        exc_info=error,
    )
    # this response is made by the outermost layer, so the headers are added here
    headers = {name.decode(): value.decode() for name, value in SECURITY_HEADERS.items()}
    if request_id:
        headers["x-request-id"] = request_id
    return JSONResponse(
        status_code=500,
        content={"detail": "Something went wrong on the server", "request_id": request_id},
        headers=headers,
    )


def install(app: FastAPI) -> None:
    app.add_exception_handler(RequestValidationError, validation_error)
    app.add_exception_handler(DataError, data_error)
    app.add_exception_handler(Exception, unexpected_error)
