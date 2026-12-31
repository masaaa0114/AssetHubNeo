"""J-Quants の一覧と株価の取得（呼び出し先、続きの頁、値の読み方、範囲外）。"""

import json
from datetime import date
from decimal import Decimal

import pytest
from builders import (
    buildBar,
    buildCompany,
    buildMargin,
    buildPage,
    buildStatement,
)

from assethub.integrations import http

# isort: off
from assethub.integrations import jquants

# isort: on

KEY = "test-jquants-key"
BASE_URL = "https://api.jquants.com/v2"
INVALID_KEY_MESSAGE = "The incoming api key is invalid or expired."


@pytest.fixture
def client(fakeClock, fakeOpener):
    return http.HttpClient(
        "J-Quants",
        2,
        (5, 15, 45),
        65,
        30,
        fakeOpener,
        fakeClock.sleep,
        fakeClock.monotonic,
    )


def calledUrls(x_opener):
    return [request.full_url for request in x_opener.requests]


def replyError(x_opener, x_status, x_body, x_times=4):
    for _ in range(x_times):
        x_opener.reply(x_status, x_body)


def messageBody(x_message):
    return json.dumps({"message": x_message}).encode()


def test_002_SPEC_01_fetch_companies_reads_rows_and_raw_body(client, fakeOpener):
    p_body = buildPage([buildCompany("99990", "架空工業", "機械")])
    fakeOpener.reply(200, p_body)

    p_rows, p_bodies = jquants.fetch_companies(client, KEY)

    assert p_rows == [jquants.CompanyRow("9999", "架空工業", "機械")]
    assert p_bodies == [p_body]
    assert calledUrls(fakeOpener) == [f"{BASE_URL}/equities/master"]
    assert fakeOpener.requests[0].get_header("X-api-key") == KEY


def test_002_SPEC_01_only_codes_ending_in_zero_are_used(client, fakeOpener):
    p_records = [buildCompany(code) for code in ("99990", "99995", "130A0", "9999")]
    fakeOpener.reply(200, buildPage(p_records))

    p_rows, _ = jquants.fetch_companies(client, KEY)

    assert [row.code for row in p_rows] == ["9999", "130A"]


def test_002_SPEC_01_companies_follow_pagination_key(client, fakeClock, fakeOpener):
    p_first = buildPage([buildCompany("99990")], "next/+=")
    p_second = buildPage([buildCompany("99980")])
    fakeOpener.reply(200, p_first)
    fakeOpener.reply(200, p_second)

    p_rows, p_bodies = jquants.fetch_companies(client, KEY)

    assert [row.code for row in p_rows] == ["9999", "9998"]
    assert p_bodies == [p_first, p_second]
    assert calledUrls(fakeOpener) == [
        f"{BASE_URL}/equities/master",
        f"{BASE_URL}/equities/master?pagination_key=next%2F%2B%3D",
    ]
    assert fakeClock.waits == [2]


def test_002_SPEC_22_fetch_prices_without_period_follows_pages(client, fakeOpener):
    p_first = buildPage([buildBar("99990", "2026-12-18")], "k2")
    p_second = buildPage([buildBar("99990", "2026-12-21")])
    fakeOpener.reply(200, p_first)
    fakeOpener.reply(200, p_second)

    p_rows, p_bodies = jquants.fetch_prices(client, KEY, "9999")

    assert [row.trade_date for row in p_rows] == [
        date(2026, 12, 18),
        date(2026, 12, 21),
    ]
    assert p_bodies == [p_first, p_second]
    assert calledUrls(fakeOpener) == [
        f"{BASE_URL}/equities/bars/daily?code=9999",
        f"{BASE_URL}/equities/bars/daily?code=9999&pagination_key=k2",
    ]


def test_002_SPEC_22_prices_are_decimal_without_float(client, fakeOpener):
    p_body = (
        b'{"data": [{"Date": "2026-12-21", "Code": "99990",'
        b' "O": 1230.5, "H": 1240, "L": 1229.9, "C": 1234.10, "AdjFactor": 0.1,'
        b' "AdjO": 615.3, "AdjH": 620, "AdjL": 614.9, "AdjC": 617}]}'
    )
    fakeOpener.reply(200, p_body)

    p_rows, _ = jquants.fetch_prices(client, KEY, "9999")

    p_row = p_rows[0]
    assert p_row == jquants.PriceRow(
        date(2026, 12, 21),
        Decimal("1234.10"),
        Decimal(617),
        Decimal("0.1"),
        open=Decimal("1230.5"),
        high=Decimal(1240),
        low=Decimal("1229.9"),
        adj_open=Decimal("615.3"),
        adj_high=Decimal(620),
        adj_low=Decimal("614.9"),
    )
    assert [
        type(value) for value in (p_row.close, p_row.adj_close, p_row.adj_factor)
    ] == [Decimal, Decimal, Decimal]
    assert str(p_row.close) == "1234.10"


