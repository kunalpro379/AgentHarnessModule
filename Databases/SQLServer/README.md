# FinKosh Unified Database Schema

All platform and usecase schemas live inside the single **`FinKosh`** SQL Server database, managed idempotently by `Application/DB/setup.py`.

## Strict Structural Rules
1. **DDL Only in `Application/DB/*.sql`**: SQL files define schemas, tables, primary/foreign keys, constraints, and indexes ONLY. Never place `INSERT INTO` data-loading statements inside `Application/DB/` SQL files.
2. **Data Migration via Python Scripts**: All historical data copies and transformations from legacy databases (`Credit_GPT`, `HFS_Bureau_Assestment`, `Harness`) belong in Python migration scripts under `Application/DB/scripts/` and `Application/Usecases/CreditGPT/Database/migrate_to_finkosh.py`.
3. **Immutable Applied Migrations**: Never modify previously applied migration files (`0001`–`0006`) recorded in `meta.schema_migrations`.

## Folder Layout
- `migrations/`: Core FinKosh platform DDL (`meta`, `tenancy`, `iam`, `catalog`, `billing`, `governance`, `audit`) plus cleanup migrations.
- `usecases/finance/`: **`fFinance_*`** tables (partners, credentials, entitlements, clients, portfolios, monthly metrics, portals, settings, conversations, messages, memory tiers, versioned knowledge base, approvals, capability gaps, ingestion jobs, partner datasets).
- `usecases/voice/`: **`fVoice_*`** tables (call audit headers, normalized diarized transcript phrases, compliance/RBI flags, interactive voice sessions & turns).
- `usecases/creditgpt/`: **`fCreditGPT_*`** tables (masters, product master, rules with rewritten T-SQL queries, pincode master, normalized CIBIL bureau tables, quick enquiry tables, deduplicated strongly-typed CRS scoring tables, cases, stage logs, user pool, processing trace, daily control flags, reports, and chat sessions).
- `reference/`: Idempotent `MERGE` reference metadata for RBAC, product/feature catalog, governance capabilities, and onboarding.
- `scripts/`: Database operational & Python data migration utilities.

## Usage
```bash
# Inspect migration status
python Application/DB/setup.py --status

# Apply pending platform, usecase & reference scripts
python Application/DB/setup.py

# Migrate legacy data via Python scripts (dry-run first)
python Application/DB/scripts/migrate_harness_to_finkosh.py --dry-run
python Application/Usecases/CreditGPT/Database/migrate_to_finkosh.py --dry-run
```
