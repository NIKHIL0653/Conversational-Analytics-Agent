# FinQuery — Enterprise Conversational Analytics Agent

**FinQuery** is an enterprise grade conversational analytics agent built for financial banking. It enables non-technical business users (branch managers, risk officers, executives) to ask analytical questions in plain English, resolves ambiguous queries through **Human-in-the-Loop (HITL)** clarification, enforces **AST-level SQL guardrails**, executes queries against **Google BigQuery** or **DuckDB**, and outputs structured **Executive Reports**.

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