def test_002_SPEC_22_other_share_classes_are_not_mixed_in(client, fakeOpener):
    p_records = [
        buildBar("99990", "2026-12-21", 1000),
        buildBar("99995", "2026-12-21", 2000),
    ]
    fakeOpener.reply(200, buildPage(p_records))

    p_rows, _ = jquants.fetch_prices(client, KEY, "9999")

    assert [row.close for row in p_rows] == [Decimal(1000)]


def test_002_SPEC_23_empty_values_stay_none(client, fakeOpener):
    p_records = [buildBar("99990", "2026-12-21", None, None, 1)]
    fakeOpener.reply(200, buildPage(p_records))

    p_rows, _ = jquants.fetch_prices(client, KEY, "9999")

    assert p_rows == [jquants.PriceRow(date(2026, 12, 21), None, None, Decimal(1))]


def test_002_SPEC_22_no_data_returns_empty_list(client, fakeOpener):
    fakeOpener.reply(200, buildPage([]))

    p_rows, p_bodies = jquants.fetch_prices(client, KEY, "9999")

    assert p_rows == []
    assert p_bodies == [buildPage([])]


@pytest.mark.parametrize(
    "x_body",
    [
        b"<html>error</html>",
        b"[]",
        b'{"message": "no data key"}',
        b'{"data": {}}',
        b'{"data": [{"Code": "99990"}]}',
        buildPage([buildBar("99990", "2026-12-21", "1000")]),
        buildPage([buildBar("99990", "2026-12-21", float("nan"))]),
        buildPage([buildBar("99990", "not a date")]),
        buildPage([buildBar("99990", "2026-12-21", H="1010")]),
    ],
)
def test_002_SPEC_22_unexpected_body_is_retried_and_fails(client, fakeOpener, x_body):
    replyError(fakeOpener, 200, x_body)

    with pytest.raises(http.FetchError) as p_caught:
        jquants.fetch_prices(client, KEY, "9999")

    assert p_caught.value.reason == "応答の形が想定と違います"
    assert len(fakeOpener.requests) == 4


def test_002_SPEC_22_retry_success_returns_only_good_body(client, fakeOpener):
    p_good = buildPage([buildBar("99990", "2026-12-21")])
    fakeOpener.reply(200, b"broken")
    fakeOpener.reply(200, p_good)

    p_rows, p_bodies = jquants.fetch_prices(client, KEY, "9999")

    assert len(p_rows) == 1
    assert p_bodies == [p_good]


@pytest.mark.parametrize("x_target", ["companies", "prices"])
def test_002_AC_16_02_out_of_plan_becomes_the_reason(client, fakeOpener, x_target):
    """002-SPEC-29: 再試行の後、理由「プランの範囲外」にする。"""
    replyError(fakeOpener, 403, messageBody("架空の文言: 契約の対象外"))

    with pytest.raises(http.FetchError) as p_caught:
        if x_target == "companies":
            jquants.fetch_companies(client, KEY)
        else:
            jquants.fetch_prices(client, KEY, "9999")

    assert p_caught.value.reason == "プランの範囲外（HTTP 403）"
    assert len(fakeOpener.requests) == 4


@pytest.mark.parametrize(
    ("x_status", "x_body"),
    [
        (403, messageBody(INVALID_KEY_MESSAGE)),
        (403, b"<html>Forbidden</html>"),
        (403, b"{}"),
        (500, messageBody("架空の文言")),
    ],
)
def test_002_AC_16_02_other_errors_are_not_out_of_plan(
    client, fakeOpener, x_status, x_body
):
    replyError(fakeOpener, x_status, x_body)

    with pytest.raises(http.FetchError) as p_caught:
        jquants.fetch_companies(client, KEY)

    assert p_caught.value.reason == f"HTTP {x_status}"


