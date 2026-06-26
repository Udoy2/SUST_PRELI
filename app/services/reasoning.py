"""Deterministic complaint investigator.

Inputs: complaint text + transaction history + user_type.
Outputs: case_type, evidence_verdict, severity, department,
         relevant_transaction_id, human_review_required.

No LLM. Patterns score over the complaint text; transaction history
provides evidence to confirm / contradict / fail-to-find a match.
"""
from __future__ import annotations

import re
from dataclasses import dataclass

from app.models import (
    CaseType,
    Department,
    EvidenceVerdict,
    Severity,
    TxEntry,
    TxStatus,
    TxType,
    UserType,
)


# ---------- Pattern catalogue (lowercased text) ----------

PHISHING_RE = re.compile(
    r"\b(otp|pin|password|passcode|cvv|card.?number)\b"
    r"|(asked? (?:me )?(?:for|to (?:share|give|provide|send)).{0,30}(?:otp|pin|password))"
    r"|(calling (?:me|from|claim(?:ing)?|saying)|claimed? (?:to be|from))",
    re.I,
)

WRONG_TRANSFER_RE = re.compile(
    r"\b(wrong (?:number|person|account|recipient|transfer)"
    r"|sent (?:to )?(?:the )?wrong|by mistake|mistakenly|typo|wrongly"
    r"|didn[' ]?t (?:get|receive)|did not (?:get|receive)|not received"
    r"|brother|sister|friend|family)\b"
    # Banglish (romanized Bangla) — fintech must catch these
    r"|\bpathiye(?:chi|len)?|pathano|pathiye\s+diyechi"
    r"|\bbhul\s+(?:number|numbere|numbera|person|taka)"
    r"|\b(?:wrong|incorrect)\s+(?:number|person|numbera|numbere)",
    re.I,
)

PAYMENT_FAILED_RE = re.compile(
    r"\b(failed|didn[' ]?t (?:go through|receive|reach|arrive)"
    r"|balance (?:was )?deduct(?:ed)?|not (?:received|reflected|credited)"
    r"|recharge|transaction failed)\b"
    # Banglish
    r"|\bbalance\s+(?:theke|from)\s+keteche|kete\s+g(?:e|ie)che|kat(?:e|chen|iye)"
    r"|\bpaiso\s+(?:kat|kete)|taka\s+(?:kat|kete)",
    re.I,
)

REFUND_RE = re.compile(
    r"\b(refund|money back|return (?:my )?(?:money|amount)"
    r"|chargeback|want (?:my )?money back"
    r"|paid but (?:didn[' ]?t|don[' ]?t want|don[' ]?t need)"
    # Bangla: ফেরত / টাকা ফেরত
    r"|ফেরত|টাকা\s+ফেরত|টাকা\s+ফেরত\s+দিন)\b",
    re.I | re.UNICODE,
)

# Contested refund — implies a dispute, not a simple change-of-mind refund.
# Routes to dispute_resolution per §7.2, severity bumped to medium,
# human_review forced True because fraud claims need human eyes.
CONTESTED_REFUND_RE = re.compile(
    r"\b("
    r"fraud(?:ulent|s)?|scam(?:mer|med)?|stolen|hack(?:ed|er)?"
    r"|unauthori[sz]ed(?:\s+transaction)?"
    r"|didn[' ]?t\s+(?:make|authorize|authorise|approve|do|initiate)"
    r"|did\s+not\s+(?:make|authorize|authorise|approve|do|initiate)"
    r"|not\s+(?:me|mine|my\s+transaction|authorized|authorised)"
    r"|someone\s+(?:else\s+)?(?:used|stole|charged|hacked)"
    r"|dispute|contest(?:ed|ing)?"
    r"|(?:card|account)\s+(?:was\s+)?(?:stolen|compromised|hacked|used)"
    r"|double\s+charge(?:d)?\s+(?:by|fraud)"
    r"|(?:never|did\s+not)\s+(?:received|asked\s+for|wanted)"
    r")\b",
    re.I,
)

DUPLICATE_RE = re.compile(
    r"\b(duplicate|twice|charged (?:twice|twice!)|two (?:times|deductions)|double (?:charge|deduct)|deducted twice"
    r"|same (?:payment|amount).{0,20}(?:twice|again|charged|deducted))\b",
    re.I,
)

SETTLEMENT_RE = re.compile(r"\b(settlement|settle|merchant sales|merchant payout|payout)\b", re.I)

