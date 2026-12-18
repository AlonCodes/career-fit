"""SQLite storage. One file in data/, created on first use."""
import json
import sqlite3
from contextlib import contextmanager

from .config import DB_PATH

SCHEMA = """
CREATE TABLE IF NOT EXISTS jobs (
    id            INTEGER PRIMARY KEY,
    source        TEXT NOT NULL,          -- linkedin | alljobs | jobmaster
    external_id   TEXT NOT NULL,
    title         TEXT NOT NULL,
    company       TEXT,
    location      TEXT,
    url           TEXT NOT NULL,
    description   TEXT,
    posted_text   TEXT,                   -- as the site shows it, e.g. "3 hours ago"
    posted_at     TEXT,                   -- ISO date when the site gives one
    track         TEXT,                   -- which search track found it
    first_seen    TEXT NOT NULL DEFAULT (datetime('now')),
    -- filled by scoring
    is_student    INTEGER,                -- 1 / 0 / NULL = not checked yet
    score         INTEGER,
    cv_version    TEXT,
    analysis      TEXT,                   -- JSON: breakdown, fits, gaps, keywords
    scored_at     TEXT,
    -- user actions
    status        TEXT NOT NULL DEFAULT 'new',   -- new | seen | applied | hidden
    UNIQUE (source, external_id)
);

CREATE TABLE IF NOT EXISTS keywords (
    id     INTEGER PRIMARY KEY,
    track  TEXT NOT NULL,
    word   TEXT NOT NULL,
    auto   INTEGER NOT NULL DEFAULT 1,
    UNIQUE (track, word)
);

CREATE TABLE IF NOT EXISTS profile_facts (
    id       INTEGER PRIMARY KEY,
    kind     TEXT NOT NULL,           -- experience | skill | strength | project
    text     TEXT NOT NULL,
    detail   TEXT,
    sources  TEXT NOT NULL,           -- JSON list of source names
    evidence TEXT,                    -- short quote, never the whole file
    status   TEXT NOT NULL DEFAULT 'approved'   -- pending | approved
);

CREATE TABLE IF NOT EXISTS cv_versions (
    letter  TEXT PRIMARY KEY,         -- A | B | C
    name    TEXT NOT NULL,
    text    TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS settings (
    key   TEXT PRIMARY KEY,
    value TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS dismissals (       -- why the user marked a job "Not relevant"; drives preferences.py
    id         INTEGER PRIMARY KEY,
    job_id     INTEGER NOT NULL REFERENCES jobs(id) ON DELETE CASCADE,
    reason     TEXT NOT NULL,                 -- a key of preferences.REASONS
    note       TEXT,
    created_at TEXT NOT NULL DEFAULT (datetime('now'))
);

CREATE TABLE IF NOT EXISTS scan_log (
    id        INTEGER PRIMARY KEY,
    started   TEXT NOT NULL DEFAULT (datetime('now')),
    finished  TEXT,
    source    TEXT,
    found     INTEGER DEFAULT 0,
    new       INTEGER DEFAULT 0,
    error     TEXT
);
"""

DEFAULT_SETTINGS = {
    "student_only": True,
    "min_score": 40,
    "scan_time": "08:00",
    "scan_enabled": True,
    "sources": {"linkedin": True, "alljobs": True, "jobmaster": True},
}

DEFAULT_KEYWORDS = {
    # Israeli boards list student jobs in Hebrew ("סטודנט" = student); LinkedIn also gets English terms
    "data": ["סטודנט דאטה", "סטודנט אנליסט", "student data analyst"],
    "ai": ["סטודנט AI", "AI student"],
    "product": ["סטודנט פרויקטים", "סטודנט תפעול"],
    "ie": ["סטודנט הנדסת תעשייה", "סטודנט תכנון ובקרה"],
}


@contextmanager
def connect():
    conn = sqlite3.connect(DB_PATH)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    finally:
        conn.close()


def init():
    with connect() as c:
        c.executescript(SCHEMA)
        for k, v in DEFAULT_SETTINGS.items():
            c.execute("INSERT OR IGNORE INTO settings (key, value) VALUES (?, ?)", (k, json.dumps(v)))
        if not c.execute("SELECT 1 FROM keywords LIMIT 1").fetchone():
            for track, words in DEFAULT_KEYWORDS.items():
                c.executemany("INSERT INTO keywords (track, word, auto) VALUES (?, ?, 0)", [(track, w) for w in words])


def get_settings() -> dict:
    with connect() as c:
        return {r["key"]: json.loads(r["value"]) for r in c.execute("SELECT key, value FROM settings")}


def set_setting(key: str, value) -> None:
    with connect() as c:
        c.execute("INSERT INTO settings (key, value) VALUES (?, ?) ON CONFLICT(key) DO UPDATE SET value = excluded.value",
                  (key, json.dumps(value)))


def get_keywords() -> dict[str, list[dict]]:
    out: dict[str, list[dict]] = {}
    with connect() as c:
        for r in c.execute("SELECT id, track, word, auto FROM keywords ORDER BY id"):
            out.setdefault(r["track"], []).append({"id": r["id"], "word": r["word"], "auto": bool(r["auto"])})
    return out
