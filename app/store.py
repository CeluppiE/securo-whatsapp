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
            for table in ("users", "history", "pending"):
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

    def get_history(self, chat_id: str) -> list[dict[str, str]]:
        with self._lock:
            rows = self._db.execute(
                "select role, content from history where chat_id=? order by id", (chat_id,)
            ).fetchall()
        return [{"role": r["role"], "content": r["content"]} for r in rows]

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
