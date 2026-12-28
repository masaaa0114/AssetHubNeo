"""実行の結果のフォルダを書く（004-SPEC-29、36、37）。"""

import shutil
import uuid
from datetime import datetime
from pathlib import Path

TEMP_PREFIX = ".tmp-"
FOLDER_FORMAT = "%Y-%m-%d_%H%M%S"


def writeRun(
    x_evaluateDir: Path, x_startedAt: datetime, x_files: dict[str, str | bytes]
) -> Path:
    """一時フォルダに全部書いてから、実行日時の名前に変える。

    名前は `qualitative/…` のようにフォルダを含んでよい。中身が bytes なら
    そのまま書く。
    書けないときと中断では、一時フォルダを消してから例外をそのまま返す。
    """
    x_evaluateDir.mkdir(parents=True, exist_ok=True)
    p_tempDir = x_evaluateDir / f"{TEMP_PREFIX}{uuid.uuid4().hex}"
    p_tempDir.mkdir()
    try:
        for name, content in x_files.items():
            p_path = p_tempDir / name
            p_path.parent.mkdir(parents=True, exist_ok=True)
            if isinstance(content, bytes):
                p_path.write_bytes(content)
            else:
                p_path.write_text(content, encoding="utf-8")
        p_folder = findFreeFolder(x_evaluateDir, x_startedAt.strftime(FOLDER_FORMAT))
        p_tempDir.rename(p_folder)
    except BaseException:
        shutil.rmtree(p_tempDir, ignore_errors=True)
        raise
    return p_folder


def findFreeFolder(x_evaluateDir: Path, x_name: str) -> Path:
    """まだ無いフォルダのパス。同じ名前があれば、末尾に -2、-3 を付ける。"""
    p_folder = x_evaluateDir / x_name
    p_number = 1
    while p_folder.exists():
        p_number += 1
        p_folder = x_evaluateDir / f"{x_name}-{p_number}"
    return p_folder


def removeLeftovers(x_evaluateDir: Path) -> None:
    """前の実行が残した一時フォルダだけを消す。"""
    for path in x_evaluateDir.glob(f"{TEMP_PREFIX}*"):
        if path.is_dir():
            shutil.rmtree(path)
