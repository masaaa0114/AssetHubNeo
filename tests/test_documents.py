"""書類一覧の差分（引く日の決め方）と、書類の索引への反映。"""

import sqlite3
from contextlib import closing
from datetime import date, datetime, timedelta
from urllib.parse import parse_qs, urlsplit

import pytest
from builders import buildDocument, buildDocumentList, buildWithdrawalNotice

from assethub import db
from assethub.clock import JST
from assethub.integrations import http

# isort: off
from assethub.data import documents

# isort: on

KEY = "test-edinet-key"
JSON_TYPE = "application/json; charset=utf-8"
# fakeClock の始まりは 2026-12-22 10:00（日本時間）。
TODAY = date(2026, 12, 22)
YESTERDAY = date(2026, 12, 21)


@pytest.fixture
def conn(dataDir):
    with closing(db.connect(dataDir / "assethub.db")) as p_conn:
        yield p_conn


@pytest.fixture
def client(fakeClock, fakeOpener):
    return http.HttpClient(
        "EDINET",
        3,
        (5, 15, 45),
        65,
        30,
        fakeOpener,
        fakeClock.sleep,
        fakeClock.monotonic,
    )


def jst(*x_parts):
    return datetime(*x_parts, tzinfo=JST)


def listDays(x_first, x_last):
    p_count = (x_last - x_first).days + 1
    return [x_first + timedelta(days=offset) for offset in range(p_count)]


def markScanned(x_conn, x_days, x_scannedAt):
    with db.transaction(x_conn):
        x_conn.executemany(
            "INSERT OR REPLACE INTO edinet_scan (file_date, scanned_at) VALUES (?, ?)",
            [(day.isoformat(), x_scannedAt.isoformat()) for day in x_days],
        )


def markPastAsFinished(x_conn, x_before):
    """x_before より前の日を、見終わった日にする（テストで引く日を絞る）。"""
    p_days = listDays(date(2016, 12, 1), x_before - timedelta(days=1))
    markScanned(x_conn, p_days, jst(2030, 1, 1))


def replyDays(x_opener, *x_recordLists):
    for records in x_recordLists:
        x_opener.reply(200, buildDocumentList(records), JSON_TYPE)


def scan(x_conn, x_client, x_clock):
    documents.scanDocuments(x_conn, x_client, KEY, x_clock, x_clock.now())


def requestedDays(x_opener):
    return [
        date.fromisoformat(parse_qs(urlsplit(request.full_url).query)["date"][0])
        for request in x_opener.requests
    ]


def readDocuments(x_conn, x_columns="doc_id"):
    return x_conn.execute(
        f"SELECT {x_columns} FROM edinet_document ORDER BY doc_id"
    ).fetchall()


def readScans(x_conn, x_since):
    return x_conn.execute(
        "SELECT file_date, scanned_at FROM edinet_scan"
        " WHERE file_date >= ? ORDER BY file_date",
        (x_since.isoformat(),),
    ).fetchall()


@pytest.mark.parametrize(
    ("x_now", "x_first"),
    [
        (jst(2026, 12, 22, 10, 0), date(2016, 12, 23)),
        # 10年前に同じ日がない2月29日は、3月1日から。
        (jst(2028, 2, 29, 10, 0), date(2018, 3, 1)),
        (jst(2026, 2, 28, 10, 0), date(2016, 2, 29)),
    ],
)
def test_002_SPEC_05_range_is_ten_years_up_to_today(conn, x_now, x_first):
    assert documents.days_to_scan(conn, x_now) == listDays(x_first, x_now.date())


@pytest.mark.parametrize(
    ("x_scannedAt", "x_isFinished"),
    [
        (jst(2026, 12, 20, 15, 0), False),
        (jst(2026, 12, 21, 23, 59, 59), False),
        (jst(2026, 12, 22, 0, 0, 0), True),
    ],
)
def test_002_SPEC_20_day_is_finished_only_when_scanned_two_days_later(
    conn, x_scannedAt, x_isFinished
):
    markPastAsFinished(conn, date(2026, 12, 20))
    markScanned(conn, [date(2026, 12, 20)], x_scannedAt)

    p_days = documents.days_to_scan(conn, jst(2026, 12, 22, 10, 0))

    assert (date(2026, 12, 20) not in p_days) is x_isFinished


