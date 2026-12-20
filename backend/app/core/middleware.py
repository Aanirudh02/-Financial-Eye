"""Request id, access log, security headers and a cap on the size of a request body.

Written as plain ASGI (not BaseHTTPMiddleware) so a response is never buffered.

Body size: an ordinary request may carry 1 MiB of JSON. The two upload routes (an import file,
a case attachment) may carry a little over their 5 MiB file limit for the form around it. A
request that declares more is refused with 413 before anything is read; one that does not
declare its size (chunked) is cut off while being read. The file limits themselves are checked
again where the file is handled.

Logs carry the method, the path (never the query string, which can hold what someone searched
for), the status, the time taken and the user id when the request was signed in. Never a body,
a token or a password.
"""

import json
import logging
import re
import time
from uuid import uuid4

from starlette.types import ASGIApp, Message, Receive, Scope, Send

log = logging.getLogger("app.access")

DEFAULT_BODY_LIMIT = 1024 * 1024
UPLOAD_BODY_LIMIT = 6 * 1024 * 1024
_UPLOADS = re.compile(r"^/api/v1/(imports/[^/]+|alerts/\d+/attachments)$")
_DOCS = ("/docs", "/redoc", "/openapi.json", "/docs/oauth2-redirect")

SECURITY_HEADERS = {
    b"x-content-type-options": b"nosniff",
    b"x-frame-options": b"DENY",
    b"referrer-policy": b"no-referrer",
    b"cache-control": b"no-store",
    # the API answers with data, never with a page that loads anything
    b"content-security-policy": b"default-src 'none'; frame-ancestors 'none'",
}
HSTS = b"max-age=31536000; includeSubDomains"


class BodyTooLarge(Exception):
    pass


def body_limit(method: str, path: str) -> int:
    return UPLOAD_BODY_LIMIT if method == "POST" and _UPLOADS.match(path) else DEFAULT_BODY_LIMIT


class HardeningMiddleware:
    def __init__(self, app: ASGIApp, hsts: bool = False):
        self.app = app
        self.hsts = hsts

    async def __call__(self, scope: Scope, receive: Receive, send: Send) -> None:
        if scope["type"] != "http":
            await self.app(scope, receive, send)
            return
        started = time.perf_counter()
        request_id = uuid4().hex[:12]
        scope["request_id"] = request_id
        method, path = scope["method"], scope["path"]
        limit = body_limit(method, path)
        status = 500
        responded = False

        def length_header() -> int | None:
            for name, value in scope["headers"]:
                if name == b"content-length":
                    return int(value) if value.isdigit() else -1
            return None

        async def limited_receive() -> Message:
            nonlocal received
            message = await receive()
            if message["type"] == "http.request":
                received += len(message.get("body", b""))
                if received > limit:
                    raise BodyTooLarge
            return message

        async def wrapped_send(message: Message) -> None:
            nonlocal status, responded
            if message["type"] == "http.response.start":
                responded = True
                status = message["status"]
                headers = list(message.get("headers", []))
                present = {name.lower() for name, _ in headers}
                headers.append((b"x-request-id", request_id.encode()))
                docs = path in _DOCS
                for name, value in SECURITY_HEADERS.items():
                    if name not in present and not (docs and name == b"content-security-policy"):
                        headers.append((name, value))
                if self.hsts:
                    headers.append((b"strict-transport-security", HSTS))
                message = {**message, "headers": headers}
            await send(message)

        received = 0
        declared = length_header()
        try:
            if declared is not None and (declared < 0 or declared > limit):
                await self._refuse(wrapped_send, f"The request is larger than {limit // 1024} KiB")
            else:
                await self.app(scope, limited_receive, wrapped_send)
        except BodyTooLarge:
            if not responded:
                await self._refuse(wrapped_send, f"The request is larger than {limit // 1024} KiB")
        finally:
            took = (time.perf_counter() - started) * 1000
            user = scope.get("state", {}).get("user_id")
            level = logging.DEBUG if path.startswith("/api/v1/health") else logging.INFO
            log.log(
                level,
                "%s %s %s %.0fms user=%s request=%s",
                method, path, status, took, user if user is not None else "-", request_id,
            )  # fmt: skip

    @staticmethod
    async def _refuse(send: Send, detail: str) -> None:
        body = json.dumps({"detail": detail}).encode()
        await send(
            {
                "type": "http.response.start",
                "status": 413,
                "headers": [
                    (b"content-type", b"application/json"),
                    (b"content-length", str(len(body)).encode()),
                    (b"connection", b"close"),
                ],
            }
        )
        await send({"type": "http.response.body", "body": body})
