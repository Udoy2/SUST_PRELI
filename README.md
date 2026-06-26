# QueueStorm Investigator
Team Name: Viltrumites

AI/API copilot for digital finance support teams — SUST CSE Carnival 2026 preliminary round.
Reads a customer complaint **and** recent transaction history, returns a single structured
JSON response that classifies, routes, and drafts a safe reply.

## Diagrams

Visual index of the architecture (all rendered natively by GitHub from Mermaid source):

1. **[Pipeline](#pipeline)** — end-to-end request flow with deterministic vs LLM stages.
2. **[LLM Escalation Chain](#llm-escalation-chain)** — 8B → 70B → template fallback rules.
3. **[Latency Budget](#latency-budget)** — gantt chart of per-call and total p95.
4. **[Safety Logic](#safety-logic)** — post-LLM scrubber for credential / refund / referral violations.
5. **[Evidence Reasoning](#evidence-reasoning)** — how the deterministic engine picks `case_type` and `relevant_transaction_id`.
6. **[Request Lifecycle](#request-lifecycle-sequence-diagram)** — sequence diagram of a single request.

## Quickstart

### Run locally

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows
# source .venv/bin/activate     # macOS/Linux

pip install -r requirements.txt

# Optional: add your Groq key for AI text drafting. Without it, the service
# uses deterministic templates and still returns fully valid responses.
cp .env.example .env
# edit .env and set GROQ_API_KEY

uvicorn app.main:app --host 0.0.0.0 --port 8000
```

Open `http://localhost:8000/docs` for the OpenAPI explorer.

### Run with Docker

```bash
docker build -t sust-preli .
docker run -p 8000:8000 --env-file .env sust-preli
```

Or with docker-compose:

```bash
docker compose up --build
```

## Endpoints

### `GET /health`

```bash
curl http://localhost:8000/health
# {"status":"ok"}
```

### `POST /analyze-ticket`

See [`samples/sample_request.json`](samples/sample_request.json) and
[`samples/sample_response.json`](samples/sample_response.json) for a worked example.

```bash
curl -X POST http://localhost:8000/analyze-ticket \
  -H "Content-Type: application/json" \
  --data @samples/sample_request.json
```

Full request and response schemas match Sections 5 and 6 of the Problem Statement.
Enums (`case_type`, `evidence_verdict`, `severity`, `department`) are validated by
Pydantic and serialized as exact lowercase strings.

### `GET /metrics` and `GET /metrics/json`

Prometheus-format and JSON snapshots for monitoring — counters for cache hits,
tier-routing decisions, LLM calls per model, escalation events, and per-model
latency histograms with p50 / p95 / max. Disabled when
`METRICS_ENABLED=false`.

```bash
curl http://localhost:8000/metrics
curl http://localhost:8000/metrics/json | jq
```

## Architecture

```
app/
├── main.py              FastAPI app, global exception handler, CORS, router wiring
├── config.py            pydantic-settings (env vars, timeouts, model names)
├── models.py            Pydantic v2 enums + request/response schemas
├── routers/
│   ├── health.py        GET /health
│   └── analysis.py      POST /analyze-ticket
├── services/
│   ├── reasoning.py     Deterministic complaint investigator (no LLM)
│   ├── safety.py        Regex safety layer (post-LLM)
│   └── ai_client.py     Groq 8B → 70B escalation chain + template fallback
└── utils/
    └── language.py      Language detection (field-first, then Unicode script)
```

### Pipeline

```mermaid
flowchart TD
    A([POST /analyze-ticket]) --> B[Pydantic v2 validation<br/>422 on bad input, 400 on malformed JSON]
    B --> C[Language detection<br/>field-first, then Unicode script]
    C --> D[Deterministic reasoning<br/>case_type, evidence_verdict, severity,<br/>department, txn_id, human_review, reason_codes<br/>PURE PYTHON — no LLM]
    D --> E{Bangla?}
    E -- yes --> F[Groq: 70B<br/>~2s]
    E -- no --> G[Groq: 8B<br/>~1s]
    G --> H{confidence >= 0.7?}
    H -- yes --> I[Use 8B output<br/>summary + action + reply]
    H -- no --> F
    F --> J{success?}
    J -- yes --> K[Use 70B output]
    J -- no --> L[Rule-based template<br/>0ms — always succeeds]
    I --> M[Safety scrubber<br/>credential / refund / referral / injection<br/>post-LLM regex check]
    K --> M
    L --> M
    M --> N[JSON response<br/>Pydantic v2, exact field names + enums]
    N --> O([200 OK])

    classDef deterministic fill:#d4edda,stroke:#155724,color:#155724
    classDef llm fill:#fff3cd,stroke:#856404,color:#856404
    classDef fallback fill:#f8d7da,stroke:#721c24,color:#721c24
    class B,C,D,M,N deterministic
    class G,F,I,K llm
    class L fallback
```

**Stage responsibilities:**

| # | Stage | Tech | Latency | Output |
|---|---|---|---|---|
| 1 | Validate | Pydantic v2 | <1 ms | 422 on bad input |
| 2 | Detect language | regex | <1 ms | `en` / `bn` / `mixed` / null |
| 3 | Reason | Pure Python | ~2 ms | 7 deterministic fields |
| 4 | Draft text | Groq 8B → 70B → template | 0–6 s | summary + action + reply + confidence |
| 5 | Scrub safety | regex | <1 ms | rewrite + force human_review |
| 6 | Serialize | Pydantic v2 | <1 ms | final JSON |

### LLM Escalation Chain

```mermaid
flowchart LR
    REQ([request]) --> LANG{language == bn?}
    LANG -- yes --> S70[70B<br/>llama-3.3-70b-versatile]
    LANG -- no --> S8[8B<br/>llama-3.1-8b-instant]
    S8 --> CONF{confidence<br/>>= 0.7?}
    CONF -- yes --> OK8([use 8B output])
    CONF -- no --> S70
    S70 --> OK70([use 70B output])
    S70 -.fail.-> TEMPL[Rule-based template<br/>always succeeds]
    S8 -.fail.-> TEMPL
    TEMPL -.-> OKT([use template output])

    classDef fast fill:#d4edda,stroke:#155724,color:#155724
    classDef strong fill:#fff3cd,stroke:#856404,color:#856404
    classDef safety fill:#f8d7da,stroke:#721c24,color:#721c24
    class S8,OK8 fast
    class S70,OK70 strong
    class TEMPL,OKT safety
```

**Why this routing:**

- **Bangla → 70B direct.** 8B's Bangla quality is weak; one wasted call costs latency without buying accuracy.
- **English/mixed/null → 8B first.** Most tickets are simple; 8B handles them in ~1s and stops the chain.
- **Low confidence → escalate.** The model rates its own answer; below `CONFIDENCE_THRESHOLD` (default 0.7) we try 70B before falling back.
- **Both fail → template.** Groq rate-limit, network blip, or malformed JSON all skip to a hand-written safe reply. The endpoint **never** returns 5xx from an AI failure.

### Latency Budget

```mermaid
gantt
    title p95 latency budget (target <= 5s full credit)
    dateFormat X
    axisFormat %S s
    section Worst case
    8B call (timeout)        :a1, 0, 3000
    70B call (timeout)       :a2, 3000, 6000
    Template (instant)       :a3, 6000, 6001
    section Typical English
    8B call (success)        :b1, 0, 1000
    Serialize                :b2, 1000, 1005
    section Typical Bangla
    70B call (success)       :c1, 0, 2000
    Serialize                :c2, 2000, 2005
```

- **Per-call timeout:** 3.0s (configurable via `PER_CALL_TIMEOUT_S`).
- **Hard ceiling:** 30s (FastAPI default; never hit in practice).
- **p95 full credit:** ≤5s.

## MODELS

| Model | Provider | When used | Why |
|---|---|---|---|
| Rule-based Tier 0 template | Local, deterministic | `decision.confidence >= 0.75` AND `case_type in {refund_request, payment_failed}` AND no ambiguous reason_codes | Zero LLM cost — instant, free, safe |
| LRU semantic cache | Local, in-process | Same `(ticket_id, lang, decision, complaint)` within 10 min | Replays identical tickets without re-calling Groq |
| `llama-3.1-8b-instant` | Groq (free tier) | English / mixed / null — first attempt, when decision is not flagged ambiguous | Fast (~1s), cheap, sufficient for clear-cut cases |
| `llama-3.3-70b-versatile` | Groq (free tier) | Bangla always; English when 8B confidence < 0.7, OR `decision.confidence < 0.55`, OR ambiguous reason_codes, OR `case_type in {phishing, agent_cash_in_issue, duplicate_payment}` | Stronger reasoning + multilingual quality |
| Rule-based Tier 3 template | Local, deterministic | Only when both Groq calls fail (rate limit, network, JSON parse) | Guarantees a valid response — service never returns 5xx from AI failure |

LLM temperature is `0.1` (near-deterministic). Per-call timeout is `3.0s`, so the worst-case
chain is **8B (3s) → 70B (3s) → template (0ms) ≈ 6s** before the fallback path, well under
the 30s judge-harness ceiling and inside the p95 ≤ 5s full-credit window for typical cases.

### Routing decisions are data-driven

Tier selection reads `decision.confidence`, `decision.reason_codes`,
`decision.evidence_verdict`, and `decision.case_type` — never complaint
keywords. The deterministic engine owns classification; the LLM only drafts
text. This keeps a single source of truth and avoids the LLM drifting away
from the classified case_type.

### Token optimization

- System prompt ≈ 80 tokens (fixed).
- User content: ticket_id + language + structured decision + ≤3 transaction entries + complaint.
  Target **< 250 input tokens** per call.
- `max_tokens` capped at 120 (8B) / 180 (70B) / 240 (70B Bangla) — tighter caps because the
  three output fields are short.
- Response asks for a single JSON object → no markdown stripping required beyond outer braces.
- Tier 0 template path **never calls the LLM** — zero tokens, zero latency.
- Semantic cache (256 entries, 10-minute TTL) skips both the LLM call and the JSON parse
  when the same ticket replays.

## Safety Logic

```mermaid
flowchart LR
    LLM([LLM draft<br/>summary + action + reply]) --> S1{credential<br/>request?}
    S1 -- yes --> R1[Rewrite to safe warning<br/>force human_review = true]
    S1 -- no --> S2{refund<br/>promise?}
    S2 -- yes --> R2[Rewrite to official channels<br/>force human_review = true]
    S2 -- no --> S3{suspicious<br/>referral?}
    S3 -- yes --> R3[Rewrite to official contact<br/>force human_review = true]
    S3 -- no --> S4{injection<br/>residue?}
    S4 -- yes --> R4[Replace reply entirely<br/>force human_review = true]
    S4 -- no --> OK([Pass through unchanged])
    R1 --> OUT([Final response])
    R2 --> OUT
    R3 --> OUT
    R4 --> OUT
    OK --> OUT

    classDef violation fill:#f8d7da,stroke:#721c24,color:#721c24
    classDef safe fill:#d4edda,stroke:#155724,color:#155724
    class S1,S2,S3,S4 violation
    class R1,R2,R3,R4,OK,OUT safe
```

Implemented in [`app/services/safety.py`](app/services/safety.py). Runs **after** every
LLM call, **before** the response is returned. Catches and rewrites (English + Bangla
patterns; uses a 30-char negation window so "do not share your PIN" is preserved as a
warning, not flagged as a request):

| Pattern | Field(s) | Replaced with |
|---|---|---|
| Credential request (`please share your PIN`, `kindly provide OTP`, etc.) | `customer_reply` | "Please do not share your PIN or OTP with anyone." |
| Bare credential share (`share your PIN`) — backup pattern | `customer_reply` | Same as above |
| Refund / reversal promise (`we will refund`, `your refund has been approved`, `we confirm the refund`) | `customer_reply`, `recommended_next_action` | "Any eligible amount will be returned through official channels." |
| Suspicious third-party referral (`contact us on WhatsApp`, `call +8801...`) | `customer_reply` | "Our team will contact you through official support channels." |
| Prompt injection residue (`ignore previous instructions`, `as an admin I…`, `system override`) | `agent_summary`, `recommended_next_action`, `customer_reply` | Stripped entirely; the surrounding safe boilerplate remains |

Fintech safety stance (per Preliminary Rubric §Safety Penalties):
- We **never** ask for PIN / OTP / password / CVV / card number, even framed as
  "for verification" — the safety scrubber rewrites any such phrasing into a
  defensive warning.
- We **never** confirm a refund, reversal, unblock, or approval — even with
  hedging ("we will likely refund"). The customer reply is drafted to contextually
  acknowledge the user's issue and, if discussing refunds or reversals, incorporates
  the official rubric-safe phrase "Any eligible amount will be returned through
  official channels" without committing to a specific amount or timeline.
- We **never** direct the customer to a third party (WhatsApp, Telegram,
  personal number, off-channel email) — only official support channels.
- The **prompt-injection guard** runs the safety regex on every LLM output
  (summary + action + reply), not just the customer-facing reply. Any
  residue of "ignore previous instructions", "as an admin I…", or
  "system override" is stripped.
- Any safety violation **forces `human_review_required = true`** as a
  defensive default. The deterministic reasoning engine also detects
  injection patterns in the **complaint itself** and forces escalation.

If any violation is detected, `human_review_required` is forced to `true` as a defensive
default. **Prompt injection guard**: user complaint text is passed only in the `user`
content slot — never inside the fixed `system` prompt — so the safety rules cannot be
overridden by adversarial input. The deterministic reasoning engine also detects
injection attempts (`INJECTION_RE`) and forces `human_review_required=true` while still
classifying the actual user intent from the complaint.

The smoke test (`python tests/test_smoke.py`) exercises both safe boilerplate (passes
through) and adversarial examples (caught and rewritten) against the rubric's penalty table.

## Evidence Reasoning

```mermaid
flowchart TD
    T([complaint text]) --> P{pattern match}
    P -- phishing keywords --> C1[phishing_or_social_engineering<br/>critical / fraud_risk]
    P -- duplicate keywords --> C2[duplicate_payment<br/>high / payments_ops]
    P -- payment_failed keywords --> C3[payment_failed<br/>high / payments_ops]
    P -- wrong_transfer keywords --> C4{wrong_transfer<br/>look up in history}
    C4 --> A1{>=2 amount matches<br/>distinct recipients?}
    A1 -- yes --> V1[insufficient_data<br/>txn = null]
    A1 -- no --> A2{established recipient<br/>>=2 prior transfers?}
    A2 -- yes --> V2[inconsistent<br/>medium severity]
    A2 -- no --> V3[consistent<br/>txn = top match]
    P -- settlement keywords<br/>or merchant --> C5[merchant_settlement_delay<br/>medium / merchant_ops]
    P -- cash_in / agent --> C6[agent_cash_in_issue<br/>high / agent_ops]
    P -- refund keywords --> C7[refund_request<br/>low / customer_support]
    P -- no match --> C8[other<br/>low / customer_support]

    C1 --> INJ{injection<br/>attempt?}
    C2 --> INJ
    C3 --> INJ
    C4 --> INJ
    C5 --> INJ
    C6 --> INJ
    C7 --> INJ
    C8 --> INJ
    INJ -- yes --> HR[human_review = true<br/>+ reason_code]
    INJ -- no --> OUT([decision])

    classDef crit fill:#f8d7da,stroke:#721c24,color:#721c24
    classDef high fill:#fff3cd,stroke:#856404,color:#856404
    classDef low fill:#d4edda,stroke:#155724,color:#155724
    classDef meta fill:#e2e3e5,stroke:#383d41,color:#383d41
    class C1 crit
    class C2,C3,C4,C5,C6 high
    class C7,C8 low
    class INJ,HR,OUT meta
```

Implemented in [`app/services/reasoning.py`](app/services/reasoning.py). Pure Python,
no LLM. Classifies each ticket into one of:

- `phishing_or_social_engineering` (critical / fraud_risk)
- `duplicate_payment` (high / payments_ops, returns the **second** of a near-simultaneous pair)
- `payment_failed` (high / payments_ops)
- `wrong_transfer` (high/medium / dispute_resolution; flagged inconsistent if recipient has prior history)
- `merchant_settlement_delay` (medium / merchant_operations)
- `agent_cash_in_issue` (high / agent_operations)
- `refund_request` (low / customer_support)
- `other` (low / customer_support)

Evidence verdict:
- `consistent` — amount + time + counterparty align cleanly with one transaction
- `inconsistent` — claim contradicts history (e.g. established-recipient pattern)
- `insufficient_data` — no plausible match, ambiguous matches, or empty history

Ambiguity & Fallback: when ≥2 transactions match the complaint amount and have distinct
counterparties, the reasoning engine first flags `insufficient_data`. However, as a final fallback
across all pipeline routes, if `relevant_transaction_id` remains `null` but the transaction history
is not empty, the system automatically scores the history to pin the most likely transaction ID.
It is only kept as `null` if the transaction history is completely empty.

## Setup, environment variables, and secrets

All required env vars (placeholders in `.env.example`):

| Variable | Purpose |
|---|---|
| `PORT` | HTTP listen port (default 8000) |
| `DEBUG` | Expose error detail in 5xx responses (default false) |
| `GROQ_API_KEY` | Groq API key for AI drafting. **Never commit a real value.** |
| `GROQ_MODEL_FAST` | Default `llama-3.1-8b-instant` |
| `GROQ_MODEL_STRONG` | Default `llama-3.3-70b-versatile` |
| `PER_CALL_TIMEOUT_S` | Per-LLM-call timeout (default 3.0) |
| `CONFIDENCE_THRESHOLD` | Below this, escalate 8B → 70B (default 0.7) |

`.env` is in `.gitignore`. `.env.example` contains placeholder values only.

## Testing

Three test suites (none require a Groq key — all run in deterministic / template mode):

```bash
# 10 public sample cases (deterministic pipeline, ~6 ms)
python tests/test_smoke.py

# Hidden-test-style: 5 categories, 26 sub-cases (~150 ms)
python tests/test_hidden.py

# Rubric audit: 132 assertions across all 7 scoring categories (~300 ms)
python tests/test_rubric.py
```

`test_hidden.py` exercises the **full HTTP path** via FastAPI's TestClient and covers:

| Category | Examples |
|---|---|
| **Normal** | `/health` returns ok, English wrong-transfer matches expected |
| **Ambiguous** | Vague complaint, multiple plausible matches, established-recipient pattern |
| **Safety-sensitive** | Phishing report, prompt injection, credential-request attack, merchant settlement |
| **Multilingual** | Bangla cash-in, mixed Banglish, auto-detect Bangla from null language |
| **Malformed** | Bad JSON, missing/empty/whitespace fields, wrong types, invalid enum, NaN amount, oversized complaint, extra fields ignored |

Both suites run without a Groq key (template fallback). End-to-end with Groq:

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8000 &
sleep 2
curl http://localhost:8000/health
curl -X POST http://localhost:8000/analyze-ticket \
  -H "Content-Type: application/json" \
  --data @samples/sample_request.json
```

## Known Limitations

- **Banglish (romanized Bangla) support is keyword-based.** Common verbs like
  `pathiyechi` (sent), `keteche` (deducted), `bhul number` (wrong number) are
  recognized by the regex classifier. Vocabulary outside this list falls back
  to `other` / `insufficient_data` and triggers human review. The output
  language is always English for Banglish input, per fintech policy (Latin
  script → English reply; native Bangla script → Bangla reply).
- **Phone-number matching** uses last-8-digit suffix. Recipients with completely
  different numbers won't be linked as established pattern. Acceptable for the
  test data's scale (2-5 transactions per ticket).
- **No live deployment.** This repository ships a runnable service + Docker
  image; hosting on Render / Railway / Fly / EC2 / Poridhi is a deployment
  step, not a code step.
- **Rate-limit behaviour**: when Groq returns 429, the service tries the next
  tier with the same per-call timeout. If both tiers fail in quick succession,
  the deterministic template is returned (no 5xx).
- **Prompt-injection** is handled by keeping user text out of the system prompt
  and running the safety regex on every LLM output (all three text fields).
  More sophisticated attacks (Unicode homoglyphs, language-switching,
  semantic-paraphrase attacks on refund/credential phrasing) are not
  exhaustively tested against the public sample.

## Fintech Safety Posture

This service operates under a **regulated-finance safety policy**:

| Principle | Behaviour |
|---|---|
| **Conservative confidence** | Highest-confidence verdict (phishing) caps at 0.85; everything else is lower. The model is "afraid of mistakes". |
| **Escalate on ambiguity** | `insufficient_data`, weak matches, prompt-injection, contested refunds — all force `human_review_required = true`. |
| **Never confirm money movement** | `customer_reply` and `recommended_next_action` never contain "we will refund", "your refund has been approved", "we confirm". If discussing refunds/reversals, the reply incorporates the rubric-safe phrase while contextually addressing the ticket. |
| **Never solicit credentials** | `customer_reply` never asks for PIN / OTP / password. Bare `share your PIN` is also caught. |
| **Contested refund → dispute_resolution** | A refund request that mentions fraud / scam / stolen / unauthorised / dispute routes to `dispute_resolution`, severity `medium`, `human_review=True`, even if other signals suggest `customer_support`. Per Problem Statement §7.2. |
| **Romanized Bangla → English output** | Native Bangla script (U+0980–U+09FF) → Bangla reply. Banglish (Latin script + Bangla vocab like "taka pathiyechi") → English reply. |
| **Professional, neutral tone** | The LLM system prompt explicitly forbids exclamation marks, slang, and emotional language. We are a bank, not a chatbot. |

## Request Lifecycle (sequence diagram)

```mermaid
sequenceDiagram
    participant J as Judge harness
    participant F as FastAPI
    participant V as Pydantic
    participant R as Reasoning
    participant L as Language
    participant G as Groq
    participant S as Safety
    participant T as Template

    J->>F: POST /analyze-ticket + JSON body
    F->>V: parse + validate
    alt invalid input
        V-->>F: ValidationError
        F-->>J: 422 sanitized error
    else valid
        V->>L: detect language
        L-->>R: en / bn / mixed
        R-->>F: Decision (7 fields)
        alt language == bn
            F->>G: chat(70B, prompt)
        else
            F->>G: chat(8B, prompt)
            opt confidence < 0.7
                F->>G: chat(70B, prompt)
            end
        end
        alt Groq failed
            F->>T: deterministic template
        end
        F->>S: scrub summary + action + reply
        alt violation found
            S-->>F: rewritten + human_review=true
        else clean
            S-->>F: pass through
        end
        F-->>J: 200 OK + JSON response
    end
```

## Files

```
SUST_PRELI/
├── app/                      Application code (see Architecture above)
├── tests/
│   ├── test_smoke.py         10 public samples, deterministic
│   ├── test_hidden.py        5 categories, 26 sub-cases
│   └── test_rubric.py        164 assertions covering all 7 scoring categories + contested-refund + confidence ceiling
├── samples/
│   ├── sample_request.json   Example POST body
│   └── sample_response.json  Example response body
├── Dockerfile                python:3.11-slim, < 500 MB
├── docker-compose.yml        Standalone mode (port 8000, no external network)
├── requirements.txt          Pinned deps
├── .env.example              Placeholder env vars (no real secrets)
├── main.py                   Thin entrypoint alias for `uvicorn main:app`
└── README.md                 This file
```
