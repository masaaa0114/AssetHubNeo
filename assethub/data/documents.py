"""EDINET の書類一覧の差分、書類の索引への反映、年度の計画、書類の注意。

002-SPEC-05、002-SPEC-06、002-SPEC-17、002-SPEC-20、002-SPEC-21、002-SPEC-34。
"""

import sqlite3
from dataclasses import dataclass, replace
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
# 新規公開時の有価証券届出書と、その訂正。
REGISTRATION_TYPE, REGISTRATION_CORRECTION_TYPE = edinet.REGISTRATION_TYPES
# 元の書類の種別ごとの、訂正の種別。
CORRECTION_TYPES = {
    REPORT_TYPE: CORRECTION_TYPE,
    REGISTRATION_TYPE: REGISTRATION_CORRECTION_TYPE,
}
# 届出書は、上場日の前のこの日数の間に出たものを探す。
REGISTRATION_DAYS = timedelta(days=60)
# 届出書から補う、有価証券報告書で分かる最も古い決算期より前の年数。
REGISTRATION_YEARS = 2
# 届出書も読み取った日。今ある表は変えず、表の版も上げない。
REGISTRATION_SCHEMA = (
    "CREATE TABLE IF NOT EXISTS registration_scan (file_date TEXT NOT NULL PRIMARY KEY)"
)
# 年度の値の区分。
CURRENT_VALUE = "当年の値"
PRIOR_VALUE = "後の書類の前期の値"
REGISTRATION_VALUE = "新規公開時の届出書の値"
# 注意の種類。
NO_XBRL_REPORT = "有価証券報告書に読めるデータがない"
NO_XBRL_CORRECTION = "訂正報告書に読めるデータがない"
WITHDRAWN_SOURCE = "元の書類が取り下げられた"
UNKNOWN_PARENT = "訂正の元の書類が分からない"


@dataclass(frozen=True)
class YearPlan:
    """1つの決算期に使う書類。"""

    period_end: date
    # CURRENT_VALUE、PRIOR_VALUE、REGISTRATION_VALUE のどれか。
    value_kind: str
    # 元の書類。PRIOR_VALUE では翌年度の有価証券報告書。
    base: edinet.DocumentRow
    # 提出の古い順。
    corrections: list[edinet.DocumentRow]
    saved: bool


@dataclass(frozen=True)
class Notice:
    """結果ファイルに出す注意1件。"""

    # NO_XBRL_REPORT などの4種類。
    kind: str
    # 決算期が分からないときは None。
    period_end: date | None
    doc_id: str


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
) -> tuple[int, int]:
    """見終わっていない日の一覧を古い順に引き、1日ずつ索引に反映する。

    範囲は命令を始めた日時 x_startedAt で決める。取得か保存に失敗した日で止まり、
    例外をそのまま出す（前の日までは保存されている）。
    戻り値は、引いた日数と、一覧にあった書類の数（取下げの知らせは数えない）。
    """
    return scanDays(x_conn, x_client, x_key, x_clock, days_to_scan(x_conn, x_startedAt))


def scanDays(
    x_conn: sqlite3.Connection,
    x_client: HttpClient,
    x_key: str,
    x_clock: Clock,
    x_days: list[date],
) -> tuple[int, int]:
    """x_days の一覧を引いて、1日ずつ索引に反映する。戻り値は scanDocuments と同じ。"""
    p_documentCount = 0
    for day in x_days:
        p_scannedAt = x_clock.now()
        p_rows = edinet.list_documents(x_client, x_key, day)
        saveDay(x_conn, day, p_rows, p_scannedAt)
        p_documentCount += sum(not row.withdrawn for row in p_rows)
    return len(x_days), p_documentCount


