"""Cleaning shared by forms, imports and detection, so the same text always compares equal."""

import unicodedata


def _is_word_char(char: str) -> bool:
    # letters, combining marks (e.g. Devanagari vowel signs) and digits, in any script
    return unicodedata.category(char)[0] in "LMN"


def normalize_name(name: str) -> str:
    """'  ACME  Traders, Pvt. Ltd. ' -> 'acme traders pvt ltd'"""
    text = unicodedata.normalize("NFKC", name).casefold()
    return " ".join("".join(c if _is_word_char(c) else " " for c in text).split())


def normalize_invoice_number(number: str) -> str:
    """'abc/25-26 / 0042' -> 'ABC25260042'. Separators and case are ignored, so copies match."""
    text = unicodedata.normalize("NFKC", number).upper()
    return "".join(c for c in text if _is_word_char(c))


def normalize_code(code: str) -> str:
    return code.strip().upper()


def normalize_reference(reference: str | None) -> str:
    """Bank and payment references compare like invoice numbers: 'utr 0042-x' -> 'UTR0042X'."""
    return normalize_invoice_number(reference) if reference else ""
