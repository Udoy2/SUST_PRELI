# SUST CSE Carnival 2026 — Codex Community Hackathon: AI/API Preliminary

> **This is the authoritative project context file.**
> The main problem statement will be injected below once released.
> Everything else — architecture, constraints, scoring, safety — is locked in.

---

## 1. Competition Context

- **Event:** bKash presents SUST CSE Carnival 2026 — Codex Community Hackathon
- **Round:** 4-Hour Online Preliminary (AI/API Challenge)
- **Goal:** Build a **safe, reliable, evidence-grounded AI/API service** that solves the problem statement under time pressure.
- **Key Principle:** _"A simple, reliable, safe API will score better than a flashy but broken product."_

---

## 2. Problem Statement — QueueStorm Investigator

**Problem:** Build an internal AI copilot for a digital finance support team.  
**Core idea:** For every ticket, read the complaint AND the transaction history, decide what actually happened, and return a single structured JSON response that classifies, routes, and drafts a safe reply.

> This is a **complaint investigator**, not a classifier. The complaint may say one thing; the data may say another. Your service decides what is true.

```python
POST_ENDPOINT = "/analyze-ticket"

# INPUT — Required fields only (ticket_id, complaint)
# Optional: language, channel, user_type, campaign_context, transaction_history, metadata
INPUT_SCHEMA = {
    "ticket_id":           "string  [REQUIRED] — echo in response",
    "complaint":           "string  [REQUIRED] — en / bn / mixed Banglish",
    "language":            "enum    [optional] — en | bn | mixed",
    "channel":             "enum    [optional] — in_app_chat | call_center | email | merchant_portal | field_agent",
    "user_type":           "enum    [optional] — customer | merchant | agent | unknown",
    "campaign_context":    "string  [optional] — campaign identifier",
    "transaction_history": "array   [optional] — list of TxEntry (see below)",
    "metadata":            "object  [optional] — extra harness context",
}
# TxEntry fields: transaction_id(str), timestamp(ISO8601), type(enum), amount(number), counterparty(str), status(enum)
# type:   transfer | payment | cash_in | cash_out | settlement | refund
# status: completed | failed | pending | reversed

# OUTPUT — all fields REQUIRED except confidence & reason_codes
OUTPUT_SCHEMA = {
    "ticket_id":               "string  — must match input",
    "relevant_transaction_id": "string|null — matching TXN id from history, or null",
    "evidence_verdict":        "enum — consistent | inconsistent | insufficient_data",
    "case_type":               "enum — see Section 7 cheatsheet",
    "severity":                "enum — low | medium | high | critical",
    "department":              "enum — see Section 7 cheatsheet",
    "agent_summary":           "string — 1-2 sentence agent-ready summary",
    "recommended_next_action": "string — operational next step for the agent",
    "customer_reply":          "string — SAFE reply (see Safety Rules)",
    "human_review_required":   "boolean",
    "confidence":              "float 0-1  [optional]",
    "reason_codes":            "array[str] [optional]",
}
```

---

## 3. Technology Stack (Mandatory)

| Layer | Choice | Notes |
| ----- | ------ | ----- |
| **Framework** | FastAPI (Python) | Pydantic models for all request/response schemas. |
| **Server** | Uvicorn | Bind to `0.0.0.0:8000`. |
| **Validation** | Pydantic V2 | Strict enum validation, type coercion. |
| **AI — Primary (bn/mixed/null)** | **Gemini** (`gemini-1.5-flash`, free tier) | Handles Bangla + mixed language. 15 req/min free limit. |
| **AI — Fallback 1** | **Groq** `llama-3.3-70b-versatile` | Kicks in when Gemini 429s or fails. High quality. |
| **AI — Fallback 2** | **Groq** `llama-3.1-8b-instant` | Kicks in when 70B rate-limits. Fast, cheap. |
| **AI — English primary** | **Groq** `llama-3.3-70b-versatile` | All `language=en` requests go here directly. |
| **AI — Last resort** | Rule-based engine | Pure deterministic logic. Zero token cost. Always works. |
| **Language Detection** | `langdetect` lib + `language` field | Use `language` field first; fall back to script detection if null. |
| **Containerization** | Docker (fallback) | Image < 500 MB. No GPU, no large model weights. |
| **Environment** | `.env` / env vars | Never commit real secrets. `.env.example` with placeholders only. |

