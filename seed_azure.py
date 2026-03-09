"""
Seed Azure SQL with data from onboarding_cases.csv.
Run once:  python seed_azure.py
"""

import sys
import pandas as pd
import pyodbc

from config.settings import AZURE_SQL_CONNECTION_STRING, ONBOARDING_CSV

if not AZURE_SQL_CONNECTION_STRING:
    print("ERROR: AZURE_SQL_CONNECTION_STRING is not set in .env")
    sys.exit(1)

# ── Connect ──────────────────────────────────────────────────────────────────
print(f"Connecting to Azure SQL...")
conn = pyodbc.connect(AZURE_SQL_CONNECTION_STRING)
cursor = conn.cursor()
print("Connected ✓")

# ── Create onboarding_cases table ────────────────────────────────────────────
cursor.execute("""
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'onboarding_cases')
CREATE TABLE onboarding_cases (
    case_id               NVARCHAR(32) PRIMARY KEY,
    employee_type         NVARCHAR(32),
    department            NVARCHAR(64),
    country               NVARCHAR(32),
    role_family           NVARCHAR(64),
    requested_apps        NVARCHAR(512),
    request_created_at    DATETIME2,
    manager_approved_at   DATETIME2,
    security_approved_at  DATETIME2,
    provisioning_completed_at DATETIME2,
    sla_breached          BIT,
    rework_count          INT,
    blocker_reason        NVARCHAR(256),
    missing_fields_count  INT,
    access_risk_level     NVARCHAR(16),
    final_status          NVARCHAR(32)
);
""")
conn.commit()
print("Table 'onboarding_cases' ensured ✓")

# ── Create audit_log table ───────────────────────────────────────────────────
cursor.execute("""
IF NOT EXISTS (SELECT * FROM sys.tables WHERE name = 'audit_log')
CREATE TABLE audit_log (
    id                NVARCHAR(64) PRIMARY KEY,
    timestamp         NVARCHAR(64) NOT NULL,
    action_type       NVARCHAR(64) NOT NULL,
    case_id           NVARCHAR(32),
    approver          NVARCHAR(128),
    status            NVARCHAR(32) NOT NULL DEFAULT 'pending',
    model_used        NVARCHAR(128),
    correlation_id    NVARCHAR(64),
    details           NVARCHAR(MAX),
    comment           NVARCHAR(MAX)
);
""")
conn.commit()
print("Table 'audit_log' ensured ✓")

# ── Load CSV ─────────────────────────────────────────────────────────────────
df = pd.read_csv(ONBOARDING_CSV)
print(f"Loaded {len(df)} rows from CSV")

# ── Insert rows ──────────────────────────────────────────────────────────────
inserted = 0
skipped = 0
for _, row in df.iterrows():
    try:
        cursor.execute("""
            MERGE onboarding_cases AS target
            USING (SELECT ? AS case_id) AS source ON target.case_id = source.case_id
            WHEN NOT MATCHED THEN INSERT
                (case_id, employee_type, department, country, role_family,
                 requested_apps, request_created_at, manager_approved_at,
                 security_approved_at, provisioning_completed_at, sla_breached,
                 rework_count, blocker_reason, missing_fields_count,
                 access_risk_level, final_status)
            VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?);
        """,
            row["case_id"],
            row["case_id"],
            row.get("employee_type"),
            row.get("department"),
            row.get("country"),
            row.get("role_family"),
            row.get("requested_apps"),
            row.get("request_created_at") if pd.notna(row.get("request_created_at")) else None,
            row.get("manager_approved_at") if pd.notna(row.get("manager_approved_at")) else None,
            row.get("security_approved_at") if pd.notna(row.get("security_approved_at")) else None,
            row.get("provisioning_completed_at") if pd.notna(row.get("provisioning_completed_at")) else None,
            bool(row.get("sla_breached", False)) if pd.notna(row.get("sla_breached")) else False,
            int(row.get("rework_count", 0)) if pd.notna(row.get("rework_count")) else 0,
            row.get("blocker_reason") if pd.notna(row.get("blocker_reason")) else None,
            int(row.get("missing_fields_count", 0)) if pd.notna(row.get("missing_fields_count")) else 0,
            row.get("access_risk_level"),
            row.get("final_status"),
        )
        inserted += 1
    except Exception as exc:
        skipped += 1
        print(f"  Skipped {row['case_id']}: {exc}")

conn.commit()
conn.close()

print(f"\nDone: {inserted} inserted, {skipped} skipped")
print("Azure SQL is ready.")
