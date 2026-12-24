"""Persistência mínima em SQLite: quem está cadastrado, histórico curto, confirmação pendente.

A identidade de quem fala é o `chat_id` que o WAHA entrega — o mesmo da conversa em
que a pessoa se cadastrou. Nada de normalizar número de telefone.
"""
from __future__ import annotations

import json
import sqlite3
import threading
import time
from typing import Any, Optional

from cryptography.fernet import Fernet, InvalidToken

HISTORY_LIMIT = 16  # mensagens (texto) guardadas por conversa
PENDING_TTL_SECONDS = 10 * 60  # confirmação esquece depois de 10 min

_SCHEMA = """
create table if not exists users (
    chat_id   text primary key,
    token_enc text not null,
    label     text not null default '',
    created_at integer not null
);
create table if not exists history (
    id integer primary key autoincrement,
    chat_id text not null,
    role text not null,
    content text not null,
    created_at integer not null
);
create index if not exists history_chat on history(chat_id, id);
create table if not exists pending (
    chat_id text primary key,
    calls text not null,
    created_at integer not null
);
create table if not exists reminders (
    id integer primary key autoincrement,
    chat_id text not null,
    text text not null,
    due_at integer not null,
    sent_at integer
);
create index if not exists reminders_due on reminders(sent_at, due_at);
create table if not exists seen (
    message_id text primary key,
    created_at integer not null
);
"""


class Store:
    def __init__(self, path: str, encryption_key: str) -> None:
        self._fernet = Fernet(encryption_key.encode())
        self._db = sqlite3.connect(path, check_same_thread=False)
        self._db.row_factory = sqlite3.Row
        self._lock = threading.Lock()
        with self._lock:
            self._db.executescript(_SCHEMA)
            self._db.commit()

    # -- usuários -------------------------------------------------------------
    def add_user(self, chat_id: str, token: str, label: str = "") -> None:
        enc = self._fernet.encrypt(token.encode()).decode()
        with self._lock:
            self._db.execute(
                "insert into users(chat_id, token_enc, label, created_at) values (?,?,?,?) "
                "on conflict(chat_id) do update set token_enc=excluded.token_enc, label=excluded.label",
                (chat_id, enc, label, int(time.time())),
            )
            self._db.commit()

    def get_token(self, chat_id: str) -> Optional[str]:
        with self._lock:
            row = self._db.execute("select token_enc from users where chat_id=?", (chat_id,)).fetchone()
        if row is None:
            return None
        try:
            return self._fernet.decrypt(row["token_enc"].encode()).decode()
        except InvalidToken:
            return None

    def remove_user(self, chat_id: str) -> None:
        with self._lock:
            for table in ("users", "history", "pending", "reminders"):
                self._db.execute(f"delete from {table} where chat_id=?", (chat_id,))
            self._db.commit()

    # -- histórico ------------------------------------------------------------
    def add_history(self, chat_id: str, role: str, text: str) -> None:
        with self._lock:
            self._db.execute(
                "insert into history(chat_id, role, content, created_at) values (?,?,?,?)",
                (chat_id, role, text, int(time.time())),
            )
            self._db.execute(
                "delete from history where chat_id=? and id not in "
                "(select id from history where chat_id=? order by id desc limit ?)",
                (chat_id, chat_id, HISTORY_LIMIT),
            )
            self._db.commit()

    def get_history(self, chat_id: str, max_age_seconds: int | None = None) -> list[dict[str, str]]:
        """Mensagens em ordem. Com `max_age_seconds`, só as recentes: conversa de ontem não volta."""
        since = int(time.time()) - max_age_seconds if max_age_seconds else 0
        with self._lock:
            rows = self._db.execute(
                "select role, content from history where chat_id=? and created_at>=? order by id",
                (chat_id, since),
            ).fetchall()
        out = [{"role": r["role"], "content": r["content"]} for r in rows]
        while out and out[0]["role"] != "user":  # a API exige começar por "user"
            out.pop(0)
        return out

    # -- confirmação pendente -------------------------------------------------
    def set_pending(self, chat_id: str, calls: list[dict[str, Any]]) -> None:
        with self._lock:
            self._db.execute(
                "insert into pending(chat_id, calls, created_at) values (?,?,?) "
                "on conflict(chat_id) do update set calls=excluded.calls, created_at=excluded.created_at",
                (chat_id, json.dumps(calls), int(time.time())),
            )
            self._db.commit()

    def pop_pending(self, chat_id: str) -> Optional[list[dict[str, Any]]]:
        with self._lock:
            row = self._db.execute(
                "select calls, created_at from pending where chat_id=?", (chat_id,)
            ).fetchone()
            self._db.execute("delete from pending where chat_id=?", (chat_id,))
            self._db.commit()
        if row is None or time.time() - row["created_at"] > PENDING_TTL_SECONDS:
            return None
        return json.loads(row["calls"])

    # -- deduplicação de webhook ---------------------------------------------
    def first_time_seeing(self, message_id: str) -> bool:
        with self._lock:
            try:
                self._db.execute(
                    "insert into seen(message_id, created_at) values (?,?)", (message_id, int(time.time()))
                )
                self._db.execute("delete from seen where created_at < ?", (int(time.time()) - 86400,))
                self._db.commit()
                return True
            except sqlite3.IntegrityError:
                return False

    # -- lembretes ------------------------------------------------------------
    def add_reminder(self, chat_id: str, text: str, due_at: int) -> int:
        with self._lock:
            cur = self._db.execute(
                "insert into reminders(chat_id, text, due_at) values (?,?,?)", (chat_id, text, due_at)
            )
            self._db.commit()
            return int(cur.lastrowid)

    def list_reminders(self, chat_id: str) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "select id, text, due_at from reminders where chat_id=? and sent_at is null order by due_at",
                (chat_id,),
            ).fetchall()
        return [dict(r) for r in rows]

    def cancel_reminder(self, chat_id: str, reminder_id: int) -> bool:
        with self._lock:
            cur = self._db.execute(
                "delete from reminders where id=? and chat_id=? and sent_at is null", (reminder_id, chat_id)
            )
            self._db.commit()
            return cur.rowcount > 0

    def due_reminders(self, now: int, max_late: int) -> list[dict[str, Any]]:
        with self._lock:
            rows = self._db.execute(
                "select id, chat_id, text, due_at from reminders "
                "where sent_at is null and due_at <= ? and due_at > ? order by due_at",
                (now, now - max_late),
            ).fetchall()
        return [dict(r) for r in rows]

    def mark_reminder_sent(self, reminder_id: int) -> None:
        with self._lock:
            self._db.execute("update reminders set sent_at=? where id=?", (int(time.time()), reminder_id))
            self._db.commit()

    def drop_stale_reminders(self, now: int, max_late: int) -> None:
        with self._lock:
            self._db.execute(
                "delete from reminders where (sent_at is not null and sent_at < ?) "
                "or (sent_at is null and due_at <= ?)",
                (now - 7 * 86400, now - max_late),
            )
            self._db.commit()
