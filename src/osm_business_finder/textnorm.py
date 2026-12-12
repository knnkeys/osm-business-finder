"""Turkish-aware text folding for case- and accent-insensitive search.

str.lower() maps 'I' to 'i' and 'İ' to 'i̇' (i + combining dot), which breaks
Turkish matching. We map İ/I explicitly first, then strip diacritics so that
"cay", "ÇAY" and "Çay" all match. The browser build implements the same rules.
"""

from __future__ import annotations

import unicodedata

_TR_UPPER = str.maketrans({"İ": "i", "I": "ı"})


def fold(text: str) -> str:
    s = text.translate(_TR_UPPER).lower().replace("ı", "i")
    s = unicodedata.normalize("NFKD", s)
    return "".join(ch for ch in s if not unicodedata.combining(ch)).strip()


def contains(haystack: str, needle: str) -> bool:
    return fold(needle) in fold(haystack)
