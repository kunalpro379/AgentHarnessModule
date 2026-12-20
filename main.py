"""Unified launcher for AgentVerse: SQL Server (AgentSena), Webserver (FastAPI), Agent, and Frontend.

Usage:
    python main.py                  # Ensure DB, start backend (8000) + frontend (3000) + agent
    python main.py --create-admin   # Create the initial Admin user via CLI
    python main.py --skip-frontend  # Run DB + backend + agent only
"""
from __future__ import annotations

import argparse
import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent
FRONTEND_DIR = ROOT / "Frontend"


def ensure_db(dry_run: bool = False) -> bool:
    """Ensure AgentSena SQL Server database and migrations are up to date."""
    try:
        from Agents.Env import load_env
        load_env()
        from Databases.SQLServer import setup as db_setup

        db_name = os.environ.get("AGENTSENA_DATABASE", "AgentSena")
        db_setup.ensure_database(db_name, dry_run)
        db_setup.migrate(dry_run, False, None)
        owners = db_setup.owner_count()
        if owners == 0:
            print("[db] No admin account found yet. Run: python main.py --create-admin")
        else:
            print(f"[db] AgentSena ready (admins={owners}).")
        return True
    except Exception as exc:
        print(f"[db] Warning: SQL Server setup skipped/failed: {exc}")
        return False


def create_admin_cli(allow_weak: bool = False) -> int:
    """Create the initial Admin (platform_owner) account via CLI."""
    from Agents.Env import load_env
    load_env()
    from Databases.SQLServer import setup as db_setup

    db_name = os.environ.get("AGENTSENA_DATABASE", "AgentSena")
    db_setup.ensure_database(db_name, False)
    db_setup.migrate(False, False, None)
    db_setup.create_owner(allow_weak=allow_weak)
    return 0


def build_default_agent() -> None:
    """Validate and warm the active agent configuration on startup."""
    from API.routes import _load_active_config_dict
    cfg = _load_active_config_dict()
    print(f"[agent] Active config loaded: name={cfg.get('name')} provider={(cfg.get('llm') or {}).get('provider')}")


def _frontend_cmd(port: int) -> list[str]:
    npm = shutil.which("npm") or shutil.which("npm.cmd")
    bun = shutil.which("bun")
    if bun:
        return [bun, "run", "dev", "--", "--port", str(port)]
    if npm:
        return [npm, "run", "dev", "--", "--port", str(port)]
    raise RuntimeError("Neither npm nor bun was found in PATH to start Frontend.")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run AgentVerse (DB + Backend + Agent + Frontend).")
    parser.add_argument("--create-admin", action="store_true", help="Create the Admin account via CLI and exit.")
    parser.add_argument("--allow-weak-password", action="store_true", help="Allow weak password for CLI admin creation.")
    parser.add_argument("--skip-db", action="store_true", help="Skip SQL Server database check/migrations.")
    parser.add_argument("--skip-frontend", action="store_true", help="Do not start the Frontend dev server.")
    parser.add_argument("--backend-port", type=int, default=8000, help="FastAPI backend port (default: 8000).")
    parser.add_argument("--frontend-port", type=int, default=3000, help="Frontend port (default: 3000).")
    args = parser.parse_args(argv)

    if args.create_admin:
        return create_admin_cli(allow_weak=args.allow_weak_password)

    if not args.skip_db:
        ensure_db()

    build_default_agent()

    procs: list[subprocess.Popen] = []

    def _shutdown(*_args):
        print("\n[main] Shutting down services...")
        for p in procs:
            if p.poll() is None:
                p.terminate()
        for p in procs:
            try:
                p.wait(timeout=5)
            except Exception:
                p.kill()
        raise SystemExit(0)

    signal.signal(signal.SIGINT, _shutdown)
    signal.signal(signal.SIGTERM, _shutdown)

    backend_cmd = [
        sys.executable,
        "-m",
        "uvicorn",
        "Webserver.server:create_app",
        "--factory",
        "--host",
        "127.0.0.1",
        "--port",
        str(args.backend_port),
    ]
    print(f"[backend] Starting FastAPI on http://127.0.0.1:{args.backend_port}")
    procs.append(subprocess.Popen(backend_cmd, cwd=str(ROOT)))

    if not args.skip_frontend and FRONTEND_DIR.exists():
        fe_cmd = _frontend_cmd(args.frontend_port)
        print(f"[frontend] Starting UI on http://127.0.0.1:{args.frontend_port}")
        procs.append(subprocess.Popen(fe_cmd, cwd=str(FRONTEND_DIR)))

    print("[main] All services started. Press Ctrl+C to stop.")
    try:
        while True:
            for p in procs:
                code = p.poll()
                if code is not None:
                    print(f"[main] Process exited with code {code}. Stopping remaining services.")
                    _shutdown()
            time.sleep(1.0)
    except SystemExit:
        return 0


if __name__ == "__main__":
    raise SystemExit(main())
