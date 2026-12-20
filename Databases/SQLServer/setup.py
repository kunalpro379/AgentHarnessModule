"""Set up the AgentSena platform database. This script only executes the SQL in this folder.

    python DB/setup.py                 create the database if missing, apply new migrations,
                                       refresh reference data, then offer to create the owner
    python DB/setup.py --status        show applied / pending migrations
    python DB/setup.py --dry-run       list what would run, change nothing
    python DB/setup.py --create-owner  create the product-owner (super admin) account

Layout
    migrations/NNNN_name.sql          platform schema changes. Each runs once, in order, inside a transaction,
                                      and is recorded in meta.schema_migrations with its SHA-256.
                                      An applied file must never be edited: add a new one instead.
    usecases/<domain>/NNNN_name.sql   usecase DDL (finance -> fFinance_*, voice -> fVoice_*, creditgpt -> fCreditGPT_*).
    reference/NNNN_name.sql           definitions (permissions, roles, features, products, capabilities).
                                      Idempotent MERGEs, re-run every time.

No users, prices or sample data are created. The owner account is created only on request,
with a password typed at the prompt (or AGENTSENA_OWNER_EMAIL / AGENTSENA_OWNER_PASSWORD).

Connection: AGENTSENA_MSSQL_DSN, or FINANCE_MSSQL_DSN with the database swapped for
AGENTSENA_DATABASE (default FinKosh). See Application/Platform/db.py.
"""
from __future__ import annotations

import argparse
import getpass
import hashlib
import os
import re
import sys
from pathlib import Path
from typing import List, Tuple

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
REPO_ROOT = ROOT.parent
for p in (str(REPO_ROOT), str(ROOT)):
    if p not in sys.path:
        sys.path.insert(0, p)

from Webserver.Platform.db import platform_dsn  # noqa: E402
from Webserver.Platform.security import PasswordHasher, password_problem  # noqa: E402

MIGRATIONS = HERE / "migrations"
USECASES = HERE / "usecases"
USECASE_DOMAINS = ("finance", "voice", "creditgpt", "hindsighting")
REFERENCE = HERE / "reference"
_NAME = re.compile(r"^\d{4}_[a-z0-9_]+\.sql$")
_EMAIL = re.compile(r"^[^@\s]{1,64}@[^@\s]{1,190}\.[a-z]{2,24}$")


def _batches(sql: str) -> List[str]:
    out, cur = [], []
    for line in sql.splitlines():
        if line.strip().upper() == "GO":
            if "\n".join(cur).strip():
                out.append("\n".join(cur))
            cur = []
        else:
            cur.append(line)
    if "\n".join(cur).strip():
        out.append("\n".join(cur))
    return out


def _files(folder: Path) -> List[Tuple[str, Path, str]]:
    found = []
    if not folder.exists():
        return found
    for p in sorted(folder.glob("*.sql")):
        if not _NAME.match(p.name):
            raise SystemExit(f"Bad file name {p.name}: use NNNN_lower_snake.sql")
        text = p.read_text(encoding="utf-8")
        found.append((p.stem, p, hashlib.sha256(text.replace("\r\n", "\n").encode("utf-8")).hexdigest()))
    return found


def _usecase_files() -> List[Tuple[str, Path, str]]:
    found = []
    if not USECASES.exists():
        return found
    for domain in USECASE_DOMAINS:
        sub = USECASES / domain
        if not sub.exists():
            continue
        for stem, path, digest in _files(sub):
            found.append((f"usecases/{domain}/{stem}", path, digest))
    return found


def _connect(database: str, autocommit: bool):
    import pyodbc

    return pyodbc.connect(platform_dsn(database), timeout=15, autocommit=autocommit)


def ensure_database(name: str, dry: bool) -> None:
    conn = _connect("master", autocommit=True)
    try:
        exists = conn.cursor().execute("SELECT DB_ID(?)", name).fetchone()[0] is not None
        if exists:
            print(f"database  {name}: exists")
            return
        print(f"database  {name}: missing -> {'would create' if dry else 'creating'}")
        if not dry:
            conn.cursor().execute(f"CREATE DATABASE [{name}]")  # name validated in platform_dsn
    finally:
        conn.close()


def ensure_meta(conn) -> None:
    cur = conn.cursor()
    cur.execute("IF SCHEMA_ID('meta') IS NULL EXEC('CREATE SCHEMA meta')")
    cur.execute(
        """
        IF OBJECT_ID('meta.schema_migrations') IS NULL
        CREATE TABLE meta.schema_migrations (
            version     VARCHAR(100) NOT NULL CONSTRAINT PK_schema_migrations PRIMARY KEY,
            checksum    CHAR(64)     NOT NULL,
            applied_at  DATETIME2(3) NOT NULL CONSTRAINT DF_schema_migrations_at DEFAULT SYSUTCDATETIME()
        )
        """
    )
    conn.commit()


def applied(conn) -> dict:
    return {r[0]: r[1] for r in conn.cursor().execute("SELECT version, checksum FROM meta.schema_migrations").fetchall()}


def run_file(conn, path: Path) -> None:
    cur = conn.cursor()
    for i, batch in enumerate(_batches(path.read_text(encoding="utf-8")), 1):
        try:
            cur.execute(batch)
        except Exception as exc:
            raise SystemExit(f"\n{path.name} batch {i} failed: {exc}\n--- batch ---\n{batch[:800]}") from exc


