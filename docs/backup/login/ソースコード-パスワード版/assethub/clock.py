"""時計。時刻は日本時間のオフセットつきで返す（001-SPEC-09・11・14）。"""

from datetime import datetime
from typing import Protocol
from zoneinfo import ZoneInfo

JST = ZoneInfo("Asia/Tokyo")


class Clock(Protocol):
    def now(self) -> datetime: ...


class SystemClock:
    def now(self) -> datetime:
        return datetime.now(JST)
