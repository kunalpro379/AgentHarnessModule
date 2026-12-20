"""Thin CLI entrypoint under Application/DB/scripts for CreditGPT -> FinKosh migration."""
from __future__ import annotations

import sys
from pathlib import Path

APP_DIR = Path(__file__).resolve().parents[2]
REPO_ROOT = APP_DIR.parent
for _p in (str(REPO_ROOT), str(APP_DIR)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from Application.Usecases.CreditGPT.Database.migrate_to_finkosh import main  # noqa: E402

if __name__ == "__main__":
    main()
