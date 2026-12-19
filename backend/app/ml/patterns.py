"""Advanced transaction patterns (Phase 8). Six more rules, each with the evidence behind it.

NEAR_APPROVAL_LIMIT   amounts just below a limit the company set
SUPPLIER_PRICE_HIGH   a supplier charges much more than other suppliers for the same item
RELATED_PARTY         parties that share details, or one the company declared related
BEHAVIOUR_SHIFT       a party's recent invoice size or payment delay against its own history
PAYMENT_BURST         many payments to or from one party in a short window
PURCHASE_UNUSUAL      a supplier bills an item it never billed before, or a far larger quantity

Like the other rules these use only what was stored: related-party detection sees contact details
and names, never ownership or bank accounts (docs/ML_PIPELINE.md).
"""

from collections.abc import Callable, Iterator
from difflib import SequenceMatcher

import numpy as np
import pandas as pd

from app.ml.frames import Frames
from app.ml.params import POINTS, RuleParams
from app.ml.signals import Signal, money
from app.ml.stats import ROBUST_Z, bursts, day, robust_z

DAY = np.timedelta64(1, "D")


def _party_word(kind: str) -> str:
    return "customer" if kind in ("sales", "in", "customer") else "supplier"


# ---------- NEAR_APPROVAL_LIMIT ----------


