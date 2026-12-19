"""No hindsight: nothing said about a record may depend on later records. Also the 36-month
histories the evaluation runs on, and that the evaluation sees the same books as the app."""

from dataclasses import replace

import pandas as pd
import pytest
from sqlalchemy.orm import Session

from app.ml import rules
from app.ml.anomaly import group_scores, groups
from app.ml.frames import Frames, as_of, load
from app.ml.history import keys_of_month, replay_month
from app.ml.params import DetectionParams, ModelParams, RuleParams
from app.models import Company
from scripts.evaluation_data import Truth, frames_of
from scripts.generate_data import Dataset, generate
from tests.detection_data import import_generated
from tests.test_detection import day, invoice_frame


@pytest.fixture(scope="module")
def medium() -> tuple[Frames, Truth]:
    return frames_of(generate(42, size="medium"))


def described(found) -> set[tuple]:
    return {(s.entity_type, s.entity_id, s.code, s.points, s.message) for s in found.signals}


def test_a_month_is_judged_the_same_whatever_happens_later(medium):
    """The leak test: cut the books off after the month, or add rubbish after it. The month's
    signals, features and model scores stay exactly the same."""
    frames, _ = medium
    params = DetectionParams()
    month = frames.invoices["invoice_date"].max().to_period("M") - 4
    keys, full = replay_month(frames, params, month)
    assert len(keys) > 20

    cut = as_of(frames, month.end_time.normalize() + pd.Timedelta(days=7))
    changed = Frames(
        frames.invoices.copy(), frames.items.copy(), frames.payments.copy(), frames.parties,
        frames.approval_limits,
    )  # fmt: skip
    late = month.end_time + pd.Timedelta(days=8)
    later = changed.invoices["invoice_date"] > late
    assert later.any()
    changed.invoices.loc[later, ["total", "subtotal"]] *= 100
    changed.invoices.loc[later, "total_paise"] *= 100
    changed.items.loc[changed.items["invoice_date"] > late, "unit_price"] *= 100

    for other in (cut, changed):
        other_keys, found = replay_month(other, params, month)
        assert other_keys == keys
        assert described(found) == described(full)
        assert found.percentile == full.percentile
        assert found.features == full.features
        assert {k: found.stat[k] for k in found.stat} == full.stat


def test_the_forest_learns_only_from_earlier_records(medium):
    """Changing the scored month changes neither the model nor the other records' scores."""
    frames, _ = medium
    month = frames.invoices["invoice_date"].max().to_period("M") - 2
    start = month.start_time
    group = groups(frames)[0]
    raw, _ = group_scores(group, "isolation_forest", ModelParams(), start)
    new = (group.dates >= start).to_numpy()
    assert new.any()
    features = group.features.copy()
    features.loc[new, "log_amount"] = 50.0
    other, _ = group_scores(
        replace(group, features=features), "isolation_forest", ModelParams(), start
    )
    assert (raw[~new] == other[~new]).all()
    assert (raw[new] != other[new]).any()


def test_as_of_hides_later_settlements_and_parties(medium):
    frames, _ = medium
    end = frames.invoices["invoice_date"].min() + pd.Timedelta(days=60)
    view = as_of(frames, end)
    assert view.invoices["invoice_date"].max() <= end
    assert view.items["invoice_date"].max() <= end
    assert view.payments["payment_date"].max() <= end
    assert view.invoices["settled_date"].dropna().max() <= end
    assert len(view.parties) < len(frames.parties)
    assert len(frames.invoices) > len(view.invoices)  # the original is untouched


def test_a_new_party_is_compared_only_with_earlier_invoices():
    """A leak until Phase 8: the percentile was taken over all invoices, later ones too."""
    usual = [{"party_id": 2, "party_code": "C2", "invoice_date": day(5 * i), "total": 1000.0 + i}
             for i in range(30)]  # fmt: skip
    first = {"party_id": 1, "invoice_date": day(160), "total": 5000.0}
    later = [{"party_id": 2, "party_code": "C2", "invoice_date": day(170 + i), "total": 90_000.0}
             for i in range(60)]  # fmt: skip

    def flagged(rows: list[dict]) -> list[int]:
        found = rules.new_party_large(invoice_frame(rows), RuleParams())
        return [s.entity_id for s in found]

    assert flagged([*usual, first]) == [31]
    assert 31 in flagged([*usual, first, *later])
    # with fewer than 20 earlier invoices there is nothing to compare with
    assert flagged([*usual[11:], first]) == []


def test_a_months_keys_are_its_own_records(medium):
    frames, _ = medium
    month = frames.invoices["invoice_date"].max().to_period("M") - 4
    keys = keys_of_month(frames, month)
    dates = frames.invoices.set_index("id")["invoice_date"]
    assert all(dates[i].to_period("M") == month for kind, i in keys if kind == "invoice")


# ---------- 36 months ----------


@pytest.fixture(scope="module")
def long_history() -> Dataset:
    return generate(42, size="medium", months=36)


def test_a_long_history_spreads_the_planted_problems(long_history: Dataset):
    dates = [inv.invoice_date for inv in long_history.invoices]
    span = (max(dates).year - min(dates).year) * 12 + max(dates).month - min(dates).month + 1
    assert 35 <= span <= 37
    first = pd.Timestamp(min(dates)).to_period("M")
    months = {
        (pd.Timestamp(getattr(label.record, "invoice_date", None)
                      or label.record.payment_date).to_period("M") - first).n + 1
        for label in long_history.labels
    }  # fmt: skip
    for window in (range(1, 25), range(25, 31), range(31, 37)):
        assert months & set(window), f"nothing planted in months {window}"


def test_a_long_history_is_reproducible(long_history: Dataset):
    again = generate(42, size="medium", months=36)
    assert [i.invoice_number for i in again.invoices] == [
        i.invoice_number for i in long_history.invoices
    ]
    assert len(generate(42, size="medium").invoices) < len(again.invoices)


def test_the_evaluation_sees_the_same_books_as_the_app(
    client, headers_for, db: Session, company: Company, tmp_path, medium
):
    """The frames built in memory equal those loaded after importing the same files."""
    import_generated(client, headers_for("analyst"), 42, tmp_path, "medium", headers_for("admin"))
    stored, built = load(db, company.id), medium[0]

    def rows(frame: pd.DataFrame, columns: list[str], order: list[str]) -> pd.DataFrame:
        out = frame[columns].copy()
        for column in out.select_dtypes("datetime"):
            out[column] = out[column].astype("datetime64[ns]")
        return out.sort_values(order).reset_index(drop=True)

    for name, columns in (
        ("invoices", ["party_code", "invoice_type", "number_key", "invoice_date", "due_date",
                      "total", "total_paise", "discount_pct", "settled_date"]),
        ("payments", ["party_code", "direction", "reference_key", "payment_date", "amount",
                      "amount_paise", "method"]),
        ("items", ["invoice_type", "item_key", "invoice_date", "unit_price", "quantity"]),
        ("parties", ["code", "party_type", "name_key", "tax_id_key", "email_key", "phone_key"]),
    ):  # fmt: skip
        mine, theirs = getattr(built, name), getattr(stored, name)
        order = [c for c in columns if c != "settled_date"]
        pd.testing.assert_frame_equal(
            rows(mine, columns, order), rows(theirs, columns, order), check_dtype=False
        )
    assert stored.approval_limits == built.approval_limits
