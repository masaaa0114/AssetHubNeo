"""決算と会社の予想の公表、信用残高、取得の状態の保存と読み出し（006-SPEC-02、03）。

年次の財務（EDINET）の表には書かない。
"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, fields
from datetime import date, datetime
from decimal import Decimal

from assethub import db
from assethub.data import store
from assethub.integrations.jquants import MarginRow, StatementRow

# 取得の状態の種類。
STATEMENT = "statement"
MARGIN = "margin"
# 取得の状態。
FETCHED = "取得済み"
OUT_OF_PLAN = "契約外"

# 列の名前は、StatementRow と MarginRow の項目の名前と同じ。
STATEMENT_COLUMNS = tuple(field.name for field in fields(StatementRow))
MARGIN_COLUMNS = tuple(field.name for field in fields(MarginRow))
DATE_COLUMNS = {
    "disc_date",
    "period_start",
    "period_end",
    "fy_end",
    "next_fy_end",
    "balance_date",
    "published_date",
}
TEXT_COLUMNS = {"disc_no", "disc_time", "doc_type", "period_type"}

# 今ある表は変えず、表の版も上げない（db.addPriceColumns と同じ理由）。
SCHEMA = (
    f"""
    CREATE TABLE IF NOT EXISTS statement (
        {" TEXT, ".join(STATEMENT_COLUMNS)} TEXT,
        code TEXT NOT NULL,
        source TEXT,
        fetched_at TEXT,
        PRIMARY KEY (disc_no)
    )
    """,
    "CREATE INDEX IF NOT EXISTS statement_code ON statement (code)",
    f"""
    CREATE TABLE IF NOT EXISTS margin_balance (
        {" TEXT, ".join(MARGIN_COLUMNS)} TEXT,
        code TEXT NOT NULL,
        source TEXT,
        fetched_at TEXT,
        PRIMARY KEY (code, balance_date)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS jquants_fetch_state (
        code TEXT NOT NULL,
        kind TEXT NOT NULL,
        state TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (code, kind)
    )
    """,
)


@dataclass(frozen=True)
class FetchState:
    state: str
    # 状態を確かめた日時。取得済みなら、取得日時。
    fetchedAt: datetime


def saveStatements(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_rows: Sequence[StatementRow],
    x_now: datetime,
) -> None:
    """1社の公表を1つの取引で保存する。同じ番号の公表は置き換える。"""
    saveRows(x_conn, x_code, STATEMENT, "statement", STATEMENT_COLUMNS, x_rows, x_now)


def saveMargins(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_rows: Sequence[MarginRow],
    x_now: datetime,
) -> None:
    """1社の信用残高を1つの取引で保存する。同じ時点は置き換える。"""
    saveRows(x_conn, x_code, MARGIN, "margin_balance", MARGIN_COLUMNS, x_rows, x_now)


def saveOutOfPlan(
    x_conn: sqlite3.Connection, x_code: str, x_kind: str, x_now: datetime
) -> None:
    """契約外と分かったことを残す。前に取れた値は消さない。"""
    with db.transaction(x_conn):
        createTables(x_conn)
        saveState(x_conn, x_code, x_kind, OUT_OF_PLAN, x_now)


def saveRows(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_kind: str,
    x_table: str,
    x_columns: tuple[str, ...],
    x_rows: Sequence[StatementRow | MarginRow],
    x_now: datetime,
) -> None:
    p_fetchedAt = x_now.isoformat(timespec="seconds")
    p_columns = (*x_columns, "code", "source", "fetched_at")
    p_insert = (
        f"INSERT OR REPLACE INTO {x_table} ({', '.join(p_columns)})"
        f" VALUES ({', '.join('?' * len(p_columns))})"
    )
    with db.transaction(x_conn):
        createTables(x_conn)
        for row in x_rows:
            p_values = [toStored(name, getattr(row, name)) for name in x_columns]
            x_conn.execute(
                p_insert, (*p_values, x_code, store.JQUANTS_SOURCE, p_fetchedAt)
            )
        saveState(x_conn, x_code, x_kind, FETCHED, x_now)


def createTables(x_conn: sqlite3.Connection) -> None:
    """表がなければ作る。後から足した列（半期の予想）も、なければ足す。

    取引の中で呼ぶ。
    """
    for statement in SCHEMA:
        x_conn.execute(statement)
    p_columns = listColumns(x_conn, "statement")
    for column in STATEMENT_COLUMNS:
        if column not in p_columns:
            x_conn.execute(f"ALTER TABLE statement ADD COLUMN {column} TEXT")


def saveState(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_kind: str,
    x_state: str,
    x_now: datetime,
) -> None:
    x_conn.execute(
        "INSERT OR REPLACE INTO jquants_fetch_state (code, kind, state, fetched_at)"
        " VALUES (?, ?, ?, ?)",
        (x_code, x_kind, x_state, x_now.isoformat(timespec="seconds")),
    )


def loadStatements(x_conn: sqlite3.Connection, x_code: str) -> list[StatementRow]:
    """1社の公表。公表の古い順。表がなければ空。"""
    return [
        StatementRow(*cells)
        for cells in loadRows(
            x_conn,
            x_code,
            "statement",
            STATEMENT_COLUMNS,
            "disc_date, disc_time, disc_no",
        )
    ]


def loadMargins(x_conn: sqlite3.Connection, x_code: str) -> list[MarginRow]:
    """1社の信用残高。時点の古い順。表がなければ空。"""
    return [
        MarginRow(*cells)
        for cells in loadRows(
            x_conn, x_code, "margin_balance", MARGIN_COLUMNS, "balance_date"
        )
    ]


def loadFetchStates(x_conn: sqlite3.Connection, x_code: str) -> dict[str, FetchState]:
    """{種類: 状態}。一度も取っていない種類は入れない。"""
    if not hasTable(x_conn, "jquants_fetch_state"):
        return {}
    p_rows = x_conn.execute(
        "SELECT kind, state, fetched_at FROM jquants_fetch_state WHERE code = ?",
        (x_code,),
    )
    return {
        kind: FetchState(state, datetime.fromisoformat(fetchedAt))
        for kind, state, fetchedAt in p_rows
    }


def loadRows(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_table: str,
    x_columns: tuple[str, ...],
    x_order: str,
) -> list[list]:
    p_saved = listColumns(x_conn, x_table)
    if not p_saved:
        return []
    # 前の版が作った表にまだない列は、値なしとして読む。
    p_cells = [column if column in p_saved else "NULL" for column in x_columns]
    p_rows = x_conn.execute(
        f"SELECT {', '.join(p_cells)} FROM {x_table} WHERE code = ? ORDER BY {x_order}",
        (x_code,),
    )
    return [
        [fromStored(name, text) for name, text in zip(x_columns, texts, strict=True)]
        for texts in p_rows
    ]


def listColumns(x_conn: sqlite3.Connection, x_table: str) -> set[str]:
    """表の列の名前。表がなければ空。"""
    return {row[1] for row in x_conn.execute(f"PRAGMA table_info({x_table})")}


def hasTable(x_conn: sqlite3.Connection, x_table: str) -> bool:
    p_found = x_conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (x_table,)
    ).fetchone()
    return p_found is not None


def toStored(x_name: str, x_value: str | date | Decimal | None) -> str | None:
    """日付は ISO、数は10進の文字にする。"""
    if x_value is None or x_name in TEXT_COLUMNS:
        return x_value
    if x_name in DATE_COLUMNS:
        return x_value.isoformat()
    return store.toText(x_value)


def fromStored(x_name: str, x_text: str | None) -> str | date | Decimal | None:
    if x_text is None or x_name in TEXT_COLUMNS:
        return x_text
    if x_name in DATE_COLUMNS:
        return date.fromisoformat(x_text)
    return Decimal(x_text)