def near_approval_limit(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """A total or payment just below an approval limit; stronger when the same party (or the
    same user) keeps landing there, which is how a large purchase gets split to avoid approval."""
    limits = frames.approval_limits
    if not limits:
        return
    window = pd.Timedelta(days=params.approval_repeat_days)
    sources = [
        ("invoice", frames.invoices, "invoice_type", "invoice_date", "total", "total_paise"),
        ("payment", frames.payments, "direction", "payment_date", "amount", "amount_paise"),
    ]
    for entity, frame, kind_column, date_column, amount_column, paise_column in sources:
        if frame.empty:
            continue
        for kind, limit in limits.items():
            limit_paise = round(limit * 100)
            of_kind = frame[frame[kind_column] == kind]
            near = of_kind[
                (of_kind[paise_column] >= limit_paise * (1 - params.approval_margin))
                & (of_kind[paise_column] < limit_paise)
            ]
            for row in near.itertuples():
                when = getattr(row, date_column)
                amount = getattr(row, amount_column)
                close = near[(near[date_column] - when).abs() <= window]
                same_party = close[close["party_id"] == row.party_id]
                same_user = 0
                creator = getattr(row, "created_by", pd.NA)
                if not pd.isna(creator):
                    same_user = int((close["created_by"] == creator).fillna(False).sum())
                repeated = (
                    len(same_party) >= params.approval_repeat_count
                    or same_user >= params.approval_creator_count
                )
                below = 100 * (1 - amount / limit)
                text = f"{money(amount)} is {below:.1f}% below the {money(limit)} approval limit"
                if len(same_party) > 1:
                    text += (
                        f"; {len(same_party)} records from this "
                        f"{_party_word(kind)} sit just below it within "
                        f"{params.approval_repeat_days} days"
                    )
                elif same_user >= params.approval_creator_count:
                    text += f"; {same_user} such records were entered by the same user"
                others = [ref for ref in same_party["ref_code"] if ref != row.ref_code]
                yield Signal(
                    entity, int(row.id), "NEAR_APPROVAL_LIMIT", "rule",
                    POINTS["NEAR_APPROVAL_LIMIT_REPEATED" if repeated else "NEAR_APPROVAL_LIMIT"],
                    text,
                    {"amount": amount, "limit": limit, "percent_below": round(below, 2),
                     "near_limit_from_party": int(len(same_party)),
                     "near_limit_by_user": same_user, "related": others[:5]},
                )  # fmt: skip


# ---------- SUPPLIER_PRICE_HIGH ----------


def supplier_price_high(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """A purchase line priced well above what other suppliers charged for the same item around
    the same time. PRICE_VARIATION compares a supplier with itself, so a supplier that always
    charges more is only caught here."""
    items = frames.items
    if items.empty:
        return
    purchases = items[items["invoice_type"] == "purchase"]
    window = np.timedelta64(params.supplier_price_window_days, "D")
    worst: dict[int, dict] = {}
    for _, group in purchases.groupby("item_key", sort=False):
        if group["party_id"].nunique() < params.supplier_price_min_others + 1:
            continue
        prices = group["unit_price"].to_numpy()
        dates = group["invoice_date"].to_numpy()
        suppliers = group["party_id"].to_numpy()
        for i, row in enumerate(group.itertuples()):
            others = (suppliers != suppliers[i]) & (np.abs(dates - dates[i]) <= window)
            if (
                others.sum() < params.supplier_price_min_lines
                or len(set(suppliers[others])) < params.supplier_price_min_others
            ):
                continue
            median = float(np.median(prices[others]))
            if median <= 0:
                continue
            excess = row.unit_price / median - 1
            if excess <= params.supplier_price_excess:
                continue
            best = worst.get(row.invoice_id)
            if best is None or excess > best["excess"]:
                worst[row.invoice_id] = {
                    "excess": excess, "item": row.description, "price": row.unit_price,
                    "median": median, "lines": int(others.sum()),
                    "suppliers": len(set(suppliers[others])),
                }  # fmt: skip
    for invoice_id, line in worst.items():
        yield Signal(
            "invoice", int(invoice_id), "SUPPLIER_PRICE_HIGH", "rule",
            POINTS["SUPPLIER_PRICE_HIGH"],
            f"'{line['item']}' at {money(line['price'])} is {line['excess']:.0%} above what "
            f"{line['suppliers']} other suppliers charged within "
            f"{params.supplier_price_window_days} days (median {money(line['median'])})",
            {"item": line["item"], "unit_price": line["price"],
             "other_suppliers_median": round(line["median"], 2),
             "excess_pct": round(100 * line["excess"], 1),
             "other_suppliers": line["suppliers"], "other_lines": line["lines"],
             "window_days": params.supplier_price_window_days},
        )  # fmt: skip


# ---------- RELATED_PARTY ----------

# words that say what kind of company it is, not which one
LEGAL_WORDS = {
    "pvt", "private", "ltd", "limited", "llp", "co", "company", "and", "enterprises", "traders",
    "inc", "corp", "the", "firm",
}  # fmt: skip
SHARED_LABEL = {"tax_id": "tax id", "email": "e-mail address", "phone": "phone number",
                "name": "a very similar name"}  # fmt: skip
SHARED_POINTS = {"tax_id": "RELATED_PARTY_TAX_ID", "email": "RELATED_PARTY_CONTACT",
                 "phone": "RELATED_PARTY_CONTACT", "name": "RELATED_PARTY_NAME"}  # fmt: skip


def core_name(name_key: str) -> str:
    return " ".join(word for word in name_key.split() if word not in LEGAL_WORDS)


def _may_be_related(a_type: str, b_type: str) -> bool:
    """A customer and a supplier, or two suppliers. Two customers sharing a phone say nothing
    about buying and selling to ourselves."""
    return not (a_type == "customer" and b_type == "customer")


def related_party_pairs(parties: pd.DataFrame, params: RuleParams) -> dict[tuple[int, int], list]:
    """(party id, party id) with the smaller id first -> what the two share."""
    types = dict(zip(parties["id"], parties["party_type"], strict=True))
    shared: dict[tuple[int, int], list[str]] = {}

    def add(a: int, b: int, kind: str) -> None:
        if _may_be_related(types[a], types[b]):
            shared.setdefault((min(a, b), max(a, b)), []).append(kind)

    for column, kind in (("tax_id_key", "tax_id"), ("email_key", "email"), ("phone_key", "phone")):
        for _, group in parties[parties[column].notna()].groupby(column):
            ids = [int(i) for i in group["id"]]
            for i, a in enumerate(ids):
                for b in ids[i + 1 :]:
                    add(a, b, kind)

    cores = {int(row.id): core_name(row.name_key) for row in parties.itertuples()}
    buckets: dict[str, list[int]] = {}
    for party_id, core in cores.items():
        if len(core) >= params.related_min_name_length:
            buckets.setdefault(core.split()[0], []).append(party_id)
    for ids in buckets.values():
        for i, a in enumerate(ids):
            for b in ids[i + 1 :]:
                ratio = SequenceMatcher(None, cores[a], cores[b]).ratio()
                if ratio >= params.related_name_similarity:
                    add(a, b, "name")
    return shared


def related_parties(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """Parties that share a tax id, e-mail, phone or a near-identical name (flagged on each
    party's first record, so the finding stays on one record for good), and records of parties
    the company declared related (those above the median of their type)."""
    parties = frames.parties
    if parties.empty:
        return
    records = parties.set_index("id")
    first: dict[int, tuple[str, int]] = {}
    for entity, frame in (("payment", frames.payments), ("invoice", frames.invoices)):
        if not frame.empty:
            for party_id, record_id in frame.drop_duplicates("party_id")[
                ["party_id", "id"]
            ].itertuples(index=False):
                first[int(party_id)] = (entity, int(record_id))  # invoices overwrite payments

    partners: dict[int, list[tuple[int, list[str]]]] = {}
    for (a, b), kinds in related_party_pairs(parties, params).items():
        partners.setdefault(a, []).append((b, kinds))
        partners.setdefault(b, []).append((a, kinds))

    flagged: set[tuple[str, int]] = set()
    for party_id, others in partners.items():
        if party_id not in first:
            continue
        entity, record_id = first[party_id]
        kinds = {kind for _, shared in others for kind in shared}
        strongest = next(k for k in ("tax_id", "email", "phone", "name") if k in kinds)
        code = SHARED_POINTS[strongest]
        other_id, shared = max(others, key=lambda o: ("tax_id" in o[1], len(o[1])))
        other = records.loc[other_id]
        text = (
            f"Shares {' and '.join(SHARED_LABEL[k] for k in dict.fromkeys(shared))} with "
            f"{other.party_type} {other.code} ({other['name']})"
        )
        if len(others) > 1:
            text += f" and {len(others) - 1} more"
        mine = records.loc[party_id]
        flagged.add((entity, record_id))
        yield Signal(
            entity, record_id, "RELATED_PARTY", "rule", POINTS[code], text,
            {"party_code": mine.code,
             "related_parties": [
                 {"code": records.loc[o].code, "name": records.loc[o]["name"],
                  "type": records.loc[o].party_type, "shared": list(dict.fromkeys(s))}
                 for o, s in others[:5]
             ]},
        )  # fmt: skip

    declared = records[records["is_related"].astype(bool)]
    invoices = frames.invoices
    if declared.empty or invoices.empty:
        return
    medians = invoices.groupby("invoice_type")["total"].median()
    for row in invoices[invoices["party_id"].isin(declared.index)].itertuples():
        if row.total <= medians[row.invoice_type] or ("invoice", int(row.id)) in flagged:
            continue
        party = declared.loc[row.party_id]
        note = f": {party.related_note}" if party.related_note else ""
        yield Signal(
            "invoice", int(row.id), "RELATED_PARTY", "rule", POINTS["RELATED_PARTY_DECLARED"],
            f"{party.party_type.capitalize()} {party.code} is declared a related party{note}; "
            f"total {money(row.total)} is above the usual {row.invoice_type} invoice",
            {"party_code": party.code, "declared": True, "note": party.related_note,
             "total": row.total, "median_total": round(float(medians[row.invoice_type]), 2)},
        )  # fmt: skip


# ---------- BEHAVIOUR_SHIFT ----------


def _sustained(flags: list[bool], limit: int) -> list[bool]:
    """Keeps only the first `limit` of each unbroken run of True: a lasting change is news on
    its first records, not on every later one."""
    kept, run = [], 0
    for flag in flags:
        run = run + 1 if flag else 0
        kept.append(flag and run <= limit)
    return kept


def _size_shifts(group: pd.DataFrame, params: RuleParams) -> Iterator[Signal]:
    dates = group["invoice_date"].to_numpy()
    totals = group["total"].to_numpy()
    window = np.timedelta64(params.shift_window_days, "D")
    found: list[dict | None] = []
    for k in range(len(group)):
        start = dates[k] - window
        recent = totals[(dates > start) & (np.arange(len(group)) <= k)]
        history = totals[dates <= start]
        found.append(None)
        if (
            len(recent) < params.shift_min_recent
            or len(history) < params.shift_min_history
            or (start - dates[0]) / DAY < params.shift_min_history_days
        ):
            continue
        usual = float(np.median(history))
        now = float(np.median(recent))
        if usual <= 0 or now <= 0:
            continue
        ratio = now / usual
        spread = max(float(np.median(np.abs(history - usual))), 0.05 * usual)
        z = ROBUST_Z * (now - usual) / (spread / np.sqrt(len(recent)))
        # only a rise: smaller invoices are as likely a quiet season as a problem
        halfway = (1 + params.shift_size_ratio) / 2  # this record must itself be halfway up
        if (
            ratio >= params.shift_size_ratio
            and totals[k] / usual >= halfway
            and z >= params.shift_size_z
        ):
            found[k] = {
                "kind": "size", "recent": now, "usual": usual, "ratio": ratio,
                "recent_count": int(len(recent)), "history_count": int(len(history)),
            }  # fmt: skip
    for k, keep in enumerate(_sustained([f is not None for f in found], params.shift_max_flags)):
        if not keep:
            continue
        row, info = group.iloc[k], found[k]
        party = _party_word(row.invoice_type)
        yield Signal(
            "invoice", int(row.id), "BEHAVIOUR_SHIFT", "rule", POINTS["BEHAVIOUR_SHIFT"],
            f"Invoice size has shifted: this {party}'s last {info['recent_count']} invoices "
            f"(within {params.shift_window_days} days) have a median of {money(info['recent'])}, "
            f"{info['ratio']:.1f} times its usual {money(info['usual'])}",
            {"kind": "size", "recent_median": round(info["recent"], 2),
             "usual_median": round(info["usual"], 2), "ratio": round(info["ratio"], 2),
             "recent_count": info["recent_count"], "history_count": info["history_count"],
             "window_days": params.shift_window_days},
        )  # fmt: skip


def _delay_text(days: float) -> str:
    """'3 days after the due date', '1 day before the due date'."""
    count = round(abs(days))
    unit = "day" if count == 1 else "days"
    return f"{count} {unit} {'after' if days > 0 else 'before'} the due date"


def _delay_shifts(group: pd.DataFrame, params: RuleParams) -> Iterator[Signal]:
    if "settled_date" not in group:
        return
    settled = group[group["settled_date"].notna()]
    if len(settled) < params.shift_min_history + params.shift_min_recent:
        return
    dates = settled["invoice_date"].to_numpy()
    delays = ((settled["settled_date"] - settled["due_date"]) / pd.Timedelta(days=1)).to_numpy()
    window = np.timedelta64(params.shift_delay_window_days, "D")
    found: list[dict | None] = []
    for k in range(len(settled)):
        start = dates[k] - window
        recent = delays[(dates > start) & (np.arange(len(settled)) <= k)]
        history = delays[dates <= start]
        found.append(None)
        if (
            len(recent) < params.shift_min_recent
            or len(history) < params.shift_min_history
            or (start - dates[0]) / DAY < params.shift_min_history_days
        ):
            continue
        usual = float(np.median(history))
        now = float(np.median(recent))
        spread = max(float(np.median(np.abs(history - usual))), 7.0)
        z = ROBUST_Z * (now - usual) / (spread / np.sqrt(len(recent)))
        if (
            now - usual >= params.shift_delay_days
            and delays[k] >= usual + (now - usual) / 2
            and z >= params.shift_delay_z
        ):
            found[k] = {"recent": now, "usual": usual, "recent_count": int(len(recent)),
                        "history_count": int(len(history))}  # fmt: skip
    for k, keep in enumerate(_sustained([f is not None for f in found], params.shift_max_flags)):
        if not keep:
            continue
        row, info = settled.iloc[k], found[k]
        yield Signal(
            "invoice", int(row.id), "BEHAVIOUR_SHIFT", "rule", POINTS["BEHAVIOUR_SHIFT"],
            f"Payment has slowed: this {_party_word(row.invoice_type)}'s last "
            f"{info['recent_count']} settled invoices were paid a median of "
            f"{_delay_text(info['recent'])}, against {_delay_text(info['usual'])} earlier",
            {"kind": "delay", "recent_median_days": round(info["recent"], 1),
             "usual_median_days": round(info["usual"], 1),
             "recent_count": info["recent_count"], "history_count": info["history_count"],
             "window_days": params.shift_delay_window_days},
        )  # fmt: skip


def behaviour_shifts(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """A party's recent invoice size, or how late it pays, against its own earlier history
    (at least six invoices over at least six months)."""
    invoices = frames.invoices
    if invoices.empty:
        return
    for _, group in invoices.groupby(["party_id", "invoice_type"], sort=False):
        if len(group) < params.shift_min_history + params.shift_min_recent:
            continue
        yield from _size_shifts(group, params)
        yield from _delay_shifts(group, params)


# ---------- PAYMENT_BURST ----------


def payment_bursts(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """Many payments to or from one party inside a short window, far above its usual rate: the
    payment-side twin of FREQ_BURST."""
    payments = frames.payments
    if payments.empty:
        return
    for _, group in payments.groupby(["party_id", "direction"], sort=False):
        if len(group) < params.payment_burst_min_history + params.payment_burst_min_count:
            continue
        in_burst, usual = bursts(
            group["payment_date"], params.payment_burst_window_days,
            params.payment_burst_min_count, params.payment_burst_rate_multiple,
            params.payment_burst_min_history, params.payment_burst_max_chance,
        )  # fmt: skip
        rows = group.reset_index(drop=True)
        for k, (count, first) in in_burst.items():
            row = rows.iloc[k]
            word = "to" if row.direction == "out" else "from"
            yield Signal(
                "payment", int(row.id), "PAYMENT_BURST", "rule", POINTS["PAYMENT_BURST"],
                f"{count} payments {word} this party within {params.payment_burst_window_days} "
                f"days of {day(first)}; usually about {usual:.1f}",
                {"count": count, "usual_per_window": round(usual, 2),
                 "window_start": day(first)},
            )  # fmt: skip


# ---------- PURCHASE_UNUSUAL ----------


def purchase_unusual(frames: Frames, params: RuleParams) -> Iterator[Signal]:
    """A supplier bills an item it never billed before (once it has a long history), or a
    quantity far above what that supplier usually bills for the item."""
    items = frames.items
    if items.empty:
        return
    purchases = items[items["invoice_type"] == "purchase"]
    reasons: dict[int, list[dict]] = {}
    for _, supplier in purchases.groupby("party_id", sort=False):
        dates = supplier["invoice_date"].to_numpy()
        invoice_ids = supplier["invoice_id"].to_numpy()
        keys = supplier["item_key"].to_numpy()
        quantities = supplier["quantity"].to_numpy()
        for i, row in enumerate(supplier.itertuples()):
            earlier = dates < dates[i]
            earlier_invoices = len(set(invoice_ids[earlier]))
            long_enough = (
                earlier_invoices >= params.unusual_min_invoices
                and (dates[i] - dates[0]) / DAY >= params.unusual_min_days
            )
            if long_enough and not (earlier & (keys == keys[i])).any():
                reasons.setdefault(row.invoice_id, []).append({
                    "kind": "new_item", "item": row.description,
                    "earlier_invoices": earlier_invoices,
                })  # fmt: skip
            history = quantities[earlier & (keys == keys[i])]
            if len(history) >= params.unusual_qty_min_history:
                z, median, _ = robust_z(row.quantity, history)
                ratio = row.quantity / median if median > 0 else float("inf")
                if ratio >= params.unusual_qty_ratio and (z is None or z >= params.unusual_qty_z):
                    reasons.setdefault(row.invoice_id, []).append({
                        "kind": "quantity", "item": row.description, "quantity": row.quantity,
                        "usual_quantity": median, "history_count": int(len(history)),
                    })  # fmt: skip
    for invoice_id, found in reasons.items():
        texts = []
        for reason in found:
            if reason["kind"] == "new_item":
                texts.append(
                    f"'{reason['item']}' was never billed by this supplier in its "
                    f"{reason['earlier_invoices']} earlier invoices"
                )
            else:
                texts.append(
                    f"'{reason['item']}' quantity {reason['quantity']:g} is "
                    f"{reason['quantity'] / reason['usual_quantity']:.1f} times its usual "
                    f"{reason['usual_quantity']:g}"
                )
        yield Signal(
            "invoice",
            int(invoice_id),
            "PURCHASE_UNUSUAL",
            "rule",
            POINTS["PURCHASE_UNUSUAL"],
            "; ".join(texts),
            {"reasons": found},
        )


PATTERNS: list[Callable[[Frames, RuleParams], Iterator[Signal]]] = [
    near_approval_limit,
    supplier_price_high,
    related_parties,
    behaviour_shifts,
    payment_bursts,
    purchase_unusual,
]
