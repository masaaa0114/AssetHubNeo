"""ログイン失敗の制限（001-SPEC-09）。

失敗の記録は login_failure の1行（id=1）に置く。読み書きに失敗したときは
sqlite3.Error をそのまま出し、呼び出し側が 500 にする（拒否側に倒す）。
"""

import sqlite3
from datetime import datetime, timedelta

from assethub.clock import Clock

MAX_FAILURES = 5
LOCK_DURATION = timedelta(minutes=15)


class LoginThrottle:
    def __init__(self, conn: sqlite3.Connection, clock: Clock) -> None:
        self._conn = conn
        self._clock = clock

    def _read(self) -> tuple[int, datetime | None]:
        row = self._conn.execute(
            "SELECT failed_count, last_failed_at FROM login_failure WHERE id = 1"
        ).fetchone()
        if row is None:
            return 0, None
        last = row["last_failed_at"]
        return row["failed_count"], datetime.fromisoformat(last) if last else None

    def is_locked(self) -> bool:
        count, last = self._read()
        if count < MAX_FAILURES or last is None:
            return False
        return self._clock.now() - last < LOCK_DURATION

    def record_failure(self) -> None:
        # 読んでから書くと同時リクエストで数え落とすため、1文で原子的に更新する。
        # 拒否中は更新しない。15分たっていれば 1 から数え直す。
        now = self._clock.now()
        cutoff = (now - LOCK_DURATION).isoformat()
        with self._conn:
            self._conn.execute(
                "INSERT INTO login_failure (id, failed_count, last_failed_at) "
                "VALUES (1, 1, :now) "
                "ON CONFLICT(id) DO UPDATE SET "
                "failed_count = CASE WHEN failed_count >= :max THEN 1 "
                "ELSE failed_count + 1 END, "
                "last_failed_at = excluded.last_failed_at "
                "WHERE NOT (failed_count >= :max "
                "AND COALESCE(julianday(last_failed_at), 0) > julianday(:cutoff))",
                {"now": now.isoformat(), "max": MAX_FAILURES, "cutoff": cutoff},
            )

    def reset(self) -> None:
        self._write(0, None)

    def _write(self, count: int, last_failed_at: str | None) -> None:
        with self._conn:
            self._conn.execute(
                "INSERT INTO login_failure (id, failed_count, last_failed_at) "
                "VALUES (1, ?, ?) "
                "ON CONFLICT(id) DO UPDATE SET "
                "failed_count = excluded.failed_count, "
                "last_failed_at = excluded.last_failed_at",
                (count, last_failed_at),
            )
