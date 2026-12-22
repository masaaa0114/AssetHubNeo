"""生ファイル（EDINET の書類と J-Quants の応答）。名前に取得日時を入れる。"""

import re
from datetime import datetime, timedelta
from pathlib import Path

from assethub.clock import JST, Clock
from assethub.logs import DayLog

KEEP_PERIOD = timedelta(hours=90 * 24)
TIME_FORMAT = "%Y%m%dT%H%M%S"
NAME_PATTERN = re.compile(r"(\d{8}T\d{6})_.+")


class RawFiles:
    def __init__(self, x_rawDir: Path, x_clock: Clock, x_log: DayLog) -> None:
        self.edinetDir = x_rawDir / "edinet"
        self.jquantsDir = x_rawDir / "jquants"
        self.clock = x_clock
        self.dayLog = x_log

    def saveDocument(self, x_docId: str, x_content: bytes) -> Path:
        return self.save(self.edinetDir, f"{x_docId}.zip", x_content)

    def saveResponse(
        self, x_kind: str, x_code: str, x_page: int, x_content: bytes
    ) -> Path:
        p_suffix = f"{x_kind}_{x_code}_{x_page}.json"
        return self.save(self.jquantsDir, p_suffix, x_content)

    def save(self, x_folder: Path, x_suffix: str, x_content: bytes) -> Path:
        """`.part` に書き終えてから、取得日時を入れた名前を付ける。"""
        x_folder.mkdir(parents=True, exist_ok=True)
        p_name = f"{self.clock.now().strftime(TIME_FORMAT)}_{x_suffix}"
        p_partPath = x_folder / f"{p_name}.part"
        p_partPath.write_bytes(x_content)
        return p_partPath.replace(x_folder / p_name)

    def findDocument(self, x_docId: str) -> Path | None:
        """書類の生ファイル。2つ以上あれば、取得日時の新しい方。"""
        p_paths = [
            path
            for path in self.edinetDir.glob("*.zip")
            if parseFetchTime(path.name)
            and path.name.split("_", 1)[1] == f"{x_docId}.zip"
        ]
        return max(p_paths, default=None)

    def deleteOld(self) -> None:
        """取得から90×24時間以上の生ファイルと、書きかけの `.part` を消す。"""
        p_now = self.clock.now()
        for folder in (self.edinetDir, self.jquantsDir):
            for path in sorted(folder.glob("*")):
                if path.suffix != ".part":
                    p_fetchTime = parseFetchTime(path.name)
                    if p_fetchTime is None or p_now - p_fetchTime < KEEP_PERIOD:
                        continue
                self.delete(path)

    def delete(self, x_path: Path) -> None:
        try:
            x_path.unlink()
        except OSError as p_err:
            p_reason = type(p_err).__name__
            self.dayLog.warning(
                "生ファイルの削除", f"削除できません: {x_path.name} {p_reason}"
            )


def parseFetchTime(x_name: str) -> datetime | None:
    """名前の先頭の取得日時（日本時間）。その形でなければ None。"""
    p_match = NAME_PATTERN.fullmatch(x_name)
    if p_match is None:
        return None
    try:
        p_time = datetime.strptime(p_match[1], TIME_FORMAT)
    except ValueError:
        return None
    return p_time.replace(tzinfo=JST)
