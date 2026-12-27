"""会社の決算の合図（005-SPEC-22）。

合図の条件は3値で、分からない条件を「当てはまらない」にしない。
"""

from dataclasses import dataclass
from decimal import Decimal

from assethub.evaluate import figures, indicators, judging, markdown, saved
from assethub.judge import criteria


@dataclass(frozen=True)
class Condition:
    """合図の条件の1つ。applies は、分からなければ None。"""

    applies: bool | None
    basis: str
    # 分からないときの、元の値の状態。
    statuses: tuple[str, ...] = ()


def judgeDebt(x_evaluation, x_rules, x_judgeRules):
    """B-704。返済年数か、負債の割合の上昇のどちらかで該当。

    x_rules は 004 の Rules。
    """

    def build(x_status, x_basis):
        return criteria.Finding("B-704", "借金", x_status, x_basis)

    if x_evaluation.isExcluded:
        return build(figures.EXCLUDED, criteria.EXCLUDED_BASIS)
    p_entries = (x_rules.get("B-306"), x_judgeRules.get("B-704"))
    p_unreadable = criteria.describeUnreadable(p_entries)
    if p_unreadable:
        return build(figures.UNREADABLE_RULE, p_unreadable)
    p_line = p_entries[1].values
    with figures.exactContext():
        p_conditions = (
            checkRepaymentYears(x_evaluation.saved, p_line),
            checkDebtRatio(x_evaluation.saved, p_line),
        )
    p_basis = "、".join(each.basis for each in p_conditions)
    if any(each.applies for each in p_conditions):
        return build(criteria.MET, p_basis)
    p_unknown = [each for each in p_conditions if each.applies is None]
    if p_unknown:
        p_statuses = {status for each in p_unknown for status in each.statuses}
        p_status = criteria.decideUnknownStatus(p_statuses)
        return build(p_status, f"分からない条件がある。{p_basis}")
    return build(criteria.NOT_MET, p_basis)


def checkRepaymentYears(x_saved, x_line):
    """直近の年の返済年数が線を超えるか。"""
    p_year = x_saved.latestYear
    p_limit = x_line["repay_years_over"]
    p_debt = saved.longTermDebt(x_saved, p_year)
    p_income = x_saved.item(p_year, "net_income")
    # 借金がなければ、当期純利益を問わず0年。
    if p_debt.status == figures.HAS_VALUE and p_debt.value == 0:
        p_years = figures.Figure(Decimal(0), figures.HAS_VALUE)
    elif p_debt.status == p_income.status == figures.HAS_VALUE and p_income.value <= 0:
        p_basis = (
            f"返済年数：{p_limit}年を超える"
            "（長期の有利子負債があり、当期純利益が0以下）"
        )
        return Condition(True, p_basis)
    else:
        p_years = judging.repaymentYears(x_saved, p_year)
    p_basis = f"返済年数：{markdown.formatFigure(p_years, figures.YEARS)}"
    if p_years.status != figures.HAS_VALUE:
        return Condition(None, p_basis, (p_years.status,))
    return Condition(p_years.value > p_limit, p_basis)


def checkDebtRatio(x_saved, x_line):
    """直近の年の負債の割合が線を超え、かつ続けて上昇しているか。"""
    p_limit = x_line["debt_ratio_over"]
    p_years = indicators.listRecentYears(x_saved, x_line["rising_times"] + 1)
    p_ratios = {year: indicators.adjustedDebtRatio(x_saved, year) for year in p_years}
    # 分母が0以下で負債がある年度は、値がないまま線を超えると数える。
    p_overYears = {
        year
        for year, ratio in p_ratios.items()
        if ratio.status == figures.UNCOMPUTABLE
        and x_saved.item(year, "total_liabilities").value > 0
    }
    p_basis = formatDebtRatios(p_ratios, p_overYears, p_limit)

    p_latest = p_ratios[x_saved.latestYear]
    p_isOver = None
    if x_saved.latestYear in p_overYears:
        p_isOver = True
    elif p_latest.status == figures.HAS_VALUE:
        p_isOver = p_latest.value > p_limit
    if p_isOver is False:
        return Condition(False, p_basis)

    # 割合を出せない年度があれば、上昇は分からない。
    p_statuses = tuple(
        ratio.status for ratio in p_ratios.values() if ratio.status != figures.HAS_VALUE
    )
    if p_statuses:
        return Condition(None, p_basis, p_statuses)
    p_isRising = all(
        p_ratios[year].value > p_ratios[year - 1].value for year in p_years[1:]
    )
    return Condition(p_isRising, p_basis)


def formatDebtRatios(x_ratios, x_overYears, x_limit):
    """負債の割合の根拠。x_overYears は、値がないまま線を超える年度。"""
    p_texts = [
        f"{year}年度 "
        + (
            f"{x_limit}を超える"
            if year in x_overYears
            else markdown.formatFigure(ratio, figures.PERCENT)
        )
        for year, ratio in x_ratios.items()
    ]
    return f"負債の割合：{'・'.join(p_texts)}"
