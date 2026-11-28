"""Integer VND validation and deterministic Vietnamese currency parsing."""

from __future__ import annotations

import re
import unicodedata
from typing import Any

MAX_SAFE_VND = 9_007_199_254_740_991  # Number.MAX_SAFE_INTEGER (2^53 - 1)
MIN_VND = 0

_UNIT_MULTIPLIERS: dict[str, int] = {
    "ty": 1_000_000_000,
    "trieu": 1_000_000,
    "tr": 1_000_000,
    "cu": 1_000_000,
    "nghin": 1_000,
    "ngan": 1_000,
    "k": 1_000,
    "dong": 1,
    "vnd": 1,
    "d": 1,
}

# Pre-strip qualitative prefixes like "dưới", "tầm", "khoảng", "tối đa", "ngân sách"
_PREFIX_NOISE_RE = re.compile(
    r"\b(duoi|tam|khoang|toi da|toi thieu|gan|hon|duoi muc|ngan sach|gia|budget|under|below|max|around|about)\b",
    re.IGNORECASE,
)

# Pattern 1: compact compound form e.g. "1tr5", "1tr25", "2ty5", "1trieu5", "1k5"
_COMPOUND_RE = re.compile(
    r"(?<!\d)(\d+)\s*(ty|trieu|tr|cu|nghin|ngan|k)\s*(\d+)(?!\d)",
    re.IGNORECASE,
)

# Pattern 2: decimal or integer with explicit unit e.g. "1,5 triệu", "1.5tr", "1500k", "1.200.000đ"
_NUMBER_WITH_UNIT_RE = re.compile(
    r"(?<!\d)(\d+(?:[.,]\d+)*)\s*(ty|trieu|tr|cu|nghin|ngan|k|vnd|dong|d)\b",
    re.IGNORECASE,
)

# Pattern 3: plain integer / grouped integer without unit e.g. "1.200.000", "1500000"
_PLAIN_NUMBER_RE = re.compile(r"(?<!\d)(\d+(?:[.,]\d{3})+|\d+)(?!\d)")


def _strip_accents(text: str) -> str:
    """Fold Vietnamese diacritics into ASCII equivalents (including đ/Đ -> d)."""
    normalized = unicodedata.normalize("NFD", text)
    folded = "".join(ch for ch in normalized if unicodedata.category(ch) != "Mn")
    return folded.replace("đ", "d").replace("Đ", "D")


def validate_vnd(value: Any, *, field_name: str = "amount_vnd") -> int:
    """Validate that value is a non-boolean integer VND in [0, MAX_SAFE_VND].

    Raises ValueError on bool, float, non-numeric, negative, or overflow values.
    """
    if isinstance(value, bool):
        raise ValueError(f"{field_name} must be an integer, got bool")
    if isinstance(value, float):
        raise ValueError(f"{field_name} must be an integer VND, floats are forbidden")
    if isinstance(value, str):
        stripped = value.strip()
        if not re.fullmatch(r"-?\d+", stripped):
            raise ValueError(f"{field_name} must be an integer VND, got {value!r}")
        value = int(stripped)
    if not isinstance(value, int):
        raise ValueError(f"{field_name} must be an integer VND, got {type(value).__name__}")
    if value < MIN_VND or value > MAX_SAFE_VND:
        raise ValueError(
            f"{field_name} out of bounds [{MIN_VND}, {MAX_SAFE_VND}]: {value}"
        )
    return value


def _parse_grouped_or_decimal(raw: str, has_unit: bool) -> float | int:
    """Interpret '.' and ',' as thousand separators vs decimal separators deterministically."""
    if "." not in raw and "," not in raw:
        return int(raw)

    # Multiple separators -> thousand groupings (e.g. "1.200.000" or "1,200,000")
    if raw.count(".") > 1 or raw.count(",") > 1:
        cleaned = raw.replace(".", "").replace(",", "")
        return int(cleaned)

    sep = "," if "," in raw else "."
    left, right = raw.split(sep, 1)

    # e.g., "1.200" with no unit or "1.200.000" or "150.000đ" -> 3 digits after sep and unit is dong/vnd/d/none
    if len(right) == 3 and left != "0":
        # Ambiguous "1.500" with "k" -> 1500k = 1,500,000; "1.200" with "trieu" -> 1.2 * 1e6?
        # Wait: in Vietnamese, "1.500k" = 1,500 * 1,000 = 1,500,000; "1.200.000đ" = 1,200,000;
        # whereas "1,5 triệu" has len(right)==1. For 3 digits after separator:
        # treat as thousands grouping unless unit is 'trieu'/'tr'/'ty' and left is tiny? Actually
        # even "1.500k" -> 1500 * 1000. For "1.200tr", nobody writes 1200 million; usually 1.2tr.
        if not has_unit:
            return int(left + right)
        # With small unit like k/d/dong/vnd, definitely thousands separator
        return int(left + right)

    # Decimal like "1,5" or "1.25"
    return float(f"{left}.{right}")


