"""決算の要約と信用残高の保存と読み出し（006-SPEC-03、04）。

今ある表は変えず、表の版も上げない（版を上げると evaluate が開けない）。
"""

import json
import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from decimal import Decimal

from assethub import db
from assethub.data import store
from assethub.evaluate import shares
from assethub.integrations.jquants import MarginRow, StatementRow

SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS timing_statement (
        code TEXT NOT NULL,
        disc_no TEXT NOT NULL,
        disc_date TEXT NOT NULL,
        disc_time TEXT NOT NULL,
        doc_type TEXT NOT NULL,
        period_type TEXT NOT NULL,
        period_end TEXT,
        fy_end TEXT,
        next_fy_end TEXT,
        numbers TEXT NOT NULL,
        source TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (code, disc_no)
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS timing_margin (
        code TEXT NOT NULL,
        margin_date TEXT NOT NULL,
        std_long TEXT,
        std_short TEXT,
        source TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (code, margin_date)
    )
    """,
    # 一般信用（neg）と合計（total）。後から足したので、別の表にする。
    """
    CREATE TABLE IF NOT EXISTS timing_margin_other (
        code TEXT NOT NULL,
        margin_date TEXT NOT NULL,
        neg_long TEXT,
        neg_short TEXT,
        total_long TEXT,
        total_short TEXT,
        PRIMARY KEY (code, margin_date)
    )
    """,
    # 最後に取得したときの結果。reason は、取れなかった理由（取れたら空）。
    """
    CREATE TABLE IF NOT EXISTS timing_fetch (
        code TEXT NOT NULL,
        kind TEXT NOT NULL,
        reason TEXT NOT NULL,
        fetched_at TEXT NOT NULL,
        PRIMARY KEY (code, kind)
    )
    """,
)
STATEMENTS = "statements"
MARGINS = "margins"


STANDARD_MARGIN = "制度信用"
GENERAL_MARGIN = "一般信用"
TOTAL_MARGIN = "合算信用"


def readStandard(x_row: MarginRow) -> tuple[Decimal | None, Decimal | None]:
    """(買い残, 売り残)。ほかの2つも同じ。"""
    return x_row.std_long, x_row.std_short


def readGeneral(x_row: MarginRow) -> tuple[Decimal | None, Decimal | None]:
    return x_row.neg_long, x_row.neg_short


def readTotal(x_row: MarginRow) -> tuple[Decimal | None, Decimal | None]:
    return x_row.total_long, x_row.total_short


MARGIN_KINDS = (
    (STANDARD_MARGIN, readStandard),
    (GENERAL_MARGIN, readGeneral),
    (TOTAL_MARGIN, readTotal),
)


@dataclass(frozen=True)
class FetchState:
    # 取れなかった理由。取れたら空。
    reason: str
    fetchedAt: datetime


@dataclass(frozen=True)
class Bar:
    """1日の調整後の株価。高値と安値はないことがある。"""

    day: date
    close: Decimal
    high: Decimal | None = None
    low: Decimal | None = None


@dataclass(frozen=True)
class TimingData:
    """1社の、判定に使う保存データ。"""

    # 終値のある日だけ。古い順。
    bars: tuple[Bar, ...] = ()
    priceFetchedAt: datetime | None = None
    # 開示の古い順。
    statements: tuple[StatementRow, ...] = ()
    # 申込日の古い順。
    margins: tuple[MarginRow, ...] = ()
    # {種類: 最後の取得の結果}。取得したことがなければ、ない。
    states: dict[str, FetchState] = field(default_factory=dict)
    # 分割・併合。権利落ち日の古い順。
    splits: tuple[shares.Split, ...] = ()
    # {取引日: 調整前の終値} と {取引日: 売買高}。信用残高の一覧に使う。
    closes: dict[date, Decimal] = field(default_factory=dict)
    volumes: dict[date, Decimal] = field(default_factory=dict)


def createTables(x_conn: sqlite3.Connection) -> None:
    for statement in SCHEMA:
        x_conn.execute(statement)


def saveStatements(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_rows: Sequence[StatementRow],
    x_now: datetime,
) -> None:
    """開示を保存する。同じ開示番号で数字が変わったら、履歴に残す。"""
    p_time = x_now.isoformat(timespec="seconds")
    with db.transaction(x_conn):
        createTables(x_conn)
        p_saved = {row.disc_no: row for row in loadStatements(x_conn, x_code)}
        for row in x_rows:
            p_new = toNumbersText(row.numbers)
            p_old = p_saved.get(row.disc_no)
            if p_old is not None and isChanged(p_old.numbers, row.numbers):
                store.insertChange(
                    x_conn,
                    p_time,
                    x_code,
                    "決算の要約",
                    row.disc_no,
                    store.JQUANTS_SOURCE,
                    toNumbersText(p_old.numbers),
                    p_new,
                )
            x_conn.execute(
                "INSERT OR REPLACE INTO timing_statement VALUES"
                " (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (
                    x_code,
                    row.disc_no,
                    row.disc_date.isoformat(),
                    row.disc_time,
                    row.doc_type,
                    row.period_type,
                    toDateText(row.period_end),
                    toDateText(row.fy_end),
                    toDateText(row.next_fy_end),
                    p_new,
                    store.JQUANTS_SOURCE,
                    p_time,
                ),
            )
        saveState(x_conn, x_code, STATEMENTS, "", p_time)


def isChanged(x_old: dict[str, Decimal], x_new: dict[str, Decimal]) -> bool:
    """前からある数字が変わったか、消えたか。

    読む項目を増やした後の取り直しで、増えただけの項目は変更に数えない。
    """
    return any(x_new.get(key) != value for key, value in x_old.items())


def saveMargins(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_rows: Sequence[MarginRow],
    x_now: datetime,
) -> None:
    """信用残高を保存する。同じ申込日の値が変わったら、履歴に残す。"""
    p_time = x_now.isoformat(timespec="seconds")
    with db.transaction(x_conn):
        createTables(x_conn)
        p_saved = {row.margin_date: row for row in loadMargins(x_conn, x_code)}
        for row in x_rows:
            p_old = p_saved.get(row.margin_date)
            for label, read in MARGIN_KINDS:
                p_former = (None, None) if p_old is None else read(p_old)
                # 一般信用と合計は、読む項目を増やした後に初めて入る。
                p_isNew = p_old is None or (
                    label != STANDARD_MARGIN and p_former == (None, None)
                )
                if p_isNew or p_former == read(row):
                    continue
                store.insertChange(
                    x_conn,
                    p_time,
                    x_code,
                    f"{label}の残高（買い、売り）",
                    row.margin_date.isoformat(),
                    store.JQUANTS_SOURCE,
                    "、".join(map(str, p_former)),
                    "、".join(map(str, read(row))),
                )
            x_conn.execute(
                "INSERT OR REPLACE INTO timing_margin VALUES (?, ?, ?, ?, ?, ?)",
                (
                    x_code,
                    row.margin_date.isoformat(),
                    store.toText(row.std_long),
                    store.toText(row.std_short),
                    store.JQUANTS_SOURCE,
                    p_time,
                ),
            )
            x_conn.execute(
                "INSERT OR REPLACE INTO timing_margin_other VALUES (?, ?, ?, ?, ?, ?)",
                (
                    x_code,
                    row.margin_date.isoformat(),
                    *map(store.toText, (*readGeneral(row), *readTotal(row))),
                ),
            )
        saveState(x_conn, x_code, MARGINS, "", p_time)


def saveFailure(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_kind: str,
    x_reason: str,
    x_now: datetime,
) -> None:
    """取れなかった理由を残す。保存済みの値は変えない。"""
    with db.transaction(x_conn):
        createTables(x_conn)
        p_time = x_now.isoformat(timespec="seconds")
        saveState(x_conn, x_code, x_kind, x_reason, p_time)


def saveState(x_conn, x_code, x_kind, x_reason, x_time) -> None:
    x_conn.execute(
        "INSERT OR REPLACE INTO timing_fetch VALUES (?, ?, ?, ?)",
        (x_code, x_kind, x_reason, x_time),
    )


def loadData(x_conn: sqlite3.Connection, x_code: str) -> TimingData:
    """1社の保存データ。取得したことがない種類は空。"""
    p_ranges = store.load_ranges(x_conn, x_code)
    p_rows = store.load_prices(x_conn, x_code)
    p_prices = [price for price in p_rows if price.adj_close is not None]
    p_splits = tuple(shares.findSplits(p_rows))
    p_bars = tuple(
        Bar(
            price.trade_date,
            price.adj_close,
            *p_ranges.get(price.trade_date, (None, None)),
        )
        for price in p_prices
    )
    p_priceTime = p_prices[-1].fetched_at if p_prices else None
    if not store.hasTable(x_conn, "timing_fetch"):
        return TimingData(p_bars, p_priceTime, splits=p_splits)
    p_states = x_conn.execute(
        "SELECT kind, reason, fetched_at FROM timing_fetch WHERE code = ?", (x_code,)
    )
    return TimingData(
        p_bars,
        p_priceTime,
        loadStatements(x_conn, x_code),
        loadMargins(x_conn, x_code),
        {
            kind: FetchState(reason, datetime.fromisoformat(time))
            for kind, reason, time in p_states
        },
        p_splits,
        {row.trade_date: row.close for row in p_rows if row.close is not None},
        store.load_volumes(x_conn, x_code),
    )


def loadStatements(x_conn: sqlite3.Connection, x_code: str) -> tuple[StatementRow, ...]:
    p_rows = x_conn.execute(
        "SELECT disc_no, disc_date, disc_time, doc_type, period_type, period_end,"
        " fy_end, next_fy_end, numbers FROM timing_statement WHERE code = ?"
        " ORDER BY disc_date, disc_time, disc_no",
        (x_code,),
    )
    return tuple(
        StatementRow(
            discNo,
            date.fromisoformat(discDate),
            discTime,
            docType,
            periodType,
            *(None if text is None else date.fromisoformat(text) for text in days),
            {key: Decimal(value) for key, value in json.loads(numbers).items()},
        )
        for discNo, discDate, discTime, docType, periodType, *days, numbers in p_rows
    )


def loadMargins(x_conn: sqlite3.Connection, x_code: str) -> tuple[MarginRow, ...]:
    # 読み取り専用で開いたときは、後から足した表がないことがある。
    p_query = (
        "SELECT margin_date, std_long, std_short FROM timing_margin WHERE code = ?"
        " ORDER BY margin_date"
    )
    if store.hasTable(x_conn, "timing_margin_other"):
        p_query = (
            "SELECT margin_date, std_long, std_short, neg_long, neg_short, total_long,"
            " total_short FROM timing_margin LEFT JOIN timing_margin_other"
            " USING (code, margin_date) WHERE code = ? ORDER BY margin_date"
        )
    p_rows = x_conn.execute(p_query, (x_code,))
    return tuple(
        MarginRow(
            date.fromisoformat(day),
            *(None if text is None else Decimal(text) for text in volumes),
        )
        for day, *volumes in p_rows
    )


def toNumbersText(x_numbers: dict[str, Decimal]) -> str:
    return json.dumps({key: store.toText(value) for key, value in x_numbers.items()})


def toDateText(x_day: date | None) -> str | None:
    return None if x_day is None else x_day.isoformat()