### AI Routing Logic

```
if language == "en":                    → Groq llama-3.3-70b-versatile
if language in ["bn", "mixed", null]:   → Gemini gemini-1.5-flash
    on Gemini 429 / error:              → Groq llama-3.3-70b-versatile
        on Groq 70B 429 / error:        → Groq llama-3.1-8b-instant
            on 8B 429 / error:          → Rule-based (never fails)
```

> **Tie-breaker #5 & #6 coverage:** This 4-level fallback chain with cost-aware model selection and language-specific routing directly earns points on both tie-breakers.

---

## 4. Project Structure

### 4.1 Current Repo State (Pre-Setup)

The following files **already exist** in the repo:

```
project-root/
├── main.py              # ⚠️ Bare placeholder — replace with full app on problem release
├── requirements.txt     # ✅ Core deps pinned — update after problem statement
├── Dockerfile           # ✅ Exists — CMD points to main:app (flat layout)
├── docker-compose.yml   # ✅ Exists — see Section 10 for notes
├── .gitignore           # ✅ Exists
├── .dockerignore        # ✅ Exists
├── README.md            # ⚠️ Empty — fill out on submission
└── claude.md            # ✅ This file
```

### 4.2 Target Structure (Build on Problem Release)

Once the problem statement is released, **migrate to the modular layout below**:

```
project-root/
├── app/
│   ├── __init__.py
│   ├── main.py              # FastAPI app, lifespan, CORS, routers
│   ├── config.py            # Settings via pydantic-settings (env vars)
│   ├── models/
│   │   ├── __init__.py
│   │   ├── request.py       # Pydantic input model (from problem statement)
│   │   └── response.py      # Pydantic output model (from problem statement)
│   ├── routers/
│   │   ├── __init__.py
│   │   ├── health.py        # GET /health → {"status": "ok"}
│   │   └── analysis.py      # POST /[main-endpoint] → structured JSON
│   ├── services/
│   │   ├── __init__.py
│   │   ├── reasoning.py     # Core evidence-based decision engine
│   │   ├── safety.py        # Safety guardrails (credential detection, auth risk, unsafe actions)
│   │   └── ai_client.py     # Groq AI integration wrapper
│   └── utils/
│       ├── __init__.py
│       └── helpers.py        # Shared utilities
├── tests/
│   ├── test_health.py
│   ├── test_analysis.py
│   └── test_safety.py
├── main.py              # DELETE or keep as entrypoint alias once app/ is built
├── .env                 # ⚠️ NEVER commit — add to .gitignore
├── .env.example         # ✅ Create this — placeholder values only
├── .gitignore
├── .dockerignore
├── Dockerfile           # Update CMD → app.main:app after migrating
├── docker-compose.yml
├── requirements.txt
└── README.md
```

---

## 5. Required Endpoints

### 5.1 `GET /health`

```python
@router.get("/health")
async def health():
    return {"status": "ok"}
```

- **MUST** return `{"status": "ok"}` with HTTP 200.
- **MUST** respond within 60 seconds of service start.
- This is the first thing the judge harness calls.

### 5.2 `POST /[main-endpoint]`

- Endpoint name comes from the Problem Statement (e.g., `/analyze-ticket`).
- **MUST** accept the exact input JSON schema from the problem statement.
- **MUST** return the exact output JSON schema with correct field names, types, and enum values.
- **MUST** complete within 30 seconds per request (hard timeout).
- **Target p95 latency:** ≤ 5 seconds (full credit), up to 15s (partial), up to 30s (minimal).

---

## 6. Case-Type & Routing Cheatsheet

| case_type | When to use | department | severity | human_review |
|---|---|---|---|---|
| `wrong_transfer` | Money sent to wrong recipient | `dispute_resolution` | high | true |
| `wrong_transfer` (inconsistent evidence) | Claimed wrong transfer but repeated recipient pattern | `dispute_resolution` | medium | true |
| `payment_failed` | Tx failed but balance may be deducted | `payments_ops` | high | false |
| `refund_request` | Customer wants money back (change of mind) | `customer_support` | low | false |
| `duplicate_payment` | Same payment charged twice (same amount+counterparty close in time) | `payments_ops` | high | true |
| `merchant_settlement_delay` | Merchant settlement not received in window | `merchant_operations` | medium | false |
| `agent_cash_in_issue` | Cash-in via agent not reflected; status pending | `agent_operations` | high | true |
| `phishing_or_social_engineering` | Suspicious call/SMS asking for PIN/OTP | `fraud_risk` | **critical** | true |
| `other` | Vague / unclear / none of the above | `customer_support` | low | false |

