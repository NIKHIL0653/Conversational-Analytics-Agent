# FinQuery — Enterprise Conversational Analytics Agent

**FinQuery** is a production-style conversational analytics agent built for financial banking. It enables non-technical business users (branch managers, risk officers, executives) to ask analytical questions in plain English, resolves ambiguous queries through **Human-in-the-Loop (HITL)** clarification, enforces **AST-level SQL guardrails**, executes queries against **Google BigQuery** or **DuckDB**, and outputs structured **Executive Reports**.

---

## Architecture

```mermaid
flowchart LR
    U["Non-Technical User<br/>(Streamlit UI)"] -->|"HTTP / JSON"| API["FastAPI Backend<br/>(/api/v1/chat)"]
    API --> LG["LangGraph StateGraph<br/>(Agent Orchestrator)"]
    LG -->|"Grounding"| SEM["Semantic Layer<br/>(catalog.yaml)"]
    LG -->|"Structured Output"| LLM["Google Gemini<br/>(langchain-google-genai)"]
    LG -->|"AST Validation"| GUARD["SQL Guardrails<br/>(sqlglot + PII + Limit)"]
    GUARD -->|"Safe Read-Only SQL"| WH{"Warehouse Adapter"}
    WH -->|"Local Dev"| DUCK["DuckDB<br/>(Banking Seed Data)"]
    WH -->|"Production"| BQ["Google BigQuery<br/>(Dry-Run + Cost Cap)"]
    API --> AUDIT["Audit & Session Store<br/>(SQLite)"]
```

### LangGraph Agent Workflow

```mermaid
stateDiagram-v2
    [*] --> assess_intent
    assess_intent --> ask_clarification: "status == ambiguous"
    assess_intent --> out_of_scope: "status == out_of_scope"
    assess_intent --> generate_sql: "status == clear"
    ask_clarification --> [*]: "Return clarifying questions + chips (HITL)"
    out_of_scope --> [*]: "Return polite guidance"
    generate_sql --> validate_sql
    validate_sql --> execute_sql: "guardrail passed"
    validate_sql --> generate_sql: "guardrail failed & retries < 2"
    validate_sql --> [*]: "blocked after max retries"
    execute_sql --> synthesize_report: "query succeeded"
    execute_sql --> generate_sql: "SQL error & retries < 2"
    execute_sql --> [*]: "error after max retries"
    synthesize_report --> [*]: "Return Executive Report"
```

---

## Enterprise Layers & Interview Talking Points

| Layer | Implementation | Why It Matters in Production |
|---|---|---|
| **Stateful Agent Orchestration** | `LangGraph` `StateGraph` + `MemorySaver` | Explicit, debuggable state machine with conditional routing, multi-turn memory, and bounded cyclic self-correction (`max_retries=2`). |
| **Structured Outputs** | `Pydantic v2` + `with_structured_output()` | Eliminates brittle regex/JSON parsing for `IntentAssessment`, `SQLPlan`, and `ExecutiveReport`. |
| **Semantic Layer** | `src/finquery/semantic_layer/catalog.yaml` | Grounds the LLM in curated table descriptions, join keys, PII flags, and canonical KPI formulas (e.g., *Delinquency Rate*, *NPL Rate*) instead of raw `INFORMATION_SCHEMA` dumps. |
| **AST SQL Guardrails** | `sqlglot` (`src/finquery/guardrails/sql_validator.py`) | Parses SQL into an AST to block DDL/DML (`DROP`, `DELETE`, `UPDATE`), enforce table allowlisting, block raw PII selection (`full_name`, `email`), and inject/cap `LIMIT 500`. |
| **Warehouse Abstraction** | `WarehouseAdapter` ABC (`DuckDB` / `BigQuery`) | Decouples agent logic from the database; includes BigQuery `dry_run` cost estimation and `maximum_bytes_billed` protection. |
| **Observability & Audit** | SQLite `audit_logs` + `sessions` | Records every user prompt, generated SQL, guardrail pass/fail, row count, and latency for compliance and debugging. |

---

## Project Structure

```text
finquery-agent/
├── .env.example
├── pyproject.toml
├── SETUP_GUIDE.md                 # Step-by-step Gemini & BigQuery credential setup
├── README.md
├── src/finquery/
│   ├── config.py                  # Typed Pydantic Settings
│   ├── semantic_layer/
│   │   ├── catalog.yaml           # Banking schema, PII flags & KPI glossary
│   │   └── loader.py              # Catalog loader & prompt formatter
│   ├── warehouse/
│   │   ├── base.py                # WarehouseAdapter ABC
│   │   ├── duckdb_adapter.py      # Local DuckDB adapter
│   │   ├── bigquery_adapter.py    # Production BigQuery adapter (dry-run + cost cap)
│   │   ├── seed.py                # Deterministic banking seed generator
│   │   ├── seed_bigquery.py       # CLI to upload seed data to BigQuery
│   │   └── factory.py             # Backend factory
│   ├── guardrails/
│   │   └── sql_validator.py       # sqlglot AST read-only, allowlist, PII & limit checks
│   ├── agent/
│   │   ├── state.py               # LangGraph AgentState TypedDict
│   │   ├── schemas.py             # Pydantic v2 structured output models
│   │   ├── prompts.py             # Grounded prompt templates
│   │   └── graph.py               # Compiled LangGraph StateGraph
│   ├── observability/
│   │   └── store.py               # SQLite session history & audit log store
│   ├── api/
│   │   └── main.py                # FastAPI REST API (/chat, /health, /schema, /audit)
│   └── frontend/
│       └── app.py                 # Minimal Vercel-inspired Streamlit UI
└── tests/
    ├── test_guardrails.py
    ├── test_semantic_layer.py
    ├── test_duckdb_warehouse.py
    └── test_api.py
```

---

## Quickstart

See **[SETUP_GUIDE.md](./SETUP_GUIDE.md)** for full step-by-step instructions to get your `GEMINI_API_KEY` and optional BigQuery credentials.

```powershell
# 1. Install dependencies
uv sync --all-extras

# 2. Configure .env (add your GEMINI_API_KEY)
Copy-Item .env.example .env

# 3. Start FastAPI backend
uv run uvicorn finquery.api.main:app --reload --port 8000

# 4. Start Streamlit frontend (in a second terminal)
uv run streamlit run src/finquery/frontend/app.py
```

---

## Running Tests

All unit and API integration tests run offline with a mocked LangGraph/Gemini layer:

```powershell
$env:GEMINI_API_KEY = "test-dummy-key"
uv run pytest -v
```
