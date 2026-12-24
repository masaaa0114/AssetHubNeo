"""日本時間（+09:00 固定）の時計。"""

from datetime import datetime, timedelta, timezone
from typing import Protocol

JST = timezone(timedelta(hours=9))


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    """PC の時刻を日本時間で返す。"""

    def now(self) -> datetime:
        return datetime.now(JST)