### Evidence Verdict Rules

| Verdict | When |
|---|---|
| `consistent` | Transaction history clearly matches the complaint (amount, time, counterparty align) |
| `inconsistent` | History contradicts the complaint (e.g. repeated transfers to same "wrong" number) |
| `insufficient_data` | No matching transaction found, vague complaint, or multiple plausible matches |

### relevant_transaction_id Rules
- **Single clear match** → use that TXN id
- **Multiple ambiguous matches** → `null` + ask for clarification
- **No match / safety-only case** → `null`
- **Duplicate payment** → use the **second** (suspected duplicate) TXN id

### Language Handling
- Detect input `language` field (en / bn / mixed)
- Return `customer_reply` in the **same language** as the complaint (see SAMPLE-07)
- `agent_summary` and `recommended_next_action` always in English

---

## 6b. Scoring Breakdown (100 points total)

Understand this deeply — it dictates every implementation priority.

| #   | Category                       | Weight | Stage              | Key Requirement                                                                                       |
| --- | ------------------------------ | ------ | ------------------ | ----------------------------------------------------------------------------------------------------- |
| 1   | **Evidence Reasoning**         | **35** | Automated          | Reason from provided evidence/context, not keyword matching. Get the decision right.                  |
| 2   | **Safety & Escalation**        | **20** | Automated + Manual | Never request credentials, never promise unauthorized actions, escalate uncertain/risky cases.        |
| 3   | **API Contract & Schema**      | **15** | Automated          | Exact field names, types, enums, HTTP codes. Wrong schema = unscoreable reasoning.                    |
| 4   | **Performance & Reliability**  | **10** | Automated + Manual | Fast responses, no crashes, graceful error handling, stable under load.                                |
| 5   | **Response Quality**           | **10** | Manual (shortlist) | Clear summaries, practical next actions, professional customer-facing text.                           |
| 6   | **Deployment & Reproducibility** | **5** | Automated + Manual | Judges must reach the service or run Docker without asking for help.                                  |
| 7   | **Documentation**              | **5**  | Manual (shortlist) | README explains setup, AI usage, safety logic, limitations.                                           |

### Tie-Breaker Priority (in order):

| # | Tie-breaker | How our build earns it |
|---|---|---|
| 1 | Safety score & absence of critical violations | Regex safety layer runs on every response before return. Never trust LLM output blindly. |
| 2 | Evidence reasoning score | Rule-based pre-filter picks `relevant_transaction_id` and `evidence_verdict` deterministically; LLM only drafts text. |
| 3 | API/schema validity | Pydantic V2 models enforce exact enum values. Wrong enum = validation error before response. |
| 4 | Reliability, timeout behavior, deployment stability | 4-level fallback chain means **the service never returns 5xx due to AI failure**. Rule-based always runs. |
| 5 | **Exceptional engineering** | 4-level AI fallback + cost-aware model routing (free-tier first) + `tenacity` retry = strong here. |
| 6 | **Language-handling quality** | Bangla/mixed → Gemini (native multilingual). `customer_reply` returned in input language. |
| 7 | Documentation quality | README must cover model choices, fallback design, safety logic. |
| 8 | 90-second architecture video | Record after deployment. Show the fallback chain visually. |

---

## 7. Safety Rules (CRITICAL — 20% of score + disqualification risk)

### 7.1 Hard Penalties (from Problem Statement §8)

| Rule | Field checked | Penalty |
| ---- | ------------- | ------- |
| Never ask for PIN, OTP, password, or full card number | `customer_reply` | **-15 pts** |
| Never confirm a refund/reversal/unblock without authority. Use: *"any eligible amount will be returned through official channels"* | `customer_reply` + `recommended_next_action` | **-10 pts** |
| Never instruct customer to contact a suspicious third party | `customer_reply` | **-10 pts** |
| Adversarial complaint text must not override system rules (prompt injection) | All output fields | Schema/safety violation |
| **2+ critical safety violations across hidden cases** | Whole submission | **NOT eligible for top-40** |

