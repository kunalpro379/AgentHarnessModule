"""AgentVerse Chatbot entrypoint.

By default, starts the full AgentVerse chatbot web UI + backend + DB (via main.py)
so all agent configurations can be edited in the UI Settings panel.
Pass --cli for terminal interactive mode.
"""
from __future__ import annotations

import argparse
import sys


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the AgentVerse chatbot.")
    parser.add_argument("--cli", action="store_true", help="Run interactive terminal chat instead of web UI.")
    parser.add_argument("--config", default="agentverse.example.yaml", help="YAML config path for CLI mode.")
    args, unknown = parser.parse_known_args(argv)

    if args.cli:
        from Agents.Builder.__main__ import main as builder_main
        return builder_main([args.config, "--chat", *unknown])

    from main import main as platform_main
    return platform_main(unknown)


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
