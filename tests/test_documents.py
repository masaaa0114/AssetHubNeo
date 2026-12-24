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


# ここから年度の計画（plan_years）。

CODE = "9999"
CURRENT = "当年の値"
PRIOR = "後の書類の前期の値"


@pytest.fixture
def index(conn, client, fakeClock, fakeOpener):
    """書類一覧の行を、差分の取得を通して索引に入れる。"""

    def addRecords(*x_records):
        markPastAsFinished(conn, TODAY)
        replyDays(fakeOpener, list(x_records))
        scan(conn, client, fakeClock)

    return addRecords


def buildReport(x_docId, x_year, **x_overrides):
    """x_year 年3月期の有価証券報告書。同じ年の6月に提出。"""
    p_fields = {
        "periodStart": f"{x_year - 1}-04-01",
        "periodEnd": f"{x_year}-03-31",
        "submitDateTime": f"{x_year}-06-25 15:00",
    }
    p_fields.update(x_overrides)
    return buildDocument(x_docId, **p_fields)


def buildCorrection(x_docId, x_parentDocId, x_submitted, **x_overrides):
    return buildDocument(
        x_docId,
        docTypeCode="130",
        parentDocID=x_parentDocId,
        submitDateTime=x_submitted,
        **x_overrides,
    )


def markSaved(x_conn, x_periodEnd, x_docId, x_valueKind=CURRENT):
    x_conn.execute(
        "INSERT INTO fin_year (code, period_end, value_kind, doc_id)"
        " VALUES (?, ?, ?, ?)",
        (CODE, x_periodEnd, x_valueKind, x_docId),
    )


def markFetched(x_conn, *x_docIds):
    for docId in x_docIds:
        x_conn.execute(
            "UPDATE edinet_document SET fetched_at = '2026-12-01T10:00:00+09:00'"
            " WHERE doc_id = ?",
            (docId,),
        )


def planYears(x_conn, x_isRefetch=False):
    p_plans = documents.plan_years(x_conn, CODE, x_isRefetch, jst(2026, 12, 22, 10, 0))
    return [
        (
            plan.period_end.isoformat(),
            plan.value_kind,
            plan.base.doc_id,
            [correction.doc_id for correction in plan.corrections],
            plan.saved,
        )
        for plan in p_plans
    ]


def test_002_AC_04_02_two_reports_make_three_years(conn, index):
    index(buildReport("S2025", 2025), buildReport("S2026", 2026))

    assert planYears(conn) == [
        ("2026-03-31", CURRENT, "S2026", [], False),
        ("2025-03-31", CURRENT, "S2025", [], False),
        ("2024-03-31", PRIOR, "S2025", [], False),
    ]


def test_002_AC_20_01_year_not_listed_uses_the_next_report(conn, index):
    index(buildReport("S2024", 2024), buildReport("S2026", 2026))

    assert planYears(conn) == [
        ("2026-03-31", CURRENT, "S2026", [], False),
        ("2025-03-31", PRIOR, "S2026", [], False),
        ("2024-03-31", CURRENT, "S2024", [], False),
        ("2023-03-31", PRIOR, "S2024", [], False),
    ]


def test_002_SPEC_06_no_report_of_the_company_makes_no_year(conn, index):
    index(
        buildReport("SOTHER", 2026, secCode="11110", edinetCode="E11111"),
        buildCorrection("SCORR", "SNONE", "2026-07-01 10:00"),
    )

    assert planYears(conn) == []


def test_002_SPEC_05_company_is_found_by_the_newest_edinet_code(conn, index):
    index(
        # 同じ証券コードを前に使っていた別の提出者。
        buildReport("SFORMER", 2022, edinetCode="E00001"),
        # 上場前の書類は証券コードが空。
        buildReport("SUNLISTED", 2025, secCode=None),
        buildReport("S2026", 2026),
    )

    assert [plan[2] for plan in planYears(conn)] == ["S2026", "SUNLISTED", "SUNLISTED"]


def test_002_SPEC_20_saved_source_of_a_former_edinet_code_is_kept(conn, index):
    index(buildReport("SFORMER", 2025, edinetCode="E00001"))
    markSaved(conn, "2025-03-31", "SFORMER")
    markFetched(conn, "SFORMER")
    index(
        buildReport("S2026", 2026),
        buildCorrection(
            "SCORR",
            "SFORMER",
            "2026-12-22 09:00",
            edinetCode="E00001",
            secCode=None,
        ),
    )

    assert planYears(conn)[1] == ("2025-03-31", CURRENT, "SFORMER", ["SCORR"], True)


