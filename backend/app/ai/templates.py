"""Texts built without AI, in the same shape as the model's: the fallback when there is no key, the
model is unavailable, or its text fails validation twice. They use only the evidence pack, so they
pass the same checks (tests make sure of that for every signal type).
"""

from datetime import date
from decimal import Decimal, InvalidOperation

from app.ai.evidence import Pack

# what a reviewer should look at for each signal (docs/ML_PIPELINE.md lists the rules)
CHECK_HINTS = {
    "DUP_INVOICE_EXACT": "Compare it with the earlier invoice; if it is the same bill entered "
    "twice, cancel the copy.",
    "DUP_INVOICE_NEAR": "Check whether the same goods or services were billed twice under "
    "different numbers.",
    "DUP_PAYMENT_REF": "Check the bank statement: one transfer should not be recorded as two "
    "payments.",
    "DUP_PAYMENT_NEAR": "Check whether the party was paid twice for the same thing.",
    "AMOUNT_OUTLIER": "Check the order or contract behind this amount.",
    "FREQ_BURST": "Check why so many invoices were raised for this party in a short time.",
    "NEW_PARTY_LARGE": "Check that the new party is genuine (tax ID, bank details, contact) and "
    "the order is real.",
    "DISCOUNT_UNUSUAL": "Check who approved the discount and why.",
    "PRICE_VARIATION": "Check the unit price against the price list or the quote.",
    "NEAR_APPROVAL_LIMIT": "Check whether a larger purchase was split to stay under the "
    "approval limit, and who approved each part.",
    "SUPPLIER_PRICE_HIGH": "Compare the price with the quotes and prices of other suppliers "
    "for the same item.",
    "RELATED_PARTY": "Check whether the two parties are connected, and whether the dealings "
    "were at arm's length and approved.",
    "BEHAVIOUR_SHIFT": "Ask the account owner what changed for this party, and check the "
    "recent invoices or payments against orders.",
    "PAYMENT_BURST": "Check why so many payments were made in a short time, and whether "
    "each one has an invoice behind it.",
    "PURCHASE_UNUSUAL": "Check that the item or quantity was ordered, and received.",
    "ML_ANOMALY": "No single rule explains it; look at the amount, timing and party together.",
    "STAT_OUTLIER": "Check the order behind this figure and why it differs from the usual.",
}
SCORE_CAVEAT = "The score sets the order of review; it is not the chance of fraud."
STATUS_NAMES = {
    "open": "open", "in_review": "in review", "resolved": "resolved",
    "false_alarm": "a false alarm",
}  # fmt: skip
OUTCOME_NAMES = {
    "duplicate_entry": "a duplicate entry",
    "pricing_error": "a pricing error",
    "suspected_fraud": "suspected fraud",
    "other_issue": "another issue",
}


def money(value) -> str:
    try:
        return f"₹{Decimal(str(value)):,.2f}"
    except InvalidOperation:
        return str(value)


def day(value: str | None) -> str:
    if not value:
        return "an unknown date"
    d = date.fromisoformat(value[:10])
    return f"{d.day} {d:%b %Y}"


def _sentence(text: str) -> str:
    text = text.strip()
    return text if text.endswith((".", "!", "?")) else text + "."


def _opening(data: dict) -> str:
    record, flag = data["record"], data["flag"]
    level = flag["risk_level"].capitalize()
    if record is None:
        return f"This flagged record scored {flag['risk_score']} ({level})"
    side = "from" if record["kind"] in ("purchase invoice", "payment received") else "to"
    party = record["party"]
    return (
        f"{record['ref_code']} is a {record['kind']} {side} {party['name']} ({party['code']}) "
        f"for {money(record['amount'])}, dated {day(record['date'])}. "
        f"It scored {flag['risk_score']} ({level})"
    )


def _signal_points(data: dict, limit: int) -> list[dict]:
    own = [data["record"]["ref_code"]] if data["record"] else []
    points = []
    for signal in data["signals"][:limit]:
        evidence = signal.get("evidence") or {}
        related = [c for c in evidence.get("related", []) if isinstance(c, str)]
        text = _sentence(signal["message"])
        if signal["code"] == "ML_ANOMALY" and evidence.get("percentile") is not None:
            text += (
                f" Its anomaly score is at the {evidence['percentile']} percentile of "
                "comparable records."
            )
        points.append({"text": text, "cites": own + related})
    return points


def explanation(pack: Pack) -> dict:
    data = pack.data
    signals = data["signals"]
    summary = _opening(data)
    summary += f" mainly because: {_sentence(signals[0]['message'])}" if signals else "."
    points = _signal_points(data, 5)
    hints = list(dict.fromkeys(CHECK_HINTS[s["code"]] for s in signals if s["code"] in CHECK_HINTS))
    points += [{"text": f"What to check: {hint}", "cites": []} for hint in hints]
    related = [r["ref_code"] for r in data["related_records"]]
    if related and len(points) < 8:
        points.append({"text": "Related records: " + ", ".join(related) + ".", "cites": related})
    return {"summary": summary, "points": points[:8], "caveats": [SCORE_CAVEAT]}


def report(pack: Pack) -> dict:
    data = pack.data
    flag = data["flag"]
    signals = data["signals"]
    summary = _opening(data)
    summary += f" mainly because: {_sentence(signals[0]['message'])}" if signals else "."
    status = f" The case is {STATUS_NAMES[flag['review_status']]}"
    if flag["outcome"]:
        status = f" The case was resolved as {OUTCOME_NAMES[flag['outcome']]}"
    summary += status + "."
    points = _signal_points(data, 4)
    notes, history = data.get("notes", []), data.get("history", [])
    if notes:
        last = notes[-1]
        text = f"Reviewers added {len(notes)} note(s); the latest is from {day(last['date'])}"
        # quoted whole or not at all: the validator recognises a note only as written
        text += f" and reads: {last['note']}" if len(last["note"]) <= 300 else "."
        points.append({"text": text, "cites": []})
    if history:
        points.append({
            "text": f"The case history has {len(history)} event(s), the latest on "
            f"{day(history[-1]['date'])}: {_sentence(history[-1]['event'])}",
            "cites": [],
        })  # fmt: skip
    if data.get("attachments"):
        points.append({"text": f"{len(data['attachments'])} file(s) are attached to the case.",
                       "cites": []})  # fmt: skip
    return {"summary": summary, "points": points[:8], "caveats": [SCORE_CAVEAT]}


def _scalars(result: dict, limit: int = 8) -> str:
    parts = []
    for key, value in result.items():
        if isinstance(value, str | int | float) and not isinstance(value, bool):
            parts.append(f"{key.replace('_', ' ')} {value}")
        if len(parts) == limit:
            break
    return "; ".join(parts)


def answer(pack: Pack) -> dict:
    """No AI text could be checked: show what the tools looked up, nothing more."""
    looked_up = pack.data.get("tool_results", [])
    points = []
    for item in looked_up[:8]:
        result = item.get("result") or {}
        detail = _scalars(result) if isinstance(result, dict) else ""
        text = f"Looked up {item['tool'].replace('_', ' ')}" + (f": {detail}" if detail else ".")
        points.append({"text": text[:480], "cites": []})
    summary = (
        "The AI answer could not be checked, so it is not shown. "
        "These are the figures it looked up."
        if points
        else "The AI answer could not be checked, so it is not shown. Try asking in other words."
    )
    return {"summary": summary, "points": points, "caveats": []}


BUILDERS = {"explanation": explanation, "report": report, "answer": answer}


def build(pack: Pack) -> dict:
    return BUILDERS[pack.kind](pack)
