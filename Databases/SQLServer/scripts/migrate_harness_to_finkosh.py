"""Migrate Finance & Voice (CallAudit) data from legacy ``Harness`` SQL Server DB
into unified ``FinKosh`` ``dbo.fFinance_*`` and ``dbo.fVoice_*`` tables.

Strict separation:
- Structure (DDL) lives exclusively in ``Application/DB/usecases/{finance,voice}/*.sql``.
- Data copying runs exclusively via this idempotent Python migration script.

Usage:
    python Application/DB/scripts/migrate_harness_to_finkosh.py --dry-run
    python Application/DB/scripts/migrate_harness_to_finkosh.py
    python Application/DB/scripts/migrate_harness_to_finkosh.py --reset
"""
from __future__ import annotations

import argparse
import os
import re
import sys
from pathlib import Path
from typing import Dict, List, Optional, Sequence, Tuple

APP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = APP_DIR.parent
for _p in (str(REPO_ROOT), str(APP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from Application.Agent.Env import load_env  # noqa: E402
from Webserver.Platform.db import platform_dsn  # noqa: E402


# Ordered strictly parent -> child so foreign keys are satisfied on insert and deleted in reverse.
HARNESS_TO_FINKOSH_TABLES: Sequence[Tuple[str, str, Optional[str], Tuple[str, ...]]] = [
    # (source_table, target_table, identity_col_or_none, key_cols_for_idempotency)
    ("partners", "fFinance_partners", None, ("id",)),
    ("partner_credentials", "fFinance_partner_credentials", None, ("id",)),
    # InvestmentZ referral tables (entitlements, clients, client map, portfolios, monthly metrics) were removed.
    ("portal_accounts", "fFinance_portal_accounts", None, ("id",)),
    ("partner_settings", "fFinance_partner_settings", None, ("partner_id",)),
    ("conversations", "fFinance_conversations", None, ("id",)),
    ("messages", "fFinance_messages", None, ("id",)),
    ("thread_attachments", "fFinance_thread_attachments", None, ("id",)),
    ("partner_memory_facts", "fFinance_partner_memory_facts", None, ("id",)),
    ("partner_memory_items", "fFinance_partner_memory_items", None, ("id",)),
    ("partner_short_term_memory", "fFinance_partner_short_term_memory", None, ("id",)),
    ("partner_conversation_memory", "fFinance_partner_conversation_memory", None, ("conversation_id",)),
    ("knowledge_documents", "fFinance_knowledge_documents", None, ("id",)),
    ("knowledge_chunks", "fFinance_knowledge_chunks", None, ("id",)),
    ("audit_events", "fFinance_audit_events", "id", ("id",)),
    ("rag_feedback", "fFinance_rag_feedback", "id", ("id",)),
    ("approvals", "fFinance_approvals", None, ("id",)),
    ("capability_gaps", "fFinance_capability_gaps", None, ("id",)),
    ("ingestion_jobs", "fFinance_ingestion_jobs", None, ("id",)),
    ("ingestion_job_events", "fFinance_ingestion_job_events", None, ("id",)),
    ("partner_datasets", "fFinance_partner_datasets", None, ("id",)),
    ("call_audits", "fVoice_call_audits", None, ("id",)),
]


def _dsn_for(database: str) -> str:
    return re.sub(r"DATABASE=[^;]+", f"DATABASE={database}", platform_dsn("FinKosh"), flags=re.IGNORECASE)


def _fetch_columns(cur, table_name: str) -> List[str]:
    rows = cur.execute(
        """
        SELECT COLUMN_NAME
        FROM INFORMATION_SCHEMA.COLUMNS
        WHERE TABLE_SCHEMA = 'dbo' AND TABLE_NAME = ?
        ORDER BY ORDINAL_POSITION
        """,
        (table_name,),
    ).fetchall()
    return [str(r[0]) for r in rows]


def _resolve_org_id(tgt_cur, org_slug: Optional[str]) -> Optional[str]:
    if not org_slug:
        return None
    row = tgt_cur.execute("SELECT CAST(id AS NVARCHAR(64)) FROM tenancy.organizations WHERE slug = ?", (org_slug,)).fetchone()
    if not row:
        raise SystemExit(f"Organization slug {org_slug!r} not found in FinKosh tenancy.organizations.")
    return str(row[0])


def migrate(
    *,
    source_db: str = "Harness",
    target_db: str = "FinKosh",
    org_slug: Optional[str] = None,
    reset: bool = False,
    dry_run: bool = False,
) -> Dict[str, int]:
    import pyodbc

    load_env(APP_DIR / ".env")
    src_conn = pyodbc.connect(_dsn_for(source_db), timeout=30)
    tgt_conn = pyodbc.connect(_dsn_for(target_db), timeout=30, autocommit=False)
    results: Dict[str, int] = {}

    try:
        src_cur = src_conn.cursor()
        tgt_cur = tgt_conn.cursor()
        org_id = _resolve_org_id(tgt_cur, org_slug)

        if reset and not dry_run:
            for _, tgt_table, _, _ in reversed(HARNESS_TO_FINKOSH_TABLES):
                tgt_cur.execute(f"DELETE FROM dbo.[{tgt_table}]")
            tgt_conn.commit()
            print(f"[reset] Cleared {len(HARNESS_TO_FINKOSH_TABLES)} target tables in {target_db}")

        for src_table, tgt_table, identity_col, key_cols in HARNESS_TO_FINKOSH_TABLES:
            src_exists = src_cur.execute("SELECT 1 FROM sys.tables WHERE name = ?", (src_table,)).fetchone()
            if not src_exists:
                print(f"  [skip] {source_db}.dbo.{src_table}: table missing")
                continue

            tgt_exists = tgt_cur.execute("SELECT 1 FROM sys.tables WHERE name = ?", (tgt_table,)).fetchone()
            if not tgt_exists and not dry_run:
                raise SystemExit(f"Target table {target_db}.dbo.{tgt_table} does not exist. Run python Application/DB/setup.py first.")

            src_cols = _fetch_columns(src_cur, src_table)
            tgt_cols = set(_fetch_columns(tgt_cur, tgt_table)) if tgt_exists else set(src_cols)
            shared_cols = [c for c in src_cols if c in tgt_cols]
            rows = src_cur.execute(f"SELECT {', '.join(f'[{c}]' for c in shared_cols)} FROM dbo.[{src_table}]").fetchall()

            insert_cols = list(shared_cols)
            add_org = org_id is not None and "organization_id" in tgt_cols and "organization_id" not in insert_cols
            if add_org:
                insert_cols.append("organization_id")

            # Fetch existing keys for idempotent skipping when not --reset
            existing_keys = set()
            if key_cols and not reset and tgt_exists:
                key_sql = ", ".join(f"[{k}]" for k in key_cols)
                existing_keys = {tuple(r) for r in tgt_cur.execute(f"SELECT {key_sql} FROM dbo.[{tgt_table}]").fetchall()}

            key_indices = [shared_cols.index(k) for k in key_cols]
            to_insert = []
            for row in rows:
                key_val = tuple(row[i] for i in key_indices)
                if key_val in existing_keys:
                    continue
                vals = list(row)
                if add_org:
                    vals.append(org_id)
                to_insert.append(tuple(vals))

            results[tgt_table] = len(to_insert)
            if dry_run:
                print(f"  [dry-run] {src_table} ({len(rows)} src) -> {tgt_table}: would insert {len(to_insert)} rows")
                continue

            if not to_insert:
                print(f"  [ok] {src_table} -> {tgt_table}: 0 new rows (already up to date, src={len(rows)})")
                continue

            col_list = ", ".join(f"[{c}]" for c in insert_cols)
            placeholders = ", ".join("?" for _ in insert_cols)
            sql = f"INSERT INTO dbo.[{tgt_table}] ({col_list}) VALUES ({placeholders})"

            if identity_col:
                tgt_cur.execute(f"SET IDENTITY_INSERT dbo.[{tgt_table}] ON")
            try:
                tgt_cur.fast_executemany = True
                tgt_cur.executemany(sql, to_insert)
            finally:
                if identity_col:
                    tgt_cur.execute(f"SET IDENTITY_INSERT dbo.[{tgt_table}] OFF")
            tgt_conn.commit()
            print(f"  [migrated] {src_table} -> {tgt_table}: inserted {len(to_insert)} rows")

        return results
    except BaseException:
        tgt_conn.rollback()
        raise
    finally:
        src_conn.close()
        tgt_conn.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Migrate Harness Finance/Voice data into FinKosh fFinance_* and fVoice_* tables.")
    ap.add_argument("--source-db", default=os.environ.get("LEGACY_HARNESS_DB", "Harness"))
    ap.add_argument("--target-db", default=os.environ.get("FINKOSH_DATABASE", "FinKosh"))
    ap.add_argument("--org-slug", default=None, help="Optional FinKosh tenancy.organizations.slug to associate with top-level records")
    ap.add_argument("--reset", action="store_true", help="Delete existing target rows before migrating")
    ap.add_argument("--dry-run", action="store_true", help="Inspect counts only without writing to FinKosh")
    args = ap.parse_args()
    migrate(
        source_db=args.source_db,
        target_db=args.target_db,
        org_slug=args.org_slug,
        reset=args.reset,
        dry_run=args.dry_run,
    )


if __name__ == "__main__":
    main()
