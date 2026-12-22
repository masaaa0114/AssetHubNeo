"""保存と読み出し。1回の保存の呼び出しが1つの取引（002-SPEC-26）。"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from assethub import db
from assethub.data.derive import Basis, ItemResult
from assethub.data.documents import YearPlan
from assethub.data.extract import Row, YearRows
from assethub.data.items import ITEMS
from assethub.integrations.jquants import CompanyRow, PriceRow

JQUANTS_SOURCE = "J-Quants"
EDINET_SOURCE = "EDINET"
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


@dataclass(frozen=True)
class FinYear:
    """保存してある1社の1年度分の財務。"""

    # 訂正を重ねた後の行。決算期、会計基準、連結かどうかもここにある。
    rows: YearRows
    items: dict[str, ItemResult]
    value_kind: str
    # 出どころの有価証券報告書と、その提出日時。
    doc_id: str
    submitted_at: datetime
    source: str
    fetched_at: datetime


class MissingDocumentId(ValueError):
    """書類 ID のない財務の値は保存しない（002-SPEC-08）。"""

    def __init__(self, x_code: str, x_names: Sequence[str]) -> None:
        super().__init__(f"書類 ID がない: {x_code} {', '.join(x_names)}")
        self.code = x_code
        # 項目名。行は「行:<科目名>」。
        self.names = tuple(x_names)


def save_year(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_plan: YearPlan,
    x_rows: YearRows,
    x_items: dict[str, ItemResult],
    x_now: datetime,
    x_fetchedDocIds: Sequence[str] = (),
) -> None:
    """1社の1年度分を保存し、x_fetchedDocIds の書類を取得済みにする。"""
    p_missing = [
        item
        for item, result in x_items.items()
        if result.value is not None and not result.doc_id
    ] + [f"行:{row.row_name or row.concept}" for row in x_rows.rows if not row.doc_id]
    if p_missing:
        raise MissingDocumentId(x_code, p_missing)
    p_key = (x_code, x_rows.period_end.isoformat())
    p_now = x_now.isoformat(timespec="seconds")
    with db.transaction(x_conn):
        x_conn.execute(
            "INSERT INTO fin_year (code, period_end, period_start, standard,"
            " consolidated, value_kind, doc_id, submitted_at, source, fetched_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                *p_key,
                x_rows.period_start.isoformat(),
                x_rows.standard,
                int(x_rows.consolidated),
                x_plan.value_kind,
                x_plan.base.doc_id,
                x_plan.base.submitted_at.isoformat(timespec="seconds"),
                EDINET_SOURCE,
                p_now,
            ),
        )
        insertValues(x_conn, p_key, x_rows.rows, x_items)
        insertLines(x_conn, p_key, x_rows.rows)
        x_conn.executemany(
            "UPDATE edinet_document SET fetched_at = ? WHERE doc_id = ?",
            [(p_now, docId) for docId in x_fetchedDocIds],
        )


def insertValues(
    x_conn: sqlite3.Connection,
    x_key: tuple[str, str],
    x_lines: list[Row],
    x_items: dict[str, ItemResult],
) -> None:
    """項目の値と根拠を足す。取引の中で呼ぶ。"""
    # 取得元と取得日時は、値を取った書類の行のもの。
    p_origins = {row.doc_id: (row.source, row.fetched_at) for row in x_lines}
    for item, result in x_items.items():
        p_source, p_fetchedAt = (
            p_origins[result.doc_id] if result.doc_id else (None,) * 2
        )
        p_value = result.value
        x_conn.execute(
            "INSERT INTO fin_value (code, period_end, item, value, status, reason,"
            " unit, row_name, doc_id, source, fetched_at)"
            " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
            (
                *x_key,
                item,
                p_value if ITEMS[item].kind == "flag" else toText(p_value),
                result.status,
                result.reason,
                toText(result.unit),
                result.row_name,
                result.doc_id,
                p_source,
                toTimeText(p_fetchedAt),
            ),
        )
        # part は、項目の中の根拠の順番。
        x_conn.executemany(
            "INSERT INTO fin_basis (code, period_end, item, part, section, concept,"
            " kind) VALUES (?, ?, ?, ?, ?, ?, ?)",
            [
                (*x_key, item, str(part), basis.section, basis.concept, basis.kind)
                for part, basis in enumerate(result.basis)
            ],
        )


def insertLines(
    x_conn: sqlite3.Connection, x_key: tuple[str, str], x_lines: list[Row]
) -> None:
    """書類の行を足す。取引の中で呼ぶ。"""
    x_conn.executemany(
        "INSERT INTO fin_row (code, period_end, section, concept, is_total, row_name,"
        " value, written, sign, unit, merged_items, doc_id, source, fetched_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        [
            (
                *x_key,
                row.section,
                row.concept,
                int(row.is_total),
                row.row_name,
                toText(row.value),
                row.written,
                row.sign,
                toText(row.unit),
                ",".join(row.merged_items),
                row.doc_id,
                row.source,
                toTimeText(row.fetched_at),
            )
            for row in x_lines
        ],
    )


def load_years(x_conn: sqlite3.Connection, x_code: str) -> list[FinYear]:
    """保存してある1社の財務。決算期の新しい順。"""
    p_records = x_conn.execute(
        "SELECT period_end, period_start, standard, consolidated, value_kind, doc_id,"
        " submitted_at, source, fetched_at FROM fin_year"
        " WHERE code = ? ORDER BY period_end DESC",
        (x_code,),
    ).fetchall()
    p_years = []
    for (
        periodEnd,
        periodStart,
        standard,
        consolidated,
        valueKind,
        docId,
        submittedAt,
        source,
        fetchedAt,
    ) in p_records:
        p_key = (x_code, periodEnd)
        p_rows = YearRows(
            date.fromisoformat(periodStart),
            date.fromisoformat(periodEnd),
            standard,
            bool(consolidated),
            loadLines(x_conn, p_key),
        )
        p_years.append(
            FinYear(
                p_rows,
                loadItems(x_conn, p_key),
                valueKind,
                docId,
                datetime.fromisoformat(submittedAt),
                source,
                datetime.fromisoformat(fetchedAt),
            )
        )
    return p_years


def loadLines(x_conn: sqlite3.Connection, x_key: tuple[str, str]) -> list[Row]:
    """保存した順の行。提出日時は書類の索引から引く。"""
    p_records = x_conn.execute(
        "SELECT line.section, line.concept, line.is_total, line.row_name, line.value,"
        " line.written, line.sign, line.unit, line.merged_items, line.doc_id,"
        " line.source, line.fetched_at, document.submitted_at"
        " FROM fin_row AS line"
        " LEFT JOIN edinet_document AS document ON document.doc_id = line.doc_id"
        " WHERE line.code = ? AND line.period_end = ? ORDER BY line.rowid",
        x_key,
    )
    return [
        Row(
            section=section,
            concept=concept,
            is_total=bool(isTotal),
            row_name=rowName,
            value=toNumber(value),
            written=written,
            sign=sign,
            unit=toNumber(unit),
            merged_items=tuple(mergedItems.split(",")) if mergedItems else (),
            doc_id=docId,
            source=source,
            fetched_at=toTime(fetchedAt),
            submitted_at=toTime(submittedAt),
        )
        for (
            section,
            concept,
            isTotal,
            rowName,
            value,
            written,
            sign,
            unit,
            mergedItems,
            docId,
            source,
            fetchedAt,
            submittedAt,
        ) in p_records
    ]


def loadItems(
    x_conn: sqlite3.Connection, x_key: tuple[str, str]
) -> dict[str, ItemResult]:
    """項目の名前ごとの値と根拠。"""
    p_basis = {}
    for item, section, concept, kind in x_conn.execute(
        "SELECT item, section, concept, kind FROM fin_basis"
        " WHERE code = ? AND period_end = ? ORDER BY rowid",
        x_key,
    ):
        p_basis.setdefault(item, []).append(Basis(kind, section, concept))
    p_records = x_conn.execute(
        "SELECT item, value, status, reason, unit, row_name, doc_id FROM fin_value"
        " WHERE code = ? AND period_end = ? ORDER BY rowid",
        x_key,
    )
    p_items = {}
    for item, value, status, reason, unit, rowName, docId in p_records:
        p_kind = ITEMS[item].kind
        if value is not None and p_kind != "flag":
            value = Decimal(value) if p_kind == "decimal" else toNumber(value)
        p_items[item] = ItemResult(
            value,
            status,
            reason,
            toNumber(unit),
            rowName,
            p_basis.get(item, []),
            docId,
        )
    return p_items


def toTimeText(x_time: datetime | None) -> str | None:
    return None if x_time is None else x_time.isoformat(timespec="seconds")


def toTime(x_text: str | None) -> datetime | None:
    return None if x_text is None else datetime.fromisoformat(x_text)


def toNumber(x_text: str | None) -> int | Decimal | None:
    """toText で保存した文字列を戻す。整数の形なら int、ほかは Decimal。"""
    if x_text is None:
        return None
    return int(x_text) if x_text.lstrip("-").isdigit() else Decimal(x_text)


def toText(x_value: Decimal | int | None) -> str | None:
    """数値を保存する文字列にする。浮動小数点数などは受け付けない。"""
    if x_value is None:
        return None
    # 型を完全一致で比べる: bool が int として通らないように。
    if type(x_value) not in (Decimal, int):
        raise TypeError(f"数値は Decimal か整数で渡してください: {x_value!r}")
    return str(x_value)
