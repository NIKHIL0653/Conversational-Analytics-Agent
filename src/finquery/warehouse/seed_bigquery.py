"""
BigQuery Seed Helper — CLI script
----------------------------------
Uploads the same synthetic banking data used by DuckDB into a BigQuery dataset.
Run once after creating your GCP project and dataset.

Usage:
    uv run python -m finquery.warehouse.seed_bigquery

Prerequisites:
  - GOOGLE_APPLICATION_CREDENTIALS pointing to a service-account JSON key
  - BQ_PROJECT_ID and BQ_DATASET set in .env
  - Service account has BigQuery Data Editor + BigQuery Job User roles
"""
from __future__ import annotations

import sys
from pathlib import Path


# ---------------------------------------------------------------------------
# Step 1: Generate the seed data into a temporary DuckDB file
# ---------------------------------------------------------------------------
def _generate_seed_frames():
    """Return pandas DataFrames for all 5 tables using the DuckDB seed."""
    import duckdb

    tmp_path = Path("./data/tmp_seed.duckdb")
    from finquery.warehouse.seed import seed_database
    seed_database(tmp_path)

    con = duckdb.connect(str(tmp_path))
    frames = {}
    for table in ["branches", "customers", "accounts", "transactions", "loans"]:
        df = con.execute(f"SELECT * FROM {table}").df()
        frames[table] = df
    con.close()
    tmp_path.unlink(missing_ok=True)
    return frames


# ---------------------------------------------------------------------------
# Step 2: Upload to BigQuery
# ---------------------------------------------------------------------------
def upload_to_bigquery(project_id: str, dataset: str) -> None:
    from google.cloud import bigquery  # type: ignore

    client = bigquery.Client(project=project_id)

    # Ensure dataset exists
    dataset_ref = bigquery.Dataset(f"{project_id}.{dataset}")
    dataset_ref.location = "US"
    client.create_dataset(dataset_ref, exists_ok=True)
    print(f"✅  Dataset `{project_id}.{dataset}` ready.")

    frames = _generate_seed_frames()

    for table_name, df in frames.items():
        table_ref = f"{project_id}.{dataset}.{table_name}"
        job_config = bigquery.LoadJobConfig(write_disposition="WRITE_TRUNCATE")
        job = client.load_table_from_dataframe(df, table_ref, job_config=job_config)
        job.result()
        print(f"✅  Uploaded {len(df):,} rows → {table_ref}")

    print("\n🎉  All banking tables seeded in BigQuery successfully.")


if __name__ == "__main__":
    # Load settings
    import os

    from dotenv import load_dotenv
    load_dotenv()

    project_id = os.getenv("BQ_PROJECT_ID")
    dataset = os.getenv("BQ_DATASET", "finquery_banking")

    if not project_id:
        print("❌  BQ_PROJECT_ID not set in .env.  See SETUP_GUIDE.md.")
        sys.exit(1)

    upload_to_bigquery(project_id, dataset)
