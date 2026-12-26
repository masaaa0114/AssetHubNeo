"""1社分の結果の形と、判定・項目6の数字・価格をまとめて計算する入口。

004-SPEC-13、20、29、34。
"""

from dataclasses import dataclass

from assethub.evaluate import (
    figures,
    indicators,
    judging,
    rules,
    saved,
    shares,
    valuation,
)

# 付記B に出す、行から取る値。
DERIVED_VALUES = (
    ("有利子負債", saved.totalDebt),
    ("長期の有利子負債", saved.longTermDebt),
    ("棚卸資産", saved.inventories),
    ("支払利息", saved.interestExpense),
)


@dataclass(frozen=True)
class Evaluation:
    """1社分の結果。"""

    saved: saved.SavedCompany
    judgements: tuple[judging.Judgement, ...]
    total: judging.TotalResult
    indicators: indicators.Indicators
    valuation: valuation.Valuation
    isExcluded: bool
    # 保存がある年度のうち直近の長い年数分。古い順。
    usedYears: tuple[int, ...]
    derivedValues: tuple[figures.Series, ...]
    yearEnds: tuple[shares.YearEnd, ...]
    splits: tuple[shares.Split, ...]


def evaluateCompany(
    x_saved: saved.SavedCompany,
    x_rules: rules.Rules,
    x_peerMedians: dict[int, judging.PeerMedian] | str | None,
) -> Evaluation:
    """x_peerMedians は judging.judgeCompany と同じ。"""
    with figures.exactContext():
        p_judgements = judging.judgeCompany(x_saved, x_rules, x_peerMedians)
        p_stop = judging.findStop(x_saved, x_rules)
        p_usedYears = listUsedYears(x_saved, x_rules)
        return Evaluation(
            saved=x_saved,
            judgements=p_judgements,
            total=judging.judgeTotal(p_judgements, x_rules),
            indicators=indicators.buildIndicators(x_saved, x_rules),
            valuation=valuation.valueCompany(x_saved, x_rules),
            isExcluded=p_stop is not None and p_stop[0] == figures.EXCLUDED,
            usedYears=p_usedYears,
            derivedValues=buildDerivedValues(x_saved, p_usedYears),
            yearEnds=tuple(shares.listYearEnds(x_saved, p_usedYears)),
            splits=tuple(shares.listSplits(x_saved)),
        )


def buildDerivedValues(
    x_saved: saved.SavedCompany, x_years: tuple[int, ...]
) -> tuple[figures.Series, ...]:
    """DERIVED_VALUES の順の、年度ごとの値。"""
    return tuple(
        figures.Series(
            label,
            figures.YEN,
            tuple((year, calculate(x_saved, year)) for year in x_years),
        )
        for label, calculate in DERIVED_VALUES
    )


def listUsedYears(x_saved: saved.SavedCompany, x_rules: rules.Rules) -> tuple[int, ...]:
    """長い年数のルールを読めなければ、保存がある年度の全部。"""
    p_longYears = x_rules.get("common.long_years")
    p_years = sorted(x_saved.years)
    if isinstance(p_longYears, rules.RuleProblem):
        return tuple(p_years)
    p_recent = indicators.listRecentYears(x_saved, p_longYears.values["long_years"])
    return tuple(year for year in p_years if year in p_recent)
