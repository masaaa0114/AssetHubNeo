"""保存と読み出し。1回の保存の呼び出しが1つの取引（002-SPEC-26）。"""

import sqlite3
from collections.abc import Sequence
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from assethub import db
from assethub.data.derive import HAS_VALUE, MISSING, Basis, ItemResult, newestDocId
from assethub.data.documents import YearPlan
from assethub.data.extract import SCHEDULE_SECTIONS, Row, YearRows
from assethub.data.item_result import DEBT_ITEMS, DOUBTFUL_LINE
from assethub.data.items import ITEMS
from assethub.integrations.jquants import CompanyRow, PriceRow

JQUANTS_SOURCE = "J-Quants"
EDINET_SOURCE = "EDINET"
EMPTY_REASON = "値が空"
# 履歴で、書類の行がないことを表す値。
NOT_LISTED = "記載なし"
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

RANGE_SCHEMA = """
    CREATE TABLE IF NOT EXISTS price_range (
        code TEXT NOT NULL,
        trade_date TEXT NOT NULL,
        adj_high TEXT,
        adj_low TEXT,
        PRIMARY KEY (code, trade_date)
    )
"""

VOLUME_SCHEMA = """
    CREATE TABLE IF NOT EXISTS price_volume (
        code TEXT NOT NULL,
        trade_date TEXT NOT NULL,
        volume TEXT,
        PRIMARY KEY (code, trade_date)
    )
"""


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
        saveRanges(x_conn, x_code, x_prices)
        saveVolumes(x_conn, x_code, x_prices)


def saveRanges(
    x_conn: sqlite3.Connection, x_code: str, x_prices: Sequence[PriceRow]
) -> None:
    """調整後の高値と安値を保存する。取引の中で呼ぶ（006-SPEC-02）。

    今ある表は変えず、表の版も上げない。値が1つもなければ表も作らない。
    """
    p_rows = [
        (
            x_code,
            row.trade_date.isoformat(),
            toText(row.adj_high),
            toText(row.adj_low),
        )
        for row in x_prices
    ]
    if not any(high or low for _, _, high, low in p_rows):
        return
    x_conn.execute(RANGE_SCHEMA)
    x_conn.executemany(
        "INSERT INTO price_range (code, trade_date, adj_high, adj_low)"
        " VALUES (?, ?, ?, ?) ON CONFLICT (code, trade_date) DO UPDATE SET"
        " adj_high = excluded.adj_high, adj_low = excluded.adj_low",
        p_rows,
    )


def load_ranges(
    x_conn: sqlite3.Connection, x_code: str
) -> dict[date, tuple[Decimal | None, Decimal | None]]:
    """{取引日: (調整後の高値, 調整後の安値)}。表がなければ空。"""
    if not hasTable(x_conn, "price_range"):
        return {}
    p_rows = x_conn.execute(
        "SELECT trade_date, adj_high, adj_low FROM price_range WHERE code = ?",
        (x_code,),
    )
    return {
        date.fromisoformat(day): tuple(
            None if text is None else Decimal(text) for text in (high, low)
        )
        for day, high, low in p_rows
    }


def saveVolumes(
    x_conn: sqlite3.Connection, x_code: str, x_prices: Sequence[PriceRow]
) -> None:
    """売買高を保存する。表の扱いは saveRanges と同じ（006-SPEC-25）。"""
    p_rows = [
        (x_code, row.trade_date.isoformat(), toText(row.volume)) for row in x_prices
    ]
    if not any(volume for _, _, volume in p_rows):
        return
    x_conn.execute(VOLUME_SCHEMA)
    x_conn.executemany(
        "INSERT INTO price_volume (code, trade_date, volume) VALUES (?, ?, ?)"
        " ON CONFLICT (code, trade_date) DO UPDATE SET volume = excluded.volume",
        p_rows,
    )


def load_volumes(x_conn: sqlite3.Connection, x_code: str) -> dict[date, Decimal]:
    """{取引日: 売買高}。値のない日は含まない。表がなければ空。"""
    if not hasTable(x_conn, "price_volume"):
        return {}
    p_rows = x_conn.execute(
        "SELECT trade_date, volume FROM price_volume"
        " WHERE code = ? AND volume IS NOT NULL",
        (x_code,),
    )
    return {date.fromisoformat(day): Decimal(volume) for day, volume in p_rows}


def hasTable(x_conn: sqlite3.Connection, x_name: str) -> bool:
    p_row = x_conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = ?", (x_name,)
    ).fetchone()
    return p_row is not None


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
            insertChange(
                x_conn,
                x_changedAt,
                x_code,
                item,
                x_new.trade_date.isoformat(),
                JQUANTS_SOURCE,
                MISSING if p_oldValue is None else toText(p_oldValue),
                MISSING if p_newValue is None else toText(p_newValue),
            )


