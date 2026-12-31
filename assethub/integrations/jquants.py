"""J-Quants API V2 の上場企業の一覧、株価、決算と予想、信用残高の取得（002-SPEC-29、006-SPEC-01〜03）。"""

import json
import re
from collections.abc import Callable
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from functools import partial
from urllib.parse import urlencode

from assethub.integrations.http import FetchError, HttpClient, Response

BASE_URL = "https://api.jquants.com/v2"
# 公式の仕様ページにある、鍵が無効なときの 403 の文言。
INVALID_KEY_MESSAGE = "The incoming api key is invalid or expired."
OUT_OF_PLAN_REASON = "プランの範囲外（HTTP 403）"
BAD_FORMAT_REASON = "応答の形が想定と違います"
TEXT_NUMBER = re.compile(r"-?[0-9]+(?:\.[0-9]+)?")


class OutOfPlanError(FetchError):
    """今の契約では取れない口（契約外）。"""


@dataclass(frozen=True)
class CompanyRow:
    code: str
    name: str
    sector33: str


@dataclass(frozen=True)
class PriceRow:
    """値がない項目は None。"""

    trade_date: date
    close: Decimal | None
    adj_close: Decimal | None
    adj_factor: Decimal | None
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None
    adj_open: Decimal | None = None
    adj_high: Decimal | None = None
    adj_low: Decimal | None = None


@dataclass(frozen=True)
class StatementRow:
    """決算か会社の予想の公表1件。値がない項目は None。

    決算の値は、その期の初めからの累計。forecast_ は対象の決算期（fy_end）、
    next_forecast_ は次の決算期（next_fy_end）の通期の予想。half_ が付くものは、
    その期の第2四半期までの累計（半期）の予想。
    """

    disc_no: str
    disc_date: date
    disc_time: str
    doc_type: str
    period_type: str
    period_start: date | None
    period_end: date | None
    fy_end: date | None
    next_fy_end: date | None
    sales: Decimal | None
    operating_income: Decimal | None
    ordinary_income: Decimal | None
    net_income: Decimal | None
    forecast_sales: Decimal | None
    forecast_operating_income: Decimal | None
    forecast_ordinary_income: Decimal | None
    forecast_net_income: Decimal | None
    next_forecast_sales: Decimal | None
    next_forecast_operating_income: Decimal | None
    next_forecast_ordinary_income: Decimal | None
    next_forecast_net_income: Decimal | None
    half_forecast_sales: Decimal | None
    half_forecast_operating_income: Decimal | None
    half_forecast_ordinary_income: Decimal | None
    half_forecast_net_income: Decimal | None
    next_half_forecast_sales: Decimal | None
    next_half_forecast_operating_income: Decimal | None
    next_half_forecast_ordinary_income: Decimal | None
    next_half_forecast_net_income: Decimal | None


@dataclass(frozen=True)
class MarginRow:
    """1つの時点の、制度信用だけの残高（株数）。一般信用は含まない。"""

    balance_date: date
    published_date: date | None
    long_std: Decimal | None
    short_std: Decimal | None


def fetch_companies(
    x_client: HttpClient, x_key: str
) -> tuple[list[CompanyRow], list[bytes]]:
    """上場企業の一覧と、生の応答。"""
    return fetchAll(x_client, x_key, "/equities/master", {}, parseCompany)


def fetch_prices(
    x_client: HttpClient, x_key: str, x_code: str
) -> tuple[list[PriceRow], list[bytes]]:
    """1社の日次の株価と、生の応答。期間は指定しない。"""
    p_params = {"code": x_code}
    p_parse = partial(parsePrice, x_code=x_code)
    return fetchAll(x_client, x_key, "/equities/bars/daily", p_params, p_parse)


def fetch_statements(
    x_client: HttpClient, x_key: str, x_code: str
) -> tuple[list[StatementRow], list[bytes]]:
    """1社の決算と会社の予想の公表と、生の応答。契約外なら OutOfPlanError。"""
    p_parse = partial(parseStatement, x_code=x_code)
    return fetchAll(x_client, x_key, "/fins/summary", {"code": x_code}, p_parse)