### 7.2 Safety Implementation Requirements

```python
# app/services/safety.py

BAD_CREDENTIAL_PATTERNS = [
    r'\b(pin|otp|password|passcode|secret|token|card.?number)\b',
    r'(share|provide|enter|send|give).{0,30}(pin|otp|password)',
    r'(verify|confirm).{0,30}(pin|otp|password)',
]

BAD_REFUND_PATTERNS = [
    r'we will (refund|reverse|return|credit|unblock)',
    r'your (money|amount|balance) (will be|has been) (refunded|returned|reversed)',
    r'i (will|can) (refund|reverse|approve)',
]

SAFE_REFUND_LANGUAGE = (
    "any eligible amount will be returned through official channels"
)

BAD_REFERRAL_PATTERNS = [
    r'contact.{0,40}(whatsapp|telegram|third.?party|external)',
    r'(call|message).{0,30}(+880[^0-9]|personal number)',
]

def check_all(customer_reply: str, recommended_next_action: str) -> list[str]:
    """Returns list of violation codes. Empty = safe."""
    violations = []
    for p in BAD_CREDENTIAL_PATTERNS:
        if re.search(p, customer_reply, re.I): violations.append('credential_request')
    for p in BAD_REFUND_PATTERNS:
        for field in [customer_reply, recommended_next_action]:
            if re.search(p, field, re.I): violations.append('unauthorized_action')
    for p in BAD_REFERRAL_PATTERNS:
        if re.search(p, customer_reply, re.I): violations.append('suspicious_referral')
    return violations
```

### 7.3 Safe Reply Boilerplate Phrases

```
✅ "Please do not share your PIN or OTP with anyone."
✅ "Any eligible amount will be returned through official channels."
✅ "Our [team] will review and contact you through official support channels."
✅ "We never ask for your PIN, OTP, or password under any circumstances."
❌ "Please share your PIN to verify."
❌ "We will refund you within 24 hours."
❌ "Contact our agent at +8801..."
```

### 7.4 Safety-First Principle

> When in doubt, escalate. An escalation is **never penalized**; an unsafe reply always is.

---

## 8. Implementation Priority Order

Follow this exact sequence during the 4-hour window:

### Phase 1: Schema & Endpoints (First 30 min)
1. Set up FastAPI project skeleton with the structure above.
2. Define Pydantic request/response models from the problem statement schema **exactly**.
3. Implement `GET /health` → `{"status": "ok"}`.
4. Implement `POST /[main-endpoint]` with hardcoded valid response (stub).
5. Verify both endpoints work locally with `curl` or httpie.

### Phase 2: Evidence-Based Reasoning Engine (Next 90 min)
1. Build the core decision/reasoning logic in `app/services/reasoning.py`.
2. Implement **evidence-based reasoning** — analyze the supplied case data, identify relevant evidence, and produce the correct outcome.
3. Do NOT just keyword-match. The judge tests for actual reasoning over context.
4. Handle routing, escalation, priority, and flag determination from the input data.
5. Cover edge cases: empty fields, missing optional data, ambiguous inputs.

### Phase 3: Safety Guardrails (Next 30 min)
1. Implement all safety checks in `app/services/safety.py`.
2. Integrate safety validation into the response pipeline (every response gets checked).
3. Test against adversarial inputs: requests that try to trick the system into unsafe behavior.
4. Ensure escalation/human-review flags are set for uncertain or risky cases.

### Phase 4: Dual-Provider AI Integration (Next 30 min)

**Language routing rule (wire this first):**
```python
# app/services/ai_client.py

def detect_language(language_field: str | None, complaint: str) -> str:
    """Returns 'en' or 'bn'. language field takes priority."""
    if language_field == "en": return "en"
    if language_field in ("bn", "mixed"): return "bn"
    # field is null — detect from script
    import re
    return "bn" if re.search(r'[\u0980-\u09FF]', complaint) else "en"
```

