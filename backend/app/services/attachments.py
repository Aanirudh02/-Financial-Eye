"""Files kept with a case: what is accepted, and how names are made safe.

A file is accepted only if its extension is allowed and its first bytes agree with it, so a script
renamed to .pdf is refused. The type the client sends is ignored: the stored type comes from what
the file turned out to be, and downloads are never served as that type (see the API).
"""

import hashlib
import re
from dataclasses import dataclass
from pathlib import PurePosixPath, PureWindowsPath

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Alert, AlertAttachment

MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_COMPANY_BYTES = 100 * 1024 * 1024
MAX_NAME_LENGTH = 120

# kind -> (extensions, stored content type)
KINDS = {
    "pdf": ({".pdf"}, "application/pdf"),
    "png": ({".png"}, "image/png"),
    "jpeg": ({".jpg", ".jpeg"}, "image/jpeg"),
    "csv": ({".csv"}, "text/csv"),
}
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_BAD_CSV_BYTES = re.compile(rb"[\x00-\x08\x0b\x0c\x0e-\x1f]")


class AttachmentError(Exception):
    """The file is refused; the message says why (HTTP 422, or 413 when too large)."""

    def __init__(self, message: str, too_large: bool = False):
        super().__init__(message)
        self.too_large = too_large


@dataclass(frozen=True)
class Checked:
    file_name: str
    content_type: str
    size_bytes: int
    sha256: str


def safe_name(raw: str | None) -> str:
    """The file's own name without any folder, control characters or excess length."""
    name = PureWindowsPath(PurePosixPath(raw or "").name).name  # either kind of separator
    name = _CONTROL.sub("", name).strip().strip(".")
    if len(name) > MAX_NAME_LENGTH:
        stem, dot, extension = name.rpartition(".")
        keep = MAX_NAME_LENGTH - len(extension) - 1
        name = f"{stem[:keep]}.{extension}" if dot and keep > 0 else name[:MAX_NAME_LENGTH]
    return name or "file"


def _kind_of(name: str, content: bytes) -> str | None:
    extension = PurePosixPath(name.lower()).suffix
    kind = next((k for k, (extensions, _) in KINDS.items() if extension in extensions), None)
    if kind is None:
        return None
    if kind == "pdf":
        ok = content.startswith(b"%PDF-")
    elif kind == "png":
        ok = content.startswith(b"\x89PNG\r\n\x1a\n")
    elif kind == "jpeg":
        ok = content.startswith(b"\xff\xd8\xff")
    else:  # csv: text, no binary control bytes
        ok = _BAD_CSV_BYTES.search(content) is None
    return kind if ok else None


def check(db: Session, company_id: int, raw_name: str | None, content: bytes) -> Checked:
    name = safe_name(raw_name)
    if not content:
        raise AttachmentError("The file is empty")
    if len(content) > MAX_FILE_BYTES:
        raise AttachmentError("The file is larger than 5 MB", too_large=True)
    kind = _kind_of(name, content)
    if kind is None:
        raise AttachmentError(
            "Only PDF, PNG, JPEG and CSV files are accepted, "
            "and the file must be what its name says"
        )
    used = db.scalar(
        select(func.coalesce(func.sum(AlertAttachment.size_bytes), 0)).where(
            AlertAttachment.company_id == company_id
        )
    )
    if used + len(content) > MAX_COMPANY_BYTES:
        raise AttachmentError("This company has used its 100 MB of attachment storage")
    return Checked(
        file_name=name,
        content_type=KINDS[kind][1],
        size_bytes=len(content),
        sha256=hashlib.sha256(content).hexdigest(),
    )


def store(
    db: Session, alert: Alert, user_id: int, raw_name: str | None, content: bytes
) -> AlertAttachment:
    checked = check(db, alert.company_id, raw_name, content)
    attachment = AlertAttachment(
        company_id=alert.company_id,
        alert_id=alert.id,
        file_name=checked.file_name,
        content_type=checked.content_type,
        size_bytes=checked.size_bytes,
        sha256=checked.sha256,
        data=content,
        uploaded_by=user_id,
    )
    db.add(attachment)
    db.flush()
    return attachment