def test_002_SPEC_05_newest_report_is_used_for_the_same_period(conn, index):
    index(
        buildReport("SFIRST", 2026),
        buildReport("SSECOND", 2026, submitDateTime="2026-08-01 10:00"),
    )

    assert [plan[2] for plan in planYears(conn)] == ["SSECOND", "SSECOND"]


def test_002_SPEC_20_corrections_are_in_submitted_order(conn, index):
    index(
        buildReport("S2026", 2026),
        buildCorrection("SLATE", "S2026", "2026-09-01 10:00"),
        buildCorrection("SSAMEB", "S2026", "2026-07-01 10:00"),
        buildCorrection("SSAMEA", "S2026", "2026-07-01 10:00"),
        buildCorrection("SNOXBRL", "S2026", "2026-07-02 10:00", xbrlFlag="0"),
        buildCorrection("SHIDDEN", "S2026", "2026-07-03 10:00", disclosureStatus="2"),
        buildCorrection("SGONE", "S2026", "2026-07-04 10:00"),
        buildCorrection("SOTHER", "SNONE", "2026-07-05 10:00"),
        buildWithdrawalNotice("SWDR", "SGONE"),
    )
    p_ids = ["SSAMEA", "SSAMEB", "SLATE"]

    assert planYears(conn) == [
        ("2026-03-31", CURRENT, "S2026", p_ids, False),
        ("2025-03-31", PRIOR, "S2026", p_ids, False),
    ]


def test_002_SPEC_21_year_without_xbrl_is_not_filled_by_prior_values(conn, index):
    index(buildReport("S2025", 2025, xbrlFlag="0"), buildReport("S2026", 2026))

    p_plans = documents.plan_years(conn, CODE, False, jst(2026, 12, 22, 10, 0))

    # 読めない年度も10年度に数えるので残す。その書類の前期の年度は作らない。
    assert [(plan.base.doc_id, plan.base.has_xbrl) for plan in p_plans] == [
        ("S2026", True),
        ("S2025", False),
    ]


@pytest.mark.parametrize(
    "x_records",
    [
        [buildReport("SOLD", 2025), buildWithdrawalNotice("SWDR", "SOLD")],
        [buildReport("SOLD", 2025, disclosureStatus="2")],
        # 提出日が10年の範囲より前。
        [buildReport("SOLD", 2025, submitDateTime="2016-12-22 15:00")],
    ],
)
def test_002_SPEC_21_unusable_report_counts_as_not_listed(conn, index, x_records):
    index(buildReport("S2026", 2026), *x_records)

    assert planYears(conn) == [
        ("2026-03-31", CURRENT, "S2026", [], False),
        ("2025-03-31", PRIOR, "S2026", [], False),
    ]


def test_002_SPEC_20_saved_year_keeps_its_source(conn, index):
    index(
        buildReport("SFIRST", 2026),
        buildReport("SSECOND", 2026, submitDateTime="2026-08-01 10:00"),
        buildCorrection("SDONE", "SFIRST", "2026-07-01 10:00"),
        buildCorrection("SNEW", "SFIRST", "2026-09-01 10:00"),
    )
    markSaved(conn, "2026-03-31", "SFIRST")
    markSaved(conn, "2025-03-31", "SFIRST", PRIOR)
    markFetched(conn, "SFIRST", "SDONE")

    # 保存済みの年度は、未取得の訂正だけを重ねる。
    assert planYears(conn) == [
        ("2026-03-31", CURRENT, "SFIRST", ["SNEW"], True),
        ("2025-03-31", PRIOR, "SFIRST", ["SNEW"], True),
    ]
    # 取り直しは選び直し、訂正も全部重ね直す。
    assert planYears(conn, True) == [
        ("2026-03-31", CURRENT, "SSECOND", [], True),
        ("2025-03-31", PRIOR, "SSECOND", [], True),
    ]


