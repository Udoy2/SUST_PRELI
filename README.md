# QueueStorm Investigator

AI/API copilot for digital finance support teams — SUST CSE Carnival 2026 preliminary round.
Reads a customer complaint **and** recent transaction history, returns a single structured
JSON response that classifies, routes, and drafts a safe reply.

> Built to the Preliminary Problem Statement, Evaluation Rubric, and Team Instructions Manual.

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

```
POST /analyze-ticket
  │
  ▼
1. validate (Pydantic) ── 422 on bad input, 400 on malformed JSON
  │
  ▼
2. detect_language(field or script)
  │
  ▼
3. reasoning.investigate()  ──► case_type, evidence_verdict,
  │                            severity, department, txn_id,
  │                            human_review_required, reason_codes
  │                            (all deterministic, zero LLM)
  ▼
4. ai_client.generate_draft() ──► summary, action, reply, confidence
  │                                  8B first → 70B on conf < 0.7
  │                                  Bangla → 70B direct
  │                                  → deterministic template if all LLMs fail
  ▼
5. safety.check() ──► scrub credential / refund / referral violations,
  │                    force human_review_required=True if any found
  ▼
6. JSON response (Pydantic v2, exact field names + enums)
```

## MODELS

| Model | Provider | When used | Why |
|---|---|---|---|
| `llama-3.1-8b-instant` | Groq (free tier) | English / mixed / null — first attempt | Fast (~1s), cheap, sufficient for clear-cut cases |
| `llama-3.3-70b-versatile` | Groq (free tier) | Bangla always; English when 8B confidence < 0.7 | Stronger reasoning + multilingual quality |
| Rule-based templates | Local, deterministic | Only when both Groq calls fail (rate limit, network, JSON parse) | Guarantees a valid response — service never returns 5xx from AI failure |

LLM temperature is `0.1` (near-deterministic). Per-call timeout is `3.0s`, so the worst-case
chain is **8B (3s) → 70B (3s) → template (0ms) ≈ 6s** before the fallback path, well under
the 30s judge-harness ceiling and inside the p95 ≤ 5s full-credit window for typical cases.

### Token optimization

- System prompt ≈ 80 tokens (fixed).
- User content: ticket_id + language + structured decision + ≤3 transaction entries + complaint.
  Target **< 250 input tokens** per call.
- `max_tokens` capped at 180 (8B) / 220 (70B) / 280 (70B Bangla) — enough for the three
  output fields without bloat.
- Response asks for a single JSON object → no markdown stripping required beyond outer braces.

## Safety Logic

Implemented in [`app/services/safety.py`](app/services/safety.py). Runs **after** every
LLM call, **before** the response is returned. Catches and rewrites (English + Bangla
patterns; uses a 30-char negation window so "do not share your PIN" is preserved as a
warning, not flagged as a request):

| Pattern | Field(s) | Replaced with |
|---|---|---|
| Credential request (`please share your PIN`, `kindly provide OTP`, etc.) | `customer_reply` | "Please do not share your PIN or OTP with anyone." |
| Refund / reversal promise (`we will refund you`, `your money will be returned`, etc.) | `customer_reply`, `recommended_next_action` | "Any eligible amount will be returned through official channels." |
| Suspicious third-party referral (`contact us on WhatsApp`, `call +8801...`) | `customer_reply` | "Our team will contact you through official support channels." |
| Prompt injection residue (e.g. "ignore previous instructions" in reply) | `customer_reply` | Whole reply replaced with safe generic template |

If any violation is detected, `human_review_required` is forced to `true` as a defensive
default. **Prompt injection guard**: user complaint text is passed only in the `user`
content slot — never inside the fixed `system` prompt — so the safety rules cannot be
overridden by adversarial input. The deterministic reasoning engine also detects
injection attempts (`INJECTION_RE`) and forces `human_review_required=true` while still
classifying the actual user intent from the complaint.

The smoke test (`python tests/test_smoke.py`) exercises both safe boilerplate (passes
through) and adversarial examples (caught and rewritten) against the rubric's penalty table.

## Evidence Reasoning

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

Ambiguity guard: when ≥2 transactions match the complaint amount and have distinct
counterparties, the service returns `relevant_transaction_id: null` and `insufficient_data`
rather than guessing (matches SAMPLE-08 expected behaviour).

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

Two test suites:

```bash
# Offline smoke test (10 public samples, deterministic pipeline)
python tests/test_smoke.py

# Hidden-test-style coverage (5 categories: normal, ambiguous, safety, multilingual, malformed)
python tests/test_hidden.py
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

- **English-only reasoning keywords** in `reasoning.py`. Bangla keywords (e.g. `এজেন্ট`) are
  included for the most common patterns, but the LLM produces the actual Bangla text draft.
  Without a Groq key, Bangla inputs fall back to a fixed Bangla template.
- **Phone-number matching** uses last-8-digit suffix. Recipients with completely different
  numbers won't be linked as established pattern. Acceptable for the test data's scale (2-5
  transactions per ticket).
- **No live deployment.** This repository ships a runnable service + Docker image; hosting
  on Render / Railway / Fly / EC2 / Poridhi is a deployment step, not a code step.
- **Rate-limit behaviour**: when Groq returns 429, the service tries the next tier with the
  same per-call timeout. If both tiers fail in quick succession, the deterministic template
  is returned (no 5xx).
- **Prompt-injection** is handled by keeping user text out of the system prompt and running
  the safety regex on every LLM output. More sophisticated attacks (Unicode homoglyphs,
  language-switching) are not exhaustively tested against the public sample.

## Files

```
SUST_PRELI/
├── app/                      Application code (see Architecture above)
├── tests/
│   ├── test_smoke.py         Offline smoke test (10 public samples, deterministic)
│   └── test_hidden.py        Hidden-test-style: 5 categories, 26 sub-cases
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
