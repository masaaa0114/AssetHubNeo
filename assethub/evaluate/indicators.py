"""年度ごとの比率の式と、項目5・6の数字（004-SPEC-04、08、10、20、21、29）。

比率の式は judging などもこれを使う。計算は figures.exactContext の中で呼ぶ。
"""

from dataclasses import dataclass, replace
from operator import add, sub

from assethub.evaluate import figures, rules, saved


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


def returnOnAssets(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """分母はその年度末の資産合計。"""
    return itemRatio(x_saved, x_year, "net_income", "total_assets")


def freeCashFlow(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """営業CF＋投資CF（投資CF は符号つき）。"""
    return figures.combine(
        add,
        x_saved.item(x_year, "operating_cf"),
        x_saved.item(x_year, "investing_cf"),
    )


def retainedProfit(x_saved: saved.SavedCompany, x_year: int) -> figures.Figure:
    """内部留保（当期純利益−配当）。"""
    return figures.combine(
        sub,
        x_saved.item(x_year, "net_income"),
        x_saved.item(x_year, "dividends_paid"),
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


@dataclass(frozen=True)
class Indicators:
    """項目5・6の数字（plan §1.3.1）。Series は直近の年数分の推移。"""

    grossMargins: figures.Series
    operatingMargins: figures.Series
    returnsOnEquity: figures.Series
    freeCashFlows: figures.Series
    cashConversions: figures.Series
    capex: figures.Series
    shareBuybacks: figures.Series
    dividendsPaid: figures.Series
    goodwill: figures.Series
    averageReturnOnEquity: figures.Figure
    lowestReturnOnEquity: figures.Figure
    # ここから下は直近の年の値。
    debtToOperatingIncome: figures.Figure
    debtToFreeCashFlow: figures.Figure
    ownerEarnings: figures.Figure
    latestGrossMargin: figures.Figure
    latestOperatingMargin: figures.Figure
    latestReturnOnEquity: figures.Figure


def buildIndicators(x_saved: saved.SavedCompany, x_rules: rules.Rules) -> Indicators:
    p_latest = x_saved.latestYear
    p_judgeYears = x_rules.get("common.judge_years")

    def buildRecentSeries(x_label, x_unit, x_function):
        return buildSeries(x_saved, p_judgeYears, x_label, x_unit, x_function)

    def buildItemSeries(x_label, x_item):
        return buildRecentSeries(
            x_label,
            figures.YEN,
            lambda x_company, x_year: x_company.item(x_year, x_item),
        )

    p_average, p_lowest = summarizeReturnOnEquity(x_saved, x_rules)
    p_debt = saved.totalDebt(x_saved, p_latest)
    return Indicators(
        grossMargins=buildRecentSeries("粗利率", figures.PERCENT, grossMargin),
        operatingMargins=buildRecentSeries(
            "営業利益率", figures.PERCENT, operatingMargin
        ),
        returnsOnEquity=buildRecentSeries("ROE", figures.PERCENT, returnOnEquity),
        freeCashFlows=buildRecentSeries("FCF", figures.YEN, freeCashFlow),
        cashConversions=buildRecentSeries(
            "営業CF÷当期純利益", figures.TIMES, cashConversion
        ),
        capex=buildItemSeries("設備投資", "capex"),
        shareBuybacks=buildItemSeries("自己株式の取得", "share_buybacks"),
        dividendsPaid=buildItemSeries("配当", "dividends_paid"),
        goodwill=buildItemSeries("のれん", "goodwill"),
        averageReturnOnEquity=p_average,
        lowestReturnOnEquity=p_lowest,
        debtToOperatingIncome=figures.ratio(
            p_debt, x_saved.item(p_latest, "operating_income"), p_latest
        ),
        debtToFreeCashFlow=figures.ratio(
            p_debt, freeCashFlow(x_saved, p_latest), p_latest
        ),
        # オーナー収益は当期純利益（004-SPEC-15）。
        ownerEarnings=x_saved.item(p_latest, "net_income"),
        latestGrossMargin=grossMargin(x_saved, p_latest),
        latestOperatingMargin=operatingMargin(x_saved, p_latest),
        latestReturnOnEquity=returnOnEquity(x_saved, p_latest),
    )


def buildSeries(
    x_saved: saved.SavedCompany,
    x_judgeYears: rules.RuleValues | rules.RuleProblem,
    x_label: str,
    x_unit: str,
    x_function,
    x_key: str = "judge_years",
) -> figures.Series:
    """直近の年数分の推移。x_judgeYears は common の x_key のルール。"""
    if isinstance(x_judgeYears, rules.RuleProblem):
        p_problem = figures.unreadableText(x_judgeYears)
        return figures.Series(x_label, x_unit, (), p_problem)
    p_years = listRecentYears(x_saved, x_judgeYears.values[x_key])
    p_points = tuple((year, x_function(x_saved, year)) for year in p_years)
    return figures.Series(x_label, x_unit, p_points)


def listRecentYears(x_saved: saved.SavedCompany, x_count: int) -> range:
    """直近の年度までの x_count 年度。保存がない年度も含む。"""
    return range(x_saved.latestYear - x_count + 1, x_saved.latestYear + 1)


def summarizeReturnOnEquity(
    x_saved: saved.SavedCompany, x_rules: rules.Rules
) -> tuple[figures.Figure, figures.Figure]:
    """ROE の長い年数の (平均, 最低)。値のない年度と分母が0以下の年度を除く。"""
    p_entries = [
        x_rules.get(f"common.{key}") for key in ("long_years", "min_long_years")
    ]
    for entry in p_entries:
        if isinstance(entry, rules.RuleProblem):
            p_unreadable = figures.Figure(
                None, figures.UNREADABLE_RULE, figures.unreadableText(entry)
            )
            return p_unreadable, p_unreadable
    p_longYears = p_entries[0].values["long_years"]
    p_minYears = p_entries[1].values["min_long_years"]
    p_returns = {
        year: returnOnEquity(x_saved, year)
        for year in listRecentYears(x_saved, p_longYears)
    }
    p_used = [
        figure for figure in p_returns.values() if figure.status == figures.HAS_VALUE
    ]
    p_excludedNotes = tuple(
        f"{year}年度は分母が0以下で除いた"
        for year, figure in p_returns.items()
        if figure.status == figures.UNCOMPUTABLE
    )
    # 下限が0でも、値のある年度がなければ平均は出せない。
    if len(p_used) < max(p_minYears, 1):
        p_missing = figures.Figure(
            None,
            figures.MISSING,
            f"値のある年度が{p_minYears}未満",
            figures.joinUnique(figure.gaps for figure in p_returns.values()),
            p_excludedNotes,
        )
        return p_missing, p_missing
    p_notes = p_excludedNotes
    if len(p_used) < p_longYears:
        p_notes = (f"{len(p_used)}年で計算", *p_excludedNotes)
    p_average = replace(figures.average(p_used), notes=p_notes)
    p_lowest = replace(min(p_used, key=lambda x_figure: x_figure.value), notes=p_notes)
    return p_average, p_lowest