def insertChange(
    x_conn: sqlite3.Connection,
    x_changedAt: str,
    x_code: str,
    x_item: str,
    x_target: str,
    x_origin: str,
    x_oldValue: str,
    x_newValue: str,
) -> None:
    """履歴を1件足す。取引の中で呼ぶ。"""
    x_conn.execute(
        "INSERT INTO change_log"
        " (changed_at, code, item, target, origin, old_value, new_value)"
        " VALUES (?, ?, ?, ?, ?, ?, ?)",
        (x_changedAt, x_code, x_item, x_target, x_origin, x_oldValue, x_newValue),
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


@dataclass(frozen=True)
class ItemChange:
    """保存で値か状態が変わった項目。値の書き方は変更の履歴と同じ。"""

    code: str
    period_end: date
    item: str
    old_value: str
    new_value: str
    # 変更の履歴に残した書類 ID と同じ。
    doc_id: str
    # 003 の対象（借入の5項目か、確かめられない行があるデータ不足）。
    isTarget: bool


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
) -> list[ItemChange]:
    """1社の1年度分を保存し、x_fetchedDocIds の書類を取得済みにする。

    保存済みの年度は、違うところだけを置き換え、変わった数字を履歴に残す。
    値か状態が変わった項目を返す（初めての年度は空）。
    """
    p_missing = [
        item
        for item, result in x_items.items()
        if result.value is not None and not result.doc_id
    ] + [f"行:{row.row_name or row.concept}" for row in x_rows.rows if not row.doc_id]
    if p_missing:
        raise MissingDocumentId(x_code, p_missing)
    p_key = (x_code, x_rows.period_end.isoformat())
    p_now = x_now.isoformat(timespec="seconds")
    p_changes = []
    with db.transaction(x_conn):
        p_saved = findSavedYear(x_conn, x_code, x_rows.period_end)
        # 初めての年度には、履歴を作らない。
        if p_saved is not None:
            p_changes = logItemChanges(x_conn, x_code, p_saved, x_rows, x_items, p_now)
            logLineChanges(x_conn, x_code, p_saved, x_rows, p_now)
        replaceYearInfo(x_conn, p_key, p_saved, x_plan, x_rows, p_now)
        replaceValues(x_conn, p_key, p_saved, x_rows.rows, x_items)
        replaceLines(x_conn, p_key, p_saved, x_rows.rows)
        x_conn.executemany(
            "UPDATE edinet_document SET fetched_at = ? WHERE doc_id = ?",
            [(p_now, docId) for docId in x_fetchedDocIds],
        )
    return p_changes


def findSavedYear(
    x_conn: sqlite3.Connection, x_code: str, x_periodEnd: date
) -> FinYear | None:
    """保存してある1年度分の財務。なければ None。"""
    return next(
        (
            year
            for year in load_years(x_conn, x_code)
            if year.rows.period_end == x_periodEnd
        ),
        None,
    )


def logItemChanges(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_saved: FinYear,
    x_rows: YearRows,
    x_items: dict[str, ItemResult],
    x_changedAt: str,
) -> list[ItemChange]:
    """値か状態が変わった項目を履歴に残し、同じ中身を返す。取引の中で呼ぶ。"""
    p_newestDocId = newestDocId(x_rows.rows)
    p_changes = []
    for item, result in x_items.items():
        p_old = x_saved.items.get(item)
        if p_old is None or (p_old.status, p_old.value) == (
            result.status,
            result.value,
        ):
            continue
        # 値が同じで状態だけが変わるのは、ほかの行が変わったため。
        p_isNewValue = p_old.value != result.value and result.doc_id
        p_change = ItemChange(
            x_code,
            x_rows.period_end,
            item,
            toHistoryText(p_old),
            toHistoryText(result),
            result.doc_id if p_isNewValue else p_newestDocId,
            isTargetItem(item, result),
        )
        insertChange(
            x_conn,
            x_changedAt,
            x_code,
            item,
            x_rows.period_end.isoformat(),
            p_change.doc_id,
            p_change.old_value,
            p_change.new_value,
        )
        p_changes.append(p_change)
    return p_changes


def isTargetItem(x_item: str, x_result: ItemResult) -> bool:
    """003 の対象の項目か。借入の5項目か、確かめられない行があるデータ不足。"""
    return x_item in DEBT_ITEMS or (
        x_result.status == MISSING
        and any(basis.kind == DOUBTFUL_LINE for basis in x_result.basis)
    )


def toHistoryText(x_result: ItemResult) -> str:
    """履歴に残す項目の値。値がない、または確かでないときは状態の名前を入れる。"""
    if x_result.status == HAS_VALUE:
        return str(x_result.value)
    if x_result.value is None:
        return x_result.status
    return f"{x_result.status}:{x_result.value}"