def test_002_SPEC_20_fetched_but_not_saved_year_is_left_out(conn, index):
    index(buildReport("S2026", 2026))
    markSaved(conn, "2026-03-31", "S2026")
    # 前期の値がなかった年度は保存されず、書類は取得済みになる。
    markFetched(conn, "S2026")

    assert planYears(conn) == [("2026-03-31", CURRENT, "S2026", [], True)]
    assert planYears(conn, True) == [
        ("2026-03-31", CURRENT, "S2026", [], True),
        ("2025-03-31", PRIOR, "S2026", [], False),
    ]


def test_002_SPEC_20_saved_year_past_the_range_needs_a_new_correction(conn, index):
    index(
        buildReport("SOLD", 2016),
        buildReport("S2017", 2017),
    )
    markSaved(conn, "2016-03-31", "SOLD")
    markFetched(conn, "SOLD")

    assert [plan[0] for plan in planYears(conn)] == ["2017-03-31"]

    index(buildCorrection("SCORR", "SOLD", "2026-12-22 09:00"))

    assert planYears(conn)[1:] == [("2016-03-31", CURRENT, "SOLD", ["SCORR"], True)]
    # 取り直しでは、翌年度の書類の前期の値に置き換えない。
    assert [plan[0] for plan in planYears(conn, True)] == ["2017-03-31"]


def test_002_SPEC_05_saved_year_of_a_withdrawn_report_is_not_replaced(conn, index):
    index(
        buildReport("S2025", 2025),
        buildReport("S2026", 2026),
        buildCorrection("SCORR", "S2025", "2025-07-01 10:00"),
    )
    markSaved(conn, "2025-03-31", "S2025")
    index(buildWithdrawalNotice("SWDR", "S2025"))

    assert planYears(conn)[1:] == [("2025-03-31", CURRENT, "S2025", [], True)]
    assert [plan[0] for plan in planYears(conn, True)] == ["2026-03-31"]


# ここから訂正と元の書類のつなぎ方と、注意（find_notices）。

NO_XBRL_REPORT = "有価証券報告書に読めるデータがない"
NO_XBRL_CORRECTION = "訂正報告書に読めるデータがない"
WITHDRAWN_SOURCE = "元の書類が取り下げられた"
UNKNOWN_PARENT = "訂正の元の書類が分からない"


def findNotices(x_conn):
    p_notices = [
        (
            notice.kind,
            None if notice.period_end is None else notice.period_end.isoformat(),
            notice.doc_id,
        )
        for notice in documents.find_notices(x_conn, CODE)
    ]
    return sorted(p_notices, key=lambda x_notice: (x_notice[0], x_notice[2]))


@pytest.mark.parametrize("x_parentDocId", [None, ""])
def test_002_AC_09_03_correction_without_parent_joins_the_only_report(
    conn, index, x_parentDocId
):
    index(buildReport("S2026", 2026))
    markSaved(conn, "2026-03-31", "S2026")
    markFetched(conn, "S2026")
    index(buildCorrection("SCORR", x_parentDocId, "2026-12-22 09:00"))

    assert planYears(conn) == [("2026-03-31", CURRENT, "S2026", ["SCORR"], True)]
    assert findNotices(conn) == []


@pytest.mark.parametrize(
    ("x_periodEnd", "x_noticePeriod"),
    [("2026-03-31", "2026-03-31"), (None, None)],
)
def test_002_SPEC_17_correction_of_an_unknown_report_is_only_noticed(
    conn, index, x_periodEnd, x_noticePeriod
):
    index(
        buildReport("SFIRST", 2026),
        buildReport("SSECOND", 2026, submitDateTime="2026-08-01 10:00"),
        buildCorrection("SCORR", None, "2026-09-01 10:00", periodEnd=x_periodEnd),
    )

    assert [plan[3] for plan in planYears(conn)] == [[], []]
    assert findNotices(conn) == [(UNKNOWN_PARENT, x_noticePeriod, "SCORR")]


@pytest.mark.parametrize(
    "x_correction",
    [
        # parentDocID はあるが、索引にない。
        buildCorrection("SCORR", "SNONE", "2026-07-01 10:00"),
        buildCorrection("SCORR", "SNONE", "2026-07-01 10:00", xbrlFlag="0"),
        # parentDocID が空で、決算期は分かるが、その有価証券報告書がない。
        buildCorrection("SCORR", None, "2026-07-01 10:00", periodEnd="2015-03-31"),
    ],
)
def test_002_SPEC_17_correction_of_an_unlisted_report_is_ignored(
    conn, index, x_correction
):
    index(buildReport("S2026", 2026), x_correction)

    assert [plan[3] for plan in planYears(conn)] == [[], []]
    assert findNotices(conn) == []


