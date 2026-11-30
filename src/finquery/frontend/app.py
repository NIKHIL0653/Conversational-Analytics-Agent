"""
FinQuery Streamlit Frontend — Minimal Black & White Dark Mode
-------------------------------------------------------------
Run with: uv run streamlit run src/finquery/frontend/app.py
"""
from __future__ import annotations

import os
import uuid

import httpx
import pandas as pd
import streamlit as st

API_BASE = os.getenv("API_BASE_URL", "http://localhost:8000")

st.set_page_config(
    page_title="FinQuery",
    page_icon="▪",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------------
# Pure Black & White Dark Mode CSS
# ---------------------------------------------------------------------------
st.markdown(
    """
<style>
/* Base canvas & typography */
.stApp,
[data-testid="stAppViewContainer"],
[data-testid="stHeader"] {
    background-color: #0A0A0A !important;
    color: #FAFAFA !important;
}

[data-testid="stSidebar"] {
    background-color: #111111 !important;
    border-right: 1px solid #262626 !important;
}

[data-testid="stSidebar"] * {
    color: #E4E4E7 !important;
}

/* Header */
.fq-header {
    display: flex;
    align-items: center;
    justify-content: space-between;
    padding: 8px 0 16px 0;
    border-bottom: 1px solid #262626;
    margin-bottom: 20px;
}
.fq-title {
    font-size: 1.4rem;
    font-weight: 700;
    letter-spacing: -0.03em;
    color: #FFFFFF;
}
.fq-subtitle {
    font-size: 0.82rem;
    color: #A1A1AA;
    margin-top: 2px;
}
.fq-pill {
    font-size: 0.75rem;
    font-weight: 500;
    padding: 4px 12px;
    border-radius: 999px;
    border: 1px solid #333333;
    background: #141414;
    color: #FAFAFA;
}

/* Buttons — clean monochrome */
.stButton > button {
    background-color: #141414 !important;
    color: #FAFAFA !important;
    border: 1px solid #2E2E2E !important;
    border-radius: 8px !important;
    font-size: 0.84rem !important;
    text-align: left !important;
    transition: border-color 0.15s, background-color 0.15s;
}
.stButton > button:hover {
    background-color: #1F1F1F !important;
    border-color: #FAFAFA !important;
    color: #FFFFFF !important;
}

/* Metric cards */
[data-testid="stMetric"] {
    background-color: #111111 !important;
    border: 1px solid #262626 !important;
    border-radius: 10px !important;
    padding: 12px 16px !important;
}
[data-testid="stMetricLabel"] {
    color: #A1A1AA !important;
}
[data-testid="stMetricValue"] {
    color: #FFFFFF !important;
}

/* Expanders */
[data-testid="stExpander"] {
    background-color: #111111 !important;
    border: 1px solid #262626 !important;
    border-radius: 8px !important;
}

/* Chat input */
[data-testid="stChatInput"] textarea {
    background-color: #141414 !important;
    color: #FAFAFA !important;
    border-color: #2E2E2E !important;
}

hr {
    border-color: #262626 !important;
}
</style>
""",
    unsafe_allow_html=True,
)


# ---------------------------------------------------------------------------
# Session state
# ---------------------------------------------------------------------------
if "session_id" not in st.session_state:
    st.session_state.session_id = str(uuid.uuid4())
if "messages" not in st.session_state:
    st.session_state.messages = []
if "pending_input" not in st.session_state:
    st.session_state.pending_input = None


# ---------------------------------------------------------------------------
# API helpers
# ---------------------------------------------------------------------------
def _api_health() -> dict:
    try:
        r = httpx.get(f"{API_BASE}/api/v1/health", timeout=4)
        return r.json()
    except Exception:
        return {
            "status": "error",
            "warehouse_backend": "?",
            "warehouse_connected": False,
            "llm_configured": False,
        }


def _api_schema() -> dict:
    try:
        r = httpx.get(f"{API_BASE}/api/v1/schema", timeout=5)
        return r.json()
    except Exception:
        return {"tables": [], "metrics": []}


def _api_audit() -> list[dict]:
    try:
        r = httpx.get(f"{API_BASE}/api/v1/audit?limit=15", timeout=5)
        return r.json().get("logs", [])
    except Exception:
        return []


def _send_chat(message: str) -> dict:
    r = httpx.post(
        f"{API_BASE}/api/v1/chat",
        json={"session_id": st.session_state.session_id, "message": message},
        timeout=120,
    )
    if r.status_code >= 400:
        detail = r.text
        try:
            detail = r.json().get("detail", r.text)
        except Exception:
            pass
        return {"status": "error", "error_message": detail}
    return r.json()


# ---------------------------------------------------------------------------
# Render helpers
# ---------------------------------------------------------------------------
def _df_to_markdown(df: pd.DataFrame) -> str:
    """Format a DataFrame as a Markdown table without requiring tabulate."""
    headers = [str(c) for c in df.columns]
    lines = [
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join("---" for _ in headers) + " |",
    ]
    for row in df.itertuples(index=False):
        lines.append("| " + " | ".join(str(v) for v in row) + " |")
    return "\n".join(lines)


def _render_report(data: dict, msg_idx: int) -> None:
    st.markdown(f"### {data.get('headline', 'Report')}")
    if data.get("summary"):
        st.write(data["summary"])

    metrics = data.get("key_metrics", [])
    if metrics:
        cols = st.columns(min(len(metrics), 4))
        for i, m in enumerate(metrics[:4]):
            cols[i].metric(
                label=m["label"],
                value=m["value"],
                delta=m.get("delta") or None,
            )

    rows = data.get("rows", [])
    cols = data.get("columns", [])
    df = pd.DataFrame(rows, columns=cols) if rows and cols else pd.DataFrame()

    if not df.empty:
        st.dataframe(df, use_container_width=True, height=260)

        c1, c2 = st.columns(2)
        c1.download_button(
            "Download CSV",
            df.to_csv(index=False),
            file_name="finquery_result.csv",
            mime="text/csv",
            key=f"csv_{msg_idx}",
            use_container_width=True,
        )
        c2.download_button(
            "Download Markdown",
            _df_to_markdown(df),
            file_name="finquery_result.md",
            mime="text/markdown",
            key=f"md_{msg_idx}",
            use_container_width=True,
        )

    with st.expander("View SQL & Audit"):
        st.code(data.get("sql", ""), language="sql")
        if data.get("sql_explanation"):
            st.caption(data["sql_explanation"])
        m1, m2, m3 = st.columns(3)
        m1.metric("Rows", data.get("row_count", 0))
        m2.metric("Query Time", f"{data.get('execution_time_ms', 0):.0f} ms")
        m3.metric("Total Latency", f"{data.get('latency_ms', 0):.0f} ms")

    followups = data.get("follow_up_questions", [])
    if followups:
        st.caption("Suggested follow-ups")
        for j, fq in enumerate(followups):
            if st.button(fq, key=f"fq_{msg_idx}_{j}"):
                st.session_state.pending_input = fq
                st.rerun()


def _render_clarification(data: dict, msg_idx: int) -> None:
    st.markdown("**I need a few more details to answer accurately:**")
    for q in data.get("clarifying_questions", []):
        st.markdown(f"- {q}")

    options = data.get("suggested_options", [])
    if options:
        st.caption("Quick options")
        cols = st.columns(min(len(options), 4))
        for i, opt in enumerate(options[:4]):
            if cols[i].button(opt, key=f"chip_{msg_idx}_{i}", use_container_width=True):
                st.session_state.pending_input = opt
                st.rerun()


# ---------------------------------------------------------------------------
# Sidebar
# ---------------------------------------------------------------------------
SAMPLE_QUESTIONS = [
    "How are our loans doing?",
    "Show me branch performance",
    "Top 5 branches by total loan principal in 2025",
    "What is the delinquency rate by loan type?",
    "Total outstanding loan balance by region",
    "Which customer segment has the highest average credit score?",
]

with st.sidebar:
    st.markdown("### Sample Questions")
    for i, q in enumerate(SAMPLE_QUESTIONS):
        if st.button(q, key=f"sq_{i}", use_container_width=True):
            st.session_state.pending_input = q
            st.rerun()

    st.markdown("---")
    st.markdown("### Data Catalog")
    catalog = _api_schema()
    for table in catalog.get("tables", []):
        with st.expander(table["name"]):
            for col in table.get("columns", []):
                pii = " [PII]" if col.get("pii") else ""
                st.markdown(f"- `{col['name']}` ({col['type']}){pii}")

    st.markdown("---")
    st.markdown("### Audit Trail")
    logs = _api_audit()
    if not logs:
        st.caption("No queries logged yet.")
    for log in logs[:6]:
        st.caption(f"[{log['status']}] {log['user_prompt'][:42]}")

    st.markdown("---")
    if st.button("New Chat", use_container_width=True):
        st.session_state.session_id = str(uuid.uuid4())
        st.session_state.messages = []
        st.rerun()


# ---------------------------------------------------------------------------
# Header
# ---------------------------------------------------------------------------
health = _api_health()
backend = str(health.get("warehouse_backend", "?")).upper()
connected = health.get("warehouse_connected", False)
llm_ok = health.get("llm_configured", True)
status_text = f"{backend} · {'Connected' if connected else 'Disconnected'}"

st.markdown(
    f"""
<div class="fq-header">
  <div>
    <div class="fq-title">FinQuery</div>
    <div class="fq-subtitle">Conversational Banking Analytics</div>
  </div>
  <div class="fq-pill">{status_text}</div>
</div>
""",
    unsafe_allow_html=True,
)

if connected and not llm_ok:
    st.warning(
        "GEMINI_API_KEY is not configured in `.env`. Add your key from "
        "https://aistudio.google.com/app/apikey and restart the FastAPI server."
    )
elif not connected:
    st.error("Backend API is unreachable. Start FastAPI on port 8000 (`uv run uvicorn finquery.api.main:app --reload --port 8000`).")


# ---------------------------------------------------------------------------
# Chat history
# ---------------------------------------------------------------------------
for idx, msg in enumerate(st.session_state.messages):
    with st.chat_message(msg["role"]):
        mtype = msg.get("type", "text")
        if mtype == "clarification":
            _render_clarification(msg["data"], idx)
        elif mtype == "report":
            _render_report(msg["data"], idx)
        elif mtype in ("error", "blocked", "out_of_scope"):
            st.error(msg["content"])
        else:
            st.write(msg["content"])


# ---------------------------------------------------------------------------
# Input handling
# ---------------------------------------------------------------------------
def _handle_message(user_input: str) -> None:
    if not user_input.strip():
        return

    st.session_state.messages.append({"role": "user", "type": "text", "content": user_input})

    with st.spinner("Analyzing..."):
        resp = _send_chat(user_input)

    status = resp.get("status", "error")
    if status == "clarification_needed":
        st.session_state.messages.append(
            {"role": "assistant", "type": "clarification", "content": "", "data": resp}
        )
    elif status == "completed":
        st.session_state.messages.append(
            {"role": "assistant", "type": "report", "content": resp.get("headline", ""), "data": resp}
        )
    elif status == "out_of_scope":
        st.session_state.messages.append(
            {
                "role": "assistant",
                "type": "out_of_scope",
                "content": resp.get("error_message") or "I can only answer questions about banking data.",
                "data": resp,
            }
        )
    else:
        st.session_state.messages.append(
            {
                "role": "assistant",
                "type": "error",
                "content": resp.get("error_message") or "An unexpected error occurred.",
                "data": resp,
            }
        )
    st.rerun()


if st.session_state.pending_input:
    pending = st.session_state.pending_input
    st.session_state.pending_input = None
    _handle_message(pending)

user_prompt = st.chat_input("Ask a question about your banking data...")
if user_prompt:
    _handle_message(user_prompt)
