# FinQuery — Step-by-Step Setup Guide

This guide walks you through obtaining all required API keys and credentials, configuring `.env`, and running **FinQuery** locally with **DuckDB** (zero cloud cost) or in production mode with **Google BigQuery**.

---

## Prerequisites

- **uv** (Python package manager): Verify with `uv --version`. If not installed, run:
  ```powershell
  powershell -ExecutionPolicy ByPass -c "irm https://astral.sh/uv/install.ps1 | iex"
  ```
- **Google Account** (for Gemini API Studio, and optionally Google Cloud BigQuery).

---

## Step 1: Install Dependencies

```powershell
cd C:\Users\nikhil\Projects\finquery-agent
uv sync --all-extras
```

---

## Step 2: Get Your Google Gemini API Key (Required)

FinQuery uses Google Gemini (`gemini-3.1-flash-lite`, with automatic fallbacks) via `langchain-google-genai` for intent classification, SQL generation, and executive report synthesis.

1. Go to **Google AI Studio**: [https://aistudio.google.com/app/apikey](https://aistudio.google.com/app/apikey)
2. Sign in with your Google account.
3. Click **"Create API key"** (select an existing Google Cloud project or create a new one when prompted).
4. Copy the generated key (starts with `AIza...`).

### Step 2b (Optional): Free-Tier Multi-Provider Failover Keys
If Gemini hits rate limits or `503` high-demand spikes, FinQuery automatically fails over to free-tier **Groq** and **OpenRouter** models:
1. **Groq (Free Tier)**: Go to [https://console.groq.com/keys](https://console.groq.com/keys) → **Create API Key** → paste into `GROQ_API_KEY=` in `.env`.
2. **OpenRouter (`:free` models)**: Go to [https://openrouter.ai/keys](https://openrouter.ai/keys) → **Create Key** → paste into `OPENROUTER_API_KEY=` in `.env`.

---

## Step 3: Create Your `.env` File (Local DuckDB Mode)

Copy `.env.example` to `.env`:

```powershell
Copy-Item .env.example .env
```

Open `.env` and paste your Gemini API key (and optional failover keys):

```env
GEMINI_API_KEY=AIzaSy...your-key-here...
GEMINI_MODEL=gemini-3.1-flash-lite
GEMINI_FAST_MODEL=gemini-3.1-flash-lite
GEMINI_REASONING_MODEL=gemini-3.7-flash

GROQ_API_KEY=
OPENROUTER_API_KEY=

SCHEMA_TOP_K=3
SEMANTIC_CACHE_ENABLED=true
SEMANTIC_CACHE_TTL_SECONDS=3600

WAREHOUSE_BACKEND=duckdb
DUCKDB_PATH=./data/finquery.duckdb
```

> **That's it for Local Mode!** On first startup, FinQuery automatically creates `./data/finquery.duckdb` and seeds 5 banking tables (`branches`, `customers`, `accounts`, `transactions`, `loans`).

---

## Step 4: Run the Application

Inside `C:\Users\nikhil\Projects\finquery-agent`, run:

```powershell
uv run uvicorn finquery.api.main:app --reload --port 8000
```
- **Web UI**: [http://localhost:8000](http://localhost:8000)
- **API Docs (Swagger UI)**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **Health Check & Routing**: [http://localhost:8000/api/v1/health](http://localhost:8000/api/v1/health)

---

## Step 5 (Optional): Connect Google BigQuery

If you want to run FinQuery against a real **Google BigQuery** data warehouse instead of local DuckDB:

### 5.1 Create a GCP Project & Enable BigQuery API
1. Go to the [Google Cloud Console](https://console.cloud.google.com/).
2. Create a new project (or select an existing one) and note the **Project ID** (e.g. `my-finquery-project`).
3. In the left menu, go to **APIs & Services → Library**, search for **BigQuery API**, and click **Enable**.

### 5.2 Create a Service Account & Download JSON Key
1. Go to **IAM & Admin → Service Accounts** ([link](https://console.cloud.google.com/iam-admin/serviceaccounts)).
2. Click **+ Create Service Account**:
   - Name: `finquery-agent`
   - Click **Create and Continue**.
3. Grant the following IAM roles:
   - **BigQuery Job User** (allows running queries)
   - **BigQuery Data Editor** (allows seeding the sample tables; for strict read-only production, use **BigQuery Data Viewer** after seeding)
4. Click **Done**.
5. Click on the newly created service account → **Keys** tab → **Add Key → Create new key → JSON** → **Create**.
6. Save the downloaded `.json` file to:
   ```text
   C:\Users\nikhil\Projects\finquery-agent\credentials\bigquery-key.json
   ```
   *(Make sure `credentials/` is in `.gitignore` — never commit JSON keys to Git!)*

### 5.3 Update `.env` for BigQuery
```env
WAREHOUSE_BACKEND=bigquery
GOOGLE_APPLICATION_CREDENTIALS=./credentials/bigquery-key.json
BQ_PROJECT_ID=my-finquery-project
BQ_DATASET=finquery_banking
BQ_MAX_BYTES_BILLED=1073741824
```

### 5.4 Seed the Banking Dataset into BigQuery
Run the included seed helper once to create the `finquery_banking` dataset and upload all 5 banking tables:

```powershell
uv run python -m finquery.warehouse.seed_bigquery
```

Restart the FastAPI backend, and the Streamlit header badge will switch to **`BIGQUERY · Connected`**.

---

## Troubleshooting

| Issue | Fix |
|---|---|
| `GEMINI_API_KEY` validation error on startup | Ensure `.env` exists in `finquery-agent/` and `GEMINI_API_KEY` is set. |
| Streamlit shows `Disconnected` | Make sure the FastAPI server (`uvicorn`) is running on port `8000`. |
| BigQuery `403 Access Denied` | Verify the service account has both `BigQuery Job User` and `BigQuery Data Viewer`/`Editor`. |
