"""`judge` の命令が使う場所と時計、結果のファイルの書き方。

鍵も通信も持たないので、`.env` も設定も読まない。
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from assethub.clock import Clock

FILE_TIME_FORMAT = "%Y-%m-%d_%H%M%S"


@dataclass(frozen=True)
class Deps:
    dataDir: Path
    contextDir: Path
    clock: Clock


def writeNewFile(x_dir: Path, x_startedAt: datetime, x_label: str, x_text: str) -> Path:
    """実行日時の名前の新しいファイルに書く。前のファイルは上書きしない。"""
    x_dir.mkdir(parents=True, exist_ok=True)
    p_name = f"{x_startedAt.strftime(FILE_TIME_FORMAT)}-{x_label}"
    p_path = x_dir / f"{p_name}.md"
    p_number = 1
    while p_path.exists():
        p_number += 1
        p_path = x_dir / f"{p_name}-{p_number}.md"
    p_path.write_text(x_text, encoding="utf-8")
    return p_path
