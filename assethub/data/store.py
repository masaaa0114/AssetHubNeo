"""保存と読み出し。1回の保存の呼び出しが1つの取引（002-SPEC-26）。"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime

from assethub import db
from assethub.integrations.jquants import CompanyRow

JQUANTS_SOURCE = "J-Quants"


@dataclass(frozen=True)
class Company:
    code: str
    name: str
    sector33: str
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