def test_002_SPEC_20_next_runs_read_only_unfinished_days(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, YESTERDAY)
    replyDays(fakeOpener, [], [])
    scan(conn, client, fakeClock)

    assert documents.days_to_scan(conn, jst(2026, 12, 22, 15, 0)) == listDays(
        YESTERDAY, TODAY
    )
    p_later = jst(2026, 12, 25, 10, 0)
    assert documents.days_to_scan(conn, p_later) == listDays(YESTERDAY, p_later.date())

    fakeClock.current = p_later
    replyDays(fakeOpener, *[[]] * 5)
    scan(conn, client, fakeClock)

    p_last = jst(2026, 12, 28, 10, 0)
    assert documents.days_to_scan(conn, p_last) == listDays(
        date(2026, 12, 24), p_last.date()
    )


def test_002_SPEC_05_documents_are_saved_to_the_index(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, TODAY)
    p_correction = buildDocument(
        "S100CORR",
        2,
        docTypeCode="130",
        parentDocID="S100BASE",
        periodStart=None,
        periodEnd=None,
        xbrlFlag="0",
    )
    replyDays(fakeOpener, [buildDocument("S100BASE", 1), p_correction])

    scan(conn, client, fakeClock)

    p_columns = (
        "doc_id, edinet_code, sec_code, doc_type, parent_doc_id, period_start,"
        " period_end, submitted_at, has_xbrl, withdrawn, available, fetched_at"
    )
    p_submittedAt = "2026-06-25T15:00:00+09:00"
    assert readDocuments(conn, p_columns) == [
        (
            "S100BASE",
            "E99999",
            "99990",
            "120",
            None,
            "2025-04-01",
            "2026-03-31",
            p_submittedAt,
            1,
            0,
            1,
            None,
        ),
        (
            "S100CORR",
            "E99999",
            "99990",
            "130",
            "S100BASE",
            None,
            None,
            p_submittedAt,
            0,
            0,
            1,
            None,
        ),
    ]
    assert readScans(conn, TODAY) == [("2026-12-22", "2026-12-22T10:00:00+09:00")]


def test_002_AC_11_02_only_the_new_document_is_left_unfetched(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, TODAY)
    replyDays(fakeOpener, [buildDocument("S100OLD1")])
    scan(conn, client, fakeClock)
    with db.transaction(conn):
        conn.execute("UPDATE edinet_document SET fetched_at = '2026-12-22T10:05:00'")

    # 翌日、新しい年度の書類が1件提出された。前の日は引き直しになる。
    fakeClock.current = jst(2026, 12, 23, 10, 0)
    replyDays(
        fakeOpener,
        [buildDocument("S100OLD1")],
        [buildDocument("S100NEW1", periodEnd="2027-03-31")],
    )
    scan(conn, client, fakeClock)

    p_unfetched = conn.execute(
        "SELECT doc_id FROM edinet_document WHERE fetched_at IS NULL"
    ).fetchall()
    assert p_unfetched == [("S100NEW1",)]
    assert readDocuments(conn) == [("S100NEW1",), ("S100OLD1",)]


def test_002_SPEC_05_later_information_wins_in_date_and_sequence_order(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, YESTERDAY)
    # 応答の並びは連番の順とは限らない。
    replyDays(
        fakeOpener,
        [
            buildDocument("S100AAAA", 2, periodEnd="2026-04-30"),
            buildDocument("S100AAAA", 1, periodEnd="2026-03-31"),
            buildDocument("S100BBBB", 3, secCode="11110"),
        ],
        [buildDocument("S100BBBB", 1, secCode="22220", docInfoEditStatus="1")],
    )

    scan(conn, client, fakeClock)

    assert requestedDays(fakeOpener) == [YESTERDAY, TODAY]
    assert readDocuments(conn, "doc_id, period_end, sec_code") == [
        ("S100AAAA", "2026-04-30", "99990"),
        ("S100BBBB", "2026-03-31", "22220"),
    ]


def test_002_SPEC_05_withdrawal_marks_the_row_and_is_not_cleared(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, YESTERDAY)
    replyDays(
        fakeOpener,
        [buildDocument("S100BASE")],
        [
            buildWithdrawalNotice("S100WDR1", "S100BASE", 1),
            # 索引にない書類の取下げは、行を足さない。
            buildWithdrawalNotice("S100WDR2", "S100NONE", 2),
        ],
    )
    scan(conn, client, fakeClock)

    assert readDocuments(conn, "doc_id, doc_type, withdrawn") == [
        ("S100BASE", "120", 1)
    ]

    # 元の行を引き直しても、印は消えない。
    replyDays(fakeOpener, [buildDocument("S100BASE")], [])
    scan(conn, client, fakeClock)

    assert readDocuments(conn, "doc_id, withdrawn") == [("S100BASE", 1)]


