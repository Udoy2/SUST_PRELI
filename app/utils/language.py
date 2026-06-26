"""Language detection: explicit field wins; else Unicode script detection."""
from __future__ import annotations
import re

_BANGLA_RE = re.compile(r"[ঀ-৿]")


def detect_language(language: str | None, text: str) -> str:
    """Returns 'en', 'bn', or 'mixed'."""
    if language in ("en", "bn", "mixed"):
        return language
    if not text:
        return "en"
    has_bn = bool(_BANGLA_RE.search(text))
    has_lat = bool(re.search(r"[A-Za-z]", text))
    if has_bn and has_lat:
        return "mixed"
    if has_bn:
        return "bn"
    return "en"