"""`python -m assethub judge ...` の書き方の確認、画面の表示、終了コード。"""

import sqlite3
import sys
from contextlib import closing
from datetime import datetime
from pathlib import Path

from assethub import db
from assethub.clock import SystemClock
from assethub.data import store
from assethub.judge import sectors, service

# context/ と data/ はリポジトリの直下（どこから実行しても同じ場所）。
ROOT = Path(__file__).resolve().parents[2]
COMMAND_LINE = "python -m assethub judge list <業種名>"
USAGE = f"使い方: {COMMAND_LINE}"
NOT_SAVED = (
    "企業の一覧が保存されていない。先に次の命令を実行してください: "
    "python -m assethub data list"
)
FILE_TIME_FORMAT = "%Y-%m-%d_%H%M%S"


def main(x_argv: list[str], x_deps: service.Deps | None = None) -> int:
    """`judge` より後ろの語を受け取り、終了コードを返す。"""
    p_error = findUsageError(x_argv)
    if p_error is not None:
        # 書き方の誤りは、何も読まず、何も作らない（005-SPEC-02）。
        print(p_error, file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    p_deps = buildDeps() if x_deps is None else x_deps
    return runList(p_deps, sectors.findSector(x_argv[1]))


def findUsageError(x_argv: list[str]) -> str | None:
    """書き方の誤りの理由。誤りがなければ None。"""
    if not x_argv:
        return "命令の語がない"
    if x_argv[0] != "list":
        return f"知らない命令の語: {x_argv[0]}"
    p_args = x_argv[1:]
    if any(p_arg.startswith("-") for p_arg in p_args):
        return "- で始まる指定はない"
    if len(p_args) != 1:
        return "業種名を1つ指定してください"
    if sectors.findSector(p_args[0]) is None:
        return f"33業種にない名前: {p_args[0]}"
    return None


def buildDeps() -> service.Deps:
    """本物の時計と場所。設定と `.env` は読まない。"""
    return service.Deps(ROOT / "data", ROOT / "context", SystemClock())


def runList(x_deps: service.Deps, x_sector: str) -> int:
    """業種の会社の一覧をファイルに書き、パスと社数を出す（005-SPEC-01）。"""
    p_companies = loadSectorCompanies(x_deps.dataDir / "assethub.db", x_sector)
    if p_companies is None:
        print(NOT_SAVED, file=sys.stderr)
        return 1
    p_document = sectors.buildListDocument(x_sector, p_companies)
    try:
        p_path = writeNewFile(
            x_deps.dataDir / "judge" / "lists",
            x_deps.clock.now(),
            x_sector,
            p_document,
        )
    except OSError as p_err:
        print(f"結果を書けない: {type(p_err).__name__}: {p_err}", file=sys.stderr)
        return 1
    if not p_companies:
        print("該当する会社なし")
    print(f"社数: {len(p_companies)}社")
    print(f"一覧のファイル: {p_path}")
    return 0


def loadSectorCompanies(
    x_dbPath: Path, x_sector: str
) -> tuple[sectors.SectorCompany, ...] | None:
    """業種の会社。企業の一覧が保存されていなければ None。"""
    try:
        with closing(db.connectReadOnly(x_dbPath)) as p_conn:
            if not store.load_companies(p_conn):
                return None
            return sectors.listSectorCompanies(p_conn, x_sector)
    except sqlite3.Error:
        return None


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
