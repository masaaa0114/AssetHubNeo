"""1社分の保存データを読み、年度ごとの項目を Figure で返す（004-SPEC-02、06、07）。"""

import sqlite3
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from assethub.data import store
from assethub.data.items import ITEMS
from assethub.evaluate import figures

NOT_LISTED = "一覧にない"
NO_FINANCIALS = "保存した財務がない"
NO_PRICES = "保存した株価がない"
YEAR_NOT_SAVED = "この年度の保存がない"
# 保存した符号を外して、大きさを使う項目。
SPENDING_ITEMS = ("capex", "dividends_paid", "share_buybacks", "interest_expense")


class CompanyFailure(Exception):
    """その会社を評価できない。reasons は理由の並び。"""

    def __init__(self, x_reasons: tuple[str, ...]) -> None:
        super().__init__("、".join(x_reasons))
        self.reasons = x_reasons


@dataclass(frozen=True)
class SavedCompany:
    company: store.Company
    # キーは年度（決算期の終了日から3か月を引いた日の西暦年）。
    years: dict[int, store.FinYear]
    # 取引日の古い順。
    prices: list[store.Price]
    latestYear: int
    latestPeriodEnd: date
    # 終値の値がある、最も新しい取引日の株価。
    latestPrice: store.Price

    def item(self, x_year: int, x_item: str) -> figures.Figure:
        """45項目の1つ。値がなければ、状態と理由と足りない項目を持つ。"""
        p_year = self.years.get(x_year)
        if p_year is None:
            return buildNoValue(
                x_item, x_year, None, figures.MISSING, YEAR_NOT_SAVED
            )
        p_result = p_year.items[x_item]
        if p_result.status != figures.HAS_VALUE:
            return buildNoValue(
                x_item,
                x_year,
                p_year.rows.period_end,
                p_result.status,
                p_result.reason,
            )
        p_value = p_result.value
        if ITEMS[x_item].kind != "flag":
            p_value = Decimal(p_value)
            if x_item in SPENDING_ITEMS:
                p_value = p_value.copy_abs()
        return figures.Figure(p_value, figures.HAS_VALUE)

    def origin(self, x_year: int, x_docId: str | None) -> tuple[str, datetime]:
        """その書類の (取得元, 取得日時)。行がなければ年度のもの。"""
        p_year = self.years[x_year]
        return next(
            (
                (row.source, row.fetched_at)
                for row in p_year.rows.rows
                if row.doc_id == x_docId
            ),
            (p_year.source, p_year.fetched_at),
        )


def buildNoValue(x_item, x_year, x_periodEnd, x_status, x_reason):
    p_gap = figures.Gap(ITEMS[x_item].label, x_year, x_periodEnd, x_status, x_reason)
    return figures.Figure(None, x_status, x_reason, gaps=(p_gap,))


def fiscalYear(x_periodEnd: date) -> int:
    """決算期の終了日から3か月を引いた日の西暦年。"""
    return x_periodEnd.year if x_periodEnd.month > 3 else x_periodEnd.year - 1


def loadCompany(
    x_conn: sqlite3.Connection, x_companies: dict[str, store.Company], x_code: str
) -> SavedCompany:
    """1社の保存データ。評価できなければ CompanyFailure。"""
    p_company = x_companies.get(x_code)
    if p_company is None:
        raise CompanyFailure((NOT_LISTED,))
    # load_years は新しい順。古い順に入れて、同じ年度は終了日が新しい方を残す。
    p_years = {
        fiscalYear(year.rows.period_end): year
        for year in reversed(store.load_years(x_conn, x_code))
    }
    p_prices = store.load_prices(x_conn, x_code)
    p_latestPrice = next(
        (price for price in reversed(p_prices) if price.close is not None), None
    )
    p_reasons = []
    if not p_years:
        p_reasons.append(NO_FINANCIALS)
    if p_latestPrice is None:
        p_reasons.append(NO_PRICES)
    if p_reasons:
        raise CompanyFailure(tuple(p_reasons))
    p_latestYear = max(p_years)
    return SavedCompany(
        p_company,
        p_years,
        p_prices,
        p_latestYear,
        p_years[p_latestYear].rows.period_end,
        p_latestPrice,
    )