def fetch_margins(
    x_client: HttpClient, x_key: str, x_code: str
) -> tuple[list[MarginRow], list[bytes]]:
    """1社の信用残高と、生の応答。契約外なら OutOfPlanError。

    2026-09-25 からは日次、それより前は週末の時点が返る。
    """
    p_params = {"code": x_code}
    p_parse = partial(parseMargin, x_code=x_code)
    return fetchAll(x_client, x_key, "/markets/margin-interest", p_params, p_parse)


def fetchAll[T](
    x_client: HttpClient,
    x_key: str,
    x_path: str,
    x_params: dict[str, str],
    x_parse: Callable[[dict], T | None],
) -> tuple[list[T], list[bytes]]:
    """続きがなくなるまで取る。x_parse が None を返した行は使わない。"""
    p_rows = []
    p_bodies = []
    p_params = dict(x_params)
    while True:
        p_url = BASE_URL + x_path
        if p_params:
            p_url += "?" + urlencode(p_params)
        p_pageRows, p_nextKey, p_body = fetchPage(x_client, p_url, x_key, x_parse)
        p_rows.extend(p_pageRows)
        p_bodies.append(p_body)
        if p_nextKey is None:
            return p_rows, p_bodies
        p_params["pagination_key"] = p_nextKey


def fetchPage[T](
    x_client: HttpClient,
    x_url: str,
    x_key: str,
    x_parse: Callable[[dict], T | None],
) -> tuple[list[T], str | None, bytes]:
    """1頁の行、続きの鍵、生の応答。読み取りの失敗も再試行する。"""
    p_pages = []

    def checkResponse(x_response: Response) -> None:
        if 200 <= x_response.status < 300:
            p_pages.append(parsePage(x_response.body, x_parse))
        elif isOutOfPlan(x_response):
            raise OutOfPlanError(OUT_OF_PLAN_REASON)

    p_response = x_client.get(x_url, {"x-api-key": x_key}, checkResponse)
    p_rows, p_nextKey = p_pages[-1]
    return p_rows, p_nextKey, p_response.body


def parsePage[T](
    x_body: bytes, x_parse: Callable[[dict], T | None]
) -> tuple[list[T], str | None]:
    try:
        p_payload = json.loads(x_body, parse_float=Decimal)
        p_records = p_payload["data"]
        if not isinstance(p_records, list):
            raise FetchError(BAD_FORMAT_REASON)
        p_parsed = [x_parse(record) for record in p_records]
        p_nextKey = p_payload.get("pagination_key") or None
    except (ValueError, KeyError, TypeError, AttributeError):
        raise FetchError(BAD_FORMAT_REASON) from None
    return [row for row in p_parsed if row is not None], p_nextKey


def parseCompany(x_record: dict) -> CompanyRow | None:
    """末尾が 0 の5桁コードだけを、先頭4文字の証券コードにする。"""
    p_code = x_record["Code"]
    if len(p_code) != 5 or not p_code.endswith("0"):
        return None
    return CompanyRow(p_code[:4], x_record["CoName"], x_record["S33Nm"])


def parsePrice(x_record: dict, x_code: str) -> PriceRow | None:
    """指定した企業の普通株（コードの後ろが 0）の行だけを読む。"""
    if x_record["Code"] != f"{x_code}0":
        return None
    return PriceRow(
        date.fromisoformat(x_record["Date"]),
        readNumber(x_record["C"]),
        readNumber(x_record["AdjC"]),
        readNumber(x_record["AdjFactor"]),
        open=readNumber(x_record["O"]),
        high=readNumber(x_record["H"]),
        low=readNumber(x_record["L"]),
        adj_open=readNumber(x_record["AdjO"]),
        adj_high=readNumber(x_record["AdjH"]),
        adj_low=readNumber(x_record["AdjL"]),
    )


