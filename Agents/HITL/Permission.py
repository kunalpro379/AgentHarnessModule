from __future__ import annotations

import enum
import re
import shlex


class Risk(enum.IntEnum):
    READ = 0
    WORKSPACE_WRITE = 1
    EXTERNAL = 2
    DANGEROUS = 3


_DANGEROUS = [
    r"\brm\s+(-[a-zA-Z]*[rf][a-zA-Z]*\s+)+(/|~|\$HOME|\*)",
    r"\bmkfs\b", r"\bdd\b", r":\(\)\s*\{", r"\bshutdown\b", r"\breboot\b",
    r"\bformat\s+[a-z]:", r"\breg\s+delete\b", r"\bcipher\s+/w\b",
    r"\bgit\s+push\s+.*--force", r"\bgit\s+push\s+.*-f\b",
    r"\bchmod\s+-R\s+777", r"\bchown\s+-R",
    r"\b(sudo|doas)\b", r"\bsu\s+-",
    r"\bpasswd\b", r"\buseradd\b", r"\buserdel\b",
    r"\bkill(all)?\s+-9\s+-1\b",
]

_EXTERNAL = [
    r"\bcurl\b", r"\bwget\b", r"\bnc\b", r"\bnetcat\b", r"\btelnet\b",
    r"\bssh\b", r"\bscp\b", r"\brsync\b", r"\bsftp\b",
    r"\bgit\s+(push|fetch|pull|clone|remote\s+add|submodule)\b",
    r"\bpip\s+install\b", r"\bpip3\s+install\b", r"\bnpm\s+(i|install|add)\b",
    r"\byarn\s+add\b", r"\bapt(-get)?\b", r"\bbrew\b", r"\bwinget\b",
    r"\bchmod\b.*\b(ssh|\.ssh)\b",
    r"\b(mail|sendmail|mutt)\b",
]

_BROWSER_TRANSACTION = [
    r"add[-_ ]?to[-_ ]?cart", r"buy\s*now", r"place\s*(your\s*)?order",
    r"proceed\s*to\s*(checkout|payment|order)", r"\bcheckout\b",
    r"\bpayment\b", r"credit\s*card", r"\bcvv\b", r"card\s*number",
    r"\bupi\b", r"place\s*bid", r"confirm\s*(purchase|order|payment)",
]


def browser_action_risk(arguments: dict) -> Risk:
    import json
    blob = json.dumps(arguments, default=str).lower()
    for pattern in _BROWSER_TRANSACTION:
        if re.search(pattern, blob):
            return Risk.DANGEROUS
    return Risk.WORKSPACE_WRITE


_READ_ONLY_PROGRAMS = {
    "ls", "cat", "head", "tail", "wc", "grep", "egrep", "fgrep", "rg", "ag",
    "find", "pwd", "echo", "printf", "date", "whoami", "hostname", "uname",
    "env", "printenv", "which", "type", "file", "stat", "du", "df", "tree",
    "sort", "uniq", "cut", "tr", "sed", "awk", "diff", "comm", "basename",
    "dirname", "realpath", "readlink", "test", "true", "false", "id",
}

_READ_ONLY_GIT = {"status", "diff", "log", "show", "blame", "ls-files",
                  "ls-tree", "rev-parse", "describe", "shortlog", "branch",
                  "tag", "stash", "grep", "remote", "config"}


def classify_command(command: str) -> Risk:
    for pattern in _DANGEROUS:
        if re.search(pattern, command):
            return Risk.DANGEROUS
    for pattern in _EXTERNAL:
        if re.search(pattern, command):
            return Risk.EXTERNAL
    if re.search(r"[>;&`]|\$\(", command):
        return Risk.WORKSPACE_WRITE
    try:
        parts = [shlex.split(seg) for seg in command.split("|")]
    except ValueError:
        return Risk.WORKSPACE_WRITE
    for words in parts:
        if not words:
            return Risk.WORKSPACE_WRITE
        prog = words[0].rsplit("/", 1)[-1]
        if prog == "git" and len(words) > 1 and words[1] in _READ_ONLY_GIT:
            continue
        if prog == "find" and any(w in ("-delete", "-exec", "-execdir") for w in words):
            return Risk.WORKSPACE_WRITE
        if prog in ("sed", "awk") and any(w == "-i" or w.startswith("-i") for w in words):
            return Risk.WORKSPACE_WRITE
        if prog not in _READ_ONLY_PROGRAMS:
            return Risk.WORKSPACE_WRITE
    return Risk.READ
