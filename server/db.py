"""Small SQLite layer. Queries are standard SQL to ease a later move to PostgreSQL."""
import json
import sqlite3
import threading
import time
import uuid
from contextlib import closing

SCHEMA = """
CREATE TABLE IF NOT EXISTS videos(id TEXT PRIMARY KEY, name TEXT, created REAL, size INTEGER, state TEXT,
  info TEXT, error TEXT);
CREATE TABLE IF NOT EXISTS configs(id TEXT PRIMARY KEY, name TEXT UNIQUE, created REAL, data TEXT);
CREATE TABLE IF NOT EXISTS jobs(id TEXT PRIMARY KEY, video_id TEXT, created REAL, finished REAL, state TEXT,
  progress REAL, stage TEXT, eta_s REAL, error TEXT, config TEXT, settings TEXT);
CREATE TABLE IF NOT EXISTS decisions(job_id TEXT, step INTEGER, decision TEXT, username TEXT, at REAL,
  PRIMARY KEY(job_id, step));
CREATE TABLE IF NOT EXISTS signal_log(job_id TEXT, at REAL, username TEXT, command TEXT, detail TEXT, video_t REAL);
"""
JSON_COLUMNS = {"info", "data", "config", "settings"}


class Database:
    def __init__(self, path):
        self.path = path
        self.lock = threading.RLock()
        with self.lock, closing(self._connect()) as c:
            c.executescript(SCHEMA)

    def _connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        return connection

    def query(self, sql, args=()):
        with self.lock, closing(self._connect()) as c, c:
            rows = c.execute(sql, args).fetchall()
        return [{k: json.loads(r[k]) if k in JSON_COLUMNS and r[k] else r[k] for k in r.keys()} for r in rows]

    def one(self, sql, args=()):
        rows = self.query(sql, args)
        return rows[0] if rows else None

    def insert(self, table, **values):
        values.setdefault("created", time.time())
        values.setdefault("id", uuid.uuid4().hex)
        values = {k: json.dumps(v) if k in JSON_COLUMNS else v for k, v in values.items()}
        marks = ",".join("?" * len(values))
        self.query(f"INSERT INTO {table}({','.join(values)}) VALUES({marks})", tuple(values.values()))
        return values["id"]

    def update(self, table, row_id, **values):
        values = {k: json.dumps(v) if k in JSON_COLUMNS else v for k, v in values.items()}
        assignments = ",".join(f"{k}=?" for k in values)
        self.query(f"UPDATE {table} SET {assignments} WHERE id=?", (*values.values(), row_id))
