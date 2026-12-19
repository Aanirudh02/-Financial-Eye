"""The validator: every AI text passes these checks before anyone sees it.

| Check     | Rule |
|-----------|------|
| shape     | JSON {"summary", "points": [{"text", "cites"}], "caveats"}; limits; no links/markup |
| citations | every reference code mentioned or cited is in the evidence pack |
| numbers   | every amount, percentage, count and date matches a value in the pack (rounding ok) |
| claims    | no statement of fraud; "suspected fraud" only when the case was resolved that way |
| coverage  | the summary speaks to the strongest signal (explanations and reports) |

Text that came from records (party names, item names, invoice numbers, notes) is removed before
the numbers, claims and citation checks: a supplier called "Fraud Busters 2000" is data, not a
claim and not a number the model made up.
"""

import json
import re
from dataclasses import dataclass, field
from datetime import date
from typing import Any

from app.ai.evidence import DATA_TEXT_KEYS, Pack

REF_PATTERN = re.compile(r"\b(?:SI|PI|PM|BT)-\d{4,}\b")

MAX_SUMMARY = 700
MAX_POINTS = 8
MAX_POINT = 500
MAX_CITES = 10
MAX_CAVEATS = 4
MAX_CAVEAT = 300
MAX_TOTAL = 4000

_LINK = re.compile(r"https?://|\bwww\.|\]\(", re.IGNORECASE)
_MARKUP = re.compile(r"<\s*/?\s*[a-zA-Z!][^>]*>|\*\*|__|`|^\s{0,3}#{1,6}\s|\|\s*---", re.MULTILINE)

_MONTHS = {
    m: i + 1
    for i, m in enumerate(
        ["jan", "feb", "mar", "apr", "may", "jun", "jul", "aug", "sep", "oct", "nov", "dec"]
    )
}
_MONTH = (
    r"(jan(?:uary)?|feb(?:ruary)?|mar(?:ch)?|apr(?:il)?|may|june?|july?|aug(?:ust)?"
    r"|sep(?:t(?:ember)?)?|oct(?:ober)?|nov(?:ember)?|dec(?:ember)?)\b\.?"
)
_ISO_DATE = re.compile(r"\b(\d{4})-(\d{2})-(\d{2})\b")
_DAY_MONTH_YEAR = re.compile(rf"\b(\d{{1,2}})(?:st|nd|rd|th)?\s+{_MONTH},?\s+(\d{{4}})\b", re.I)
_MONTH_DAY_YEAR = re.compile(rf"\b{_MONTH}\s+(\d{{1,2}})(?:st|nd|rd|th)?,?\s+(\d{{4}})\b", re.I)
_MONTH_YEAR = re.compile(rf"\b{_MONTH},?\s+(\d{{4}})\b", re.I)
# 1,234.50  ₹1,23,456  12.5%  -3 ; not part of a word ("Q3", "2nd") or of a code
_NUMBER = re.compile(
    r"(?<![\w.,-])[-−]?(?:₹|Rs\.?|INR)?\s?(\d{1,3}(?:,\d{2,3})+|\d+)(\.\d+)?(\s?%)?(?![\w])"
)

_STRONG_CLAIMS = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b(?:is|was|are|were|be|been|being|constitutes?)\s+(?:a\s+|an\s+|clearly\s+|definitely\s+"
        r"|certainly\s+|obviously\s+|plainly\s+)?(?:fraud|fraudulent|theft|embezzlement)\b",
        r"\bfraud\s+(?:is\s+|was\s+|has\s+been\s+|had\s+been\s+)?(?:confirmed|proven|proved|"
        r"established|detected|committed|occurred|took\s+place)\b",
        r"\b(?:confirmed|proven|definite|clear|obvious|actual|deliberate)\s+fraud\b",
        r"\bcommitt?(?:ed|ing)\s+fraud\b",
        r"\b(?:stole|stolen|steal|steals|stealing|embezzl\w*|theft|thief|thieves|fraudsters?|"
        r"guilty|criminal|crook)\b",
    )
]
_FRAUD_WORD = re.compile(r"\bfraud\w*", re.IGNORECASE)
_NEGATION = re.compile(
    r"\b(?:not|no|nothing|never|without|nor|cannot|isn't|doesn't|don't|aren't|can't|neither)\b",
    re.IGNORECASE,
)
_SENTENCE = re.compile(r"[^.!?\n]+[.!?]?")