def parseStatement(x_record: dict, x_code: str) -> StatementRow | None:
    """指定した企業の普通株の行だけを読む。"""
    if x_record["Code"] != f"{x_code}0":
        return None
    return StatementRow(
        disc_no=x_record["DiscNo"],
        disc_date=date.fromisoformat(x_record["DiscDate"]),
        disc_time=x_record["DiscTime"],
        doc_type=x_record["DocType"],
        period_type=x_record["CurPerType"],
        period_start=readDate(x_record["CurPerSt"]),
        period_end=readDate(x_record["CurPerEn"]),
        fy_end=readDate(x_record["CurFYEn"]),
        next_fy_end=readDate(x_record["NxtFYEn"]),
        sales=readTextNumber(x_record["Sales"]),
        operating_income=readTextNumber(x_record["OP"]),
        ordinary_income=readTextNumber(x_record["OdP"]),
        net_income=readTextNumber(x_record["NP"]),
        forecast_sales=readTextNumber(x_record["FSales"]),
        forecast_operating_income=readTextNumber(x_record["FOP"]),
        forecast_ordinary_income=readTextNumber(x_record["FOdP"]),
        forecast_net_income=readTextNumber(x_record["FNP"]),
        next_forecast_sales=readTextNumber(x_record["NxFSales"]),
        next_forecast_operating_income=readTextNumber(x_record["NxFOP"]),
        next_forecast_ordinary_income=readTextNumber(x_record["NxFOdP"]),
        # 応答の名前が、これだけ小文字の p。
        next_forecast_net_income=readTextNumber(x_record["NxFNp"]),
        half_forecast_sales=readTextNumber(x_record["FSales2Q"]),
        half_forecast_operating_income=readTextNumber(x_record["FOP2Q"]),
        half_forecast_ordinary_income=readTextNumber(x_record["FOdP2Q"]),
        half_forecast_net_income=readTextNumber(x_record["FNP2Q"]),
        next_half_forecast_sales=readTextNumber(x_record["NxFSales2Q"]),
        next_half_forecast_operating_income=readTextNumber(x_record["NxFOP2Q"]),
        next_half_forecast_ordinary_income=readTextNumber(x_record["NxFOdP2Q"]),
        next_half_forecast_net_income=readTextNumber(x_record["NxFNp2Q"]),
    )


def parseMargin(x_record: dict, x_code: str) -> MarginRow | None:
    """指定した企業の普通株の行だけを読む。"""
    if x_record["Code"] != f"{x_code}0":
        return None
    return MarginRow(
        date.fromisoformat(x_record["Date"]),
        readDate(x_record["PubDate"]),
        readNumber(x_record["LongStdVol"]),
        readNumber(x_record["ShrtStdVol"]),
    )


def readDate(x_value: str | None) -> date | None:
    """空の文字と null は None。"""
    return date.fromisoformat(x_value) if x_value else None


def readTextNumber(x_value: object) -> Decimal | None:
    """文字で返る数。空の文字と null は None。数の形でないものは受け付けない。"""
    if x_value is None or x_value == "":
        return None
    if not isinstance(x_value, str) or not TEXT_NUMBER.fullmatch(x_value):
        raise ValueError("数値ではありません")
    return Decimal(x_value)


def readNumber(x_value: object) -> Decimal | None:
    """null は None。数値でないもの（文字列、真偽値、NaN）は受け付けない。"""
    if x_value is None:
        return None
    # 型を完全一致で比べる: bool と float（NaN、Infinity）を除くため。
    if type(x_value) not in (int, Decimal):
        raise ValueError("数値ではありません")
    return Decimal(x_value)


def isOutOfPlan(x_response: Response) -> bool:
    """契約の範囲外の文言は公式に記載がないので、鍵の無効でない 403 とみなす。

    本文に message がない 403 は、API の応答と分からないので含めない。
    """
    if x_response.status != 403:
        return False
    try:
        p_message = json.loads(x_response.body)["message"]
    except (ValueError, KeyError, TypeError):
        return False
    return isinstance(p_message, str) and INVALID_KEY_MESSAGE not in p_message