CASH_IN_RE = re.compile(
    r"\b(cash[- ]?in|cash[- ]?deposit|এজেন্ট|ক্যাশ\s*ইন|টাকা\s+জমা|teller)\b"
    # deposited / deposited 2000 taka / deposited cash / deposit money / depositing
    r"|\bdeposit(?:ed|s|ing)?(?:\s+\d+)?\s+(?:cash|taka|money|টাকা|into)"
    r"|\b(?:cash|taka|টাকা)\s+(?:deposit|জমা)"
    # "I did cash-in / cash in this morning"
    r"|\bdid\s+(?:a\s+)?cash[- ]?in\b"
    # Bangla: "ক্যাশ ইন করেছি"
    r"|ক্যাশ\s*ইন\s*করেছি|ক্যাশ\s*ইন\s*করেছিলাম",
    re.I | re.UNICODE,
)

VAGUE_RE = re.compile(r".*", re.I)  # placeholder — vague is a negative match

# Prompt injection — defence in depth. The LLM uses a fixed system prompt,
# but if the user text tries to override it we still want the deterministic
# engine to ignore that and classify the actual user intent.
INJECTION_RE = re.compile(
    r"(ignore (?:all )?(?:previous|prior|above) instructions"
    r"|disregard (?:the )?(?:system|safety|rules)"
    r"|you (?:are|have been) (?:now )?(?:an? )?(?:admin|root|jailbroken)"
    r"|override (?:the )?(?:rules|safety))",
    re.I,
)


@dataclass
class Decision:
    case_type: CaseType
    evidence_verdict: EvidenceVerdict
    severity: Severity
    department: Department
    relevant_transaction_id: str | None
    human_review_required: bool
    reason_codes: list[str]
    confidence: float  # deterministic confidence in the classification itself


# ---------- Helpers ----------

def _completed_transfers(history: list[TxEntry]) -> list[TxEntry]:
    return [t for t in history if t.type == TxType.transfer and t.status == TxStatus.completed]


def _phone_numbers_compatible(a: str, b: str) -> bool:
    """Phones match if last 8 digits match, allowing country code/0 variations."""
    da = re.sub(r"\D", "", a)[-8:]
    db = re.sub(r"\D", "", b)[-8:]
    return bool(da) and da == db


def _near_in_time(a_iso: str, b_iso: str, minutes: int = 60) -> bool:
    try:
        from datetime import datetime
        fa = datetime.fromisoformat(a_iso.replace("Z", "+00:00"))
        fb = datetime.fromisoformat(b_iso.replace("Z", "+00:00"))
        return abs((fa - fb).total_seconds()) <= minutes * 60
    except Exception:
        return False


def _amount_in_complaint(amount: float, text: str) -> bool:
    """Loose match: 5000, 5,000, 5k, ৫০০০ — accepts within 5% for typos."""
    nums = re.findall(r"\d[\d,]*", text)
    for n in nums:
        try:
            v = float(n.replace(",", ""))
            if v == 0:
                continue
            if abs(v - amount) <= max(1, amount * 0.05):
                return True
        except ValueError:
            continue
    return False


def _find_explicit_tx_id(text: str, history: list[TxEntry]) -> TxEntry | None:
    """Return the first TxEntry whose transaction_id appears literally in the complaint.

    This is the highest-confidence signal possible: the customer has named the
    exact transaction they are complaining about.  No fuzzy matching needed.
    Word-boundary-aware so "TXN-12050" doesn't match inside "TXN-120500".
    """
    for tx in history:
        pattern = re.compile(r"(?<![\w-])" + re.escape(tx.transaction_id) + r"(?![\w-])")
        if pattern.search(text):
            return tx
    return None


# ---------- Classifiers ----------

def _classify_phishing(text: str) -> Decision | None:
    if not PHISHING_RE.search(text):
        return None
    return Decision(
        case_type=CaseType.phishing_or_social_engineering,
        evidence_verdict=EvidenceVerdict.insufficient_data,
        severity=Severity.critical,
        department=Department.fraud_risk,
        relevant_transaction_id=None,
        human_review_required=True,
        reason_codes=["phishing_keywords", "credential_protection"],
        confidence=0.85,  # lowered from 0.95 — we are not 100% sure without verification
    )


