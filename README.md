# Agentic Access Onboarding Copilot

AI-assisted employee onboarding access provisioning — a Streamlit prototype
designed as a pragmatic, consulting-style enterprise demo.

## Features

| Page | Description |
|------|-------------|
| **Overview** | Process KPIs (cycle time, SLA breach rate, rework rate), blocker charts, department breakdown, and an AI Process Analysis trigger |
| **AI Recommendations** | Structured, ranked optimization suggestions with evidence, confidence scores, and human-review flags |
| **Case Explorer** | Inspect individual onboarding cases, run deterministic pre-checks, and generate AI next-best-action recommendations |
| **Approval & Audit** | Human-in-the-loop approve/reject queue, full audit trail with correlation IDs, and shadow-mode agreement metrics |

## Architecture

```
app.py                  ← Streamlit entry point
pages/
  1_Overview.py         ← KPIs, charts, AI trigger
  2_AI_Recommendations.py
  3_Case_Explorer.py
  4_Approval_and_Audit.py
services/
  llm_service.py        ← Provider-agnostic LLM client (OpenRouter/MiniMax M2)
  data_service.py       ← CSV/JSON loading with caching
  metrics_service.py    ← Deterministic KPI computation
  recommendation_service.py  ← Prompt orchestration + response parsing
  audit_service.py      ← SQLite-backed audit log
models/
  schemas.py            ← Dataclass schemas for recommendations, cases, audit
config/
  settings.py           ← Env-driven configuration
data/
  onboarding_cases.csv  ← 40 realistic mock onboarding cases
  policy_rules.json     ← Role bundles, approval rules, country exceptions
```

**Design principle:** UI, services, data, and LLM integration are cleanly separated.
All external calls go through service abstractions so n8n webhooks can replace
local/mock execution later with minimal refactoring.

## Quick Start

### 1. Prerequisites

- Python 3.11+
- pip

### 2. Install dependencies

```bash
cd agent-hr-chatgpt
pip install -r requirements.txt
```

### 3. Configure environment

```bash
cp .env.example .env
# Edit .env and set your OPENROUTER_API_KEY
```

### 4. Run

```bash
streamlit run app.py
```

The app opens at `http://localhost:8501`.

## Environment Variables

| Variable | Required | Default |
|----------|----------|---------|
| `OPENROUTER_API_KEY` | Yes | — |
| `OPENROUTER_BASE_URL` | No | `https://openrouter.ai/api/v1/chat/completions` |
| `OPENROUTER_MODEL` | No | `minimax/minimax-m2` |
| `DEBUG` | No | `false` |

## Demo Flow (10-15 min)

1. **Overview** — explore KPIs, filter by department/country, click "Run AI Process Analysis"
2. **AI Recommendations** — review ranked suggestions with evidence
3. **Case Explorer** — pick a blocked/in-progress case, click "Analyze Selected Case"
4. **Approval & Audit** — approve or reject the AI recommendation, check the audit log

## Responsible AI

- All factual metrics are computed deterministically — the LLM interprets, it does not invent
- Every recommendation shows reasoning, evidence, and confidence
- Consequential actions require explicit human approval
- Correlation IDs enable full traceability
- No PII is sent to the model; mock data is sanitized

## Future: n8n Integration

The codebase is ready for n8n webhook integration:

- `services/llm_service.py` — swap the HTTP endpoint to route through an n8n AI node
- `services/audit_service.py` — add a webhook adapter to push audit events to n8n
- `services/recommendation_service.py` — placeholder for n8n-triggered analysis flows
- Response schemas are stable and structured for downstream consumption
