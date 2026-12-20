"""Chunkers for database schemas, email threads and transcripts (VTT/SRT/audio).

Each returns ``(rendered_markdown, [StagedChunk])`` like the other chunkers.
Database *records* are never read: only schema (entities, keys, relations) is indexed,
so exact numbers stay in SQL and are queried through a controlled tool.
"""
from __future__ import annotations

import email
import io
import mailbox
import os
import re
import sqlite3
import tempfile
from email import policy
from email.utils import parsedate_to_datetime
from typing import Any, Dict, List, Optional, Tuple

from Agents.RAG.Ingestion.contextual_engine import StagedChunk, _cid, _tokens

SQL_SUFFIXES = {".sql", ".db", ".sqlite", ".sqlite3"}
EMAIL_SUFFIXES = {".eml", ".mbox"}
TRANSCRIPT_SUFFIXES = {".vtt", ".srt"}
AUDIO_SUFFIXES = {".mp3", ".wav", ".m4a", ".flac", ".ogg"}

WINDOW_SECONDS = 60.0          # transcript chunk target (30-90s)
MAX_WINDOW_SECONDS = 90.0
EMAIL_WORDS = 450


# ---------------------------------------------------------------------------- SQL schema
def _entity_chunks(tables: Dict[str, Dict[str, Any]], title: str) -> List[StagedChunk]:
    chunks: List[StagedChunk] = []
    rels: List[str] = []
    for name, t in tables.items():
        cols = t["columns"]
        lines = [f"Table {name}"]
        for c in cols:
            flags = []
            if c["name"] in t["pk"]:
                flags.append("PK")
            for fk in t["fks"]:
                if fk["from"] == c["name"]:
                    flags.append(f"FK -> {fk['table']}.{fk['to']}")
                    rels.append(f"{name}.{c['name']} references {fk['table']}.{fk['to']}")
            if c.get("notnull"):
                flags.append("NOT NULL")
            lines.append(f"  {c['name']} {c.get('type') or ''}" + (f" ({', '.join(flags)})" if flags else ""))
        if t.get("rows") is not None:
            lines.append(f"Approximate rows: {t['rows']}")
        content = "\n".join(lines)
        chunks.append(StagedChunk(
            id=_cid(), index=len(chunks) + 1, data_type="db_schema", content_type="entity",
            content=content, section_path=[title, name], parent_id="schema",
            token_count=_tokens(content),
            meta={"table": name, "columns": [c["name"] for c in cols], "primary_key": t["pk"],
                  "foreign_keys": t["fks"]},
        ))
    if rels:
        content = "Relationships:\n" + "\n".join(f"- {r}" for r in rels)
        chunks.append(StagedChunk(
            id=_cid(), index=len(chunks) + 1, data_type="db_schema", content_type="relationships",
            content=content, section_path=[title, "Relationships"], parent_id="schema",
            token_count=_tokens(content), meta={"table": "*"},
        ))
    return chunks


