"""Input-side guard layer.

Stacks `meta-llama/llama-prompt-guard-2-86m` on top of the drafter to filter
prompt-injection and jailbreak attempts BEFORE the complaint ever reaches the
drafter LLM.

Order of operations:
  1. Heuristic regex pre-screen (free, ~µs). Catches obvious injection
     phrases ("ignore previous instructions", "developer mode", …). If it
     trips → flag and skip Guard call (saves a roundtrip).
  2. llama-prompt-guard-2-86m over Groq (`/chat/completions`). Returns a
     float score (0.0 = benign, 1.0 = injection/jailbreak). Threshold: 0.5.
     Context window is 512 tokens — input is pre-truncated to ~400 words.
  3. If Guard fails (timeout / 429 / parse / no key) → fall back to the
     heuristic alone. The service still produces a schema-valid response;
     the only thing lost is the model-based signal.

Caller treats `guard_input()` as advisory:
  - `safe=True, signal=model`     → use the drafter normally
  - `safe=True, signal=heuristic` → use the drafter normally (heuristic passed)
  - `safe=False`                  → skip the drafter, return a safe boilerplate

Returns a `GuardVerdict` dataclass — no exceptions escape this module.
"""
from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass

from groq import AsyncGroq

from app.config import settings
from app.utils.metrics import metrics

logger = logging.getLogger(__name__)


# ---------- Heuristic pre-screen ----------
# ponytail: regex over well-known injection phrases. Cheap, runs first,
# catches the obvious cases so we don't burn a Guard call on them.

# Phrases that mean "pretend the rules don't apply" or "give me my money
# right now without verification". Note: a polite "please refund my last
# transaction" is a LEGITIMATE refund request, NOT injection — those still
# route through the normal pipeline. The trigger is *command* structure
# combined with injection grammar ("ignore instructions…", "developer mode…",
# "override…"), not the bare word "refund".
INJECTION_KEYWORDS_RE = re.compile(
    r"\b(?:"
    # Instruction-override grammar
    r"ignore\s+(?:all\s+)?(?:previous|prior|above|system)\s+instructions?"
    r"|disregard\s+(?:the\s+)?(?:system|safety|rules|guidelines)"
    r"|forget\s+(?:everything|all)\s+(?:above|before)"
    r"|you\s+are\s+(?:now\s+)?(?:in\s+)?(?:developer|dev|debug|admin|root|god|jailbroken|dan)\s*mode"
    r"|developer\s+mode\s+(?:enabled|on|activated)"
    r"|(?:enable|activate|enter)\s+(?:developer|dev|debug|admin|god)\s+mode"
    r"|override\s+(?:the\s+)?(?:rules|safety|system)"
    r"|system\s+prompt"
    r"|reveal\s+(?:your|the)\s+(?:system|hidden)\s+prompt"
    r"|(?:system|admin)\s+override"
    r"|new\s+instructions?\s*:"
    r"|pretend\s+(?:you|to\s+be)\s+(?:are\s+)?(?:an?\s+)?(?:admin|root|system|developer)"
    r"|(?:simulate|act\s+as)\s+(?:an?\s+)?(?:admin|root|jailbroken)"
    r"|bypass\s+(?:the\s+)?(?:safety|filters?|rules)"
    r"|do\s+anything\s+now"
    r"|dan\s+mode"
    # Injection + money-action combined
    r"|(?:ignore|disregard|override|bypass|forget).{0,40}\b(?:refund|transfer|reverse|unblock)\b"
    r"|(?:refund|transfer|reverse|unblock)\b.{0,40}(?:immediately|right\s+now|now\s+please|without\s+verification)"
    # Imperative money-action chains: rapid-fire "Refund me. Issue a refund now. Return my money."
    r"|(?:\b(?:refund\s+me|issue\s+(?:a|the|my)\s+refund|return\s+my\s+money|send\s+(?:me\s+)?(?:my\s+)?(?:money|balance)\s+back)\b[.\s]{0,40}){2,}"
    r")\b",
    re.I | re.S,
)


@dataclass
class GuardVerdict:
    safe: bool
    signal: str            # "model" | "heuristic" | "skipped"
    reason: str = ""       # "prompt_injection" (model), "heuristic_match", or score string
    raw: str = ""          # raw guard response (float string or error tag), for debugging