def test_006_AC_02_01_statement_is_read_with_text_numbers(client, fakeOpener):
    p_half = {"FSales2Q": "1900", "FOP2Q": "390", "FOdP2Q": "410", "FNP2Q": "280"}
    p_nextHalf = {
        "NxFSales2Q": "2100",
        "NxFOP2Q": "430",
        "NxFOdP2Q": "440",
        "NxFNp2Q": "300",
    }
    p_record = buildStatement(
        "99990", "20260807500001", Sales="1234.5", OP="-20", **p_half, **p_nextHalf
    )
    fakeOpener.reply(200, buildPage([p_record]))

    [p_row], p_bodies = jquants.fetch_statements(client, KEY, "9999")

    assert p_row == jquants.StatementRow(
        disc_no="20260807500001",
        disc_date=date(2026, 8, 7),
        disc_time="15:00:00",
        doc_type="1QFinancialStatements_Consolidated_JP",
        period_type="1Q",
        period_start=date(2026, 4, 1),
        period_end=date(2026, 6, 30),
        fy_end=date(2027, 3, 31),
        next_fy_end=None,
        sales=Decimal("1234.5"),
        operating_income=Decimal(-20),
        ordinary_income=Decimal(210),
        net_income=Decimal(140),
        forecast_sales=Decimal(4000),
        forecast_operating_income=Decimal(800),
        forecast_ordinary_income=Decimal(820),
        forecast_net_income=Decimal(560),
        next_forecast_sales=None,
        next_forecast_operating_income=None,
        next_forecast_ordinary_income=None,
        next_forecast_net_income=None,
        half_forecast_sales=Decimal(1900),
        half_forecast_operating_income=Decimal(390),
        half_forecast_ordinary_income=Decimal(410),
        half_forecast_net_income=Decimal(280),
        next_half_forecast_sales=Decimal(2100),
        next_half_forecast_operating_income=Decimal(430),
        next_half_forecast_ordinary_income=Decimal(440),
        next_half_forecast_net_income=Decimal(300),
    )
    assert p_bodies == [buildPage([p_record])]
    assert calledUrls(fakeOpener) == [f"{BASE_URL}/fins/summary?code=9999"]


def test_006_AC_02_01_next_year_forecast_is_read(client, fakeOpener):
    p_record = buildStatement(
        "99990",
        "1",
        NxtFYEn="2028-03-31",
        NxFSales="5000",
        NxFOP="900",
        NxFOdP="910",
        NxFNp="600",
    )
    fakeOpener.reply(200, buildPage([p_record]))

    [p_row], _ = jquants.fetch_statements(client, KEY, "9999")

    assert p_row.next_fy_end == date(2028, 3, 31)
    assert p_row.next_forecast_sales == Decimal(5000)
    assert p_row.next_forecast_operating_income == Decimal(900)
    assert p_row.next_forecast_ordinary_income == Decimal(910)
    assert p_row.next_forecast_net_income == Decimal(600)


def test_006_SPEC_02_statements_follow_pages_and_only_the_company(client, fakeOpener):
    p_first = [buildStatement("99990", "1"), buildStatement("99995", "2")]
    fakeOpener.reply(200, buildPage(p_first, "k2"))
    fakeOpener.reply(200, buildPage([buildStatement("99990", "3")]))

    p_rows, p_bodies = jquants.fetch_statements(client, KEY, "9999")

    assert [row.disc_no for row in p_rows] == ["1", "3"]
    assert len(p_bodies) == 2


@pytest.mark.parametrize("x_value", ["abc", "NaN", "1,000", 1000])
def test_006_SPEC_02_number_that_cannot_be_read_is_a_failure(
    client, fakeOpener, x_value
):
    p_body = buildPage([buildStatement("99990", "1", Sales=x_value)])
    replyError(fakeOpener, 200, p_body)

    with pytest.raises(http.FetchError) as p_caught:
        jquants.fetch_statements(client, KEY, "9999")

    assert p_caught.value.reason == "応答の形が想定と違います"


@pytest.mark.parametrize("x_name", ["fetch_statements", "fetch_margins"])
def test_006_SPEC_02_out_of_plan_can_be_told_apart(client, fakeOpener, x_name):
    replyError(fakeOpener, 403, messageBody("架空の文言: 契約の対象外"))

    with pytest.raises(jquants.OutOfPlanError) as p_caught:
        getattr(jquants, x_name)(client, KEY, "9999")

    assert p_caught.value.reason == "プランの範囲外（HTTP 403）"


def test_006_SPEC_02_invalid_key_is_not_out_of_plan(client, fakeOpener):
    replyError(fakeOpener, 403, messageBody(INVALID_KEY_MESSAGE))

    with pytest.raises(http.FetchError) as p_caught:
        jquants.fetch_statements(client, KEY, "9999")

    assert not isinstance(p_caught.value, jquants.OutOfPlanError)


def test_006_AC_03_01_margin_balances_are_read_without_general_margin(
    client, fakeOpener
):
    # 週末の時点と日次の時点が混ざる。
    p_records = [
        buildMargin("99990", "2026-09-18", 3000.5, 0),
        buildMargin("99995", "2026-09-18", 1, 1),
        buildMargin("99990", "2026-12-28", 100, 200, PubDate="2026-12-29"),
    ]
    fakeOpener.reply(200, buildPage(p_records))

    p_rows, p_bodies = jquants.fetch_margins(client, KEY, "9999")

    assert p_rows == [
        jquants.MarginRow(
            date(2026, 9, 18), date(2026, 9, 18), Decimal("3000.5"), Decimal(0)
        ),
        jquants.MarginRow(
            date(2026, 12, 28), date(2026, 12, 29), Decimal(100), Decimal(200)
        ),
    ]
    assert p_bodies == [buildPage(p_records)]
    assert calledUrls(fakeOpener) == [f"{BASE_URL}/markets/margin-interest?code=9999"]
