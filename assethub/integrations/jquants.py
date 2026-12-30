"""J-Quants API V2 の上場企業の一覧と日次の株価の取得（002-SPEC-29）。"""

import json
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
            raise FetchError(OUT_OF_PLAN_REASON)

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