# words that show the summary speaks to the strongest signal
COVERAGE_WORDS = {
    "DUP_INVOICE_EXACT": ("duplicate", "same", "twice", "again", "copy", "repeat"),
    "DUP_INVOICE_NEAR": ("duplicate", "same", "twice", "again", "copy", "repeat", "similar"),
    "DUP_PAYMENT_REF": ("duplicate", "same", "twice", "again", "copy", "repeat"),
    "DUP_PAYMENT_NEAR": ("duplicate", "same", "twice", "again", "copy", "repeat", "similar"),
    "AMOUNT_OUTLIER": ("median", "usual", "unusual", "higher", "larger", "times", "above",
                       "outlier", "typical"),  # fmt: skip
    "FREQ_BURST": ("burst", "many", "frequen", "short time", "within", "number of invoices",
                   "invoices in"),  # fmt: skip
    "NEW_PARTY_LARGE": ("new",),
    "DISCOUNT_UNUSUAL": ("discount",),
    "PRICE_VARIATION": ("price", "median", "above", "below"),
    "ML_ANOMALY": ("unusual", "anomal", "differ", "stands out", "atypical"),
    "STAT_OUTLIER": ("unusual", "usual", "times", "above", "below", "higher", "lower"),
    "NEAR_APPROVAL_LIMIT": ("approval", "limit", "below", "under"),
    "SUPPLIER_PRICE_HIGH": ("price", "above", "higher", "median", "other suppliers"),
    "RELATED_PARTY": ("related", "shares", "share", "same", "connected", "declared"),
    "BEHAVIOUR_SHIFT": ("shift", "changed", "slow", "usual", "times", "median", "later"),
    "PAYMENT_BURST": ("payments", "burst", "within", "many", "short time", "usually"),
    "PURCHASE_UNUSUAL": ("never billed", "new item", "quantity", "usual", "first time", "unusual"),
}


@dataclass
class Check:
    name: str
    problems: list[str] = field(default_factory=list)

    @property
    def ok(self) -> bool:
        return not self.problems


@dataclass
class Validation:
    output: dict | None
    checks: list[Check]

    @property
    def ok(self) -> bool:
        return self.output is not None and all(check.ok for check in self.checks)

    def problems(self) -> list[str]:
        return [f"{c.name}: {p}" for c in self.checks for p in c.problems]

    def as_dict(self) -> dict:
        return {
            "ok": self.ok,
            "checks": {c.name: {"ok": c.ok, "problems": c.problems} for c in self.checks},
        }


# ---------- reading the reply ----------


def parse(raw: str) -> dict | None:
    """The JSON object in the reply; a ```json fence around it is tolerated."""
    text = raw.strip()
    fenced = re.fullmatch(r"```(?:json)?\s*(.*?)\s*```", text, re.DOTALL | re.IGNORECASE)
    if fenced:
        text = fenced[1]
    try:
        value = json.loads(text)
    except ValueError:
        return None
    return value if isinstance(value, dict) else None


def _shape(value: dict | None) -> tuple[dict | None, Check]:
    check = Check("shape")
    if value is None:
        check.problems.append("the reply is not a JSON object")
        return None, check
    summary = value.get("summary")
    points, caveats = value.get("points", []), value.get("caveats", [])
    if not isinstance(summary, str) or not summary.strip():
        check.problems.append("summary must be a non-empty string")
    elif len(summary) > MAX_SUMMARY:
        check.problems.append(f"summary is longer than {MAX_SUMMARY} characters")
    clean_points = []
    if not isinstance(points, list):
        check.problems.append("points must be a list")
    else:
        if len(points) > MAX_POINTS:
            check.problems.append(f"more than {MAX_POINTS} points")
        for i, point in enumerate(points[:MAX_POINTS], 1):
            if not isinstance(point, dict) or not isinstance(point.get("text"), str):
                check.problems.append(f"point {i} must be an object with a text")
                continue
            cites = point.get("cites", [])
            if not isinstance(cites, list) or not all(isinstance(c, str) for c in cites):
                check.problems.append(f"point {i}: cites must be a list of reference codes")
                cites = []
            if len(point["text"]) > MAX_POINT or not point["text"].strip():
                check.problems.append(f"point {i} is empty or longer than {MAX_POINT} characters")
            if len(cites) > MAX_CITES:
                check.problems.append(f"point {i} cites more than {MAX_CITES} records")
            clean_points.append({"text": point["text"].strip(), "cites": cites[:MAX_CITES]})
    if not isinstance(caveats, list) or not all(isinstance(c, str) for c in caveats):
        check.problems.append("caveats must be a list of strings")
        caveats = []
    elif len(caveats) > MAX_CAVEATS or any(len(c) > MAX_CAVEAT for c in caveats):
        check.problems.append(f"at most {MAX_CAVEATS} caveats of {MAX_CAVEAT} characters")
    if check.problems:
        return None, check
    output = {
        "summary": summary.strip(),
        "points": clean_points,
        "caveats": [c.strip() for c in caveats if c.strip()],
    }
    text = all_text(output)
    if len(text) > MAX_TOTAL:
        check.problems.append(f"the answer is longer than {MAX_TOTAL} characters")
    if _LINK.search(text):
        check.problems.append("links are not allowed")
    if _MARKUP.search(text):
        check.problems.append("markup (HTML, markdown emphasis, code, headings) is not allowed")
    return (None if check.problems else output), check