def test_002_SPEC_05_undisclosed_mark_is_set_and_released(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, TODAY)
    replyDays(fakeOpener, [buildDocument("S100AAAA", disclosureStatus="2")])
    scan(conn, client, fakeClock)

    assert readDocuments(conn, "available") == [(0,)]

    replyDays(fakeOpener, [buildDocument("S100AAAA", disclosureStatus="3")])
    scan(conn, client, fakeClock)

    assert readDocuments(conn, "available") == [(1,)]


def test_002_SPEC_20_failed_day_stops_and_the_next_run_starts_there(
    conn, client, fakeClock, fakeOpener
):
    p_first = date(2026, 12, 20)
    markPastAsFinished(conn, p_first)
    replyDays(fakeOpener, [buildDocument("S100AAAA")])
    for _ in range(4):
        fakeOpener.reply(500)

    with pytest.raises(http.FetchError):
        scan(conn, client, fakeClock)

    assert requestedDays(fakeOpener) == [p_first] + [YESTERDAY] * 4
    assert [day for day, _ in readScans(conn, p_first)] == ["2026-12-20"]
    assert readDocuments(conn) == [("S100AAAA",)]

    # 何日後に実行しても、失敗した日から古い順に引き、間の日が抜けない。
    fakeClock.current = jst(2026, 12, 24, 10, 0)
    fakeOpener.requests.clear()
    replyDays(fakeOpener, *[[]] * 4)
    scan(conn, client, fakeClock)

    # 12月20日は翌々日（22日）に引いたので、見終わった日。
    assert requestedDays(fakeOpener) == listDays(YESTERDAY, date(2026, 12, 24))


def test_002_SPEC_05_one_day_is_saved_in_one_transaction(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, YESTERDAY)
    conn.execute(
        "CREATE TRIGGER failInsert BEFORE INSERT ON edinet_document"
        " WHEN NEW.doc_id = 'S100FAIL'"
        " BEGIN SELECT RAISE(ABORT, 'fail'); END"
    )
    replyDays(
        fakeOpener,
        [buildDocument("S100AAAA")],
        [buildDocument("S100BBBB", 1), buildDocument("S100FAIL", 2)],
    )

    with pytest.raises(sqlite3.Error):
        scan(conn, client, fakeClock)

    assert readDocuments(conn) == [("S100AAAA",)]
    assert [day for day, _ in readScans(conn, YESTERDAY)] == ["2026-12-21"]


def test_002_SPEC_05_day_without_documents_is_recorded(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, TODAY)
    replyDays(fakeOpener, [])

    scan(conn, client, fakeClock)

    assert [day for day, _ in readScans(conn, TODAY)] == ["2026-12-22"]


def test_002_SPEC_05_range_is_fixed_when_the_run_crosses_midnight(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, YESTERDAY)
    p_startedAt = jst(2026, 12, 22, 23, 50)
    fakeClock.current = p_startedAt
    # 1回の呼び出しに15分かかり、途中で0時をまたぐ。
    fakeOpener.duration = 15 * 60
    replyDays(fakeOpener, [], [])

    documents.scanDocuments(conn, client, KEY, fakeClock, p_startedAt)

    assert requestedDays(fakeOpener) == [YESTERDAY, TODAY]
    assert documents.days_to_scan(conn, fakeClock.now()) == listDays(
        YESTERDAY, date(2026, 12, 23)
    )


def test_002_SPEC_20_scanned_at_is_when_the_call_started(
    conn, client, fakeClock, fakeOpener
):
    markPastAsFinished(conn, TODAY)
    fakeClock.current = jst(2026, 12, 23, 23, 59, 59)
    # 応答が返るのは翌々日の0時を過ぎてから。
    fakeOpener.duration = 10
    replyDays(fakeOpener, [], [])

    scan(conn, client, fakeClock)

    assert readScans(conn, TODAY)[0] == ("2026-12-22", "2026-12-23T23:59:59+09:00")
    assert TODAY in documents.days_to_scan(conn, fakeClock.now())