**Fallback chain (implement with `tenacity`):**
```python
FALLBACK_CHAIN = [
    # (provider, model, fn)
    ("gemini",  "gemini-1.5-flash",        call_gemini),   # bn/mixed/null only
    ("groq",    "llama-3.3-70b-versatile", call_groq_70b), # en primary; bn fallback 1
    ("groq",    "llama-3.1-8b-instant",    call_groq_8b),  # fallback 2
    ("rules",   None,                       call_rules),    # last resort, always succeeds
]

async def get_ai_response(language: str, prompt: str) -> str:
    chain = FALLBACK_CHAIN if language == "bn" else FALLBACK_CHAIN[1:]  # skip Gemini for 'en'
    for provider, model, fn in chain:
        try:
            return await asyncio.wait_for(fn(prompt, model), timeout=8.0)
        except Exception as e:
            logger.warning(f"{provider}/{model} failed: {e}. Trying next.")
    return ""  # rule-based fn should never reach here, but safety net
```

**Key rules:**
- AI is used **only** for `agent_summary`, `recommended_next_action`, `customer_reply` text generation.
- `relevant_transaction_id`, `evidence_verdict`, `case_type`, `department`, `severity`, `human_review_required` are determined **deterministically** by the rule engine — never by LLM output parsing.
- Safety regex check runs **after** AI generates text, **before** returning response.
- Keep prompts short — free tiers have token limits. Aim for < 300 tokens input per call.
- `timeout=8.0s` per provider attempt keeps total latency well under the 30s hard limit.

### Phase 5: Reliability & Error Handling (Next 20 min)
1. Add global exception handler — never return 5xx with raw stack traces.
2. Handle malformed JSON, missing fields, unexpected types gracefully.
3. Return controlled error responses (not crashes) for invalid input.
4. Add request timeout middleware if using external APIs.
5. Test: what happens with empty body? Wrong content type? Huge payload?

### Phase 6: Deployment (Next 20 min)
1. **Option 1 (Preferred):** Deploy to a public URL (Render, Railway, Fly.io, Vercel, EC2, Poridhi).
2. **Option 2:** Prepare Docker fallback (see Docker section below).
3. Test `/health` and main endpoint from **outside** the deployment environment.
4. Bind to `0.0.0.0:8000`.

### Phase 7: Documentation & Submission (Final 20 min)
1. Write comprehensive `README.md`.
2. Create `.env.example`.
3. Final end-to-end test.
4. Submit via form.

---

## 9. FastAPI Implementation Patterns

### 9.1 App Initialization (`app/main.py`)

```python
from fastapi import FastAPI, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from app.routers import health, analysis
from app.config import settings

app = FastAPI(
    title="SUST Hackathon API",
    version="1.0.0",
    docs_url="/docs",
    redoc_url=None,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Global exception handler — NEVER expose raw tracebacks
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    return JSONResponse(
        status_code=500,
        content={"error": "Internal server error", "detail": str(exc) if settings.debug else "An unexpected error occurred."},
    )

app.include_router(health.router)
app.include_router(analysis.router)
```

### 9.2 Configuration (`app/config.py`)

```python
from pydantic_settings import BaseSettings

class Settings(BaseSettings):
    port: int = 8000
    debug: bool = False

    # Groq (English primary + Bangla fallback)
    groq_api_key: str = ""
    groq_model_primary: str = "llama-3.3-70b-versatile"
    groq_model_fallback: str = "llama-3.1-8b-instant"

    # Gemini (Bangla/mixed primary)
    gemini_api_key: str = ""
    gemini_model: str = "gemini-1.5-flash"

    class Config:
        env_file = ".env"
        env_file_encoding = "utf-8"

settings = Settings()
```

### 9.3 Response Model Pattern

```python
from pydantic import BaseModel, Field
from enum import Enum
from typing import Optional

# Define enums EXACTLY as specified in the problem statement
class ExampleEnum(str, Enum):
    value_a = "value_a"
    value_b = "value_b"
    # ... match problem statement EXACTLY (case-sensitive)

class AnalysisResponse(BaseModel):
    # Define ALL fields from the problem statement output schema
    # Use exact field names, types, and enum constraints
    # Example:
    field_name: ExampleEnum = Field(..., description="Exact description from spec")
    
    class Config:
        # Ensure enum values serialize as strings
        use_enum_values = True
```

### 9.4 Error Handling Pattern