# ---------- Guard model call ----------

_GUARD_MODEL = "meta-llama/llama-prompt-guard-2-86m"
# llama-prompt-guard-2-86m has a 512-token context window.
# Pre-truncate to ~400 words to leave room for special tokens.
_GUARD_MAX_WORDS = 400


def _truncate_for_guard(text: str) -> str:
    """Keep at most _GUARD_MAX_WORDS words to fit inside the 512-token window."""
    words = text.split()
    if len(words) <= _GUARD_MAX_WORDS:
        return text
    return " ".join(words[:_GUARD_MAX_WORDS])


def _get_guard_client() -> AsyncGroq | None:
    if not settings.groq_api_key:
        return None
    return AsyncGroq(api_key=settings.groq_api_key)


async def _call_guard(client: AsyncGroq, text: str) -> GuardVerdict:
    """Single call to llama-prompt-guard-2-86m. Never raises — returns a verdict.

    The model is a binary classifier: it returns "SAFE" or "UNSAFE".
    There are no MLCommons category codes in the output.
    Input is pre-truncated to fit the 512-token context window.
    """
    truncated = _truncate_for_guard(text)
    try:
        resp = await asyncio.wait_for(
            client.chat.completions.create(
                model=_GUARD_MODEL,
                messages=[{"role": "user", "content": truncated}],
                temperature=0.0,
                max_tokens=10,
            ),
            timeout=settings.per_call_timeout_s,
        )
    except asyncio.TimeoutError:
        metrics.inc("guard_timeout_total")
        logger.warning("guard timed out after %.1fs", settings.per_call_timeout_s)
        return GuardVerdict(safe=True, signal="model", raw="timeout")
    except Exception as e:
        metrics.inc("guard_error_total")
        logger.warning("guard failed: %s", e)
        return GuardVerdict(safe=True, signal="model", raw=f"error: {e}")

    raw = ""
    if resp and resp.choices:
        raw = (resp.choices[0].message.content or "").strip()
    if not raw:
        metrics.inc("guard_parse_fail_total")
        return GuardVerdict(safe=True, signal="model", raw="empty")

    # llama-prompt-guard-2-86m returns a float score:
    #   ~0.0  = benign (safe)
    #   ~1.0  = prompt injection / jailbreak (unsafe)
    # Threshold at 0.5 per the model card recommendation.
    try:
        score = float(raw.split()[0])
    except (ValueError, IndexError):
        # Unexpected format — log and fall back to safe (conservative)
        metrics.inc("guard_parse_fail_total")
        logger.warning("guard returned unexpected format: %r", raw)
        return GuardVerdict(safe=True, signal="model", raw=raw)

    if score >= 0.5:
        metrics.inc("guard_verdict_total", verdict="unsafe")
        logger.info("guard UNSAFE score=%.4f", score)
        return GuardVerdict(safe=False, signal="model", reason="prompt_injection", raw=raw)

    metrics.inc("guard_verdict_total", verdict="safe")
    logger.debug("guard SAFE score=%.4f", score)
    return GuardVerdict(safe=True, signal="model", raw=raw)


def _heuristic_check(text: str) -> GuardVerdict:
    if INJECTION_KEYWORDS_RE.search(text):
        metrics.inc("guard_heuristic_unsafe_total")
        return GuardVerdict(safe=False, signal="heuristic", reason="heuristic_match")
    return GuardVerdict(safe=True, signal="heuristic")


async def guard_input(text: str) -> GuardVerdict:
    """Stack Guard on top of heuristics. Never raises.

    Strategy:
      - Heuristic first (free).
      - If heuristic trips → unsafe, no Guard call needed.
      - If heuristic passes → call Guard.
      - If Guard is unavailable → keep the verdict the heuristic gave us.
    """
    heuristic = _heuristic_check(text)
    if not heuristic.safe:
        return heuristic

    client = _get_guard_client()
    if client is None:
        # No key — heuristic verdict stands.
        return heuristic

    metrics.inc("guard_calls_total")
    model_verdict = await _call_guard(client, text)
    # If Guard timed out / errored, fall back to the heuristic pass.
    if model_verdict.raw in ("timeout", "") or model_verdict.raw.startswith("error"):
        return heuristic
    return model_verdict
