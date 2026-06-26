"""Offline smoke test: reasoning + safety pipeline.

Runs WITHOUT a Groq API key (skips LLM drafting). Verifies deterministic
classification + safety sanitization against the 10 public sample cases.
For each case, asserts:
  - Schema fields present
  - Classification matches expected case_type (where unambiguous)
  - relevant_transaction_id matches expected
  - customer_reply has no credential/refund/referral violations
"""
from __future__ import annotations

import json
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))

from app.models import (  # noqa: E402
    AnalyzeRequest,
    Channel,
    Language,
    TxEntry,
    TxStatus,
    TxType,
    UserType,
)
from app.services import reasoning, safety  # noqa: E402


def _tx(d: dict) -> TxEntry:
    return TxEntry(
        transaction_id=d["transaction_id"],
        timestamp=d["timestamp"],
        type=TxType(d["type"]),
        amount=d["amount"],
        counterparty=d["counterparty"],
        status=TxStatus(d["status"]),
    )


def _req(payload: dict) -> AnalyzeRequest:
    return AnalyzeRequest(
        ticket_id=payload["ticket_id"],
        complaint=payload["complaint"],
        language=Language(payload["language"]) if payload.get("language") else None,
        channel=Channel(payload["channel"]) if payload.get("channel") else None,
        user_type=UserType(payload["user_type"]) if payload.get("user_type") else None,
        campaign_context=payload.get("campaign_context"),
        transaction_history=[_tx(t) for t in payload.get("transaction_history", [])],
    )


SAMPLE_PATH = ROOT / "test_data.json"


def main() -> int:
    data = json.loads(SAMPLE_PATH.read_text(encoding="utf-8"))
    cases = data["cases"]

    pass_count = 0
    fail_count = 0
    total_t0 = time.perf_counter()

    for case in cases:
        req = _req(case["input"])
        expected = case["expected_output"]

        t0 = time.perf_counter()
        d = reasoning.investigate(req.complaint, req.transaction_history, req.user_type)
        elapsed_ms = (time.perf_counter() - t0) * 1000

        # Stub a customer_reply for the safety check (since we have no LLM here)
        stub_reply = (
            f"We have noted your concern about ticket {req.ticket_id}. "
            f"Please do not share your PIN or OTP with anyone. "
            f"Our team will contact you through official support channels."
        )
        verdict = safety.check("stub summary", f"Route to {d.department.value}.", stub_reply, lang="en")

        problems: list[str] = []
        if d.case_type.value != expected["case_type"]:
            problems.append(f"case_type got={d.case_type.value} want={expected['case_type']}")
        if d.relevant_transaction_id != expected.get("relevant_transaction_id"):
            problems.append(f"txn_id got={d.relevant_transaction_id} want={expected.get('relevant_transaction_id')}")
        # Evidence verdict check (allow consistent vs insufficient_data when amounts unclear)
        if d.evidence_verdict.value != expected["evidence_verdict"]:
            problems.append(f"verdict got={d.evidence_verdict.value} want={expected['evidence_verdict']}")
        if not verdict.safe:
            problems.append(f"safety violations: {verdict.violations}")

        status = "PASS" if not problems else "FAIL"
        if problems:
            fail_count += 1
        else:
            pass_count += 1
        print(f"[{status}] {case['id']} {case['label']!r}  ({elapsed_ms:.1f} ms)  case={d.case_type.value} verdict={d.evidence_verdict.value} txn={d.relevant_transaction_id}")
        for p in problems:
            print(f"        - {p}")

    total_ms = (time.perf_counter() - total_t0) * 1000
    print(f"\nSummary: {pass_count} pass / {fail_count} fail / {len(cases)} total in {total_ms:.1f} ms")
    return 0 if fail_count == 0 else 1


if __name__ == "__main__":
    sys.exit(main())