def all_text(output: dict) -> str:
    return "\n".join(
        [output["summary"], *(p["text"] for p in output["points"]), *output["caveats"]]
    )


# ---------- what the pack allows ----------


def _walk(value: Any, key: str | None = None):
    """(key, leaf) for every leaf of the pack."""
    if isinstance(value, dict):
        for k, v in value.items():
            yield from _walk(v, k)
    elif isinstance(value, list):
        for item in value:
            yield from _walk(item, key)
    else:
        yield key, value


def data_strings(pack: Pack) -> list[str]:
    """Text from records and people, longest first (so a longer name is removed before a part)."""
    found = {
        leaf.strip()
        for key, leaf in _walk(pack.data)
        if key in DATA_TEXT_KEYS and isinstance(leaf, str) and len(leaf.strip()) >= 2
    }
    return sorted(found, key=len, reverse=True)


def strip_data(text: str, pack: Pack) -> str:
    for value in data_strings(pack):
        # short values ("A1") only as whole words, so they do not eat parts of other words
        pattern = re.escape(value) if len(value) >= 4 else rf"(?<!\w){re.escape(value)}(?!\w)"
        text = re.sub(pattern, " ", text, flags=re.IGNORECASE)
    return text


def _dates_in(text: str) -> tuple[set[date], set[tuple[int, int]], str]:
    """Full dates and month-years written in the text, and the text without them."""
    days: set[date] = set()
    months: set[tuple[int, int]] = set()

    def add(year: str, month: int, day: str) -> str:
        try:
            days.add(date(int(year), month, int(day)))
        except ValueError:
            days.add(date.min)  # an impossible date never matches the pack
        return " "

    text = _ISO_DATE.sub(lambda m: add(m[1], int(m[2]), m[3]), text)
    text = _DAY_MONTH_YEAR.sub(lambda m: add(m[3], _MONTHS[m[2][:3].lower()], m[1]), text)
    text = _MONTH_DAY_YEAR.sub(lambda m: add(m[3], _MONTHS[m[1][:3].lower()], m[2]), text)

    def add_month(m: re.Match) -> str:
        months.add((int(m[2]), _MONTHS[m[1][:3].lower()]))
        return " "

    text = _MONTH_YEAR.sub(add_month, text)
    return days, months, text


def _numbers_in(text: str) -> list[tuple[float, int, bool, str]]:
    """(value, decimals written, is a percentage, as written) for each number in the text."""
    found = []
    for m in _NUMBER.finditer(text):
        digits = m[1].replace(",", "")
        decimals = len(m[2]) - 1 if m[2] else 0
        found.append((float(digits + (m[2] or "")), decimals, bool(m[3]), m[0].strip()))
    return found


@dataclass
class Allowed:
    refs: set[str]
    numbers: set[float]
    days: set[date]
    months: set[tuple[int, int]]


def allowed(pack: Pack) -> Allowed:
    """What a text may mention. Reference codes: only the records the service looked up for this
    company (`pack.refs`), never codes that merely appear in some text. Numbers and dates: the
    pack's values, and those inside system text (signal messages) once record text is removed,
    so a figure planted in a party or item name is not allowed."""
    refs = set(pack.refs)
    numbers: set[float] = set()
    days: set[date] = set()

    def take_text(text: str) -> None:
        found_days, _, rest = _dates_in(REF_PATTERN.sub(" ", strip_data(text, pack)))
        days.update(found_days)
        numbers.update(abs(value) for value, _, _, _ in _numbers_in(rest))

    for key, leaf in _walk(pack.data):
        if isinstance(leaf, bool) or leaf is None or key in DATA_TEXT_KEYS:
            continue
        if isinstance(leaf, int | float):
            numbers.add(abs(float(leaf)))
        elif isinstance(leaf, str):
            take_text(leaf)

    def lengths(value: Any) -> None:  # counts of listed things ("3 related records")
        if isinstance(value, list):
            numbers.add(float(len(value)))
            for item in value:
                lengths(item)
        elif isinstance(value, dict):
            for item in value.values():
                lengths(item)

    lengths(pack.data)
    numbers.update({0.0, 1.0, 100.0})  # nothing, one, and the top of the 0-100 risk scale
    numbers.update(float(d.year) for d in days)
    return Allowed(refs, numbers, days, {(d.year, d.month) for d in days})


