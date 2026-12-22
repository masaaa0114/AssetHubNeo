"""EDINET の書類一覧の差分、書類の索引への反映、年度の計画。

002-SPEC-05、002-SPEC-06、002-SPEC-20、002-SPEC-21。
"""

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from assethub import db
from assethub.clock import JST, Clock
from assethub.integrations import edinet
from assethub.integrations.http import HttpClient

YEARS = 10
# 前日の一覧が確定する時刻は分からないので、翌々日の0時まで待つ。
FINISHED_AFTER = timedelta(days=2)
# 書類種別（有価証券報告書と、その訂正）。
REPORT_TYPE, CORRECTION_TYPE = edinet.DOC_TYPES
# 年度の値の区分。
CURRENT_VALUE = "当年の値"
PRIOR_VALUE = "後の書類の前期の値"


@dataclass(frozen=True)
class YearPlan:
    """1つの決算期に使う書類。"""

    period_end: date
    # CURRENT_VALUE か PRIOR_VALUE。
    value_kind: str
    # 元の書類。PRIOR_VALUE では翌年度の有価証券報告書。
    base: edinet.DocumentRow
    # 提出の古い順。
    corrections: list[edinet.DocumentRow]
    saved: bool


def days_to_scan(x_conn: sqlite3.Connection, x_now: datetime) -> list[date]:
    """範囲（10年前の翌日から今日まで）の中の、見終わっていない日。古い順。"""
    p_today = x_now.astimezone(JST).date()
    p_finished = finishedDays(x_conn)
    p_day = firstDay(p_today)
    p_days = []
    while p_day <= p_today:
        if p_day not in p_finished:
            p_days.append(p_day)
        p_day += timedelta(days=1)
    return p_days


def firstDay(x_today: date) -> date:
    """10年前の翌日。10年前の同じ日がない2月29日は、3月1日。"""
    p_year = x_today.year - YEARS
    try:
        p_sameDay = x_today.replace(year=p_year)
    except ValueError:
        return date(p_year, 3, 1)
    return p_sameDay + timedelta(days=1)


def finishedDays(x_conn: sqlite3.Connection) -> set[date]:
    """翌々日の0時以後に引いた日。それより早く引いた日は引き直す。"""
    p_days = set()
    p_rows = x_conn.execute("SELECT file_date, scanned_at FROM edinet_scan")
    for fileDate, scannedAt in p_rows:
        p_fileDate = date.fromisoformat(fileDate)
        p_finishedAt = datetime.combine(p_fileDate + FINISHED_AFTER, time(), JST)
        if datetime.fromisoformat(scannedAt) >= p_finishedAt:
            p_days.add(p_fileDate)
    return p_days


def scanDocuments(
    x_conn: sqlite3.Connection,
    x_client: HttpClient,
    x_key: str,
    x_clock: Clock,
    x_startedAt: datetime,
) -> None:
    """見終わっていない日の一覧を古い順に引き、1日ずつ索引に反映する。

    範囲は命令を始めた日時 x_startedAt で決める。取得か保存に失敗した日で止まり、
    例外をそのまま出す（前の日までは保存されている）。
    """
    for day in days_to_scan(x_conn, x_startedAt):
        p_scannedAt = x_clock.now()
        p_rows = edinet.list_documents(x_client, x_key, day)
        saveDay(x_conn, day, p_rows, p_scannedAt)


def saveDay(
    x_conn: sqlite3.Connection,
    x_day: date,
    x_rows: list[edinet.DocumentRow],
    x_scannedAt: datetime,
) -> None:
    """1日分の書類と引いた記録を、1つの取引で保存する。"""
    with db.transaction(x_conn):
        for row in x_rows:
            if row.withdrawn:
                markWithdrawn(x_conn, row.doc_id)
            else:
                saveDocument(x_conn, row)
        x_conn.execute(
            "INSERT INTO edinet_scan (file_date, scanned_at) VALUES (?, ?)"
            " ON CONFLICT (file_date) DO UPDATE SET scanned_at = excluded.scanned_at",
            (x_day.isoformat(), x_scannedAt.isoformat(timespec="seconds")),
        )


