"""Cleaning shared by forms, imports and detection, so the same text always compares equal."""

import unicodedata


def _is_word_char(char: str) -> bool:
    # letters, combining marks (e.g. Devanagari vowel signs) and digits, in any script
    return unicodedata.category(char)[0] in "LMN"


def normalize_name(name: str) -> str:
    """'  ACME  Traders, Pvt. Ltd. ' -> 'acme traders pvt ltd'"""
    text = unicodedata.normalize("NFKC", name).casefold()
    return " ".join("".join(c if _is_word_char(c) else " " for c in text).split())


def normalize_code(code: str) -> str:
    return code.strip().upper()