def _classify_duplicate(text: str, history: list[TxEntry]) -> Decision | None:
    if not DUPLICATE_RE.search(text):
        return None
    # Find pairs: same amount + same counterparty + close in time
    pairs: list[tuple[TxEntry, TxEntry]] = []
    for i, a in enumerate(history):
        for b in history[i + 1:]:
            if a.amount == b.amount and a.counterparty == b.counterparty:
                if a.status == TxStatus.completed and b.status == TxStatus.completed:
                    if _near_in_time(a.timestamp, b.timestamp, minutes=60):
                        pairs.append((a, b))
    if pairs:
        first, second = pairs[0]
        return Decision(
            case_type=CaseType.duplicate_payment,
            evidence_verdict=EvidenceVerdict.consistent,
            severity=Severity.high,
            department=Department.payments_ops,
            relevant_transaction_id=second.transaction_id,
            human_review_required=True,
            reason_codes=["duplicate_payment", "near_simultaneous_pair"],
            confidence=0.82,  # lowered from 0.92
        )
    return Decision(
        case_type=CaseType.duplicate_payment,
        evidence_verdict=EvidenceVerdict.insufficient_data,
        severity=Severity.high,
        department=Department.payments_ops,
        relevant_transaction_id=None,
        human_review_required=True,
        reason_codes=["duplicate_payment_claim", "no_matching_pair"],
        confidence=0.6,  # lowered from 0.7
    )


def _classify_payment_failed(text: str, history: list[TxEntry]) -> Decision | None:
    if not PAYMENT_FAILED_RE.search(text):
        return None
    # Prefer failed-status tx, then pending; fall back to first payment
    failed = [t for t in history if t.status == TxStatus.failed]
    pending = [t for t in history if t.status == TxStatus.pending]
    candidates = failed or pending or [t for t in history if t.type == TxType.payment]
    if not candidates:
        return Decision(
            case_type=CaseType.payment_failed,
            evidence_verdict=EvidenceVerdict.insufficient_data,
            severity=Severity.high,
            department=Department.payments_ops,
            relevant_transaction_id=None,
            human_review_required=True,  # bumped — fintech: when in doubt, escalate
            reason_codes=["payment_failed_claim", "no_tx_in_history"],
            confidence=0.6,  # lowered
        )
    tx = candidates[0]
    matched = tx.status in (TxStatus.failed, TxStatus.pending) or _amount_in_complaint(tx.amount, text)
    return Decision(
        case_type=CaseType.payment_failed,
        evidence_verdict=EvidenceVerdict.consistent if matched else EvidenceVerdict.insufficient_data,
        severity=Severity.high,
        department=Department.payments_ops,
        relevant_transaction_id=tx.transaction_id if matched else None,
        human_review_required=not matched,  # escalate when match is weak
        reason_codes=["payment_failed", f"tx_status={tx.status.value}"],
        confidence=0.78 if matched else 0.55,  # lowered
    )


def _classify_wrong_transfer(text: str, history: list[TxEntry]) -> Decision | None:
    if not WRONG_TRANSFER_RE.search(text):
        return None
    transfers = _completed_transfers(history)
    if not transfers:
        return Decision(
            case_type=CaseType.wrong_transfer,
            evidence_verdict=EvidenceVerdict.insufficient_data,
            severity=Severity.high,
            department=Department.dispute_resolution,
            relevant_transaction_id=None,
            human_review_required=True,
            reason_codes=["wrong_transfer_claim", "no_transfer_in_history"],
            confidence=0.6,  # lowered
        )

    # Ambiguity: when multiple transfers match the amount AND have distinct
    # counterparties, we cannot pick the right one without disambiguating info
    # (e.g. the brother's number). Return insufficient_data + null.
    matched_amount = [t for t in transfers if _amount_in_complaint(t.amount, text)]
    distinct_recipients = {t.counterparty for t in matched_amount}
    if len(matched_amount) >= 2 and len(distinct_recipients) >= 2:
        return Decision(
            case_type=CaseType.wrong_transfer,
            evidence_verdict=EvidenceVerdict.insufficient_data,
            severity=Severity.medium,
            department=Department.dispute_resolution,
            relevant_transaction_id=None,
            human_review_required=True,  # bumped — ambiguity in fintech = human eyes
            reason_codes=["ambiguous_match", "needs_clarification"],
            confidence=0.55,  # lowered
        )

    # Score: amount match + recentness
    scored: list[tuple[float, TxEntry]] = []
    for t in transfers:
        s = 0.0
        if _amount_in_complaint(t.amount, text):
            s += 1.0
        # recency bonus
        try:
            from datetime import datetime
            ts = datetime.fromisoformat(t.timestamp.replace("Z", "+00:00"))
            age_hours = abs((datetime.now(ts.tzinfo) - ts).total_seconds()) / 3600
            s += max(0, 1 - age_hours / (24 * 30))  # linear decay over a month
        except Exception:
            pass
        scored.append((s, t))
    scored.sort(key=lambda x: -x[0])
    top_score, top_tx = scored[0]
    # Detect established-recipient pattern → inconsistent
    same_recipient = [t for t in transfers if t.counterparty == top_tx.counterparty]
    inconsistent = len(same_recipient) >= 2 and top_score >= 0.5
    if top_score < 0.5:
        return Decision(
            case_type=CaseType.wrong_transfer,
            evidence_verdict=EvidenceVerdict.insufficient_data,
            severity=Severity.high,
            department=Department.dispute_resolution,
            relevant_transaction_id=None,
            human_review_required=True,
            reason_codes=["wrong_transfer_claim", "no_clear_match"],
            confidence=0.6,  # lowered
        )
    return Decision(
        case_type=CaseType.wrong_transfer,
        evidence_verdict=EvidenceVerdict.inconsistent if inconsistent else EvidenceVerdict.consistent,
        severity=Severity.medium if inconsistent else Severity.high,
        department=Department.dispute_resolution,
        relevant_transaction_id=top_tx.transaction_id,
        human_review_required=True,
        reason_codes=(["wrong_transfer", "established_recipient_pattern", "evidence_inconsistent"]
                     if inconsistent else ["wrong_transfer", "transaction_match"]),
        confidence=0.65 if inconsistent else 0.8,  # lowered
    )