def _from_sqlite(blob: bytes) -> Dict[str, Dict[str, Any]]:
    fd, path = tempfile.mkstemp(suffix=".sqlite")
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True)
        try:
            names = [r[0] for r in conn.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%' ORDER BY name")]
            tables: Dict[str, Dict[str, Any]] = {}
            for n in names:
                q = n.replace('"', '""')
                cols = [{"name": r[1], "type": r[2], "notnull": bool(r[3]), "pk": r[5]}
                        for r in conn.execute(f'PRAGMA table_info("{q}")')]
                fks = [{"from": r[3], "table": r[2], "to": r[4]} for r in conn.execute(f'PRAGMA foreign_key_list("{q}")')]
                try:
                    rows = conn.execute(f'SELECT COUNT(*) FROM "{q}"').fetchone()[0]
                except sqlite3.Error:
                    rows = None
                tables[n] = {"columns": cols, "pk": [c["name"] for c in cols if c["pk"]], "fks": fks, "rows": rows}
            return tables
        finally:
            conn.close()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


_CREATE = re.compile(r"CREATE\s+TABLE\s+(?:IF\s+NOT\s+EXISTS\s+)?[`\"\[]?([\w.]+)[`\"\]]?\s*\((.*?)\)\s*(?:ENGINE|;|$)",
                     re.I | re.S)


def _split_top(body: str) -> List[str]:
    parts, depth, cur = [], 0, ""
    for ch in body:
        if ch == "(":
            depth += 1
        elif ch == ")":
            depth -= 1
        if ch == "," and depth == 0:
            parts.append(cur.strip())
            cur = ""
        else:
            cur += ch
    if cur.strip():
        parts.append(cur.strip())
    return parts


def _from_ddl(text: str) -> Dict[str, Dict[str, Any]]:
    tables: Dict[str, Dict[str, Any]] = {}
    for m in _CREATE.finditer(text):
        name, body = m.group(1), m.group(2)
        cols: List[Dict[str, Any]] = []
        pk: List[str] = []
        fks: List[Dict[str, str]] = []
        for part in _split_top(body):
            low = part.lower()
            if low.startswith("primary key"):
                pk += re.findall(r"[`\"\[]?(\w+)[`\"\]]?", part[part.index("(") + 1:part.rindex(")")])
            elif low.startswith(("foreign key", "constraint")) and "foreign key" in low:
                fm = re.search(r"foreign\s+key\s*\(([^)]+)\)\s*references\s+[`\"\[]?([\w.]+)[`\"\]]?\s*\(([^)]+)\)", part, re.I)
                if fm:
                    fks.append({"from": fm.group(1).strip(" `\"[]"), "table": fm.group(2), "to": fm.group(3).strip(" `\"[]")})
            elif low.startswith(("unique", "key ", "index", "check")):
                continue
            else:
                tok = part.split(None, 2)
                if len(tok) < 2:
                    continue
                cname = tok[0].strip("`\"[]")
                cols.append({"name": cname, "type": tok[1], "notnull": "not null" in low})
                if "primary key" in low:
                    pk.append(cname)
                rm = re.search(r"references\s+[`\"\[]?([\w.]+)[`\"\]]?\s*\(([^)]+)\)", part, re.I)
                if rm:
                    fks.append({"from": cname, "table": rm.group(1), "to": rm.group(2).strip(" `\"[]")})
        tables[name] = {"columns": cols, "pk": pk, "fks": fks, "rows": None}
    return tables


def chunk_sql(blob: bytes, suffix: str, *, title: str) -> Tuple[str, List[StagedChunk]]:
    tables = _from_sqlite(blob) if suffix in (".db", ".sqlite", ".sqlite3") else _from_ddl(
        blob.decode("utf-8", errors="replace"))
    if not tables:
        raise ValueError("No tables found. Upload a SQLite file or a .sql file with CREATE TABLE statements.")
    chunks = _entity_chunks(tables, title)
    md = "\n\n".join(f"## {c.section_path[-1]}\n\n```\n{c.content}\n```" for c in chunks)
    return md, chunks


# ---------------------------------------------------------------------------- email
def _html_to_text(html: str) -> str:
    html = re.sub(r"(?is)<(script|style).*?</\1>", " ", html)
    html = re.sub(r"(?i)<br\s*/?>|</p>|</div>|</tr>", "\n", html)
    return re.sub(r"[ \t]+", " ", re.sub(r"<[^>]+>", " ", html)).strip()


def _body(msg: Any) -> Tuple[str, List[str]]:
    attachments: List[str] = []
    part = msg.get_body(preferencelist=("plain", "html"))
    text = ""
    if part is not None:
        text = part.get_content()
        if part.get_content_type() == "text/html":
            text = _html_to_text(text)
    for a in msg.iter_attachments():
        if a.get_filename():
            attachments.append(a.get_filename())
    # drop quoted replies so threads don't repeat themselves
    lines = [ln for ln in text.splitlines() if not ln.lstrip().startswith(">")]
    return re.sub(r"\n{3,}", "\n\n", "\n".join(lines)).strip(), attachments


def _norm_subject(s: str) -> str:
    return re.sub(r"^(\s*(re|fwd?|fw)\s*:\s*)+", "", s or "", flags=re.I).strip().lower() or "(no subject)"


def chunk_email(blob: bytes, suffix: str, *, title: str) -> Tuple[str, List[StagedChunk]]:
    msgs: List[Any] = []
    if suffix == ".mbox":
        fd, path = tempfile.mkstemp(suffix=".mbox")
        try:
            with os.fdopen(fd, "wb") as f:
                f.write(blob)
            for m in mailbox.mbox(path):
                msgs.append(email.message_from_bytes(m.as_bytes(), policy=policy.default))
        finally:
            try:
                os.unlink(path)
            except OSError:
                pass
    else:
        msgs.append(email.message_from_bytes(blob, policy=policy.default))
    if not msgs:
        raise ValueError("No messages found in this mail file.")

    threads: Dict[str, List[Dict[str, Any]]] = {}
    for m in msgs:
        try:
            when = parsedate_to_datetime(str(m["date"])).isoformat() if m["date"] else ""
        except Exception:
            when = str(m["date"] or "")
        body, atts = _body(m)
        key = _norm_subject(str(m["subject"] or ""))
        threads.setdefault(key, []).append({
            "from": str(m["from"] or ""), "to": str(m["to"] or ""), "date": when,
            "subject": str(m["subject"] or ""), "message_id": str(m["message-id"] or ""),
            "body": body, "attachments": atts,
        })

    chunks: List[StagedChunk] = []
    md_parts: List[str] = []
    for key, items in threads.items():
        items.sort(key=lambda x: x["date"])
        subject = items[0]["subject"] or key
        parent = f"thread::{key}"
        md_parts.append(f"## {subject}")
        buf: List[str] = []
        words = 0
        ids: List[str] = []
        first_date = last_date = ""

        def flush() -> None:
            nonlocal buf, words, ids, first_date, last_date
            if not buf:
                return
            content = "\n\n".join(buf)
            chunks.append(StagedChunk(
                id=_cid(), index=len(chunks) + 1, data_type="email_thread", content_type="thread",
                content=content, section_path=[title, subject], parent_id=parent,
                token_count=_tokens(content),
                meta={"thread": key, "message_ids": ids, "date_start": first_date, "date_end": last_date,
                      "participants": sorted({x for it in items for x in (it["from"], it["to"]) if x})},
            ))
            buf, words, ids, first_date, last_date = [], 0, [], "", ""

        for it in items:
            block = (f"From: {it['from']}\nTo: {it['to']}\nDate: {it['date']}\n\n{it['body']}"
                     + (f"\n\nAttachments: {', '.join(it['attachments'])}" if it["attachments"] else ""))
            md_parts.append(block)
            w = len(block.split())
            if buf and words + w > EMAIL_WORDS:
                flush()
            buf.append(block)
            words += w
            ids.append(it["message_id"])
            first_date = first_date or it["date"]
            last_date = it["date"]
        flush()
    return "\n\n".join(md_parts), chunks


# ---------------------------------------------------------------------------- transcripts
_TS = re.compile(r"(?:(\d+):)?(\d{1,2}):(\d{2})[.,](\d{1,3})")
_CUE = re.compile(r"^(\S+)\s+-->\s+(\S+)")
_SPK = re.compile(r"^(?:<v\s+([^>]+)>|([A-Za-z][\w .'-]{0,40}):\s)")


def _secs(ts: str) -> float:
    m = _TS.match(ts)
    if not m:
        return 0.0
    h, mi, s, ms = m.groups()
    return int(h or 0) * 3600 + int(mi) * 60 + int(s) + int(ms.ljust(3, "0")) / 1000


def parse_cues(text: str) -> List[Dict[str, Any]]:
    cues: List[Dict[str, Any]] = []
    lines = text.replace("\r", "").split("\n")
    i = 0
    while i < len(lines):
        m = _CUE.match(lines[i].strip())
        if not m:
            i += 1
            continue
        start, end = _secs(m.group(1)), _secs(m.group(2))
        i += 1
        body: List[str] = []
        while i < len(lines) and lines[i].strip():
            body.append(lines[i].strip())
            i += 1
        raw = " ".join(body)
        speaker = ""
        sm = _SPK.match(raw)
        if sm:
            speaker = (sm.group(1) or sm.group(2) or "").strip()
            raw = raw[sm.end():]
        raw = re.sub(r"<[^>]+>", "", raw).strip()
        if raw:
            cues.append({"start": start, "end": end, "speaker": speaker, "text": raw})
    return cues


def transcribe_audio(blob: bytes, suffix: str) -> List[Dict[str, Any]]:
    try:
        from faster_whisper import WhisperModel  # type: ignore
    except ImportError as exc:
        raise ValueError(
            "Audio needs speech-to-text. Install it with `pip install faster-whisper`, "
            "or upload a transcript (.vtt / .srt)."
        ) from exc
    fd, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as f:
            f.write(blob)
        model = WhisperModel(os.environ.get("WHISPER_MODEL", "small"), compute_type="int8")
        segments, _ = model.transcribe(path, vad_filter=True)
        return [{"start": s.start, "end": s.end, "speaker": "", "text": s.text.strip()} for s in segments if s.text.strip()]
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass


def _clock(sec: float) -> str:
    sec = int(sec)
    return f"{sec // 3600:02d}:{sec % 3600 // 60:02d}:{sec % 60:02d}"


def chunk_cues(cues: List[Dict[str, Any]], *, title: str) -> Tuple[str, List[StagedChunk]]:
    if not cues:
        raise ValueError("No timed text found in this transcript.")
    chunks: List[StagedChunk] = []
    group: List[Dict[str, Any]] = []

    def flush() -> None:
        if not group:
            return
        lines = [(f"[{_clock(c['start'])}] " + (f"{c['speaker']}: " if c["speaker"] else "") + c["text"]) for c in group]
        content = "\n".join(lines)
        t0, t1 = group[0]["start"], group[-1]["end"]
        chunks.append(StagedChunk(
            id=_cid(), index=len(chunks) + 1, data_type="transcript", content_type="segment",
            content=content, section_path=[title, f"{_clock(t0)}-{_clock(t1)}"], parent_id="transcript",
            token_count=_tokens(content),
            meta={"start_s": round(t0, 2), "end_s": round(t1, 2),
                  "speakers": sorted({c["speaker"] for c in group if c["speaker"]})},
        ))
        group.clear()

    for cue in cues:
        if group:
            span = cue["end"] - group[0]["start"]
            turn_change = cue["speaker"] and cue["speaker"] != group[-1]["speaker"]
            if span > MAX_WINDOW_SECONDS or (span > WINDOW_SECONDS and turn_change):
                flush()
        group.append(cue)
    flush()
    md = "\n".join(c.content for c in chunks)
    return md, chunks


def chunk_transcript(blob: bytes, suffix: str, *, title: str) -> Tuple[str, List[StagedChunk]]:
    if suffix in AUDIO_SUFFIXES:
        return chunk_cues(transcribe_audio(blob, suffix), title=title)
    return chunk_cues(parse_cues(blob.decode("utf-8", errors="replace")), title=title)
