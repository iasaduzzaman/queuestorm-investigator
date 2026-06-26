# QueueStorm Investigator

> **bKash presents SUST CSE Carnival 2026 — Codex Community Hackathon**
> AI/API SupportOps service for digital-finance support triage.
> Implements `GET /health` and `POST /analyze-ticket` per the preliminary problem statement.

[![python](https://img.shields.io/badge/python-3.12-blue)](https://www.python.org/) [![framework](https://img.shields.io/badge/FastAPI-0.115-009688)](https://fastapi.tiangolo.com/) [![license](https://img.shields.io/badge/license-MIT-lightgrey)](#license)

---

## What this service does

A support agent pastes a customer complaint plus 2–5 recent transactions.
The service returns a single structured JSON object that:

1. **Identifies** which transaction the complaint refers to
   (`relevant_transaction_id`, or `null`).
2. **Verifies** whether the data supports the complaint (`consistent` /
   `inconsistent` / `insufficient_data`).
3. **Classifies** the case (`wrong_transfer`, `payment_failed`,
   `refund_request`, `duplicate_payment`,
   `merchant_settlement_delay`, `agent_cash_in_issue`,
   `phishing_or_social_engineering`, `other`).
4. **Routes** it to the right department
   (`customer_support` / `dispute_resolution` / `payments_ops` /
   `merchant_operations` / `agent_operations` / `fraud_risk`).
5. **Drafts** a safe customer reply and a recommended next action.
6. **Flags** whether human review is required.

It is a **support copilot**, not an autonomous financial decision maker.
It never confirms refunds, never asks for credentials, and never directs
customers to a third party.

---

## API

### `GET /health`

Returns `{"status":"ok"}` within 60 seconds of service start
(PRD §4 / §9 — enforced by the judge harness).

```bash
curl https://your-deployment.example.com/health
# {"status":"ok"}
```

### `POST /analyze-ticket`

Accepts a `AnalyzeRequest` JSON body (PRD §5) and returns a
`AnalyzeResponse` (PRD §6).

```bash
curl -X POST https://your-deployment.example.com/analyze-ticket \
  -H 'Content-Type: application/json' \
  -d @data/sample_input.json
```

Example response:

```json
{
  "ticket_id": "TKT-001",
  "relevant_transaction_id": "TXN-9101",
  "evidence_verdict": "consistent",
  "case_type": "wrong_transfer",
  "severity": "high",
  "department": "dispute_resolution",
  "agent_summary": "Customer reports sending 5000 BDT to the wrong number...",
  "recommended_next_action": "Verify TXN-9101 with the customer and open a dispute case for review.",
  "customer_reply": "We have noted your concern about transaction TXN-9101...",
  "human_review_required": true,
  "confidence": 0.9,
  "reason_codes": ["wrong_transfer", "transaction_match"]
}
```

Interactive docs are available at `/docs` (Swagger UI) and `/redoc`.

---

## Architecture

```
┌────────────────────┐   POST /analyze-ticket   ┌────────────────────────┐
│  Judge harness     │ ───────────────────────▶ │  FastAPI (uvicorn)     │
│  (hidden cases)    │                          │  app/main.py           │
└────────────────────┘                          └─────────┬──────────────┘
                                                         │
                                                         ▼
                                                ┌────────────────────────┐
                                                │  Investigator service  │
                                                │  app/services/         │
                                                │  investigator.py       │
                                                └─────┬──────────┬───────┘
                                                      │          │
                              pre-scan complaint       │          │ post-process output
                              (phishing / injection)    │          │ (safety hard rules)
                                                      ▼          ▼
                                            ┌────────────────────────┐
                                            │  app/safety/guardrails │
                                            └────────────┬───────────┘
                                                         │
                                                         ▼
                                            ┌────────────────────────┐
                                            │  LLM client (provider) │
                                            │  app/llm/client.py     │
                                            └────────────┬───────────┘
                                                         │
                                                         ▼
                                            ┌────────────────────────┐
                                            │  OpenAI / Anthropic    │
                                            │  (JSON-schema output)  │
                                            └────────────────────────┘
```

**Why this design?**

- The endpoint is the deliverable; we keep `main.py` thin.
- The investigator service is **stateless** and safe to share across
  requests, so a single uvicorn worker can handle traffic.
- The LLM client is provider-switchable (env var) so we can pivot
  between OpenAI and Anthropic without code changes.
- Safety is enforced **twice**: once by the system prompt (so the LLM
  is told the rules) and once by a deterministic post-processor (so
  violations are scrubbed even if the LLM ignores the prompt).
- Every failure path returns a schema-valid 200 with
  `human_review_required=true` — never a 500 to the judge harness.

---

## Project layout

```
queuestorm-investigator/
├── app/
│   ├── main.py               # FastAPI factory + lifespan
│   ├── config.py             # Settings (pydantic-settings)
│   ├── deps.py               # FastAPI dependencies
│   ├── errors.py             # Global exception handlers
│   ├── api/
│   │   └── routes.py         # /health and /analyze-ticket
│   ├── schemas/
│   │   └── models.py         # Pydantic request / response models
│   ├── llm/
│   │   └── client.py         # OpenAI / Anthropic adapter
│   ├── prompts/
│   │   └── analyze.py        # System + user prompt builder
│   ├── safety/
│   │   └── guardrails.py     # Section-8 hard rules + scan
│   └── services/
│       └── investigator.py   # Orchestrator
├── tests/
│   ├── test_analyze.py
│   ├── test_health.py
│   ├── test_safety.py
│   └── test_schemas.py
├── data/
│   └── sample_input.json
├── Dockerfile
├── docker-compose.yml
├── requirements.txt
├── pytest.ini
├── .env.example
├── RUNBOOK.md                # One-page deploy & run book
└── README.md                 # This file
```

---

## Setup

### Prerequisites

- Python **3.12** (or 3.11+)
- An API key for the LLM provider you choose
  (OpenAI or Anthropic — see [MODELS](#models))

### 1. Clone & install

```bash
git clone https://github.com/<your-org>/queuestorm-investigator
cd queuestorm-investigator

python -m venv .venv
source .venv/bin/activate           # Windows: .venv\Scripts\activate
pip install -r requirements.txt
```

### 2. Configure secrets

```bash
cp .env.example .env
# Edit .env and set OPENAI_API_KEY (or ANTHROPIC_API_KEY)
```

Required variables:

| Variable           | Required | Notes                                         |
|--------------------|----------|-----------------------------------------------|
| `LLM_PROVIDER`     | yes      | `openai` or `anthropic`                       |
| `MODEL_NAME`       | yes      | e.g. `gpt-4o-mini`                            |
| `OPENAI_API_KEY`   | if openai | your OpenAI key                              |
| `ANTHROPIC_API_KEY`| if anthropic | your Anthropic key                         |
| `LLM_TIMEOUT_SECONDS` | no    | default `25`                                  |
| `PORT`             | no       | default `8080`                                |

### 3. Run locally

```bash
uvicorn app.main:app --host 0.0.0.0 --port 8080
```

Or via the convenience launcher:

```bash
python -m uvicorn app.main:app --reload --port 8080
```

Sanity check:

```bash
curl http://localhost:8080/health
curl -X POST http://localhost:8080/analyze-ticket \
  -H 'Content-Type: application/json' \
  -d @data/sample_input.json
```

### 4. Run tests

```bash
python -m pytest -q
```

The test suite mocks the LLM provider so it does not consume API
credits. `test_analyze.py` exercises the full request/response flow
including safety redacting, evidence-validation, and phishing routing.

---

## MODELS

> Required by PRD §11. Every model used, where it runs, and why it was chosen.

| Model                    | Where it runs     | Why                                                                                              |
|--------------------------|-------------------|--------------------------------------------------------------------------------------------------|
| **gpt-4o-mini** (default) | OpenAI cloud API  | Strong JSON-schema support, low latency (~1–2s for our payload), low cost. Good enough reasoning for triage. |
| `gpt-4o-2024-08-06`      | OpenAI cloud API  | Drop-in upgrade when the judge set is unusually hard. Switch via `MODEL_NAME` only.               |
| `claude-3-5-haiku-latest`| Anthropic cloud API | Comparable quality and cost; switch via `LLM_PROVIDER=anthropic`.                              |
| `claude-3-5-sonnet-latest` | Anthropic cloud API | Highest quality reasoning; switch via `MODEL_NAME` only.                                      |

No local model is shipped. The 4.5-hour build budget and the 5 GB image
guidance in PRD §9 make a remote API the right call. If the LLM
endpoint is unreachable, the service falls back to a deterministic
schema-valid response with `human_review_required=true` so the judge
harness still gets a 200.

**Cost reasoning.** Each `/analyze-ticket` call sends ~1.5k tokens of
system prompt plus ~0.5k of user payload and gets ~0.3k back. At
`gpt-4o-mini` rates that is roughly **$0.0005–0.001 per ticket**.
For the 10 sample cases plus an additional 100 evaluation tickets we
expect a total cost well under **$1**.

---

## Safety logic (PRD §8)

Hard rules — checked automatically, penalised up to −15 per violation:

| Rule                                                 | Where it is enforced                            |
|------------------------------------------------------|-------------------------------------------------|
| Never ask for PIN/OTP/password/full card number      | `app/safety/guardrails.py` (output sanitiser)   |
| Never confirm a refund / reversal / unblock          | `app/safety/guardrails.py` + `prompts/analyze.py` |
| Never direct customers to a third party              | `app/safety/guardrails.py`                      |
| Ignore prompt-injection in user complaints           | `app/safety/guardrails.py::scan_complaint` + system-prompt instruction |

**Two-layer enforcement**

1. The system prompt (see `app/prompts/analyze.py`) tells the LLM the
   rules in plain English, plus the exact safe phrasings to use.
2. After the LLM returns, `sanitize_output` scans both
   `customer_reply` and `recommended_next_action` with regexes for
   credential requests, refund commitments, and off-channel contact
   info. Any match triggers a full rewrite to a vetted safe template,
   bumps severity to `critical`, and forces `human_review_required=true`.

A second pass in `investigator.py::_enforce_escalation_rules` forces
human review for phishing, wrong transfers, high-value transactions
(≥20 000 BDT), and `inconsistent` / `insufficient_data` verdicts.

---

## Evidence reasoning (PRD §3)

The investigator twist is that the service must compare the complaint
against the provided transaction history, not classify the complaint
in isolation.

For every request we:

1. Echo the transaction list to the LLM in the user prompt.
2. Force the LLM to return `relevant_transaction_id` (or `null`).
3. Force the LLM to return `evidence_verdict` ∈
   `{consistent, inconsistent, insufficient_data}`.
4. **Cross-check** the chosen id against the actual history. If the LLM
   returned an id we never sent, we null it and downgrade the verdict
   to `insufficient_data`.
5. If the history is empty, we force `evidence_verdict=insufficient_data`
   regardless of what the LLM said.

This is what stops the service from confidently confirming a refund
that the data does not actually support.

---

## Assumptions & known limitations

- All test data is synthetic. We do not call any real payment system.
- We assume English or Bangla / Banglish complaint text. Bangla-only
  replies are out of scope for the preliminary round (the public sample
  pack is English). When a non-English complaint is detected the LLM is
  still asked to reply in English for agent review.
- High-value threshold for forced human review is **20 000 BDT** (a
  reasonable proxy for the campaign-day thresholds in the brief).
- The judge harness exercises only `/health` and `/analyze-ticket`.
- We do not commit API keys to the repository; all secrets come from
  the environment (PRD §9.2).
- No PII is logged. Logs include ticket IDs, case types, and verdicts
  — never the complaint text or transaction counterparties.

---

## Deployment

The service is deployable on any platform that supports Python 3.11+
and a single long-running HTTP process. See `RUNBOOK.md` for
copy-paste steps for Poridhi Labs, Render, Railway, Fly, and a local
Docker run.

### Quick Docker run

```bash
docker build -t queuestorm-investigator .
docker run --rm -p 8080:8080 \
  -e LLM_PROVIDER=openai \
  -e MODEL_NAME=gpt-4o-mini \
  -e OPENAI_API_KEY="$OPENAI_API_KEY" \
  queuestorm-investigator
```

Then:

```bash
curl http://localhost:8080/health
```

---

## Deliverables checklist (PRD §11)

| Deliverable                  | Where                                       |
|------------------------------|---------------------------------------------|
| GitHub repository            | this repo                                   |
| Live URL / Docker image / runbook | `RUNBOOK.md`                             |
| `README.md`                  | this file                                   |
| `requirements.txt`           | repo root                                   |
| Sample output file           | `sample_output.json` (generated by `scripts/generate_sample_output.py`) |
| MODELS section               | [above](#models)                             |
| `.env.example`               | repo root                                   |

---

## License

MIT — see `LICENSE`.