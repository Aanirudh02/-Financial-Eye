"""Row-level security: the database itself keeps companies apart, even if a query forgets to.

These queries deliberately have no company filter. Tests connect as the app role, like the API.
"""

from datetime import date
from decimal import Decimal

import pytest
from sqlalchemy import func, select, text
from sqlalchemy.exc import DBAPIError, IntegrityError
from sqlalchemy.orm import Session

from app.db.roles import bypasses_isolation
from app.db.session import scope_session
from app.models import ForecastPoint, ForecastRun, Invoice, MlModel, Party
from tests.conftest import new_company


def party(company_id: int, code: str) -> Party:
    return Party(company_id=company_id, party_type="customer", code=code, name=code,
                 name_normalized=code.lower())  # fmt: skip


@pytest.fixture
def companies(db: Session):
    a, b = new_company(db, "A"), new_company(db, "B")
    scope_session(db, [a.id, b.id])
    db.add_all([party(a.id, "C1"), party(a.id, "C2"), party(b.id, "C1")])
    db.flush()
    return a, b


def test_tests_run_as_a_role_that_cannot_bypass_isolation(db: Session):
    assert not bypasses_isolation(db.connection())


def test_unfiltered_queries_see_only_the_scoped_company(db: Session, companies):
    a, b = companies
    count = select(func.count()).select_from(Party)
    scope_session(db, [a.id])
    assert db.scalar(count) == 2
    assert set(db.scalars(select(Party.company_id))) == {a.id}
    scope_session(db, [b.id])
    assert db.scalar(count) == 1
    scope_session(db, [a.id, b.id])  # the consolidated view's scope
    assert db.scalar(count) == 3
    scope_session(db, [])
    assert db.scalar(count) == 0  # no company chosen: nothing at all


def test_the_scope_survives_a_commit(db: Session, companies):
    a, _ = companies
    scope_session(db, [a.id])
    db.commit()  # a new transaction begins; the scope is applied again
    assert db.scalar(select(func.count()).select_from(Party)) == 2
    assert db.scalar(text("SELECT current_setting('app.company_ids')")) == f"{{{a.id}}}"


def test_rows_of_another_company_cannot_be_written(db: Session, companies):
    a, b = companies
    scope_session(db, [a.id])
    with pytest.raises(DBAPIError, match="row-level security"), db.begin_nested():
        db.add(party(b.id, "SNEAKY"))
        db.flush()
    # an UPDATE cannot reach B's rows either: they are invisible
    updated = db.execute(text("UPDATE parties SET name = 'x' WHERE code = 'C1'")).rowcount
    assert updated == 1


def test_links_cannot_cross_companies(db: Session, companies):
    """Composite foreign keys: an invoice of A cannot point to a party of B."""
    a, b = companies
    scope_session(db, [a.id, b.id])
    b_party = db.scalar(select(Party).where(Party.company_id == b.id))
    invoice = Invoice(
        company_id=a.id, invoice_type="sales", party_id=b_party.id, invoice_number="X",
        invoice_number_normalized="x", invoice_date=date(2026, 1, 1),
        due_date=date(2026, 1, 31), subtotal=Decimal(1), discount_amount=Decimal(0),
        tax_amount=Decimal(0), total=Decimal(1),
    )  # fmt: skip
    with pytest.raises(IntegrityError, match="fk_invoices_company_id_parties"), db.begin_nested():
        db.add(invoice)
        db.flush()


def model(company_id: int, version: int = 1, status: str = "candidate") -> MlModel:
    return MlModel(company_id=company_id, kind="aggregator", version=version, status=status,
                   params={}, features=[], metrics={}, code_version="x")  # fmt: skip


def test_model_versions_are_kept_apart_and_cannot_be_rewritten(db: Session, companies):
    a, b = companies
    scope_session(db, [a.id, b.id])
    db.add_all([model(a.id, status="active"), model(b.id, status="active")])
    db.flush()

    scope_session(db, [a.id])
    assert set(db.scalars(select(MlModel.company_id))) == {a.id}
    with pytest.raises(DBAPIError, match="row-level security"), db.begin_nested():
        db.add(model(b.id, version=2))
        db.flush()
    # an unfiltered switch reaches only A's version
    assert db.execute(text("UPDATE ml_models SET status = 'retired'")).rowcount == 1
    for statement in ("UPDATE ml_models SET params = '{}'", "DELETE FROM ml_models"):
        with pytest.raises(DBAPIError, match="permission denied"), db.begin_nested():
            db.execute(text(statement))
    db.add_all([model(a.id, version=2, status="active"), model(a.id, version=3, status="active")])
    with pytest.raises(IntegrityError, match="uq_ml_models_one_active"), db.begin_nested():
        db.flush()


def test_forecasts_are_company_scoped_and_append_only(db: Session, companies):
    a, b = companies
    scope_session(db, [a.id, b.id])
    runs = {}
    for company in (a, b):
        run = ForecastRun(
            company_id=company.id, as_of=date(2026, 7, 15), horizon_months=6, history_months=18,
            method_by_series={}, backtest={}, details={},
        )  # fmt: skip
        db.add(run)
        db.flush()
        db.add(ForecastPoint(company_id=company.id, run_id=run.id, series="sales",
                             month=date(2026, 7, 1), predicted=Decimal(10), low=Decimal(5),
                             high=Decimal(20)))  # fmt: skip
        runs[company.id] = run
    db.flush()

    scope_session(db, [a.id])
    assert set(db.scalars(select(ForecastRun.company_id))) == {a.id}
    assert set(db.scalars(select(ForecastPoint.company_id))) == {a.id}
    with pytest.raises(DBAPIError, match="row-level security"), db.begin_nested():
        db.add(ForecastRun(company_id=b.id, as_of=date(2026, 7, 15), horizon_months=6,
                           history_months=18, method_by_series={}, backtest={},
                           details={}))  # fmt: skip
        db.flush()
    # a stored forecast cannot be rewritten or removed
    for statement in (
        "UPDATE forecast_points SET predicted = 1",
        "DELETE FROM forecast_points",
        "UPDATE forecast_runs SET backtest = '{}'",
        "DELETE FROM forecast_runs",
    ):
        with pytest.raises(DBAPIError, match="permission denied"), db.begin_nested():
            db.execute(text(statement))
    # a point must hold its own prediction in its range, on the first day of a month
    with pytest.raises(IntegrityError, match="range_holds_prediction"), db.begin_nested():
        db.add(ForecastPoint(company_id=a.id, run_id=runs[a.id].id, series="cash_in",
                             month=date(2026, 7, 1), predicted=Decimal(10), low=Decimal(11),
                             high=Decimal(20)))  # fmt: skip
        db.flush()
    with pytest.raises(IntegrityError, match="month_is_first_day"), db.begin_nested():
        db.add(ForecastPoint(company_id=a.id, run_id=runs[a.id].id, series="cash_out",
                             month=date(2026, 7, 9), predicted=Decimal(10), low=Decimal(5),
                             high=Decimal(20)))  # fmt: skip
        db.flush()
