"""保存と読み出し。1回の保存の呼び出しが1つの取引（002-SPEC-26）。"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from assethub import db
from assethub.integrations.jquants import CompanyRow, PriceRow

JQUANTS_SOURCE = "J-Quants"
HAS_VALUE = "値あり"
MISSING = "データ不足"
EMPTY_REASON = "値が空"
# 株価の3つの値。Price の属性、price の列、履歴の item に同じ名前を使う。
PRICE_ITEMS = ("close", "adj_close", "adj_factor")
PRICE_COLUMNS = (
    "code",
    "trade_date",
    *PRICE_ITEMS,
    *(f"{item}_status" for item in PRICE_ITEMS),
    *(f"{item}_reason" for item in PRICE_ITEMS),
    "source",
    "fetched_at",
)


@dataclass(frozen=True)
class Company:
    code: str
    name: str
    sector33: str
    source: str
    fetched_at: datetime


@dataclass(frozen=True)
class Price:
    """1日分の株価。「データ不足」の値は None で、理由を持つ。"""

    trade_date: date
    close: Decimal | None
    close_status: str
    close_reason: str | None
    adj_close: Decimal | None
    adj_close_status: str
    adj_close_reason: str | None
    adj_factor: Decimal | None
    adj_factor_status: str
    adj_factor_reason: str | None
    source: str
    fetched_at: datetime


def save_companies(
    x_conn: sqlite3.Connection, x_companies: Sequence[CompanyRow], x_now: datetime
) -> None:
    """一覧の全体を保存する。x_companies にない企業の行は変えない。"""
    p_fetchedAt = x_now.isoformat(timespec="seconds")
    p_values = [
        (company.code, company.name, company.sector33, JQUANTS_SOURCE, p_fetchedAt)
        for company in x_companies
    ]
    with db.transaction(x_conn):
        x_conn.executemany(
            "INSERT INTO company (code, name, sector33, source, fetched_at)"
            " VALUES (?, ?, ?, ?, ?)"
            " ON CONFLICT (code) DO UPDATE SET name = excluded.name,"
            " sector33 = excluded.sector33, source = excluded.source,"
            " fetched_at = excluded.fetched_at",
            p_values,
        )


def load_companies(x_conn: sqlite3.Connection) -> dict[str, Company]:
    """保存してある企業の一覧。キーは証券コード。"""
    p_rows = x_conn.execute(
        "SELECT code, name, sector33, source, fetched_at FROM company"
    )
    return {
        code: Company(code, name, sector33, source, datetime.fromisoformat(fetchedAt))
        for code, name, sector33, source, fetchedAt in p_rows
    }


def save_prices(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_prices: Sequence[PriceRow],
    x_now: datetime,
) -> None:
    """1社の株価を保存し、保存済みと違う値は履歴に残す。

    x_prices にない取引日の行は変えない。
    """
    p_fetchedAt = x_now.isoformat(timespec="seconds")
    p_upsert = (
        f"INSERT INTO price ({', '.join(PRICE_COLUMNS)})"
        f" VALUES ({', '.join('?' * len(PRICE_COLUMNS))})"
        " ON CONFLICT (code, trade_date) DO UPDATE SET "
        + ", ".join(f"{column} = excluded.{column}" for column in PRICE_COLUMNS[2:])
    )
    with db.transaction(x_conn):
        p_saved = {price.trade_date: price for price in load_prices(x_conn, x_code)}
        for row in x_prices:
            p_texts = [toText(getattr(row, item)) for item in PRICE_ITEMS]
            p_old = p_saved.get(row.trade_date)
            if p_old is not None:
                logPriceChanges(x_conn, x_code, p_old, row, p_fetchedAt)
            x_conn.execute(
                p_upsert,
                (
                    x_code,
                    row.trade_date.isoformat(),
                    *p_texts,
                    *(MISSING if text is None else HAS_VALUE for text in p_texts),
                    *(EMPTY_REASON if text is None else None for text in p_texts),
                    JQUANTS_SOURCE,
                    p_fetchedAt,
                ),
            )


def logPriceChanges(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_old: Price,
    x_new: PriceRow,
    x_changedAt: str,
) -> None:
    """1日分の、保存済みと違う値を履歴に残す。取引の中で呼ぶ。"""
    for item in PRICE_ITEMS:
        p_oldValue = getattr(x_old, item)
        p_newValue = getattr(x_new, item)
        # 文字列ではなく数として比べる（1234.5 と 1234.50 は同じ）。
        if p_oldValue != p_newValue:
            x_conn.execute(
                "INSERT INTO change_log"
                " (changed_at, code, item, target, origin, old_value, new_value)"
                " VALUES (?, ?, ?, ?, ?, ?, ?)",
                (
                    x_changedAt,
                    x_code,
                    item,
                    x_new.trade_date.isoformat(),
                    JQUANTS_SOURCE,
                    MISSING if p_oldValue is None else toText(p_oldValue),
                    MISSING if p_newValue is None else toText(p_newValue),
                ),
            )


def load_prices(x_conn: sqlite3.Connection, x_code: str) -> list[Price]:
    """保存してある1社の株価。取引日の古い順。"""
    p_cursor = x_conn.execute(
        f"SELECT {', '.join(PRICE_COLUMNS[1:])} FROM price"
        " WHERE code = ? ORDER BY trade_date",
        (x_code,),
    )
    p_names = [column[0] for column in p_cursor.description]
    p_prices = []
    for row in p_cursor:
        p_fields = dict(zip(p_names, row))
        p_fields["trade_date"] = date.fromisoformat(p_fields["trade_date"])
        p_fields["fetched_at"] = datetime.fromisoformat(p_fields["fetched_at"])
        for item in PRICE_ITEMS:
            if p_fields[item] is not None:
                p_fields[item] = Decimal(p_fields[item])
        p_prices.append(Price(**p_fields))
    return p_prices


def toText(x_value: Decimal | int | None) -> str | None:
    """数値を保存する文字列にする。浮動小数点数などは受け付けない。"""
    if x_value is None:
        return None
    # 型を完全一致で比べる: bool が int として通らないように。
    if type(x_value) not in (Decimal, int):
        raise TypeError(f"数値は Decimal か整数で渡してください: {x_value!r}")
    return str(x_value)
