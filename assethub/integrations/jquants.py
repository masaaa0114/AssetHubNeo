"""J-Quants API V2 の取得。

上場企業の一覧と日次の株価（002-SPEC-29）、決算の要約と信用残高（006-SPEC-02〜04）。
"""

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
NUMBER_TEXT = re.compile(r"-?[0-9]+(\.[0-9]+)?")


class OutOfPlan(Exception):
    """プランの範囲外。何度呼んでも同じなので、再試行しない。"""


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
    # 調整後の高値と安値（006-SPEC-02）。
    adj_high: Decimal | None = None
    adj_low: Decimal | None = None
    # その日の実際の売買高（分割をそろえない）。
    volume: Decimal | None = None


# 決算の要約から残す数字。応答の項目の名前のまま使う（FNP と NxFNp は公式の綴り）。
STATEMENT_NUMBERS = (
    "Sales",
    "OP",
    "OdP",
    "NP",
    "EPS",
    "DivAnn",
    "FSales",
    "FOP",
    "FOdP",
    "FNP",
    "FEPS",
    "FDivAnn",
    "NxFSales",
    "NxFOP",
    "NxFOdP",
    "NxFNp",
    "NxFEPS",
    "NxFDivAnn",
    "FSales2Q",
    "FOP2Q",
    "FOdP2Q",
    "FNP2Q",
    "FEPS2Q",
    "NxFSales2Q",
    "NxFOP2Q",
    "NxFOdP2Q",
    "NxFNp2Q",
    "NxFEPS2Q",
)


@dataclass(frozen=True)
class StatementRow:
    """開示1件。numbers は値のある項目だけ（四半期の数字は期首からの累計）。"""

    disc_no: str
    disc_date: date
    disc_time: str
    doc_type: str
    # 1Q、2Q、3Q、FY など。
    period_type: str
    period_end: date | None
    fy_end: date | None
    next_fy_end: date | None
    numbers: dict[str, Decimal]


@dataclass(frozen=True)
class MarginRow:
    """1つの申込日の信用取引の残高（株数）。std は制度信用。"""

    margin_date: date
    std_long: Decimal | None
    std_short: Decimal | None
    # 一般信用と、制度と一般の合計。前に保存した行にはない。
    neg_long: Decimal | None = None
    neg_short: Decimal | None = None
    total_long: Decimal | None = None
    total_short: Decimal | None = None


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
    """1社の決算短信と予想の修正の要約と、生の応答。"""
    p_parse = partial(parseStatement, x_code=x_code)
    return fetchAll(x_client, x_key, "/fins/summary", {"code": x_code}, p_parse)


def fetch_margins(
    x_client: HttpClient, x_key: str, x_code: str
) -> tuple[list[MarginRow], list[bytes]]:
    """1社の信用取引残高と、生の応答。プランの範囲外は、すぐに失敗にする。"""
    p_parse = partial(parseMargin, x_code=x_code)
    try:
        return fetchAll(
            x_client,
            x_key,
            "/markets/margin-interest",
            {"code": x_code},
            p_parse,
            x_isOptional=True,
        )
    except OutOfPlan:
        raise FetchError(OUT_OF_PLAN_REASON) from None


def fetchAll[T](
    x_client: HttpClient,
    x_key: str,
    x_path: str,
    x_params: dict[str, str],
    x_parse: Callable[[dict], T | None],
    x_isOptional: bool = False,
) -> tuple[list[T], list[bytes]]:
    """続きがなくなるまで取る。x_parse が None を返した行は使わない。

    x_isOptional なら、プランの範囲外のときに OutOfPlan を出す。
    """
    p_rows = []
    p_bodies = []
    p_params = dict(x_params)
    while True:
        p_url = BASE_URL + x_path
        if p_params:
            p_url += "?" + urlencode(p_params)
        p_pageRows, p_nextKey, p_body = fetchPage(
            x_client, p_url, x_key, x_parse, x_isOptional
        )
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
    x_isOptional: bool,
) -> tuple[list[T], str | None, bytes]:
    """1頁の行、続きの鍵、生の応答。読み取りの失敗も再試行する。"""
    p_pages = []

    def checkResponse(x_response: Response) -> None:
        if 200 <= x_response.status < 300:
            p_pages.append(parsePage(x_response.body, x_parse))
        elif isOutOfPlan(x_response):
            if x_isOptional:
                raise OutOfPlan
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
        readNumber(x_record.get("AdjH")),
        readNumber(x_record.get("AdjL")),
        readNumber(x_record.get("Vo")),
    )


def parseStatement(x_record: dict, x_code: str) -> StatementRow | None:
    if x_record["Code"] != f"{x_code}0":
        return None
    p_numbers = {key: readText(x_record.get(key)) for key in STATEMENT_NUMBERS}
    return StatementRow(
        str(x_record["DiscNo"]),
        date.fromisoformat(x_record["DiscDate"]),
        x_record.get("DiscTime") or "",
        x_record["DocType"],
        x_record["CurPerType"],
        readDate(x_record.get("CurPerEn")),
        readDate(x_record.get("CurFYEn")),
        readDate(x_record.get("NxtFYEn")),
        {key: value for key, value in p_numbers.items() if value is not None},
    )


def parseMargin(x_record: dict, x_code: str) -> MarginRow | None:
    if x_record["Code"] != f"{x_code}0":
        return None
    return MarginRow(
        date.fromisoformat(x_record["Date"]),
        readText(x_record["LongStdVol"]),
        readText(x_record["ShrtStdVol"]),
        readText(x_record.get("LongNegVol")),
        readText(x_record.get("ShrtNegVol")),
        readText(x_record.get("LongVol")),
        readText(x_record.get("ShrtVol")),
    )


def readDate(x_value: str | None) -> date | None:
    return date.fromisoformat(x_value) if x_value else None


def readText(x_value: object) -> Decimal | None:
    """文字か数値で書かれた数。空の文字と null は None。

    決算の要約の数字は文字で返る。数でない文字は受け付けない。
    """
    if not isinstance(x_value, str):
        return readNumber(x_value)
    if not x_value.strip():
        return None
    p_number = Decimal(x_value) if NUMBER_TEXT.fullmatch(x_value) else None
    if p_number is None:
        raise ValueError("数値ではありません")
    return p_number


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