def logLineChanges(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_saved: FinYear,
    x_rows: YearRows,
    x_changedAt: str,
) -> None:
    """書類の行の数字の変化を履歴に残す。取引の中で呼ぶ。"""
    p_newestDocId = newestDocId(x_rows.rows)
    # 数字は要素名ごとに1つ。明細の行は表の中の行で、要素名を持たないので、残さない。
    p_old, p_new = (
        {row.concept: row for row in lines if row.section not in SCHEDULE_SECTIONS}
        for lines in (x_saved.rows.rows, x_rows.rows)
    )
    for concept in {**p_old, **p_new}:
        p_before = p_old.get(concept)
        p_after = p_new.get(concept)
        if (
            p_before is not None
            and p_after is not None
            and (p_before.value, p_before.written) == (p_after.value, p_after.written)
        ):
            continue
        p_line = p_after or p_before
        insertChange(
            x_conn,
            x_changedAt,
            x_code,
            f"行:{p_line.row_name or concept}",
            x_rows.period_end.isoformat(),
            p_after.doc_id if p_after else p_newestDocId,
            toLineText(p_before),
            toLineText(p_after),
        )


def toLineText(x_line: Row | None) -> str:
    """履歴に残す行の値。数値でなければ書類の文字。"""
    if x_line is None:
        return NOT_LISTED
    return x_line.written if x_line.value is None else toText(x_line.value)


def replaceYearInfo(
    x_conn: sqlite3.Connection,
    x_key: tuple[str, str],
    x_saved: FinYear | None,
    x_plan: YearPlan,
    x_rows: YearRows,
    x_fetchedAt: str,
) -> None:
    """年度の共通の情報が違えば置き換える。取引の中で呼ぶ。"""
    if x_saved is not None and (
        x_saved.rows.period_start,
        x_saved.rows.standard,
        x_saved.rows.consolidated,
        x_saved.value_kind,
        x_saved.doc_id,
        x_saved.submitted_at,
    ) == (
        x_rows.period_start,
        x_rows.standard,
        x_rows.consolidated,
        x_plan.value_kind,
        x_plan.base.doc_id,
        x_plan.base.submitted_at,
    ):
        return
    x_conn.execute("DELETE FROM fin_year WHERE code = ? AND period_end = ?", x_key)
    x_conn.execute(
        "INSERT INTO fin_year (code, period_end, period_start, standard,"
        " consolidated, value_kind, doc_id, submitted_at, source, fetched_at)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
        (
            *x_key,
            x_rows.period_start.isoformat(),
            x_rows.standard,
            int(x_rows.consolidated),
            x_plan.value_kind,
            x_plan.base.doc_id,
            x_plan.base.submitted_at.isoformat(timespec="seconds"),
            EDINET_SOURCE,
            x_fetchedAt,
        ),
    )


def replaceValues(
    x_conn: sqlite3.Connection,
    x_key: tuple[str, str],
    x_saved: FinYear | None,
    x_lines: list[Row],
    x_items: dict[str, ItemResult],
) -> None:
    """保存済みと違う項目だけを置き換える。取引の中で呼ぶ。"""
    p_savedItems = {} if x_saved is None else x_saved.items
    # 数は数として比べる。根拠や書類 ID だけの違いも置き換える。
    p_changed = {
        item: result
        for item, result in x_items.items()
        if p_savedItems.get(item) != result
    }
    for table in ("fin_value", "fin_basis"):
        x_conn.executemany(
            f"DELETE FROM {table} WHERE code = ? AND period_end = ? AND item = ?",
            [(*x_key, item) for item in p_changed],
        )
    insertValues(x_conn, x_key, x_lines, p_changed)


def replaceLines(
    x_conn: sqlite3.Connection,
    x_key: tuple[str, str],
    x_saved: FinYear | None,
    x_lines: list[Row],
) -> None:
    """行を x_lines にする。中身が同じ行は、前の取得日時のまま。取引の中で呼ぶ。"""
    p_savedLines = {
        (row.section, row.concept): row
        for row in ([] if x_saved is None else x_saved.rows.rows)
    }
    p_lines = []
    for row in x_lines:
        p_old = p_savedLines.get((row.section, row.concept))
        p_isSame = p_old is not None and dropOrigin(p_old) == dropOrigin(row)
        p_lines.append(p_old if p_isSame else row)
    x_conn.execute("DELETE FROM fin_row WHERE code = ? AND period_end = ?", x_key)
    insertLines(x_conn, x_key, p_lines)


def dropOrigin(x_line: Row) -> Row:
    """行の中身を比べるために、取得の情報を除く。"""
    return replace(x_line, source=None, fetched_at=None, submitted_at=None)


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
