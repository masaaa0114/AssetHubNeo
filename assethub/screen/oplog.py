"""操作ログ（007-SPEC-15、16）。

画面の操作を日ごとのログに残し、命令の記録と合わせて、操作ごとにまとめて読む。
買値は残さない。
"""

import threading
import traceback
from dataclasses import dataclass, field
from datetime import date, timedelta
from pathlib import Path

from assethub.evaluate import service as evaluate_service
from assethub.judge.service import Deps, buildLog
from assethub.logs import parseDay

SCREEN = "画面"
START = "始め"
END = "終わり"
INFO = "情報"
WARNING = "注意"
ERROR = "エラー"
LEVELS = (INFO, WARNING, ERROR)
LINE_FIELDS = 4
PACKAGE_DIR = Path(__file__).resolve().parents[1]
LOCK = threading.Lock()


@dataclass(frozen=True)
class Line:
    time: str
    level: str
    place: str
    message: str


@dataclass
class Operation:
    """1回の操作と、その間に出た記録。"""

    name: str
    time: str
    detail: str = ""
    lines: list[Line] = field(default_factory=list)
    # 終わりの文。記録がなければ None。
    ending: str | None = None

    @property
    def isScreen(self) -> bool:
        return self.name.startswith(SCREEN)

    def count(self, x_level: str) -> int:
        return sum(each.level == x_level for each in self.lines)


@dataclass(frozen=True)
class History:
    # 新しい順。
    operations: tuple[Operation, ...]
    # 読めなかったファイルの名前。
    unreadable: tuple[str, ...]


def record(
    x_deps: Deps,
    x_name: str,
    x_detail: str,
    x_lines: list[tuple[str, str, str]],
    x_ending: str,
) -> None:
    """画面の1回の操作を残す。x_lines は (重さ, 場所, 内容)。

    同時の操作の行が混ざらないように、まとめて書く。
    """
    p_place = f"{SCREEN} {x_name}"
    p_log = buildLog(x_deps)
    p_writers = {INFO: p_log.info, WARNING: p_log.warning, ERROR: p_log.error}
    with LOCK:
        p_log.info(p_place, f"{START}: {x_detail}" if x_detail else START)
        for level, place, message in x_lines:
            p_writers[level](f"{SCREEN} {place}", message)
        p_log.info(p_place, f"{END}: {x_ending}")


def describeError(x_error: Exception) -> str:
    """予想外のエラーの種類と、起きた場所。文は、中身が混ざるので残さない。"""
    p_places = []
    for frame in traceback.extract_tb(x_error.__traceback__):
        p_path = Path(frame.filename).resolve()
        if p_path.is_relative_to(PACKAGE_DIR):
            p_name = p_path.relative_to(PACKAGE_DIR.parent).as_posix()
            p_places.append(f"{p_name}:{frame.lineno}")
    p_text = evaluate_service.describeUnexpected(x_error)
    return f"{p_text}（{p_places[-1]}）" if p_places else p_text


def readHistory(x_dataDir: Path, x_today: date, x_days: int) -> History:
    """今日までの x_days 日の記録。"""
    p_first = x_today - timedelta(days=x_days - 1)
    p_lines = []
    p_unreadable = []
    for path in sorted((x_dataDir / "logs").glob("*.log")):
        p_day = parseDay(path.stem)
        if p_day is None or not p_first <= p_day <= x_today:
            continue
        try:
            p_text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            p_unreadable.append(path.name)
            continue
        p_lines += readLines(p_text)
    return History(tuple(groupLines(p_lines))[::-1], tuple(p_unreadable))


def readLines(x_text: str) -> list[Line]:
    """形が違う行も捨てず、注意として出す。"""
    p_lines = []
    for text in x_text.splitlines():
        p_parts = text.split("\t")
        if len(p_parts) == LINE_FIELDS and p_parts[1] in LEVELS:
            p_lines.append(Line(*p_parts))
        elif text.strip():
            p_lines.append(Line("", WARNING, "読めない行", text.strip()))
    return p_lines


def groupLines(x_lines: list[Line]) -> list[Operation]:
    """始めから終わりまでを1つの操作にする。古い順。

    画面は命令の途中でも使えるので、画面の記録と命令の記録は別に数える。
    """
    p_operations = []
    # {画面か: まだ終わっていない操作}。
    p_open = {True: [], False: []}
    for line in x_lines:
        p_stack = p_open[line.place.startswith(SCREEN)]
        p_start = readStart(line)
        if p_start is not None:
            p_operation = Operation(p_start[0], line.time, p_start[1])
            p_operations.append(p_operation)
            p_stack.append(p_operation)
            continue
        p_ended = findEnded(line, p_stack)
        if p_ended is not None:
            p_stack.remove(p_ended)
            p_ended.ending = line.message.removeprefix(f"{END}: ")
            if line.level != INFO:
                p_ended.lines.append(line)
        elif p_stack:
            p_stack[-1].lines.append(line)
        else:
            # どの操作の中でもない記録は、1行で1つにする。
            p_operations.append(
                Operation(line.place, line.time, lines=[line], ending=line.message)
            )
    return p_operations


def readStart(x_line: Line) -> tuple[str, str] | None:
    """(操作の名前, 指定)。始めの行でなければ None。"""
    if x_line.place == "評価の開始":
        return "evaluate", x_line.message
    if x_line.message == START:
        return x_line.place, ""
    if x_line.message.startswith(f"{START}: "):
        return x_line.place, x_line.message.removeprefix(f"{START}: ")
    return None


def findEnded(x_line: Line, x_stack: list[Operation]) -> Operation | None:
    """この行で終わる操作。同じ名前の、最も新しいもの。"""
    p_name = "evaluate" if x_line.place == "評価の終了" else x_line.place
    p_isEnd = (
        x_line.place == "評価の終了"
        or x_line.message.startswith(END)
        or x_line.message == evaluate_service.INTERRUPTED
        or x_line.message.startswith(evaluate_service.UNEXPECTED)
        and x_line.level == ERROR
        and not x_line.place.startswith(SCREEN)
    )
    if not p_isEnd:
        return None
    return next((each for each in reversed(x_stack) if each.name == p_name), None)
