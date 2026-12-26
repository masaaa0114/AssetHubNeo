"""005: 架空の保存データを一時フォルダに作る道具。"""

from datetime import date

from tests import evaluate_builders

PERIOD_END = date(2026, 3, 31)
TRADE_DATE = date(2026, 12, 24)


def saveSectorCompany(
    x_conn, x_code, x_name, x_sector, x_hasFinancials=True, x_hasPrices=True
):
    """一覧の1社と、指定に応じて1年度分の財務と1日分の株価を保存する。"""
    evaluate_builders.saveCompany(x_conn, x_code, x_name, x_sector)
    if x_hasFinancials:
        evaluate_builders.saveYear(x_conn, x_code, PERIOD_END)
    if x_hasPrices:
        p_price = evaluate_builders.buildPrice(TRADE_DATE)
        evaluate_builders.savePrices(x_conn, x_code, [p_price])