def markWithdrawn(x_conn: sqlite3.Connection, x_docId: str) -> None:
    """索引にある行に取下げの印を付ける。ない書類（対象外など）の行は足さない。"""
    x_conn.execute(
        "UPDATE edinet_document SET withdrawn = 1 WHERE doc_id = ?", (x_docId,)
    )


def saveDocument(x_conn: sqlite3.Connection, x_row: edinet.DocumentRow) -> None:
    """後から引いた情報で置き換える。取下げの印と取得日時は変えない。"""
    x_conn.execute(
        "INSERT INTO edinet_document (doc_id, edinet_code, sec_code, doc_type,"
        " parent_doc_id, period_start, period_end, submitted_at, has_xbrl,"
        " withdrawn, available)"
        " VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, 0, ?)"
        " ON CONFLICT (doc_id) DO UPDATE SET edinet_code = excluded.edinet_code,"
        " sec_code = excluded.sec_code, doc_type = excluded.doc_type,"
        " parent_doc_id = excluded.parent_doc_id,"
        " period_start = excluded.period_start, period_end = excluded.period_end,"
        " submitted_at = excluded.submitted_at, has_xbrl = excluded.has_xbrl,"
        " available = excluded.available",
        (
            x_row.doc_id,
            x_row.edinet_code,
            x_row.sec_code,
            x_row.doc_type,
            x_row.parent_doc_id,
            toText(x_row.period_start),
            toText(x_row.period_end),
            x_row.submitted_at.isoformat(timespec="seconds"),
            int(x_row.has_xbrl),
            int(x_row.available),
        ),
    )


def toText(x_day: date | None) -> str | None:
    return None if x_day is None else x_day.isoformat()


def plan_years(
    x_conn: sqlite3.Connection, x_code: str, x_refetch: bool, x_now: datetime
) -> list[YearPlan]:
    """対象になり得る決算期の計画。決算期の新しい順。

    10件で止めるのは呼ぶ側（前期の値がない年度は数えないため）。
    保存済みで取り直しでない年度の corrections は、未取得の訂正だけ。
    """
    p_edinetCode = findEdinetCode(x_conn, x_code)
    p_documents = loadDocuments(x_conn, p_edinetCode, x_code)
    p_first = firstDay(x_now.astimezone(JST).date())
    p_usable = [
        row
        for row, _ in p_documents.values()
        if not row.withdrawn and row.available and row.submitted_at.date() >= p_first
    ]
    p_reports = newestReports(
        [row for row in p_usable if row.edinet_code == p_edinetCode]
    )
    p_priors = priorReports(p_reports)
    p_saved = loadSavedYears(x_conn, x_code)
    p_fetchedIds = {docId for docId, (_, fetched) in p_documents.items() if fetched}
    p_plans = []
    for periodEnd in sorted({*p_reports, *p_priors, *p_saved}, reverse=True):
        if periodEnd in p_saved and not x_refetch:
            p_valueKind, p_docId = p_saved[periodEnd]
            p_base = p_documents[p_docId][0]
            p_corrections = [
                row
                for row in correctionsOf(p_base, p_usable)
                if row.doc_id not in p_fetchedIds
            ]
            # 10年の範囲を過ぎた年度は、新しい訂正があるときだけ。
            if p_base.submitted_at.date() < p_first and not p_corrections:
                continue
        else:
            # 当年の値で保存した年度は、前期の値に置き換えない。
            p_keepsCurrent = p_saved.get(periodEnd, (None,))[0] == CURRENT_VALUE
            if periodEnd in p_reports:
                p_valueKind, p_base = CURRENT_VALUE, p_reports[periodEnd]
            elif periodEnd in p_priors and not p_keepsCurrent:
                p_valueKind, p_base = PRIOR_VALUE, p_priors[periodEnd]
            else:
                continue
            # 取得済みなのに保存がない年度は、取り直しのときだけ読み直す。
            if not x_refetch and p_base.doc_id in p_fetchedIds:
                continue
            p_corrections = correctionsOf(p_base, p_usable)
        p_plans.append(
            YearPlan(
                periodEnd, p_valueKind, p_base, p_corrections, periodEnd in p_saved
            )
        )
    return p_plans


