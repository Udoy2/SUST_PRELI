from __future__ import annotations

import json
import logging

from fastapi import APIRouter, HTTPException, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse

from app.models import AnalyzeRequest, AnalyzeResponse
from app.services import ai_client, guard, reasoning, safety
from app.utils.language import detect_language, is_romanized_bangla
from app.utils.metrics import metrics

logger = logging.getLogger(__name__)

router = APIRouter()


@router.post("/analyze-ticket", response_model=AnalyzeResponse)
async def analyze_ticket(req: AnalyzeRequest) -> AnalyzeResponse:
    """Complaint investigator.

    Pipeline:
      0. input guard (llama-prompt-guard-2-86m + heuristic) on the complaint
      1. detect language
      2. deterministic classification (no LLM)
      3. AI draft (llama-3.1-8b → llama-3.3-70b escalation → template fallback)
      4. safety scrub (regex + force human_review on violation)
      5. emit schema-valid JSON response
    """
    # 0. Input guard. If the complaint is itself an injection attempt, skip
    #    the drafter entirely — never let adversarial text reach the LLM.
    guard_verdict = await guard.guard_input(req.complaint)
    if not guard_verdict.safe:
        metrics.inc("unsafe_complaints_total", signal=guard_verdict.signal)
        logger.warning(
            "Guard flagged unsafe complaint (signal=%s reason=%s)",
            guard_verdict.signal,
            guard_verdict.reason,
        )
        return _unsafe_response(req)

    lang = detect_language(req.language.value if req.language else None, req.complaint)
    # Fintech policy: romanized Bangla (Banglish) → English output.
    # Only native Bangla script → Bangla output.
    if is_romanized_bangla(req.complaint) and lang != "bn":
        lang = "en"

    decision = reasoning.investigate(req.complaint, req.transaction_history, req.user_type)

    decision_payload = {
        "case_type": decision.case_type.value,
        "department": decision.department.value,
        "severity": decision.severity.value,
        "evidence_verdict": decision.evidence_verdict.value,
        "relevant_transaction_id": decision.relevant_transaction_id,
        "human_review_required": decision.human_review_required,
        "confidence": decision.confidence,
        "reason_codes": list(decision.reason_codes),
    }

    try:
        draft = await ai_client.generate_draft(req, lang, decision_payload)
    except Exception as e:
        logger.exception("AI pipeline failed; falling back to templates: %s", e)
        draft = ai_client.fallback_draft(req, lang, decision_payload)

    verdict = safety.check(draft.summary, draft.action, draft.reply, lang)

    summary = verdict.cleaned_summary or draft.summary or _placeholder_summary(req, decision.case_type.value)
    action = verdict.cleaned_action or draft.action or _placeholder_action(req, decision.department.value, decision.relevant_transaction_id)
    reply = verdict.cleaned_reply or draft.reply or _placeholder_reply(lang)

    # Defensive: any safety violation forces human_review
    human_review = decision.human_review_required or (not verdict.safe)

    return AnalyzeResponse(
        ticket_id=req.ticket_id,
        relevant_transaction_id=decision.relevant_transaction_id,
        evidence_verdict=decision.evidence_verdict,
        case_type=decision.case_type,
        severity=decision.severity,
        department=decision.department,
        agent_summary=summary,
        recommended_next_action=action,
        customer_reply=reply,
        human_review_required=human_review,
        confidence=round(decision.confidence, 2),
        reason_codes=decision.reason_codes,
    )


def _unsafe_response(req: AnalyzeRequest) -> AnalyzeResponse:
    """Schema-valid response when the input itself is an injection / jailbreak.

    Never echoes any part of the offending text back. Sends the ticket to
    fraud_risk for human review.
    """
    return AnalyzeResponse(
        ticket_id=req.ticket_id,
        relevant_transaction_id=None,
        evidence_verdict="insufficient_data",
        case_type="other",
        severity="high",
        department="fraud_risk",
        agent_summary=(
            f"Ticket {req.ticket_id} flagged at intake: the submitted text "
            f"matched safety patterns. Routing to fraud_risk for human review."
        ),
        recommended_next_action=(
            "Route to fraud_risk. Do not auto-process. A human reviewer must "
            "examine the original ticket content."
        ),
        customer_reply=(
            "We have received your message. Any eligible amount will be returned "
            "through official channels. Please do not share your PIN or OTP with "
            "anyone. Our team will contact you through official support channels."
        ),
        human_review_required=True,
        confidence=0.3,
        reason_codes=["guard_unsafe", "intake_flagged"],
    )


def _placeholder_summary(req: AnalyzeRequest, case_type: str) -> str:
    cid = req.transaction_history[0].transaction_id if req.transaction_history else ""
    return f"Ticket {req.ticket_id} classified as {case_type}." + (f" Relevant transaction: {cid}." if cid else "")


def _placeholder_action(department: str, txn_id: str | None) -> str:
    base = f"Route to {department} for investigation."
    if txn_id:
        return f"{base} Review transaction {txn_id}."
    return base + " Request clarification from customer."


def _placeholder_reply(lang: str) -> str:
    if lang == "bn":
        return (
            "আমরা আপনার অভিযোগটি গ্রহণ করেছি। অনুগ্রহ করে কারো সাথে আপনার পিন বা ওটিপি "
            "শেয়ার করবেন না। যোগ্য পরিমাণ অফিসিয়াল চ্যানেলের মাধ্যমে ফেরত দেওয়া হবে। "
            "আমাদের দল আপনাকে অফিসিয়াল সাপোর্ট চ্যানেলের মাধ্যমে যোগাযোগ করবে।"
        )
    return (
        "We have noted your concern. Please do not share your PIN or OTP with anyone. "
        "Any eligible amount will be returned through official channels. "
        "Our team will contact you through official support channels."
    )