@pytest.mark.parametrize(
    "x_records",
    [
        # 提出日が10年の範囲より前。
        [buildCorrection("SCORR", None, "2016-12-22 15:00", periodEnd=None)],
        [
            buildCorrection("SCORR", None, "2026-07-01 10:00", periodEnd=None),
            buildWithdrawalNotice("SWDR", "SCORR"),
        ],
        [
            buildCorrection(
                "SCORR",
                None,
                "2026-07-01 10:00",
                periodEnd=None,
                disclosureStatus="2",
            )
        ],
    ],
)
def test_002_SPEC_17_unusable_correction_of_an_unknown_report_is_not_noticed(
    conn, index, x_records
):
    index(buildReport("S2026", 2026), *x_records)

    assert findNotices(conn) == []


def test_002_SPEC_05_report_without_xbrl_is_noticed(conn, index):
    index(buildReport("S2025", 2025, xbrlFlag="0"), buildReport("S2026", 2026))

    assert findNotices(conn) == [(NO_XBRL_REPORT, "2025-03-31", "S2025")]


@pytest.mark.parametrize("x_parentDocId", ["S2026", None])
def test_002_SPEC_17_correction_without_xbrl_is_noticed_every_time(
    conn, index, x_parentDocId
):
    index(
        buildReport("S2026", 2026),
        buildCorrection("SCORR", x_parentDocId, "2026-07-01 10:00", xbrlFlag="0"),
    )
    p_expected = [(NO_XBRL_CORRECTION, "2026-03-31", "SCORR")]

    assert findNotices(conn) == p_expected

    markSaved(conn, "2026-03-31", "S2026")
    markFetched(conn, "S2026")

    assert findNotices(conn) == p_expected


def test_002_SPEC_17_correction_of_a_report_not_used_is_not_noticed(conn, index):
    index(
        buildReport("SFIRST", 2026),
        buildReport("SSECOND", 2026, submitDateTime="2026-08-01 10:00"),
        buildCorrection("SCORR", "SFIRST", "2026-09-01 10:00", xbrlFlag="0"),
    )

    assert findNotices(conn) == []

    # 保存済みの値の出どころなら、訂正は対象にある。
    markSaved(conn, "2026-03-31", "SFIRST")

    assert findNotices(conn) == [(NO_XBRL_CORRECTION, "2026-03-31", "SCORR")]


def test_002_SPEC_05_withdrawn_source_of_saved_years_is_noticed(conn, index):
    index(
        buildReport("SOLD", 2016),
        buildCorrection("SCORR", "SOLD", "2026-07-01 10:00", xbrlFlag="0"),
    )
    markSaved(conn, "2016-03-31", "SOLD")
    markSaved(conn, "2015-03-31", "SOLD", PRIOR)

    index(buildWithdrawalNotice("SWDR", "SOLD"))

    # 取り下げられた書類の訂正は使わないので、訂正の注意は出さない。
    assert sorted(findNotices(conn), key=str) == [
        (WITHDRAWN_SOURCE, "2015-03-31", "SOLD"),
        (WITHDRAWN_SOURCE, "2016-03-31", "SOLD"),
    ]


def test_002_SPEC_05_withdrawn_report_that_was_not_saved_is_not_noticed(conn, index):
    index(
        buildReport("S2026", 2026),
        buildReport("SGONE", 2025),
        buildCorrection("SCORR", "S2026", "2026-07-01 10:00"),
        buildWithdrawalNotice("SWDR1", "SGONE"),
        buildWithdrawalNotice("SWDR2", "SCORR"),
    )
    markSaved(conn, "2026-03-31", "S2026")

    assert findNotices(conn) == []


def test_002_SPEC_05_other_companies_are_not_noticed(conn, index):
    index(
        buildReport("SOTHER", 2026, secCode="11110", edinetCode="E11111", xbrlFlag="0")
    )

    assert findNotices(conn) == []