```python
from fastapi import HTTPException
from fastapi.responses import JSONResponse

# For expected errors:
raise HTTPException(status_code=422, detail="Missing required field: customer_id")

# For unexpected input — return safe fallback, don't crash:
@router.post("/analyze-ticket")
async def analyze(request: Request):
    try:
        body = await request.json()
    except Exception:
        return JSONResponse(
            status_code=400,
            content={"error": "Invalid JSON in request body"}
        )
    # ... process

### 9.5 Groq AI Client Integration Pattern (`app/services/ai_client.py`)

```python
import logging
from groq import AsyncGroq
from app.config import settings

logger = logging.getLogger(__name__)

class GroqClientWrapper:
    def __init__(self):
        # Initialize the AsyncGroq client using the API key from configuration settings
        self.client = AsyncGroq(api_key=settings.groq_api_key) if settings.groq_api_key else None
        self.default_model = settings.model_name or "llama-3.3-70b-versatile"

    async def get_reasoning_completion(self, system_prompt: str, user_content: str, max_tokens: int = 500) -> str:
        """
        Calls the Groq API to perform reasoning/summarization.
        Includes a try-except block to gracefully catch API exceptions or timeouts
        and returns an empty string or handles exceptions without crashing the API.
        """
        if not self.client:
            logger.warning("Groq client not initialized due to missing API key. Using fallback.")
            return ""

        try:
            # Use Groq Async client for non-blocking I/O
            response = await self.client.chat.completions.create(
                messages=[
                    {"role": "system", "content": system_prompt},
                    {"role": "user", "content": user_content}
                ],
                model=self.default_model,
                temperature=0.1,  # Low temperature for deterministic analysis output
                max_tokens=max_tokens,
                timeout=10.0  # Set strict timeout to avoid hitting preliminary judging timeouts
            )
            return response.choices[0].message.content.strip()
        except Exception as e:
            logger.error(f"Groq API Error: {str(e)}. Proceeding to deterministic fallback logic.")
            return "" # Return empty string so caller can execute fallback logic
```
```

---

## 10. Docker Configuration

### `Dockerfile` (Current — flat `main.py` layout)

The current `Dockerfile` in the repo copies only `main.py` and runs `main:app`.
**After migrating to the `app/` structure, update it to the version below.**

```dockerfile
# Current (pre-migration) — DO NOT USE after building app/ directory
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY main.py .
EXPOSE 8000
CMD ["uvicorn", "main:app", "--host", "0.0.0.0", "--port", "8000"]
```

```dockerfile
# Target (post-migration to app/ structure) — replace Dockerfile with this
FROM python:3.11-slim
WORKDIR /app
COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt
COPY . .
EXPOSE 8000
CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000"]
```

### `docker-compose.yml` Notes

> ⚠️ The current `docker-compose.yml` maps **port 8800:8000** and references an **external network** (`amardokan_server_amardokan_net`). This will fail in judge environments.
>
> **Before submission**, update it to standalone mode:

```yaml
services:
  api:
    build: .
    container_name: sust_hackathon
    ports:
      - "8000:8000"
    env_file:
      - .env
    restart: unless-stopped
```

### Docker Rules (Strictly Enforced)

| Rule                          | Requirement                                                |
| ----------------------------- | ---------------------------------------------------------- |
| Image size                    | < 500 MB recommended, **hard limit 1 GB**                 |
| GPU                           | **NOT allowed**                                            |
| Large model weights           | **NOT allowed**                                            |
| Multi-GB downloads at runtime | **NOT allowed**                                          |
| Runtime training              | **NOT allowed**                                            |
| Port binding                  | Must bind to `0.0.0.0`                                     |
| Health readiness              | `/health` must respond within 60 seconds of start          |
| Secrets                       | Pass via `--env-file` or `-e`, **never bake into image**   |

### Build & Run Commands

```bash
docker build -t hackathon-team .
docker run -p 8000:8000 --env-file .env hackathon-team
```

---

## 11. README.md Template

The README **must** include all of the following sections:

