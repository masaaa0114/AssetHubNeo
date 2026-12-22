"""日ごとのログ（NFR-02）。1行は「日時・重さ・場所・内容」のタブ区切り。"""

import re
from collections.abc import Sequence
from datetime import date, datetime, time, timedelta
from pathlib import Path

from assethub.clock import JST, Clock
from assethub.masking import mask

KEEP_PERIOD = timedelta(hours=90 * 24)
DATE_PATTERN = re.compile(r"\d{4}-\d{2}-\d{2}")


class DayLog:
    def __init__(
        self, x_logDir: Path, x_clock: Clock, x_secrets: Sequence[str | None]
    ) -> None:
        self.logDir = x_logDir
        self.clock = x_clock
        self.secrets = x_secrets

    def info(self, x_place: str, x_message: str) -> None:
        self.write("情報", x_place, x_message)

    def warning(self, x_place: str, x_message: str) -> None:
        self.write("注意", x_place, x_message)

    def error(self, x_place: str, x_message: str) -> None:
        self.write("エラー", x_place, x_message)

    def write(self, x_level: str, x_place: str, x_message: str) -> None:
        """鍵を伏せ、改行とタブを空白にして、その日のファイルに1行足す。"""
        p_now = self.clock.now()
        p_fields = [p_now.isoformat(timespec="seconds"), x_level]
        for text in (x_place, x_message):
            p_oneLine = " ".join(mask(text, self.secrets).splitlines())
            p_fields.append(p_oneLine.replace("\t", " "))
        self.logDir.mkdir(parents=True, exist_ok=True)
        p_path = self.logDir / f"{p_now.date().isoformat()}.log"
        with p_path.open("a", encoding="utf-8") as p_file:
            p_file.write("\t".join(p_fields) + "\n")

    def deleteOld(self) -> None:
        """その日が終わって90×24時間以上たったログを消す。"""
        p_now = self.clock.now()
        for path in self.logDir.glob("*.log"):
            p_day = parseDay(path.stem)
            if p_day is None:
                continue
            p_dayEnd = datetime.combine(p_day + timedelta(days=1), time(), JST)
            if p_now - p_dayEnd < KEEP_PERIOD:
                continue
            try:
                path.unlink()
            except OSError as p_err:
                p_reason = type(p_err).__name__
                self.warning("ログの削除", f"削除できません: {path.name} {p_reason}")


def parseDay(x_text: str) -> date | None:
    """YYYY-MM-DD の形の実在する日付でなければ None。"""
    if not DATE_PATTERN.fullmatch(x_text):
        return None
    try:
        return date.fromisoformat(x_text)
    except ValueError:
        return None