def findEdinetCode(x_conn: sqlite3.Connection, x_code: str) -> str | None:
    """証券コードから EDINET コード。複数あれば、提出が最も新しい書類のもの。"""
    # 書類一覧の証券コードは、後ろに 0 が付いた5桁。
    p_row = x_conn.execute(
        "SELECT edinet_code FROM edinet_document WHERE sec_code = ?"
        " ORDER BY submitted_at DESC LIMIT 1",
        (f"{x_code}0",),
    ).fetchone()
    return None if p_row is None else p_row[0]


def loadDocuments(
    x_conn: sqlite3.Connection, x_edinetCode: str | None, x_code: str
) -> dict[str, tuple[edinet.DocumentRow, bool]]:
    """その提出者と、保存済みの出どころの提出者の書類。

    書類 ID から、(書類, 取得済みか)。
    """
    p_rows = x_conn.execute(
        "SELECT doc_id, edinet_code, sec_code, doc_type, parent_doc_id,"
        " period_start, period_end, submitted_at, has_xbrl, withdrawn, available,"
        " fetched_at FROM edinet_document WHERE edinet_code = ?"
        " OR edinet_code IN (SELECT source.edinet_code FROM fin_year"
        " JOIN edinet_document AS source ON source.doc_id = fin_year.doc_id"
        " WHERE fin_year.code = ?)",
        (x_edinetCode, x_code),
    )
    p_documents = {}
    for (
        docId,
        edinetCode,
        secCode,
        docType,
        parentDocId,
        periodStart,
        periodEnd,
        submittedAt,
        hasXbrl,
        withdrawn,
        available,
        fetchedAt,
    ) in p_rows:
        p_row = edinet.DocumentRow(
            docId,
            edinetCode,
            secCode,
            docType,
            parentDocId,
            toDate(periodStart),
            toDate(periodEnd),
            datetime.fromisoformat(submittedAt),
            bool(hasXbrl),
            bool(withdrawn),
            bool(available),
        )
        p_documents[docId] = (p_row, fetchedAt is not None)
    return p_documents


def toDate(x_text: str | None) -> date | None:
    return None if x_text is None else date.fromisoformat(x_text)


def submittedOrder(x_row: edinet.DocumentRow) -> tuple[datetime, str]:
    return x_row.submitted_at, x_row.doc_id


def newestReports(
    x_rows: list[edinet.DocumentRow],
) -> dict[date, edinet.DocumentRow]:
    """決算期ごとの有価証券報告書。2件以上あれば、提出の新しいもの。"""
    p_reports = [
        row for row in x_rows if row.doc_type == REPORT_TYPE and row.period_end
    ]
    return {row.period_end: row for row in sorted(p_reports, key=submittedOrder)}


def priorReports(
    x_reports: dict[date, edinet.DocumentRow],
) -> dict[date, edinet.DocumentRow]:
    """前期の決算期ごとの、翌年度の有価証券報告書（読めるデータがあるもの）。"""
    return {
        row.period_start - timedelta(days=1): row
        for row in x_reports.values()
        if row.has_xbrl and row.period_start
    }


def correctionsOf(
    x_base: edinet.DocumentRow, x_rows: list[edinet.DocumentRow]
) -> list[edinet.DocumentRow]:
    """x_base を元の書類にする、読めるデータのある訂正。提出の古い順。"""
    # 元の書類が取り下げられたら、その訂正も使わない。
    if x_base.withdrawn:
        return []
    p_corrections = [
        row
        for row in x_rows
        if row.doc_type == CORRECTION_TYPE
        and row.parent_doc_id == x_base.doc_id
        and row.has_xbrl
    ]
    return sorted(p_corrections, key=submittedOrder)


def loadSavedYears(
    x_conn: sqlite3.Connection, x_code: str
) -> dict[date, tuple[str, str]]:
    """保存済みの決算期から、(値の区分, 出どころの書類 ID)。"""
    p_rows = x_conn.execute(
        "SELECT period_end, value_kind, doc_id FROM fin_year WHERE code = ?",
        (x_code,),
    )
    return {
        date.fromisoformat(periodEnd): (valueKind, docId)
        for periodEnd, valueKind, docId in p_rows
    }