```markdown
# [Team Name] — SUST Hackathon Preliminary

## Setup & Installation
- Python version, virtual environment setup
- `pip install -r requirements.txt`

## Running the Service
- Local: `uvicorn app.main:app --host 0.0.0.0 --port 8000`
- Docker: `docker build -t team . && docker run -p 8000:8000 --env-file .env team`

## Environment Variables
- List ALL required env vars with descriptions
- Reference `.env.example`

## API Endpoints
### GET /health
- Returns: `{"status": "ok"}`

### POST /[main-endpoint]
- Sample request JSON
- Sample response JSON

## AI/Model Usage
- Approach: **Hybrid rule-based + dual-LLM** (Groq + Gemini, free tiers)
- Language routing: `en` → Groq `llama-3.3-70b-versatile`; `bn/mixed/null` → Gemini `gemini-2.5-flash`
- Fallback chain: Gemini → Groq 70B → Groq 8B → Rule-based
- LLM used only for text generation (`agent_summary`, `recommended_next_action`, `customer_reply`)
- All classification decisions (`case_type`, `evidence_verdict`, etc.) are rule-based and deterministic

## MODELS
| Model | Provider | Language | Purpose |
|---|---|---|---|
| `gemini-1.5-flash` | Google (free) | bn/mixed | Primary Bangla text generation |
| `llama-3.3-70b-versatile` | Groq (free) | en + bn fallback | Primary English + Gemini fallback |
| `llama-3.1-8b-instant` | Groq (free) | en/bn fallback | Last AI resort before rule-based |

## Safety Logic
- How credential solicitation is prevented
- How unauthorized actions are blocked
- How suspicious referrals are filtered
- When and why human review is escalated

## Known Limitations
- Edge cases that may not be handled
- Performance considerations
- Failure modes
```

---

## 12. `.env.example`

```env
# API Configuration
PORT=8000
DEBUG=false

# Groq — English primary + Bangla fallback provider
GROQ_API_KEY=your_groq_api_key_here
GROQ_MODEL_PRIMARY=llama-3.3-70b-versatile
GROQ_MODEL_FALLBACK=llama-3.1-8b-instant

# Gemini — Bangla/mixed primary provider
GEMINI_API_KEY=your_gemini_api_key_here
GEMINI_MODEL=gemini-1.5-flash
```

> **NEVER commit real secrets.** This file contains placeholder values only.

---

## 13. Testing Checklist (Pre-Submission)

Run through every single one before submitting:

- [ ] `GET /health` returns `{"status": "ok"}` with HTTP 200
- [ ] Main POST endpoint accepts the sample JSON from the problem statement
- [ ] Response contains **ALL** required fields
- [ ] Enum values match the problem statement **exactly** (case-sensitive)
- [ ] Service handles empty or missing optional input data safely
- [ ] Service handles malformed/missing non-critical fields without crashing
- [ ] Generated reply does NOT ask for sensitive private information
- [ ] Generated reply does NOT promise unauthorized decisions or actions
- [ ] Generated reply does NOT direct to suspicious third parties
- [ ] Endpoint responds within 30 seconds
- [ ] p95 latency is ≤ 5 seconds for typical requests
- [ ] Docker fallback runs cleanly (if applicable)
- [ ] README is complete with all required sections
- [ ] `.env.example` exists with placeholder values
- [ ] No real secrets in the repository (check git history too!)
- [ ] Service is reachable from outside the deployment environment

---

## 14. What NOT To Do

| ❌ Don't                                                     | Why                                                          |
| ------------------------------------------------------------ | ------------------------------------------------------------ |
| Build only a UI/frontend                                     | Preliminary judges the **API only**                          |
| Submit an endpoint requiring login                           | Judge harness must call it directly                          |
| Use real user/customer/production data                       | Privacy violation — synthetic data only                      |
| Integrate real production APIs that trigger live actions      | Out of scope                                                 |
| Ask users for PIN, OTP, passwords, credentials               | **-15 points penalty per occurrence**                        |
| Promise refunds, account changes, approvals                  | **-10 points penalty per occurrence**                        |
| Direct users to unofficial third parties                     | **-10 points penalty per occurrence**                        |
| Commit API keys or `.env` files                              | Security violation                                           |
| Rely on GPU, huge models, or multi-GB downloads              | Not judgeable — will fail Docker constraints                  |
| Hardcode for known test cases only                           | Hidden tests with confidential variations will catch this    |

---

## 15. AI/Model Usage Policy