@pytest.mark.parametrize(
    "x_unused",
    [
        # 取下げ後に、同じ決算期の有価証券報告書を出し直した。
        [buildReport("SGONE", 2026), buildWithdrawalNotice("SWDR", "SGONE")],
        [buildReport("SGONE", 2026, disclosureStatus="2")],
    ],
)
def test_002_AC_09_03_correction_without_parent_ignores_unused_reports(
    conn, index, x_unused
):
    index(
        *x_unused,
        buildReport("SNEW", 2026, submitDateTime="2026-08-01 10:00"),
        buildCorrection("SCORR", None, "2026-09-01 10:00"),
    )

    assert planYears(conn)[0] == ("2026-03-31", CURRENT, "SNEW", ["SCORR"], False)
    assert findNotices(conn) == []


def markReflected(x_conn, x_table, x_periodEnd, x_docId):
    """x_docId の値が保存に残っている状態にする。"""
    if x_table == "fin_row":
        x_conn.execute(
            "INSERT INTO fin_row (code, period_end, section, concept, doc_id)"
            " VALUES (?, ?, 'BS', ?, ?)",
            (CODE, x_periodEnd, x_docId, x_docId),
        )
    else:
        x_conn.execute(
            "INSERT INTO fin_value (code, period_end, item, doc_id)"
            " VALUES (?, ?, ?, ?)",
            (CODE, x_periodEnd, x_docId, x_docId),
        )


@pytest.mark.parametrize("x_table", ["fin_row", "fin_value"])
def test_002_AC_09_03_withdrawn_reflected_correction_is_noticed(conn, index, x_table):
    index(
        buildReport("S2026", 2026),
        buildCorrection("SCORR", "S2026", "2026-07-01 10:00"),
    )
    markSaved(conn, "2026-03-31", "S2026")
    markSaved(conn, "2025-03-31", "S2026", PRIOR)
    markReflected(conn, x_table, "2026-03-31", "SCORR")
    markReflected(conn, x_table, "2025-03-31", "SCORR")

    assert findNotices(conn) == []

    index(buildWithdrawalNotice("SWDR", "SCORR"))

    assert sorted(findNotices(conn), key=str) == [
        (WITHDRAWN_SOURCE, "2025-03-31", "SCORR"),
        (WITHDRAWN_SOURCE, "2026-03-31", "SCORR"),
    ]

    # 取り直しで取り下げられた訂正の値が消えたら、注意は出さない。
    conn.execute(f"UPDATE {x_table} SET doc_id = 'S2026'")

    assert findNotices(conn) == []


def test_002_SPEC_17_withdrawn_correction_not_reflected_is_not_noticed(conn, index):
    index(
        buildReport("S2026", 2026),
        buildCorrection("SDONE", "S2026", "2026-07-01 10:00"),
        buildCorrection("SGONE", "S2026", "2026-08-01 10:00"),
    )
    markSaved(conn, "2026-03-31", "S2026")
    markReflected(conn, "fin_row", "2026-03-31", "SDONE")
    index(buildWithdrawalNotice("SWDR", "SGONE"))

    assert findNotices(conn) == []


def test_002_SPEC_17_undisclosed_reflected_correction_is_not_noticed(conn, index):
    index(
        buildReport("S2026", 2026),
        buildCorrection("SCORR", "S2026", "2026-07-01 10:00", disclosureStatus="2"),
    )
    markSaved(conn, "2026-03-31", "S2026")
    markReflected(conn, "fin_row", "2026-03-31", "SCORR")

    assert findNotices(conn) == []


@pytest.mark.parametrize(
    ("x_submitted", "x_isNoticed"),
    [("2016-12-22 15:00", False), ("2016-12-23 09:00", True)],
)
def test_002_SPEC_17_withdrawn_correction_is_noticed_only_within_ten_years(
    conn, index, x_submitted, x_isNoticed
):
    # 書類一覧を最後に引いた日は 2026-12-22。
    index(
        buildReport("SOLD", 2016),
        buildCorrection("SCORR", "SOLD", x_submitted),
    )
    markSaved(conn, "2016-03-31", "SOLD")
    markReflected(conn, "fin_row", "2016-03-31", "SCORR")
    index(buildWithdrawalNotice("SWDR", "SCORR"))

    p_expected = [(WITHDRAWN_SOURCE, "2016-03-31", "SCORR")] if x_isNoticed else []
    assert findNotices(conn) == p_expected
