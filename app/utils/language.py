"""Language detection: explicit field wins; else Unicode script detection.

Fintech policy: romanized Bangla (Banglish) is treated as English for the
*output* language, because (a) most operators in our support flow read English,
(b) the LLM produces more accurate text in English when the script is Latin,
(c) Banglish is informal and ambiguous to translate to Bangla script reliably.
Native Bangla script (U+0980–U+09FF) always produces Bangla.
"""
from __future__ import annotations
import re

_BANGLA_RE = re.compile(r"[ঀ-৿]")


def detect_language(language: str | None, text: str) -> str:
    """Returns 'en', 'bn', or 'mixed'.

    Per team policy: only native Bangla script is classified as 'bn'.
    Romanized Bangla (Banglish) — which has only Latin letters but Bengali
    vocabulary — is treated as 'en' for output. We still tag it 'mixed' on
    input if both scripts appear, but downstream the LLM prompt asks for
    English output.
    """
    if language in ("en", "bn", "mixed"):
        # Honour explicit field but remap romanized-Banglish-style inputs to en.
        # The user may also pass "mixed" when the script is Banglish; we keep it
        # as "mixed" here so the prompt can decide.
        return language
    if not text:
        return "en"
    has_bn = bool(_BANGLA_RE.search(text))
    has_lat = bool(re.search(r"[A-Za-z]", text))
    if has_bn and has_lat:
        return "mixed"
    if has_bn:
        return "bn"
    # Pure Latin (including Banglish like "ami taka pathiyechi") → English.
    return "en"


def is_romanized_bangla(text: str) -> bool:
    """Heuristic: Latin script + Bangla vocabulary (Banglish).

    Used to set the LLM prompt's output language to English when the input
    is Banglish rather than Bangla.
    """
    if not text:
        return False
    if _BANGLA_RE.search(text):
        return False  # Has native script → it's real Bangla
    t = text.lower()
    # Common Banglish vocabulary markers
    markers = (
        "ami", "tumi", "apni", "amar", "tomar", "apnar",
        "taka", "tk", "pathiyechi", "pathiye", "pathiyechilen",
        "paiso", "taka ", "bhai", "apu", "vai",
        "korte", "korchi", "korechi", "korlam", "korben",
        "dilam", "den", "dao", "dena",
        "balance", "ballance", "blance",
        "keno", "keno ", "kivabe", "kothay", "kobe",
        "hoyeche", "hoyni", "hoyni", "hoise",
        "din", "din ", "din.", "din?",
        "janina", "jani", "janto",
    )
    return any(m in t for m in markers)