def parse_vnd_text(text: str) -> int | None:
    """Deterministically parse Vietnamese currency text into integer VND, or None if not found.

    Examples:
        "1,5 triệu" -> 1500000
        "1.5tr" -> 1500000
        "1tr5" -> 1500000
        "1500k" -> 1500000
        "1.200.000đ" -> 1200000
        "dưới 1,5 triệu" -> 1500000
    """
    if not text or not isinstance(text, str):
        return None

    folded = _strip_accents(text).lower().strip()
    cleaned = _PREFIX_NOISE_RE.sub(" ", folded)

    # 1. Compound unit expressions like "1tr5" -> 1 * 1_000_000 + 5 * 100_000
    m_comp = _COMPOUND_RE.search(cleaned)
    if m_comp:
        major = int(m_comp.group(1))
        unit = m_comp.group(2).lower()
        minor_str = m_comp.group(3)
        mult = _UNIT_MULTIPLIERS[unit]
        # e.g. "1tr5" -> minor_str="5" -> 0.5 * mult; "1tr25" -> 0.25 * mult
        divisor = 10 ** len(minor_str)
        total = major * mult + (int(minor_str) * mult) // divisor
        return validate_vnd(total, field_name="parsed_vnd")

    # 2. Number followed by explicit unit
    m_unit = _NUMBER_WITH_UNIT_RE.search(cleaned)
    if m_unit:
        num_raw = m_unit.group(1)
        unit = m_unit.group(2).lower()
        mult = _UNIT_MULTIPLIERS[unit]
        # Special case: "1.500k" -> 1500 * 1000, whereas "1.500tr" wouldn't make sense as 1500tr?
        # Still handle thousands separator for small units (k, d, dong, vnd) and decimal for tr/ty/trieu/cu
        if unit in {"trieu", "tr", "cu", "ty"} and ("," in num_raw or "." in num_raw):
            if num_raw.count(".") <= 1 and num_raw.count(",") <= 1:
                sep = "," if "," in num_raw else "."
                left, right = num_raw.split(sep, 1)
                if len(right) <= 2 or (len(right) == 3 and int(left) < 10):
                    # "1,5 triệu" or "1.250 triệu" if someone wrote 1.25tr? Wait 1.250tr is 1.25M or 1250M?
                    # In VN, if len(right) <= 2 it's definitely decimal. If len(right)==3 and unit in tr/ty,
                    # check if left == "0" -> decimal, else thousands if > 10.
                    val = float(f"{left}.{right}")
                    return validate_vnd(round(val * mult), field_name="parsed_vnd")
        num_val = _parse_grouped_or_decimal(num_raw, has_unit=True)
        total = round(num_val * mult) if isinstance(num_val, float) else num_val * mult
        return validate_vnd(total, field_name="parsed_vnd")

    # 3. Plain number with >= 4 digits or grouped thousands (avoid catching years/counts < 1000 unless grouped)
    m_plain = _PLAIN_NUMBER_RE.search(cleaned)
    if m_plain:
        raw_plain = m_plain.group(1)
        val = _parse_grouped_or_decimal(raw_plain, has_unit=False)
        if isinstance(val, int) and val >= 1000:
            return validate_vnd(val, field_name="parsed_vnd")

    return None


def parse_vnd_strict(text: str) -> int:
    """Like parse_vnd_text, but raises ValueError if no valid VND amount is found."""
    parsed = parse_vnd_text(text)
    if parsed is None:
        raise ValueError(f"Could not parse VND amount from {text!r}")
    return parsed
