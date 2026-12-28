"""Conservative text normalization, CSV formula safety, and safe pattern matching."""

from __future__ import annotations

import re
import unicodedata

# Matches dangerous regex constructs prone to catastrophic backtracking (ReDoS).
_UNSAFE_REGEX_HINT = re.compile(r"\([^)]*[+*][^)]*\)\s*[+*{]")


def normalize_for_exact_match(text: str) -> str:
    """Conservative normalization preserving numbers, decimals, dates, currency, units, negation.

    Applies NFKC Unicode normalization, lowercasing, collapses whitespace, strips outer whitespace
    and trailing sentence period ONLY (never strips negation words, digits, signs, or units).
    """
    s = unicodedata.normalize("NFKC", text or "")
    # Normalize curly quotes and dashes conservatively
    s = s.replace("\u2019", "'").replace("\u2018", "'").replace("\u201c", '"').replace("\u201d", '"')
    s = s.replace("\u2013", "-").replace("\u2014", "-")
    s = s.lower()
    s = re.sub(r"\s+", " ", s).strip()
    # Trim trailing sentence period while preserving decimal values like "3.0"
    if len(s) > 1 and s.endswith(".") and not re.search(r"\d\.\d+\.$", s):
        s = s[:-1].strip()
    return s


def safe_csv_cell(value: object) -> str:
    """Prevent spreadsheet formula injection (CWE-1236) in exported CSV cells."""
    if value is None:
        return ""
    s = str(value)
    if s and s[0] in ("=", "+", "-", "@", "\t", "\r"):
        return "'" + s
    return s


def is_safe_pattern(pattern: str) -> bool:
    """Reject overly long or ReDoS-prone regex patterns."""
    if not pattern or len(pattern) > 200:
        return False
    if _UNSAFE_REGEX_HINT.search(pattern):
        return False
    if "(?=" in pattern or "(?!" in pattern or "(?<=" in pattern or "(?<!" in pattern:
        return False
    if "\\1" in pattern or "\\2" in pattern:
        return False
    try:
        re.compile(pattern, re.IGNORECASE)
    except re.error:
        return False
    return True


def compile_safe_pattern(pattern: str) -> re.Pattern[str]:
    if not is_safe_pattern(pattern):
        raise ValueError("Unsafe or invalid pattern rule; use a literal or simpler bounded regex.")
    return re.compile(pattern, re.IGNORECASE)


def canonical_text_tokens(text: str) -> list[str]:
    norm = normalize_for_exact_match(text)
    return re.findall(r"[a-z0-9$%./'-]+", norm)