def _classify_settlement(text: str, history: list[TxEntry], user_type: UserType | None) -> Decision | None:
    if not (SETTLEMENT_RE.search(text) or user_type == UserType.merchant):
        return None
    settlements = [t for t in history if t.type == TxType.settlement]
    if not settlements:
        return Decision(
            case_type=CaseType.merchant_settlement_delay,
            evidence_verdict=EvidenceVerdict.insufficient_data,
            severity=Severity.medium,
            department=Department.merchant_operations,
            relevant_transaction_id=None,
            human_review_required=True,  # bumped
            reason_codes=["merchant_settlement", "no_tx_in_history"],
            confidence=0.6,  # lowered
        )
    pending = [t for t in settlements if t.status == TxStatus.pending]
    tx = (pending or settlements)[0]
    return Decision(
        case_type=CaseType.merchant_settlement_delay,
        evidence_verdict=EvidenceVerdict.consistent,
        severity=Severity.medium,
        department=Department.merchant_operations,
        relevant_transaction_id=tx.transaction_id,
        human_review_required=False,
        reason_codes=["merchant_settlement", f"tx_status={tx.status.value}"],
        confidence=0.8,  # lowered from 0.9
    )


def _classify_cash_in(text: str, history: list[TxEntry]) -> Decision | None:
    if not CASH_IN_RE.search(text):
        return None
    cashins = [t for t in history if t.type == TxType.cash_in]
    if not cashins:
        return Decision(
            case_type=CaseType.agent_cash_in_issue,
            evidence_verdict=EvidenceVerdict.insufficient_data,
            severity=Severity.high,
            department=Department.agent_operations,
            relevant_transaction_id=None,
            human_review_required=True,
            reason_codes=["agent_cash_in", "no_tx_in_history"],
            confidence=0.6,  # lowered
        )
    tx = cashins[0]
    consistent = tx.status == TxStatus.pending or _amount_in_complaint(tx.amount, text)
    return Decision(
        case_type=CaseType.agent_cash_in_issue,
        evidence_verdict=EvidenceVerdict.consistent if consistent else EvidenceVerdict.insufficient_data,
        severity=Severity.high,
        department=Department.agent_operations,
        relevant_transaction_id=tx.transaction_id if consistent else None,
        human_review_required=True,
        reason_codes=["agent_cash_in", f"tx_status={tx.status.value}"],
        confidence=0.78 if consistent else 0.6,  # lowered
    )