def registrationDays(
    x_conn: sqlite3.Connection, x_code: str, x_listedOn: date, x_now: datetime
) -> list[date]:
    """新規公開時の届出書を探すために、引き直す日。古い順（002-SPEC-34）。

    x_listedOn は保存した株価の最も古い取引日。それより前に有価証券報告書がある
    会社は、前から上場していたか財務がそろうので、探さない。土日は書類が出ない。
    """
    p_edinetCode = findEdinetCode(x_conn, x_code)
    p_first = x_conn.execute(
        "SELECT MIN(submitted_at) FROM edinet_document"
        " WHERE edinet_code = ? AND doc_type = ?",
        (p_edinetCode, REPORT_TYPE),
    ).fetchone()[0]
    if p_first is None or datetime.fromisoformat(p_first).date() < x_listedOn:
        return []
    x_conn.execute(REGISTRATION_SCHEMA)
    p_scanned = {
        day for (day,) in x_conn.execute("SELECT file_date FROM registration_scan")
    }
    p_day = max(x_listedOn - REGISTRATION_DAYS, firstDay(x_now.astimezone(JST).date()))
    p_days = []
    while p_day <= x_listedOn:
        if p_day.weekday() < 5 and p_day.isoformat() not in p_scanned:
            p_days.append(p_day)
        p_day += timedelta(days=1)
    return p_days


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
        x_conn.execute(REGISTRATION_SCHEMA)
        x_conn.execute(
            "INSERT OR IGNORE INTO registration_scan (file_date) VALUES (?)",
            (x_day.isoformat(),),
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
    p_first = firstDay(x_now.astimezone(JST).date())
    p_documents, p_usable, p_reports = loadCompany(x_conn, x_code, p_first)
    p_priors = priorReports(p_reports)
    p_registrations = registrationYears(p_usable, p_reports, p_priors)
    p_saved = loadSavedYears(x_conn, x_code)
    p_fetchedIds = {docId for docId, (_, fetched) in p_documents.items() if fetched}
    p_plans = []
    for periodEnd in sorted(
        {*p_reports, *p_priors, *p_registrations, *p_saved}, reverse=True
    ):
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
            elif periodEnd in p_registrations and not p_keepsCurrent:
                p_valueKind, p_base = REGISTRATION_VALUE, p_registrations[periodEnd]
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


def hasReportOrSavedYear(
    x_conn: sqlite3.Connection, x_code: str, x_now: datetime
) -> bool:
    """対象にできる有価証券報告書か、保存済みの年度がある（002-SPEC-06）。

    取下げ、不開示、10年の範囲より前の書類は、一覧にないとみなす。
    保存済みの年度がある企業は、書類が取り下げられても失敗にしない。
    """
    p_first = firstDay(x_now.astimezone(JST).date())
    p_reports = loadCompany(x_conn, x_code, p_first)[2]
    return bool(p_reports) or bool(loadSavedYears(x_conn, x_code))


def find_notices(x_conn: sqlite3.Connection, x_code: str) -> list[Notice]:
    """結果ファイルに出す、書類の4つの注意。成否には影響しない。

    10年の範囲は、書類一覧を最後に引いた日を今日として決める。
    """
    p_lastDay = x_conn.execute("SELECT MAX(file_date) FROM edinet_scan").fetchone()[0]
    if p_lastDay is None:
        return []
    p_first = firstDay(date.fromisoformat(p_lastDay))
    p_documents, p_usable, p_reports = loadCompany(x_conn, x_code, p_first)
    p_saved = loadSavedYears(x_conn, x_code)

    p_noXbrlReports = [
        Notice(NO_XBRL_REPORT, periodEnd, row.doc_id)
        for periodEnd, row in p_reports.items()
        if not row.has_xbrl
    ]
    p_noXbrlCorrections = [
        Notice(NO_XBRL_CORRECTION, base.period_end, row.doc_id)
        for base in correctionTargets(p_documents, p_reports, p_saved)
        for row in linkedCorrections(base, p_usable)
        if not row.has_xbrl
    ]
    p_withdrawnSources = [
        Notice(WITHDRAWN_SOURCE, periodEnd, docId)
        for periodEnd, (_, docId) in p_saved.items()
        if p_documents[docId][0].withdrawn
    ]
    return [
        *p_noXbrlReports,
        *p_noXbrlCorrections,
        *p_withdrawnSources,
        *withdrawnCorrectionNotices(x_conn, x_code, p_documents, p_first),
        *unknownParentNotices(p_documents, p_usable),
    ]


def loadCompany(
    x_conn: sqlite3.Connection, x_code: str, x_first: date
) -> tuple[
    dict[str, tuple[edinet.DocumentRow, bool]],
    list[edinet.DocumentRow],
    dict[date, edinet.DocumentRow],
]:
    """(企業の書類, そのうち使える書類, 決算期ごとの有価証券報告書)。

    使える書類は、取下げでも不開示でもなく、提出日が x_first 以後のもの。
    """
    p_edinetCode = findEdinetCode(x_conn, x_code)
    p_documents = loadDocuments(x_conn, p_edinetCode, x_code)
    p_usable = [
        row
        for row, _ in p_documents.values()
        if not row.withdrawn and row.available and row.submitted_at.date() >= x_first
    ]
    p_reports = newestReports(
        [row for row in p_usable if row.edinet_code == p_edinetCode]
    )
    return p_documents, p_usable, p_reports


def correctionTargets(
    x_documents: dict[str, tuple[edinet.DocumentRow, bool]],
    x_reports: dict[date, edinet.DocumentRow],
    x_saved: dict[date, tuple[str, str]],
) -> list[edinet.DocumentRow]:
    """訂正が対象になる元の書類。

    保存済みの年度の出どころと、まだ保存していない年度に使う書類。
    """
    p_targets = {docId: x_documents[docId][0] for _, docId in x_saved.values()}
    for reports in (x_reports, priorReports(x_reports)):
        for periodEnd, row in reports.items():
            if periodEnd not in x_saved:
                p_targets[row.doc_id] = row
    return list(p_targets.values())


def withdrawnCorrectionNotices(
    x_conn: sqlite3.Connection,
    x_code: str,
    x_documents: dict[str, tuple[edinet.DocumentRow, bool]],
    x_first: date,
) -> list[Notice]:
    """反映済みの訂正が取り下げられ、その値が保存に残っている決算期。

    提出日が x_first より前の訂正は出さない。
    """
    p_withdrawnIds = {
        row.doc_id
        for row, _ in x_documents.values()
        if row.doc_type == CORRECTION_TYPE
        and row.withdrawn
        and row.submitted_at.date() >= x_first
    }
    return [
        Notice(WITHDRAWN_SOURCE, periodEnd, docId)
        for periodEnd, docId in loadReflectedIds(x_conn, x_code)
        if docId in p_withdrawnIds
    ]


def unknownParentNotices(
    x_documents: dict[str, tuple[edinet.DocumentRow, bool]],
    x_usable: list[edinet.DocumentRow],
) -> list[Notice]:
    """元の書類が空で、決算期も空か、同じ決算期の有価証券報告書が2件以上の訂正。"""
    p_reportIds = reportIds([row for row, _ in x_documents.values()])
    return [
        Notice(UNKNOWN_PARENT, row.period_end, row.doc_id)
        for row in x_usable
        if row.doc_type == CORRECTION_TYPE
        and not row.parent_doc_id
        and (
            row.period_end is None
            or len(p_reportIds.get((row.edinet_code, row.period_end), [])) > 1
        )
    ]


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
    元の書類が空の訂正は、つなげるものは parent_doc_id を埋めて返す。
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
    p_reportIds = reportIds([row for row, _ in p_documents.values()])
    return {
        docId: (linkByPeriod(row, p_reportIds), fetched)
        for docId, (row, fetched) in p_documents.items()
    }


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


def registrationYears(
    x_usable: list[edinet.DocumentRow],
    x_reports: dict[date, edinet.DocumentRow],
    x_priors: dict[date, edinet.DocumentRow],
) -> dict[date, edinet.DocumentRow]:
    """有価証券報告書で分からない古い決算期ごとの、新規公開時の届出書（002-SPEC-34）。

    一覧の届出書には決算期がないので、最も古い決算期の前の REGISTRATION_YEARS 年を
    候補にする。届出書にその決算期がなければ、読み取った後に外れる。
    """
    p_ends = {*x_reports, *x_priors}
    if not p_ends:
        return {}
    p_edinetCodes = {row.edinet_code for row in x_reports.values()}
    p_firstReport = min(row.submitted_at for row in x_reports.values())
    p_found = [
        row
        for row in x_usable
        if row.doc_type == REGISTRATION_TYPE
        and row.edinet_code in p_edinetCodes
        and row.has_xbrl
        and row.submitted_at < p_firstReport
    ]
    if not p_found:
        return {}
    p_newest = max(p_found, key=submittedOrder)
    # 決算期の翌日は月の初めなので、2月末の決算でも年をずらせる。
    p_nextStart = min(p_ends) + timedelta(days=1)
    return {
        p_nextStart.replace(year=p_nextStart.year - count) - timedelta(days=1): p_newest
        for count in range(1, REGISTRATION_YEARS + 1)
    }


def correctionsOf(
    x_base: edinet.DocumentRow, x_rows: list[edinet.DocumentRow]
) -> list[edinet.DocumentRow]:
    """x_base を元の書類にする、読めるデータのある訂正。提出の古い順。"""
    return [row for row in linkedCorrections(x_base, x_rows) if row.has_xbrl]


def linkedCorrections(
    x_base: edinet.DocumentRow, x_rows: list[edinet.DocumentRow]
) -> list[edinet.DocumentRow]:
    """x_base を元の書類にする訂正。提出の古い順。"""
    # 元の書類が取り下げられたら、その訂正も使わない。
    if x_base.withdrawn:
        return []
    p_corrections = [
        row
        for row in x_rows
        if row.doc_type == CORRECTION_TYPES.get(x_base.doc_type)
        and row.parent_doc_id == x_base.doc_id
    ]
    return sorted(p_corrections, key=submittedOrder)


def reportIds(
    x_rows: list[edinet.DocumentRow],
) -> dict[tuple[str, date], list[str]]:
    """(提出者, 決算期) ごとの、索引にある有価証券報告書の書類 ID。

    取下げと不開示の報告書は数えない。
    """
    p_ids = {}
    for row in x_rows:
        p_isUsed = not row.withdrawn and row.available
        if row.doc_type == REPORT_TYPE and row.period_end and p_isUsed:
            p_ids.setdefault((row.edinet_code, row.period_end), []).append(row.doc_id)
    return p_ids


def linkByPeriod(
    x_row: edinet.DocumentRow, x_reportIds: dict[tuple[str, date], list[str]]
) -> edinet.DocumentRow:
    """元の書類が空の訂正は、同じ決算期の有価証券報告書が1件ならつなぐ。"""
    if x_row.doc_type != CORRECTION_TYPE or x_row.parent_doc_id:
        return x_row
    p_ids = x_reportIds.get((x_row.edinet_code, x_row.period_end), [])
    return replace(x_row, parent_doc_id=p_ids[0]) if len(p_ids) == 1 else x_row


def loadReflectedIds(x_conn: sqlite3.Connection, x_code: str) -> list[tuple[date, str]]:
    """保存に残っている行と値の (決算期, 出どころの書類 ID)。"""
    p_rows = x_conn.execute(
        "SELECT period_end, doc_id FROM fin_row WHERE code = ?"
        " UNION SELECT period_end, doc_id FROM fin_value WHERE code = ?",
        (x_code, x_code),
    )
    return [(date.fromisoformat(periodEnd), docId) for periodEnd, docId in p_rows]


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
