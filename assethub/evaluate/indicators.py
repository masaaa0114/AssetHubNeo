"""年度ごとの比率の式（004-SPEC-10、20、21）。judging などもこの式を使う。

計算は figures.exactContext の中で呼ぶ。
"""

from operator import add

from assethub.evaluate import figures, saved


def itemRatio(
    x_saved: saved.SavedCompany, x_year: int, x_top: str, x_bottom: str
) -> figures.Figure:
    """項目 x_top ÷ 項目 x_bottom。"""
    return figures.ratio(
        x_saved.item(x_year, x_top), x_saved.item(x_year, x_bottom), x_year
    )


def grossMargin(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return itemRatio(x_saved, x_year, "gross_profit", "net_sales")


def operatingMargin(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return itemRatio(x_saved, x_year, "operating_income", "net_sales")


def netMargin(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    return itemRatio(x_saved, x_year, "net_income", "net_sales")


def returnOnEquity(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """分母はその年度末の自己資本。"""
    return itemRatio(x_saved, x_year, "net_income", "equity")


def freeCashFlow(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """営業CF＋投資CF（投資CF は符号つき）。"""
    return figures.combine(
        add,
        x_saved.item(x_year, "operating_cf"),
        x_saved.item(x_year, "investing_cf"),
    )


def cashConversion(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """営業CF÷当期純利益。"""
    return itemRatio(x_saved, x_year, "operating_cf", "net_income")


def adjustedDebtRatio(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """負債合計÷（純資産合計＋自己株式の額の大きさ）。BS-10 の値。"""
    p_capital = figures.combine(
        lambda x_netAssets, x_treasury: x_netAssets + abs(x_treasury),
        x_saved.item(x_year, "net_assets"),
        x_saved.item(x_year, "treasury_shares"),
    )
    return figures.ratio(x_saved.item(x_year, "total_liabilities"), p_capital, x_year)
