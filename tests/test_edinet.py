"""EDINET の書類一覧と書類の取得（呼び出し先、行の選び方、HTTP 200 のエラー）。"""

import json
from datetime import date, datetime

import pytest
from builders import (
    buildDocument,
    buildDocumentList,
    buildWithdrawalNotice,
    buildZip,
)

from assethub.clock import JST
from assethub.integrations import http

# isort: off
from assethub.integrations import edinet

# isort: on

KEY = "test-edinet+key"
BASE_URL = "https://api.edinet-fsa.go.jp/api/v2"
DAY = date(2026, 6, 25)
OCTET_STREAM = "application/octet-stream"
JSON_TYPE = "application/json; charset=utf-8"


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


def statusCodeBody(x_status, x_message="架空の文言"):
    return json.dumps({"StatusCode": x_status, "message": x_message}).encode()


def replyTimes(x_opener, x_body, x_contentType=JSON_TYPE, x_status=200, x_times=4):
    for _ in range(x_times):
        x_opener.reply(x_status, x_body, x_contentType)


def callApi(x_client, x_target):
    if x_target == "list":
        return edinet.list_documents(x_client, KEY, DAY)
    return edinet.download(x_client, KEY, "S100TEST")


def test_002_SPEC_05_list_documents_calls_the_day_and_reads_rows(client, fakeOpener):
    p_record = buildDocument("S100AAAA")
    fakeOpener.reply(200, buildDocumentList([p_record]), JSON_TYPE)

    p_rows = edinet.list_documents(client, KEY, DAY)

    p_url = f"{BASE_URL}/documents.json?date=2026-06-25&type=2"
    assert [request.full_url for request in fakeOpener.requests] == [
        p_url + "&Subscription-Key=test-edinet%2Bkey"
    ]
    assert p_rows == [
        edinet.DocumentRow(
            doc_id="S100AAAA",
            edinet_code="E99999",
            sec_code="99990",
            doc_type="120",
            parent_doc_id=None,
            period_start=date(2025, 4, 1),
            period_end=date(2026, 3, 31),
            submitted_at=datetime(2026, 6, 25, 15, 0, tzinfo=JST),
            has_xbrl=True,
            withdrawn=False,
            available=True,
        )
    ]


def test_002_SPEC_05_only_annual_reports_and_corrections_in_sequence(
    client, fakeOpener
):
    p_records = [
        buildDocument(
            "S100CORR",
            5,
            docTypeCode="130",
            parentDocID="S100BASE",
            periodStart=None,
            periodEnd=None,
            xbrlFlag="0",
        ),
        buildDocument("S100FUND", 2, ordinanceCode="030"),
        buildDocument("S100QTR", 3, docTypeCode="140"),
        buildDocument("S100BASE", 1),
        buildDocument("S100NULL", 4, ordinanceCode=None, docTypeCode=None),
    ]
    fakeOpener.reply(200, buildDocumentList(p_records), JSON_TYPE)

    p_rows = edinet.list_documents(client, KEY, DAY)

    assert [row.doc_id for row in p_rows] == ["S100BASE", "S100CORR"]
    p_correction = p_rows[1]
    assert p_correction.doc_type == "130"
    assert p_correction.parent_doc_id == "S100BASE"
    assert p_correction.period_start is None
    assert p_correction.period_end is None
    assert p_correction.has_xbrl is False


def test_002_SPEC_05_withdrawal_notice_is_read_before_filtering(client, fakeOpener):
    p_records = [
        buildDocument("S100BASE", 1),
        buildWithdrawalNotice("S100WDRW", "S100OLD", 2),
    ]
    fakeOpener.reply(200, buildDocumentList(p_records), JSON_TYPE)

    p_rows = edinet.list_documents(client, KEY, DAY)

    assert [(row.doc_id, row.withdrawn) for row in p_rows] == [
        ("S100BASE", False),
        ("S100OLD", True),
    ]
    assert p_rows[1].doc_type is None


@pytest.mark.parametrize(
    ("x_disclosureStatus", "x_available"),
    [("0", True), ("1", False), ("2", False), ("3", True)],
)
def test_002_SPEC_05_undisclosed_documents_are_marked(
    client, fakeOpener, x_disclosureStatus, x_available
):
    p_record = buildDocument("S100AAAA", disclosureStatus=x_disclosureStatus)
    fakeOpener.reply(200, buildDocumentList([p_record]), JSON_TYPE)

    p_rows = edinet.list_documents(client, KEY, DAY)

    assert p_rows[0].available is x_available


