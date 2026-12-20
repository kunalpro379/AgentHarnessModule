"""Run event store — SQLite `events.db`, the only writer.

Every view (watch, wait, the web page) only reads it.
"""
import json
import sqlite3
import time

from .home import RUNS


def open_db(run_id):
    db = sqlite3.connect(RUNS / run_id / "events.db", isolation_level=None)  # autocommit
    db.execute("pragma journal_mode=wal")  # readers never block the writer
    db.execute("""create table if not exists events (
        id integer primary key, ts real, agent text, type text, data text)""")
    # Every message, once: (sender, client_id) is unique, so a file read twice isn't sent twice.
    db.execute("""create table if not exists messages (
        id integer primary key, ts real, sender text, recipient text, client_id text,
        text text, expect_reply integer, in_reply_to integer, unique (sender, client_id))""")
    return db


def log(db, agent, type_, **data):
    db.execute("insert into events (ts, agent, type, data) values (?, ?, ?, ?)",
               (time.time(), agent, type_, json.dumps(data)))
