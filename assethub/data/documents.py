"""EDINET の書類一覧の差分と、書類の索引への反映（002-SPEC-05、002-SPEC-20）。"""

import sqlite3
from datetime import date, datetime, time, timedelta

from assethub import db
from assethub.clock import JST, Clock
from assethub.integrations import edinet
from assethub.integrations.http import HttpClient

YEARS = 10
# 前日の一覧が確定する時刻は分からないので、翌々日の0時まで待つ。
FINISHED_AFTER = timedelta(days=2)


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
