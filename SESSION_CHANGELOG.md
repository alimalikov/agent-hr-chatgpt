# Agentic Access Onboarding Copilot — Session Changelog

**Date:** March 8, 2026
**Scope:** Full Azure SQL migration, UI overhaul across all pages, persistent history for AI analyses and approval decisions.

---

## Table of Contents

1. [Architecture Overview (After)](#1-architecture-overview-after)
2. [Azure SQL Integration](#2-azure-sql-integration)
3. [New Services Created](#3-new-services-created)
4. [Azure SQL Tables](#4-azure-sql-tables)
5. [UI Overhaul — All Pages](#5-ui-overhaul--all-pages)
6. [Bug Fixes & Stability](#6-bug-fixes--stability)
7. [Removed Features](#7-removed-features)
8. [File-by-File Change Summary](#8-file-by-file-change-summary)
9. [Data Flow Diagram](#9-data-flow-diagram)

---

## 1. Architecture Overview (After)

```
┌─────────────────────────────────────────────────────────────────┐
│  Streamlit Multi-Page App  (Home.py + 5 pages)                  │
│                                                                 │
│  Home  │  Overview  │  AI Recs  │  Case Explorer  │  Approval   │  Data Entry
│        │            │           │                  │  & Audit    │
└────┬───┴─────┬──────┴─────┬─────┴────────┬─────────┴──────┬─────┘
     │         │            │              │                │
     ▼         ▼            ▼              ▼                ▼
┌──────────────────────────────────────────────────────────────────┐
│  Services Layer                                                  │
│  ┌──────────────┐ ┌──────────────────┐ ┌───────────────────────┐ │
│  │ db_service    │ │ data_service     │ │ audit_service         │ │
│  │ (3-retry conn)│ │ (Azure primary,  │ │ (MERGE upserts,       │ │
│  │               │ │  CSV fallback)   │ │  SQLite fallback)     │ │
│  └──────────────┘ └──────────────────┘ └───────────────────────┘ │
│  ┌──────────────────────┐ ┌──────────────────────────────────┐   │
│  │ recommendation_      │ │ case_analysis_history  [NEW]     │   │
│  │ history [NEW]        │ │ (Azure: case_analysis_history)   │   │
│  │ (Azure: ai_recs)     │ └──────────────────────────────────┘   │
│  └──────────────────────┘ ┌──────────────────────────────────┐   │
│  ┌──────────────────────┐ │ approval_history [NEW]           │   │
│  │ llm_service          │ │ (Azure: approval_decisions)      │   │
│  │ (OpenRouter +        │ └──────────────────────────────────┘   │
│  │  minimax-m2)         │ ┌──────────────────────┐               │
│  └──────────────────────┘ │ n8n_client           │               │
│                           │ (optional, fallback)  │               │
│                           └──────────────────────┘               │
└───────────────────────────────┬──────────────────────────────────┘
                                │
                    ┌───────────▼────────────┐
                    │   Azure SQL Database   │
                    │   onboarding_db        │
                    │                        │
                    │  Tables:               │
                    │  • onboarding_cases    │
                    │  • audit_log           │
                    │  • ai_recommendations  │
                    │  • case_analysis_      │
                    │    history             │
                    │  • approval_decisions  │
                    └────────────────────────┘
```

**Key Design Decisions:**
- Azure SQL is **primary** for all data access; CSV/SQLite remain as **fallback**
- Every connection uses **3-retry logic** (SSL drops on Azure are common)
- All reads use **cursor-based fetchall + DataFrame.from_records** (avoids deprecated `pd.read_sql` warnings)
- n8n is **optional** — if unreachable, LLM calls and audit logging happen locally
- LLM provider is **OpenRouter** with `minimax/minimax-m2` model

---

## 2. Azure SQL Integration

### Connection Details

| Property             | Value                                              |
|----------------------|----------------------------------------------------|
| Server               | `onboarding-server-self-project.database.windows.net` |
| Database             | `onboarding_db`                                    |
| Authentication       | SQL Authentication (enabled alongside AAD)         |
| User                 | `CloudSA57f0bbf8`                                  |
| ODBC Driver          | `ODBC Driver 18 for SQL Server`                    |
| Encryption           | `yes` (TrustServerCertificate=yes for dev)         |
| Firewall IP          | `45.55.159.110`                                    |

### Connection String (in `.env`)

```
AZURE_SQL_CONNECTION_STRING=Driver={ODBC Driver 18 for SQL Server};Server=tcp:onboarding-server-self-project.database.windows.net,1433;Database=onboarding_db;Uid=CloudSA57f0bbf8;Pwd=OnboardSelf2026!;Encrypt=yes;TrustServerCertificate=yes;Connection Timeout=30;
```

### What Changed

| File                         | Change                                                               |
|------------------------------|----------------------------------------------------------------------|
| `config/settings.py`         | Added `AZURE_SQL_CONNECTION_STRING`, `USE_AZURE_SQL` flag            |
| `services/db_service.py`     | **New file** — `get_azure_conn()` with 3-retry, `test_azure_connection()` |
| `services/data_service.py`   | Azure SQL first (cursor-based reads), CSV fallback                   |
| `services/audit_service.py`  | Azure SQL with MERGE upserts, SQLite fallback                        |
| `seed_azure.py`              | **New file** — one-time seed script (40 rows into `onboarding_cases`)  |
| `.env`                       | Added connection string + OpenRouter keys                             |

---

## 3. New Services Created

### 3.1 `services/db_service.py`
- **Purpose:** Central Azure SQL connection factory
- **Features:** 3-retry logic with 1-second backoff for SSL drops
- **Functions:** `get_azure_conn()`, `test_azure_connection()`

### 3.2 `services/recommendation_history.py`
- **Purpose:** Persist and retrieve AI recommendation analysis runs
- **Table:** `ai_recommendations`
- **Functions:** `save_n8n_result()`, `save_local_result()`, `load_history()`
- **Called from:** Overview page (auto-saves after each batch analysis), AI Recommendations page (displays history)

### 3.3 `services/case_analysis_history.py`
- **Purpose:** Persist and retrieve individual case analysis runs
- **Table:** `case_analysis_history`
- **Functions:** `save_n8n_case_result()`, `save_local_case_result()`, `load_case_history()`
- **Called from:** Case Explorer page (auto-saves after each case analysis, displays history)

### 3.4 `services/approval_history.py`
- **Purpose:** Persist and retrieve approval/rejection decisions with full context
- **Table:** `approval_decisions`
- **Functions:** `save_decision()`, `load_decisions(status_filter)`, `get_decision_counts()`
- **Called from:** Approval & Audit page (auto-saves on every approve/reject, supports filtering)

---

## 4. Azure SQL Tables

### 4.1 `onboarding_cases` (40 rows, seeded)

| Column            | Type           | Description                        |
|-------------------|----------------|------------------------------------|
| case_id           | NVARCHAR(20) PK| e.g. CASE-001                      |
| employee_name     | NVARCHAR(120)  | Full name                          |
| department        | NVARCHAR(60)   | IT, HR, Finance, etc.              |
| status            | NVARCHAR(30)   | new, in_progress, blocked, etc.    |
| days_open         | INT            | Days since case opened             |
| blocker_reason    | NVARCHAR(MAX)  | NULL or reason string              |
| created_at        | DATE           | Case creation date                 |
| identity_verified | BIT            | 0/1                                |
| system_provisioned| BIT            | 0/1                                |
| training_completed| BIT            | 0/1                                |
| badge_issued      | BIT            | 0/1                                |
| it_equipment_ready| BIT            | 0/1                                |

### 4.2 `audit_log`

| Column         | Type            | Description                        |
|----------------|----------------|------------------------------------|
| id             | NVARCHAR(64) PK | UUID                              |
| timestamp      | NVARCHAR(64)    | ISO timestamp                     |
| action_type    | NVARCHAR(64)    | approval, rejection, etc.         |
| case_id        | NVARCHAR(32)    | Related case                      |
| approver       | NVARCHAR(128)   | User who decided                  |
| status         | NVARCHAR(32)    | pending, approved, rejected       |
| model_used     | NVARCHAR(128)   | LLM model name                    |
| correlation_id | NVARCHAR(64)    | Trace correlation                 |
| details        | NVARCHAR(MAX)   | Free-text details                 |
| comment        | NVARCHAR(MAX)   | Reviewer comment                  |

### 4.3 `ai_recommendations` (NEW)

| Column          | Type           | Description                        |
|-----------------|----------------|------------------------------------|
| id              | INT (identity) | Auto-increment PK                  |
| run_timestamp   | DATETIME2      | UTC timestamp                      |
| source          | NVARCHAR(20)   | 'n8n' or 'llm'                    |
| model_used      | NVARCHAR(120)  | Model name                        |
| correlation_id  | NVARCHAR(50)   | Trace correlation                 |
| case_count      | INT            | Number of cases analyzed           |
| summary         | NVARCHAR(MAX)  | AI-generated summary              |
| recommendations | NVARCHAR(MAX)  | JSON array of recommendations     |
| latency_ms      | INT            | Response time                      |

### 4.4 `case_analysis_history` (NEW)

| Column              | Type           | Description                       |
|---------------------|----------------|-----------------------------------|
| id                  | INT (identity) | Auto-increment PK                 |
| run_timestamp       | DATETIME2      | UTC timestamp                     |
| source              | NVARCHAR(20)   | 'n8n' or 'llm'                   |
| case_id             | NVARCHAR(30)   | Analyzed case                     |
| model_used          | NVARCHAR(120)  | Model name                        |
| correlation_id      | NVARCHAR(50)   | Trace correlation                 |
| risk_level          | NVARCHAR(20)   | low, medium, high, critical       |
| status_assessment   | NVARCHAR(MAX)  | AI status description             |
| missing_fields      | NVARCHAR(MAX)  | JSON array                        |
| policy_findings     | NVARCHAR(MAX)  | JSON array                        |
| next_action_type    | NVARCHAR(60)   | send_email, escalate, etc.        |
| next_action_target  | NVARCHAR(120)  | Target group/person               |
| next_action_reason  | NVARCHAR(MAX)  | Reason for action                 |
| draft_subject       | NVARCHAR(500)  | Email draft subject               |
| draft_body          | NVARCHAR(MAX)  | Email draft body                  |
| confidence          | FLOAT          | AI confidence score               |
| latency_ms          | INT            | Response time                     |

### 4.5 `approval_decisions` (NEW)

| Column          | Type           | Description                        |
|-----------------|----------------|------------------------------------|
| id              | INT (identity) | Auto-increment PK                  |
| decided_at      | DATETIME2      | UTC timestamp                      |
| case_id         | NVARCHAR(30)   | Related case                       |
| decision        | NVARCHAR(20)   | 'approved' or 'rejected'          |
| approver        | NVARCHAR(120)  | Reviewer name                      |
| comment         | NVARCHAR(MAX)  | Reviewer comment                   |
| risk_level      | NVARCHAR(20)   | Risk from AI analysis              |
| action_type     | NVARCHAR(60)   | Recommended action type            |
| action_target   | NVARCHAR(120)  | Target group/person                |
| action_reason   | NVARCHAR(MAX)  | Reason for action                  |
| draft_subject   | NVARCHAR(500)  | Email draft subject                |
| draft_body      | NVARCHAR(MAX)  | Email draft body                   |
| correlation_id  | NVARCHAR(50)   | Trace correlation                  |
| model_used      | NVARCHAR(120)  | LLM model name                     |
| source          | NVARCHAR(20)   | 'n8n' or 'local'                  |

---

## 5. UI Overhaul — All Pages

### Global Changes
- **Removed ALL icons/emojis** from titles, subheaders, tabs, buttons, expanders, captions — everywhere
- **Professional clean layout** with structured card-style rendering (grey labels, bold values, colored borders)
- **No confidence scores / evidence details** shown to end users (removed from AI Recommendations)

### 5.1 Home Page (`Home.py`)

| Before                                   | After                                    |
|------------------------------------------|------------------------------------------|
| `app.py` with emoji-prefixed sidebar     | `Home.py`, clean sidebar (no icons)      |
| Basic description                        | 2-column capabilities grid (6 items)     |
| Simple navigation                        | `st.page_link()` buttons for each page   |
| No health checks                         | Dual health check: Azure SQL + n8n       |
| —                                        | Data Entry separated below grey line     |
| —                                        | Flow trace viewer (from `flow_trace.json`) |

### 5.2 Overview Page (`pages/1_Overview.py`)

| Before                                   | After                                    |
|------------------------------------------|------------------------------------------|
| Icons in KPI cards and headers           | Clean metric cards, no icons             |
| Single chart                             | Two bar charts: Blocker Reasons + Cases by Department |
| —                                        | Department summary table                 |
| AI Process Analysis with icons           | Clean AI Process Analysis section        |
| No persistence                           | **Auto-saves** results to `ai_recommendations` table |

### 5.3 AI Recommendations Page (`pages/2_AI_Recommendations.py`)

| Before                                   | After                                    |
|------------------------------------------|------------------------------------------|
| Confidence scores shown                  | Confidence scores **removed**            |
| Evidence details shown                   | Evidence details **removed**             |
| Icons in headers                         | No icons                                 |
| Only current session results             | **"Previous Analysis Runs"** section from Azure |
| —                                        | Expandable history cards with timestamps |

### 5.4 Case Explorer Page (`pages/3_Case_Explorer.py`)

| Before                                   | After                                    |
|------------------------------------------|------------------------------------------|
| Emoji bullet points for pre-checks       | `st.error()` / `st.warning()` / `st.info()` boxes |
| Basic key-value display                  | Grey-label / bold-value structured layout |
| Bullet-point AI analysis results         | **Card-style** layout with colored borders (green=low risk, red=high, yellow=medium) |
| Icons in buttons and headers             | No icons anywhere                        |
| No history                               | **"Previous Case Analyses"** section from Azure |
| —                                        | Expandable history cards per case         |

### 5.5 Approval & Audit Page (`pages/4_Approval_and_Audit.py`)

| Before                                        | After                                       |
|------------------------------------------------|---------------------------------------------|
| `✅ Approval & Audit` title                     | `Approval & Audit` (no icon)                |
| 4 tabs with emoji prefixes                     | **3 tabs**, no icons: Pending Actions, Decision History, Audit Log |
| `📧 Draft payload` expanders                   | `Draft payload` (plain)                     |
| `✅ Approve` / `❌ Reject` buttons              | `Approve` / `Reject` (plain)               |
| `🔬 Shadow Mode` tab                           | **Removed entirely**                        |
| No decision persistence                        | All decisions saved to `approval_decisions` table |
| —                                              | **Decision History** tab with filter (All/Approved/Rejected) |
| —                                              | Count metrics (Total / Approved / Rejected) |
| —                                              | Summary dataframe + expandable detail cards |
| —                                              | Colored borders (green=approved, red=rejected) |
| —                                              | Draft payload display in history            |
| Audit Log tab empty (n8n path skipped writes)  | **Fixed:** n8n path now also writes to `audit_log` |
| n8n status with emojis                         | Clean status captions                       |

### 5.6 Data Entry Page (`pages/5_Data_Entry.py`)

| Before                                   | After                                    |
|------------------------------------------|------------------------------------------|
| `pd.read_sql()` warnings                 | Cursor-based reads                       |
| Auto-generates `case_id`                 | No change (already clean)                |

---

## 6. Bug Fixes & Stability

| Issue                                         | Fix                                              |
|-----------------------------------------------|---------------------------------------------------|
| Azure SQL SSL connection drops                | 3-retry logic in `db_service.py` (1s backoff)    |
| `pd.read_sql()` deprecation warning          | Switched to cursor `fetchall()` + `DataFrame.from_records()` everywhere |
| `use_container_width` deprecation in `st.dataframe` | Replaced with `width="stretch"` or removed |
| Azure firewall timeout                         | Added IP `45.55.159.110` to allowed list         |
| AAD-only authentication blocking SQL login     | Enabled SQL authentication on the Azure server   |
| Password with `@` characters causing ODBC parse failure | Reset password to `OnboardSelf2026!`     |
| n8n approval path not writing to `audit_log`  | Added `log_entry()` call in n8n success branch    |
| Syntax error from merged lines during edit     | Fixed with targeted string replacement           |

---

## 7. Removed Features

| Feature                    | Reason                                                         |
|----------------------------|----------------------------------------------------------------|
| All emoji/icons            | User requirement: "clean, professional" — no decorative icons  |
| Confidence scores          | User preference: not meaningful for demo audience              |
| Evidence details           | User preference: cluttered the AI Recommendations display      |
| Shadow Mode tab            | Fake metric (approved/total ≠ real AI-human agreement); replaced by Decision History |
| SQLite as primary store    | Replaced by Azure SQL (SQLite remains as fallback only)        |

---

## 8. File-by-File Change Summary

### New Files Created

| File                                  | Purpose                                           |
|---------------------------------------|---------------------------------------------------|
| `services/db_service.py`             | Azure SQL connection factory with 3-retry          |
| `services/recommendation_history.py` | Persist/load AI recommendation batch runs          |
| `services/case_analysis_history.py`  | Persist/load individual case analysis runs         |
| `services/approval_history.py`       | Persist/load approval/rejection decisions          |
| `seed_azure.py`                      | One-time Azure SQL data seeder (40 rows)           |

### Modified Files

| File                              | Changes                                                          |
|-----------------------------------|------------------------------------------------------------------|
| `Home.py`                         | Renamed from `app.py`; capabilities grid; page links; health checks; no icons |
| `config/settings.py`              | Added `AZURE_SQL_CONNECTION_STRING`, `USE_AZURE_SQL`             |
| `services/data_service.py`        | Azure SQL primary reads (cursor-based), CSV fallback             |
| `services/audit_service.py`       | Azure SQL MERGE upserts, SQLite fallback, cursor reads           |
| `pages/1_Overview.py`             | No icons; restructured charts; auto-save to recommendation history |
| `pages/2_AI_Recommendations.py`   | No icons; removed confidence/evidence; added history section     |
| `pages/3_Case_Explorer.py`        | No icons; card-style results; pre-check boxes; case analysis history |
| `pages/4_Approval_and_Audit.py`   | No icons; 3 tabs (removed Shadow Mode); Decision History tab with filtering; n8n audit fix |
| `pages/5_Data_Entry.py`           | Cursor-based reads                                               |

---

## 9. Data Flow Diagram

```
User Action                     Service                         Azure SQL Table
───────────                     ───────                         ───────────────

[Overview: Run Analysis]  ─────► llm_service / n8n_client  ──► ai_recommendations
                                                               (batch summary + recs JSON)

[Case Explorer: Analyze]  ─────► llm_service / n8n_client  ──► case_analysis_history
                                                               (per-case risk, action, draft)

[Approval: Approve/Reject] ───► _handle_decision()         ──► approval_decisions
                                  │                             (decision + context + draft)
                                  └──► audit_service        ──► audit_log
                                       (also writes here)       (general audit trail)

[Data Entry: Add Case]    ─────► data_service              ──► onboarding_cases
                                                               (new row)

[All pages: Read data]    ─────► data_service              ◄── onboarding_cases
                                  (Azure primary,               (40 rows)
                                   CSV fallback)
```

---

## Tech Stack Summary

| Component          | Technology                                                    |
|--------------------|------------------------------------------------------------|
| Frontend           | Streamlit (multi-page, `Home.py` entry point)              |
| Backend            | Python 3.x                                                 |
| Database (primary) | Azure SQL (`onboarding_db`)                                |
| Database (fallback)| CSV files + SQLite                                         |
| LLM Provider       | OpenRouter (`minimax/minimax-m2`)                          |
| Orchestration      | n8n (optional, with webhook fallback to direct LLM)        |
| ODBC Driver        | ODBC Driver 18 for SQL Server                              |
| Connection Library  | pyodbc                                                    |
| Environment        | python-dotenv (`.env` file)                                |
| Key Packages       | streamlit, pandas, requests, python-dotenv, pyodbc         |
