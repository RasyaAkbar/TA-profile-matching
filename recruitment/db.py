"""Saved data (SQLite). Everything is in recruitment/data/recruitment.db"""
import json
import sqlite3
from contextlib import contextmanager
from pathlib import Path

DATA = Path(__file__).parent / "data"
UPLOADS = DATA / "uploads"
UPLOADS.mkdir(parents=True, exist_ok=True)

SCHEMA = """
CREATE TABLE IF NOT EXISTS candidates (
    id INTEGER PRIMARY KEY AUTOINCREMENT, role TEXT NOT NULL, consent_at TEXT NOT NULL,
    summary TEXT, summary_quotes TEXT, summary_levels TEXT,      -- summary_levels: the levels the summary was based on
    status TEXT NOT NULL DEFAULT 'idle', error TEXT);            -- idle, working, error
CREATE TABLE IF NOT EXISTS documents (
    id INTEGER PRIMARY KEY, candidate_id INTEGER NOT NULL REFERENCES candidates ON DELETE CASCADE,
    name TEXT NOT NULL, type TEXT NOT NULL, text TEXT NOT NULL DEFAULT '',
    status TEXT NOT NULL, error TEXT);                           -- working, transcript, done, error
CREATE TABLE IF NOT EXISTS ratings (
    id INTEGER PRIMARY KEY, document_id INTEGER NOT NULL REFERENCES documents ON DELETE CASCADE,
    criterion TEXT NOT NULL, label TEXT NOT NULL, detail TEXT NOT NULL, quotes TEXT NOT NULL, verified INTEGER NOT NULL,
    ai_level INTEGER NOT NULL, level INTEGER NOT NULL, reviewed INTEGER NOT NULL DEFAULT 0);
CREATE TABLE IF NOT EXISTS messages (
    id INTEGER PRIMARY KEY, candidate_id INTEGER NOT NULL REFERENCES candidates ON DELETE CASCADE,
    question TEXT NOT NULL, answer TEXT, quotes TEXT NOT NULL DEFAULT '[]',
    status TEXT NOT NULL);                                       -- working, done, refused, error
CREATE TABLE IF NOT EXISTS changes (
    id INTEGER PRIMARY KEY, at TEXT NOT NULL, candidate TEXT NOT NULL, document TEXT NOT NULL, label TEXT NOT NULL,
    ai_level INTEGER NOT NULL, old_level INTEGER NOT NULL, new_level INTEGER NOT NULL, reason TEXT NOT NULL);
"""


@contextmanager
def connect():
    """Saves everything inside the `with` block, or nothing if something fails."""
    con = sqlite3.connect(DATA / "recruitment.db", timeout=30)
    con.row_factory = sqlite3.Row
    con.execute("PRAGMA foreign_keys = ON")
    try:
        with con:
            yield con
    finally:
        con.close()


def rows(sql, *args):
    with connect() as con:
        return [dict(r) for r in con.execute(sql, args)]


def row(sql, *args):
    found = rows(sql, *args)
    return found[0] if found else None


def run(sql, *args):
    with connect() as con:
        return con.execute(sql, args).lastrowid


def save_ratings(document_id, text, ratings):
    with connect() as con:
        con.execute("UPDATE documents SET text = ?, status = 'done', error = NULL WHERE id = ?", (text, document_id))
        con.execute("DELETE FROM ratings WHERE document_id = ?", (document_id,))
        con.executemany(
            "INSERT INTO ratings (document_id, criterion, label, detail, quotes, verified, ai_level, level) VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            [(document_id, r["criterion"], r["label"], r["detail"], json.dumps(r["quotes"]), r["verified"], r["level"], r["level"]) for r in ratings])


def start():
    """Called once, when the module is added to the website."""
    with connect() as con:
        con.executescript(SCHEMA)
        # Work that was cut off when the website stopped
        stopped = "The website was stopped during this step. Try again."
        con.execute("UPDATE documents SET status = 'error', error = ? WHERE status = 'working'", (stopped,))
        con.execute("UPDATE candidates SET status = 'error', error = ? WHERE status = 'working'", (stopped,))
        con.execute("UPDATE messages SET status = 'error', answer = ? WHERE status = 'working'", (stopped,))
    for leftover in UPLOADS.iterdir():
        leftover.unlink(missing_ok=True)