def _matches(value: float, decimals: int, percent: bool, numbers: set[float]) -> bool:
    """Equal to an allowed value once that value is rounded to the decimals written: ₹18,450 and
    ₹18,450.00 match 18450.00, and "3.2 times" matches 3.24, but ₹18,540.00 does not."""
    tolerance = 0.5 * 10 ** (-decimals) + 1e-9
    for allowed_value in numbers:
        if abs(value - allowed_value) <= tolerance:
            return True
        if percent and 0 < allowed_value < 1 and abs(value - 100 * allowed_value) <= tolerance:
            return True
    return False


# ---------- the checks ----------


def _citations(output: dict, text: str, ok: Allowed) -> Check:
    check = Check("citations")
    mentioned = REF_PATTERN.findall(text)
    cited = [c for p in output["points"] for c in p["cites"]]
    for code in dict.fromkeys(mentioned + cited):
        if not REF_PATTERN.fullmatch(code):
            check.problems.append(f"'{code[:20]}' is not a reference code")
        elif code not in ok.refs:
            check.problems.append(f"{code} is not in the evidence")
    return check


def _numbers(text: str, ok: Allowed) -> Check:
    check = Check("numbers")
    days, months, rest = _dates_in(REF_PATTERN.sub(" ", text))
    for day in days:
        if day not in ok.days:
            label = "an impossible date" if day == date.min else day.isoformat()
            check.problems.append(f"{label} is not a date in the evidence")
    for month in months:
        if month not in ok.months:
            check.problems.append(f"{month[1]:02d}/{month[0]} is not a month in the evidence")
    for value, decimals, percent, written in _numbers_in(rest):
        if not _matches(abs(value), decimals, percent, ok.numbers):
            check.problems.append(f"{written} does not match any value in the evidence")
    return check


def _claims(text: str, allow_suspected: bool) -> Check:
    check = Check("claims")
    for sentence in _SENTENCE.findall(text):
        if any(p.search(sentence) for p in _STRONG_CLAIMS):
            check.problems.append(f"states wrongdoing as fact: '{sentence.strip()[:120]}'")
            continue
        for word in _FRAUD_WORD.finditer(sentence):
            before = sentence[: word.start()]
            if allow_suspected and re.search(r"\bsuspected\s+$", before, re.IGNORECASE):
                continue
            if _NEGATION.search(before):
                continue
            check.problems.append(
                f"mentions fraud without saying it is not established: '{sentence.strip()[:120]}'"
            )
            break
    return check


def _coverage(output: dict, pack: Pack, strip) -> Check:
    check = Check("coverage")
    if pack.strongest is None or pack.kind == "answer":
        return check
    summary = strip(output["summary"]).lower()
    signal = next((s for s in pack.data.get("signals", []) if s["code"] == pack.strongest), {})
    related = (signal.get("evidence") or {}).get("related") or []
    words = COVERAGE_WORDS.get(pack.strongest, ())
    if not any(w in summary for w in words) and not any(r in output["summary"] for r in related):
        check.problems.append(
            f"the summary does not mention the strongest signal ({signal.get('message', '')[:120]})"
        )
    return check


def validate(raw: str, pack: Pack) -> Validation:
    output, shape = _shape(parse(raw))
    if output is None:
        return Validation(None, [shape])
    ok = allowed(pack)
    text = all_text(output)
    stripped = strip_data(text, pack)
    checks = [
        shape,
        _citations(output, stripped, ok),
        _numbers(stripped, ok),
        _claims(stripped, pack.allow_suspected_fraud),
        _coverage(output, pack, lambda t: strip_data(t, pack)),
    ]
    return Validation(output, checks)


def validate_output(output: dict, pack: Pack) -> Validation:
    """Checks a ready-made output (a template) the same way."""
    return validate(json.dumps(output, ensure_ascii=False), pack)
