"""セッション（001-SPEC-10・11）。

サーバー側の表 session にトークンの SHA-256 だけを保存する。
Cookie の値は「トークン.署名」（署名は HMAC-SHA256）。
"""

import base64
import hashlib
import hmac
import secrets
import sqlite3
from datetime import datetime, timedelta

from assethub.clock import Clock

SESSION_LIFETIME = timedelta(days=14)


def _hash(token: str) -> str:
    return hashlib.sha256(token.encode()).hexdigest()


def _signature(token: str, secret: str) -> str:
    mac = hmac.new(secret.encode(), token.encode(), hashlib.sha256).digest()
    return base64.urlsafe_b64encode(mac).rstrip(b"=").decode()


def sign_token(token: str, secret: str) -> str:
    return f"{token}.{_signature(token, secret)}"


def unsign_token(value: str, secret: str) -> str | None:
    """署名が正しければトークンを返す。そうでなければ None。"""
    parts = value.split(".")
    if len(parts) != 2 or not parts[0] or not parts[1]:
        return None
    token, sig = parts
    if not hmac.compare_digest(sig.encode(), _signature(token, secret).encode()):
        return None
    return token


class SessionStore:
    def __init__(self, conn: sqlite3.Connection, clock: Clock) -> None:
        self._conn = conn
        self._clock = clock

    def create(self) -> str:
        token = secrets.token_urlsafe(32)
        now = self._clock.now().isoformat()
        with self._conn:
            self._conn.execute(
                "INSERT INTO session (token_hash, created_at, last_seen_at) "
                "VALUES (?, ?, ?)",
                (_hash(token), now, now),
            )
        return token

    def touch(self, token: str) -> bool:
        """有効なら最終操作を更新して True。期限切れ・不明は False（更新しない）。"""
        row = self._conn.execute(
            "SELECT last_seen_at FROM session WHERE token_hash = ?", (_hash(token),)
        ).fetchone()
        if row is None:
            return False
        now = self._clock.now()
        if now - datetime.fromisoformat(row["last_seen_at"]) >= SESSION_LIFETIME:
            return False
        with self._conn:
            self._conn.execute(
                "UPDATE session SET last_seen_at = ? WHERE token_hash = ?",
                (now.isoformat(), _hash(token)),
            )
        return True

    def delete(self, token: str) -> None:
        with self._conn:
            self._conn.execute(
                "DELETE FROM session WHERE token_hash = ?", (_hash(token),)
            )

    def purge_expired(self) -> int:
        cutoff = (self._clock.now() - SESSION_LIFETIME).isoformat()
        with self._conn:
            cur = self._conn.execute(
                "DELETE FROM session WHERE last_seen_at <= ?", (cutoff,)
            )
        return cur.rowcount
