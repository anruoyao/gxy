"""SQLite state shared by the scheduler and attendance portal."""

import hashlib
import hmac
import os
import re
import sqlite3
import time
from contextlib import contextmanager
from datetime import timedelta, timezone
from pathlib import Path

CST = timezone(timedelta(hours=8))
CST_TYPES = {"START": "上班卡", "END": "下班卡", "HOLIDAY": "休息/节假日卡"}


def account_key(secret, value):
    return hmac.new(secret.encode(), f"attendance:{value}".encode(), hashlib.sha256).hexdigest()


def normalize_phone(value):
    value = str(value or "").strip()
    return value if re.fullmatch(r"1[0-9]{10}", value) else None


def digest(token):
    return hashlib.sha256(token.encode()).hexdigest()


class PortalStore:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        fd = os.open(self.path, os.O_CREAT | os.O_WRONLY, 0o600)
        os.close(fd)
        if self.path.stat().st_mode & 0o077:
            raise ValueError("打卡网页状态数据库权限必须为 0600")
        with self.connection() as db:
            db.executescript("""
                CREATE TABLE IF NOT EXISTS attendance (
                    id INTEGER PRIMARY KEY, account TEXT NOT NULL, day TEXT NOT NULL,
                    kind TEXT NOT NULL, plan TEXT NOT NULL, status TEXT NOT NULL,
                    updated INTEGER NOT NULL, challenge TEXT, url TEXT, expires INTEGER, binding TEXT,
                    attendance_id TEXT, certify_id TEXT, request_data TEXT, account_index INTEGER,
                    UNIQUE(account, day, kind, plan)
                );
                CREATE TABLE IF NOT EXISTS login_token (
                    hash TEXT PRIMARY KEY, account TEXT NOT NULL, binding TEXT NOT NULL,
                    expires INTEGER NOT NULL, reusable INTEGER NOT NULL DEFAULT 0
                );
                CREATE TABLE IF NOT EXISTS rate_limit (
                    key TEXT PRIMARY KEY, until INTEGER NOT NULL, count INTEGER NOT NULL
                );
            """)
            columns = {row[1] for row in db.execute("PRAGMA table_info(attendance)")}
            for name, ddl in (
                ("attendance_id", "TEXT"),
                ("certify_id", "TEXT"),
                ("request_data", "TEXT"),
                ("account_index", "INTEGER"),
            ):
                if name not in columns:
                    db.execute(f"ALTER TABLE attendance ADD COLUMN {name} {ddl}")
            token_columns = {row[1] for row in db.execute("PRAGMA table_info(login_token)")}
            if "reusable" not in token_columns:
                db.execute("ALTER TABLE login_token ADD COLUMN reusable INTEGER NOT NULL DEFAULT 0")

    @contextmanager
    def connection(self, *, write=False):
        db = sqlite3.connect(self.path, timeout=5, isolation_level=None)
        db.row_factory = sqlite3.Row
        try:
            if write:
                db.execute("BEGIN IMMEDIATE")
            with db:
                yield db
        finally:
            db.close()

    def limit(self, key, maximum, seconds):
        now = int(time.time())
        with self.connection(write=True) as db:
            db.execute("DELETE FROM rate_limit WHERE until <= ?", (now,))
            row = db.execute("SELECT count FROM rate_limit WHERE key=?", (key,)).fetchone()
            if row and row['count'] >= maximum:
                return False
            db.execute("""INSERT INTO rate_limit VALUES (?, ?, 1)
                       ON CONFLICT(key) DO UPDATE SET count=count+1""", (key, now + seconds))
        return True

    def save_token(self, token, account, binding, expires, reusable=False):
        with self.connection(write=True) as db:
            db.execute("DELETE FROM login_token WHERE expires <= ?", (int(time.time()),))
            db.execute("INSERT OR REPLACE INTO login_token(hash, account, binding, expires, reusable) "
                       "VALUES (?, ?, ?, ?, ?)",
                       (digest(token), account, binding, expires, 1 if reusable else 0))

    def consume_token(self, token):
        with self.connection(write=True) as db:
            row = db.execute("SELECT * FROM login_token WHERE hash=?", (digest(token),)).fetchone()
            if not row or row['expires'] <= time.time():
                if row:
                    db.execute("DELETE FROM login_token WHERE hash=?", (digest(token),))
                return None
            if not row['reusable']:
                db.execute("DELETE FROM login_token WHERE hash=?", (digest(token),))
            return row

    def record_attempt(self, account, day, kind, plan, status,
                       attendance_id=None, certify_id=None,
                       request_data=None, account_index=None):
        if kind not in CST_TYPES:
            return
        with self.connection(write=True) as db:
            db.execute("""INSERT INTO attendance(
                              account, day, kind, plan, status, updated,
                              attendance_id, certify_id, request_data, account_index)
                          VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                          ON CONFLICT(account, day, kind, plan) DO UPDATE SET
                              status=excluded.status, updated=excluded.updated,
                              challenge=NULL, url=NULL, expires=NULL, binding=NULL,
                              attendance_id=excluded.attendance_id,
                              certify_id=excluded.certify_id,
                              request_data=excluded.request_data,
                              account_index=excluded.account_index
                          WHERE attendance.status <> 'confirmed'""",
                       (account, day, kind, plan, status, int(time.time()),
                        attendance_id, certify_id, request_data, account_index))

    def rows(self, account, task_id=None):
        with self.connection() as db:
            if task_id is not None:
                return db.execute("SELECT * FROM attendance WHERE account=? AND id=?", (account, task_id)).fetchone()
            return db.execute("""SELECT * FROM attendance WHERE account=?
                               ORDER BY day DESC, updated DESC, id DESC LIMIT 50""", (account,)).fetchall()

    def update_challenge(self, task, challenge, url, expires, binding):
        with self.connection(write=True) as db:
            return db.execute("""UPDATE attendance SET challenge=?, url=?, expires=?, binding=?
                               WHERE id=? AND account=? AND status='face' AND challenge IS ?""",
                              (challenge, url, expires, binding, task['id'], task['account'],
                               task['challenge'])).rowcount == 1

    def set_face_link(self, task, out_register_no, url, expires, binding):
        with self.connection(write=True) as db:
            return db.execute("""UPDATE attendance SET challenge=?, url=?, expires=?, binding=?
                               WHERE id=? AND account=? AND status='face'""",
                              (out_register_no, url, expires, binding,
                               task['id'], task['account'])).rowcount == 1

    def transition(self, task, status):
        with self.connection(write=True) as db:
            return db.execute("""UPDATE attendance SET status=?, updated=?, challenge=NULL, url=NULL, expires=NULL, binding=NULL
                               WHERE id=? AND account=? AND status=? AND challenge IS ?""",
                              (status, int(time.time()), task['id'], task['account'], task['status'],
                               task['challenge'])).rowcount == 1