def test_002_SPEC_05_day_without_documents_returns_empty_list(client, fakeOpener):
    fakeOpener.reply(200, buildDocumentList([]), JSON_TYPE)

    assert edinet.list_documents(client, KEY, DAY) == []


@pytest.mark.parametrize(
    ("x_body", "x_reason"),
    [
        (buildDocumentList([], "404", "Not Found"), "EDINET のエラー（404）"),
        (buildDocumentList([], "500", "架空"), "EDINET のエラー（500）"),
        (statusCodeBody(401), "EDINET のエラー（401）"),
        (b"<html>Sorry</html>", "応答の形が想定と違います"),
        (b"[]", "応答の形が想定と違います"),
        (b'{"metadata": {"status": "200"}}', "応答の形が想定と違います"),
        (
            buildDocumentList([buildDocument("S100AAAA", periodEnd="not a date")]),
            "応答の形が想定と違います",
        ),
        (
            buildDocumentList([buildDocument("S100AAAA", submitDateTime=None)]),
            "応答の形が想定と違います",
        ),
    ],
)
def test_002_AC_13_02_list_error_with_http_200_is_retried_and_fails(
    client, fakeClock, fakeOpener, x_body, x_reason
):
    replyTimes(fakeOpener, x_body)

    with pytest.raises(http.FetchError) as p_caught:
        edinet.list_documents(client, KEY, DAY)

    assert p_caught.value.reason == x_reason
    assert len(fakeOpener.requests) == 4
    assert fakeClock.waits == [5, 15, 45]


@pytest.mark.parametrize(
    ("x_body", "x_contentType", "x_reason"),
    [
        (
            buildDocumentList([], "404", "Not Found"),
            JSON_TYPE,
            "EDINET のエラー（404）",
        ),
        (statusCodeBody(401), JSON_TYPE, "EDINET のエラー（401）"),
        (b"%PDF-1.7", "application/pdf", "書類が ZIP ではありません"),
        (b"broken", OCTET_STREAM, "書類が ZIP ではありません"),
        (b"", OCTET_STREAM, "書類が ZIP ではありません"),
        (buildZip(), "text/html", "書類が ZIP ではありません"),
    ],
)
def test_002_AC_13_02_download_error_with_http_200_is_retried_and_fails(
    client, fakeOpener, x_body, x_contentType, x_reason
):
    replyTimes(fakeOpener, x_body, x_contentType)

    with pytest.raises(http.FetchError) as p_caught:
        edinet.download(client, KEY, "S100TEST")

    assert p_caught.value.reason == x_reason
    assert len(fakeOpener.requests) == 4


@pytest.mark.parametrize("x_target", ["list", "download"])
@pytest.mark.parametrize(
    "x_body", [statusCodeBody(429), buildDocumentList([], "429", "Too Many Requests")]
)
def test_002_SPEC_25_rate_limit_with_http_200_waits_longer(
    client, fakeClock, fakeOpener, x_target, x_body
):
    replyTimes(fakeOpener, x_body)

    with pytest.raises(http.FetchError) as p_caught:
        callApi(client, x_target)

    assert p_caught.value.rate_limited is True
    assert fakeClock.waits == [65, 65, 65]


@pytest.mark.parametrize("x_target", ["list", "download"])
def test_002_AC_13_02_error_reason_has_no_key(client, fakeOpener, x_target):
    """002-SPEC-27: 応答の文に鍵があっても、理由に引き継がない。"""
    replyTimes(fakeOpener, statusCodeBody(401, f"bad key {KEY}"))

    with pytest.raises(http.FetchError) as p_caught:
        callApi(client, x_target)

    assert KEY not in p_caught.value.reason
    assert len(fakeOpener.requests) == 4


def test_002_SPEC_05_download_returns_zip_bytes(client, fakeOpener):
    p_zip = buildZip()
    fakeOpener.reply(200, p_zip, OCTET_STREAM)

    assert edinet.download(client, KEY, "S100TEST") == p_zip
    assert [request.full_url for request in fakeOpener.requests] == [
        f"{BASE_URL}/documents/S100TEST?type=1&Subscription-Key=test-edinet%2Bkey"
    ]


def test_002_SPEC_25_download_succeeds_on_fourth_call(client, fakeOpener):
    p_zip = buildZip()
    replyTimes(fakeOpener, statusCodeBody(500), x_times=3)
    fakeOpener.reply(200, p_zip, OCTET_STREAM)

    assert edinet.download(client, KEY, "S100TEST") == p_zip
    assert len(fakeOpener.requests) == 4
