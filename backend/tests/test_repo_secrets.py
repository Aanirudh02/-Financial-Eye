"""The repository is public: no key, secret or real password may be committed.

Scans every tracked file (not the ignored `.env`). The only passwords allowed are the public
development defaults that docker-compose.yml and .env.example already document.
"""

import re
import shutil
import subprocess

import pytest

from app.core.config import REPO_ROOT

PATTERNS = {
    "Google API key": re.compile(r"AIza[0-9A-Za-z_\-]{35}"),
    "private key": re.compile(r"-----BEGIN (?:RSA |EC |OPENSSH |DSA |)PRIVATE KEY-----"),
    "AWS key id": re.compile(r"AKIA[0-9A-Z]{16}"),
    "GitHub token": re.compile(r"gh[pousr]_[0-9A-Za-z]{36,}"),
    "Slack token": re.compile(r"xox[abprs]-[0-9A-Za-z\-]{10,}"),
    "API key (sk-...)": re.compile(r"\bsk-[0-9A-Za-z]{32,}"),
    "bearer token in text": re.compile(r"Bearer\s+eyJ[0-9A-Za-z_\-]{20,}\.[0-9A-Za-z_\-]{20,}"),
}
# settings that must stay empty in anything committed
MUST_BE_EMPTY = re.compile(r"^[ \t]*(JWT_SECRET|LLM_API_KEY)[ \t]*=[ \t]*([^\s#]+)", re.MULTILINE)
PUBLIC_DEFAULT_PASSWORDS = {"financial_eye_app_local", "financial_eye_local"}
URL_PASSWORD = re.compile(r"postgres(?:ql)?(?:\+\w+)?://[^:/\s]+:([^@\s/]+)@")
TEXT_SUFFIXES = {
    ".py", ".md", ".txt", ".yml", ".yaml", ".toml", ".ini", ".json", ".ts", ".vue", ".js",
    ".html", ".css", ".example", ".csv", ".cfg", "",
}  # fmt: skip


def tracked_files() -> list[str]:
    if shutil.which("git") is None or not (REPO_ROOT / ".git").exists():
        pytest.skip("not a git checkout")
    out = subprocess.run(
        ["git", "-C", str(REPO_ROOT), "ls-files", "-z"], capture_output=True, check=True
    ).stdout
    return [name for name in out.decode("utf-8").split("\0") if name]


def read(name: str) -> str | None:
    path = REPO_ROOT / name
    if path.suffix.lower() not in TEXT_SUFFIXES or not path.is_file():
        return None
    if path.stat().st_size > 2_000_000:
        return None
    try:
        return path.read_text(encoding="utf-8")
    except UnicodeDecodeError:
        return None


def test_no_environment_file_is_tracked():
    bad = [n for n in tracked_files() if re.search(r"(^|/)\.env(\.|$)", n) and "example" not in n]
    assert bad == []


def test_no_key_or_token_is_committed():
    found = []
    for name in tracked_files():
        text = read(name)
        if text is None:
            continue
        for label, pattern in PATTERNS.items():
            if pattern.search(text):
                found.append((name, label))
    assert found == []


def test_secret_settings_are_empty_in_committed_files():
    found = []
    for name in tracked_files():
        text = read(name)
        if text and name != "backend/tests/test_repo_secrets.py":
            found += [(name, m.group(1)) for m in MUST_BE_EMPTY.finditer(text)]
    assert found == []


def test_only_the_public_development_passwords_appear_in_database_urls():
    found = []
    for name in tracked_files():
        text = read(name)
        if text is None:
            continue
        for match in URL_PASSWORD.finditer(text):
            password = match.group(1)
            if password not in PUBLIC_DEFAULT_PASSWORDS and not re.fullmatch(
                r"[A-Za-z0-9_\-]*(local|example|password|secret|x+)[A-Za-z0-9_\-]*|\{.*\}|\$.*",
                password,
                re.IGNORECASE,
            ):
                found.append((name, "a database URL with a password that is not a known default"))
    assert found == []


def test_generated_data_stays_out_of_git():
    assert not [n for n in tracked_files() if n.startswith("data/generated/")]
    assert not [n for n in tracked_files() if n.startswith("data/private/")]