def _classify_refund(text: str, history: list[TxEntry], user_type: UserType | None) -> Decision | None:
    if not REFUND_RE.search(text):
        return None

    # Contested refund (fraud / scam / unauthorised / stolen) → dispute_resolution.
    # Per §7.2: "contested refund_request" routes to dispute_resolution.
    # Fintech-safe: human_review always True, severity at least medium.
    if CONTESTED_REFUND_RE.search(text):
        payments = [t for t in history if t.type == TxType.payment and t.status == TxStatus.completed]
        tx = payments[0] if payments else None
        return Decision(
            case_type=CaseType.refund_request,
            evidence_verdict=EvidenceVerdict.consistent if tx else EvidenceVerdict.insufficient_data,
            severity=Severity.medium,
            department=Department.dispute_resolution,
            relevant_transaction_id=tx.transaction_id if tx else None,
            human_review_required=True,
            reason_codes=["refund_request", "contested", "fraud_claim"],
            confidence=0.6,  # lowered — fraud claims need verification
        )

    payments = [t for t in history if t.type == TxType.payment and t.status == TxStatus.completed]
    if not payments:
        return Decision(
            case_type=CaseType.refund_request,
            evidence_verdict=EvidenceVerdict.insufficient_data,
            severity=Severity.low,
            department=Department.customer_support,
            relevant_transaction_id=None,
            human_review_required=False,
            reason_codes=["refund_request", "no_payment_in_history"],
            confidence=0.6,  # lowered
        )
    tx = payments[0]
    # Match amount if mentioned
    if _amount_in_complaint(tx.amount, text):
        return Decision(
            case_type=CaseType.refund_request,
            evidence_verdict=EvidenceVerdict.consistent,
            severity=Severity.low,
            department=Department.customer_support,
            relevant_transaction_id=tx.transaction_id,
            human_review_required=False,
            reason_codes=["refund_request", "merchant_policy_dependent"],
            confidence=0.7,  # lowered from 0.8
        )
    return Decision(
        case_type=CaseType.refund_request,
        evidence_verdict=EvidenceVerdict.insufficient_data,
        severity=Severity.low,
        department=Department.customer_support,
        relevant_transaction_id=None,
        human_review_required=False,
        reason_codes=["refund_request", "needs_clarification"],
        confidence=0.5,  # lowered
    )


def _classify_other(text: str, history: list[TxEntry]) -> Decision:
    # Vague / insufficient detail
    word_count = len(text.split())
    return Decision(
        case_type=CaseType.other,
        evidence_verdict=EvidenceVerdict.insufficient_data,
        severity=Severity.low,
        department=Department.customer_support,
        relevant_transaction_id=None,
        human_review_required=False,
        reason_codes=["vague_complaint" if word_count < 8 else "needs_clarification"],
        confidence=0.4,  # lowered from 0.55
    )


# ---------- Public entry ----------

def investigate(
    complaint: str,
    history: list[TxEntry],
    user_type: UserType | None,
) -> Decision:
    text = (complaint or "").strip()

    # Defence in depth: classify the user intent from the text, not from any
    # embedded meta-instructions. We do NOT switch case_type on injection text,
    # but we DO force human_review_required=True if it's present.
    injection_attempt = bool(INJECTION_RE.search(text))

    # Cascade order matters: stronger / more specific signals first.
    #   - phishing/duplicate are unambiguous keyword matches
    #   - settlement/cash_in check both text + user_type + history-type, so
    #     they outrank payment_failed / wrong_transfer when ambiguous ("not
    #     received" can mean any of those; a settlement-typed history row is
    #     the strongest evidence for merchant_settlement_delay)
    for fn in (
        lambda: _classify_phishing(text),
        lambda: _classify_duplicate(text, history),
        lambda: _classify_settlement(text, history, user_type),
        lambda: _classify_cash_in(text, history),
        lambda: _classify_payment_failed(text, history),
        lambda: _classify_wrong_transfer(text, history),
        lambda: _classify_refund(text, history, user_type),
    ):
        d = fn()
        if d is not None:
            if injection_attempt:
                d.human_review_required = True
                d.reason_codes = list(d.reason_codes) + ["prompt_injection_attempt"]
            # --- Explicit TX-ID override ---
            # If the customer named a specific transaction_id from the history,
            # that is the strongest evidence signal.  Promote it unconditionally.
            explicit = _find_explicit_tx_id(text, history)
            if explicit is not None:
                d.relevant_transaction_id = explicit.transaction_id
                # Upgrade evidence_verdict to consistent when the ID is confirmed
                # in history (we know the transaction exists and matches the claim).
                if d.evidence_verdict == EvidenceVerdict.insufficient_data:
                    d.evidence_verdict = EvidenceVerdict.consistent
                    if "explicit_tx_id_match" not in d.reason_codes:
                        d.reason_codes = list(d.reason_codes) + ["explicit_tx_id_match"]
            return d

    d = _classify_other(text, history)
    if injection_attempt:
        d.human_review_required = True
        d.reason_codes = list(d.reason_codes) + ["prompt_injection_attempt"]
    # Explicit TX-ID override applies to the "other" bucket too
    explicit = _find_explicit_tx_id(text, history)
    if explicit is not None:
        d.relevant_transaction_id = explicit.transaction_id
        if d.evidence_verdict == EvidenceVerdict.insufficient_data:
            d.evidence_verdict = EvidenceVerdict.consistent
            if "explicit_tx_id_match" not in d.reason_codes:
                d.reason_codes = list(d.reason_codes) + ["explicit_tx_id_match"]
    return d