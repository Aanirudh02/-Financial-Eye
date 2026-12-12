"""The engine, sessions, and the company scope that row-level security reads.

`scope_session` records which companies a session may see. Every transaction the session begins
then runs `set_config('app.company_ids', ..., true)`, which lasts only for that transaction, so a
pooled connection never carries one request's companies into the next. A session with no scope
sees no company rows at all.
"""

from collections.abc import Iterable, Iterator

from sqlalchemy import create_engine, event, text
from sqlalchemy.orm import Session, sessionmaker

from app.core.config import get_settings

engine = create_engine(
    get_settings().database_url,
    pool_pre_ping=True,
    # prepare_threshold=None keeps psycopg compatible with Neon's pooled connections
    connect_args={"connect_timeout": 10, "prepare_threshold": None},
)
SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)

COMPANY_SCOPE = "company_ids"
_SET_SCOPE = text("SELECT set_config('app.company_ids', :ids, true)")


def _scope_literal(company_ids: Iterable[int] | None) -> str:
    ids = sorted({int(i) for i in company_ids or ()})
    return "{" + ",".join(map(str, ids)) + "}" if ids else ""


@event.listens_for(Session, "after_begin")
def _apply_company_scope(session: Session, _transaction, connection) -> None:
    connection.execute(_SET_SCOPE, {"ids": _scope_literal(session.info.get(COMPANY_SCOPE))})


def scope_session(session: Session, company_ids: Iterable[int]) -> None:
    """Let this session see the given companies, from now and in every later transaction."""
    session.info[COMPANY_SCOPE] = sorted({int(i) for i in company_ids})
    session.execute(_SET_SCOPE, {"ids": _scope_literal(session.info[COMPANY_SCOPE])})


def widen_scope(session: Session, company_id: int) -> None:
    """Add one company to what the session may see (used right after creating a company)."""
    scope_session(session, [*session.info.get(COMPANY_SCOPE, []), company_id])


def get_db() -> Iterator[Session]:
    with SessionLocal() as session:
        yield session