def migrate(dry: bool, status_only: bool, only: str | None = None) -> None:
    """Apply pending migrations. `only` = one usecase domain (e.g. "hindsighting"): just its files are checked and applied,
    so an unrelated checksum problem elsewhere does not block a new usecase. Reference seeds are refreshed either way."""
    conn = _connect(os.environ.get("AGENTSENA_DATABASE", "AgentSena"), autocommit=False)
    try:
        if not status_only and not dry:
            ensure_meta(conn)
        try:
            done = applied(conn)
        except Exception:
            done = {}
        pending = []
        groups = (("migration", _files(MIGRATIONS)), ("usecase  ", _usecase_files()))
        if only:
            if only not in USECASE_DOMAINS:
                raise SystemExit(f"--only must be one of {USECASE_DOMAINS}")
            groups = (("usecase  ", [e for e in _usecase_files() if e[0].startswith(f"usecases/{only}/")]),)
        for kind, entries in groups:
            for version, path, digest in entries:
                if version in done:
                    if done[version] != digest:
                        raise SystemExit(
                            f"{path.name} ({version}) was changed after it was applied (checksum mismatch). "
                            "Revert the edit and put the change in a new migration."
                        )
                    print(f"{kind} {version}: applied")
                else:
                    pending.append((version, path, digest))
                    print(f"{kind} {version}: pending")
        if status_only:
            return
        for version, path, digest in pending:
            if dry:
                print(f"  would apply {version} ({path.name})")
                continue
            run_file(conn, path)
            conn.cursor().execute("INSERT INTO meta.schema_migrations (version, checksum) VALUES (?, ?)", version, digest)
            conn.commit()  # one transaction per migration file
            print(f"  applied {version}")
        for version, path, _ in _files(REFERENCE):
            if dry:
                print(f"reference {version}: would refresh")
                continue
            run_file(conn, path)
            conn.commit()
            print(f"reference {version}: refreshed")
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def create_owner(allow_weak: bool = False) -> None:
    email = (os.environ.get("AGENTSENA_OWNER_EMAIL") or input("Owner email: ")).strip().lower()
    if not _EMAIL.match(email):
        raise SystemExit("That email doesn't look valid.")
    name = (os.environ.get("AGENTSENA_OWNER_NAME") or input("Owner display name: ")).strip()[:120] or "Product owner"
    password = os.environ.get("AGENTSENA_OWNER_PASSWORD") or getpass.getpass("Owner password (hidden): ")
    if not os.environ.get("AGENTSENA_OWNER_PASSWORD") and getpass.getpass("Repeat password: ") != password:
        raise SystemExit("Passwords don't match.")
    problem = password_problem(password, email, name)
    if problem and not allow_weak:
        raise SystemExit(f"Weak password: {problem} (use --allow-weak-password to keep it; it must then be changed at first sign-in)")
    if len(password) < 8:
        raise SystemExit("The password must be at least 8 characters even with --allow-weak-password.")
    force_change = 1 if problem else 0
    conn = _connect(os.environ.get("AGENTSENA_DATABASE", "AgentSena"), autocommit=False)
    try:
        cur = conn.cursor()
        if cur.execute("SELECT 1 FROM iam.users WHERE email = ?", email).fetchone():
            raise SystemExit(f"{email} already exists.")
        role = cur.execute("SELECT id FROM iam.roles WHERE role_key = 'platform_owner' AND organization_id IS NULL").fetchone()
        if role is None:
            raise SystemExit("Reference data missing: run setup.py first.")
        uid = cur.execute(
            "INSERT INTO iam.users (email, display_name, password_hash, is_platform_user, must_change_password) OUTPUT INSERTED.id VALUES (?, ?, ?, 1, ?)",
            email, name, PasswordHasher.hash_password(password), force_change,
        ).fetchone()[0]
        cur.execute("INSERT INTO iam.user_roles (user_id, role_id) VALUES (?, ?)", uid, role[0])
        cur.execute(
            "INSERT INTO audit.events (actor_user_id, action, target_type, target_id, decision, detail_json) "
            "VALUES (NULL, 'platform.owner.created', 'user', ?, 'allow', ?)",
            str(uid), '{"via": "DB/setup.py"}',
        )
        conn.commit()
        print(f"owner     {email}: created" + (" (must change the password at first sign-in)" if force_change else ""))
    except BaseException:
        conn.rollback()
        raise
    finally:
        conn.close()


def owner_count() -> int:
    conn = _connect(os.environ.get("AGENTSENA_DATABASE", "AgentSena"), autocommit=True)
    try:
        return int(conn.cursor().execute(
            "SELECT COUNT(*) FROM iam.user_roles ur JOIN iam.roles r ON r.id = ur.role_id WHERE r.role_key = 'platform_owner'"
        ).fetchone()[0])
    finally:
        conn.close()


def main() -> None:
    ap = argparse.ArgumentParser(description="Set up the AgentSena platform database.")
    ap.add_argument("--status", action="store_true", help="show migration status only")
    ap.add_argument("--dry-run", action="store_true", help="show what would run")
    ap.add_argument("--only", default=None, help="apply only one usecase domain, e.g. --only hindsighting")
    ap.add_argument("--create-owner", action="store_true", help="create the product-owner account")
    ap.add_argument("--allow-weak-password", action="store_true", help="accept a password below the policy; forces a change at first sign-in")
    args = ap.parse_args()
    name = os.environ.get("AGENTSENA_DATABASE", "AgentSena")
    if args.create_owner:
        create_owner(args.allow_weak_password)
        return
    if not args.status:
        ensure_database(name, args.dry_run)
    migrate(args.dry_run, args.status, args.only)
    if args.status or args.dry_run:
        return
    if owner_count() == 0:
        print("\nNo product-owner account yet.")
        if os.environ.get("AGENTSENA_OWNER_EMAIL") or (sys.stdin.isatty() and input("Create it now? [y/N] ").strip().lower() == "y"):
            create_owner()
        else:
            print("Run: python DB/setup.py --create-owner")
    print("\nDone.")


if __name__ == "__main__":
    main()