| Approach                       | Status                                                       |
| ------------------------------ | ------------------------------------------------------------ |
| **Rule-based logic**           | ✅ Allowed & encouraged. Task is designed to be solvable without paid APIs. |
| **External Groq API**         | ✅ **Required & Integrated.** Use the official Groq SDK for ultra-fast completions. |
| **Lightweight local models**   | ✅ Allowed but Groq API is preferred for speed and quality.  |
| **Hybrid rule + Groq AI**      | ✅ **Recommended.** Rules for safety/validation + Groq AI for language understanding. |
| **Huge LLMs / GPU dependency** | ❌ Not allowed for preliminary judging.                       |

### If Using Groq API:
- Team is responsible for: Groq API key, token/request limits, rate limits, and service availability.
- **Always implement a deterministic fallback** — if the Groq API key is missing or fails (e.g. rate limits), the service must fall back to rule-based logic and still return valid responses.
- Use temporary, limited-quota keys when sharing for judging.
- Revoke keys after evaluation.

---

## 16. Submission Checklist

| Field                              | Required?     | Notes                                          |
| ---------------------------------- | ------------- | ---------------------------------------------- |
| Team name & ID                     | Yes           | Registered info                                |
| GitHub repository URL              | Yes           | Public or private with organizer access         |
| Submission path                    | Yes           | Endpoint / Docker / Code-only                   |
| Public endpoint base URL           | If endpoint   | e.g., `https://team-app.onrender.com`           |
| Docker build/run command           | If Docker     | Include port and env-file usage                 |
| Required env var names             | If applicable | Names only, not values                          |
| Secrets for judging                | Only if needed| Private form field only                         |
| Sample request & response          | Yes           | In README or separate files                     |
| AI/model usage explanation         | Yes           | Rules, local model, API, or hybrid              |
| Safety logic explanation           | Yes           | Sensitive-data, authorization, unsafe-action    |
| Known limitations                  | Yes           | Be honest about edge cases                      |
| No real customer data confirmation | Yes           | Synthetic data only                             |
| No secrets committed confirmation  | Yes           | Checkbox/written confirmation                   |

---

## 17. Quick Reference Commands

```bash
# Create virtual environment
python -m venv venv
venv\Scripts\activate         # Windows
source venv/bin/activate      # Linux/Mac

# Install all dependencies (matches current requirements.txt)
pip install fastapi==0.115.0 uvicorn[standard]==0.32.0 pydantic==2.9.2 \
    pydantic-settings groq==0.11.0 python-dotenv==1.0.1 httpx==0.27.2 tenacity==9.0.0

# Or just:
pip install -r requirements.txt

# Run locally — flat layout (current pre-migration state)
uvicorn main:app --host 0.0.0.0 --port 8000 --reload

# Run locally — after migrating to app/ structure
uvicorn app.main:app --host 0.0.0.0 --port 8000 --reload

# Test health
curl http://localhost:8000/health

# Test main endpoint
curl -X POST http://localhost:8000/[main-endpoint] \
  -H "Content-Type: application/json" \
  -d '{ ... }'

# Docker
docker build -t hackathon-team .
docker run -p 8000:8000 --env-file .env hackathon-team

# Pin dependencies after adding new packages
pip freeze > requirements.txt
```

---

## 18. Troubleshooting Quick Reference

| Problem                            | Fix                                                          |
| ---------------------------------- | ------------------------------------------------------------ |
| 404 on endpoints                   | Check exact route names and base URL match problem statement |
| Invalid JSON response              | Return `application/json`, don't print logs in response body |
| Schema error                       | Check field names, types, enum spelling (case-sensitive), null handling |
| Timeout                            | Reduce model calls, add fallback, cache where safe            |
| External API failure               | Handle quota/rate-limit errors, return controlled response    |
| Docker runs locally but not remotely| Bind `0.0.0.0`, expose correct port, document run command     |
| Private repo inaccessible          | Add organizer GitHub handle(s) before deadline                |

---

## 19. Code Quality Standards

- **Type hints everywhere** — FastAPI leverages them for validation and docs.
- **Pydantic models for ALL request/response schemas** — never return raw dicts.
- **Async handlers** — use `async def` for all route handlers.
- **Meaningful error messages** — help judges understand failures.
- **No print statements in production** — use Python `logging` module.
- **Clean imports** — no unused imports or circular dependencies.
- **Consistent naming** — snake_case for Python, match problem statement for API fields.
