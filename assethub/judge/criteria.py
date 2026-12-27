"""会社の買収基準（005-SPEC-21）。"""

from dataclasses import dataclass

from assethub.evaluate import figures, indicators, markdown, rules

MET = "該当"
NOT_MET = "該当しない"


@dataclass(frozen=True)
class Finding:
    """買収基準か決算の合図の1つ。basis は状態の根拠。"""

    ruleId: str
    label: str
    status: str
    basis: str
    # 未確定の下書きの内容。
    isDraft: bool = False


def judgeScale(x_evaluation):
    """#1。直近の年の税引前利益を出すだけで、判定しない。"""
    p_saved = x_evaluation.saved
    p_profit = p_saved.item(p_saved.latestYear, "income_before_tax")
    p_basis = f"{p_saved.latestYear}年度の税引前利益：{formatYen(p_profit)}"
    if p_profit.status != figures.HAS_VALUE:
        p_basis += f"（{p_profit.reason}）"
    return Finding("#1", "利益の規模", figures.NOT_JUDGED, p_basis)


def judgeStability(x_evaluation, x_rules, x_judgeRules):
    """#2。10年で見る年度に、赤字も営業利益の大きな落ち込みもないか（B-450）。

    x_rules は 004 の Rules。
    """

    def build(x_status, x_basis):
        return Finding("#2", "安定した収益力", x_status, x_basis)

    if x_evaluation.isExcluded:
        return build(figures.EXCLUDED, "対象外の業種")
    p_entries = (
        x_rules.get("B-306"),
        x_judgeRules.get("B-450"),
        x_rules.get("common.long_years"),
        x_rules.get("common.min_long_years"),
    )
    p_problems = [each for each in p_entries if isinstance(each, rules.RuleProblem)]
    if p_problems:
        p_texts = [figures.unreadableText(each) for each in p_problems]
        return build(figures.UNREADABLE_RULE, "、".join(p_texts))
    _, p_line, p_long, p_min = p_entries
    p_longYears = p_long.values["long_years"]
    p_minYears = p_min.values["min_long_years"]
    p_saved = x_evaluation.saved
    p_operating, p_netIncome = (
        readValues(p_saved, indicators.listRecentYears(p_saved, p_longYears), item)
        for item in ("operating_income", "net_income")
    )
    p_count = len(p_operating.keys() & p_netIncome.keys())
    # 下限が0でも、値のある年度がなければ判定できない。
    if p_count < max(p_minYears, 1):
        return build(figures.MISSING, f"値のある年度が{p_minYears}未満")
    p_reasons = listUnstableReasons(p_operating, p_netIncome, p_line)
    p_status = NOT_MET if p_reasons else MET
    if not p_reasons:
        p_percent = formatPercent(p_line.values["income_drop"])
        p_reasons = [
            f"赤字の年度と、営業利益が前の年から{p_percent}以上減った年度はない"
        ]
    if p_count < p_longYears:
        p_reasons = [f"{p_count}年で計算", *p_reasons]
    return build(p_status, "、".join(p_reasons))


def readValues(x_saved, x_years, x_item):
    """値のある年度だけの {年度: 値}。古い順。"""
    p_figures = {year: x_saved.item(year, x_item) for year in x_years}
    return {
        year: figure.value
        for year, figure in p_figures.items()
        if figure.status == figures.HAS_VALUE
    }


def listUnstableReasons(x_operating, x_netIncome, x_line):
    """該当しない理由。なければ空。営業利益は連続する年度の組だけを比べる。"""
    p_drop = x_line.values["income_drop"]
    p_losses = [
        f"{year}年度（{formatYen(figures.Figure(value, figures.HAS_VALUE))}）"
        for year, value in x_netIncome.items()
        if value < 0
    ]
    p_drops = []
    p_noBases = []
    with figures.exactContext():
        for year, value in x_operating.items():
            p_previous = x_operating.get(year - 1)
            if p_previous is None:
                continue
            if p_previous <= 0:
                p_noBases.append(f"{year - 1}年度")
            elif p_previous - value >= p_drop * p_previous:
                p_rate = (p_previous - value) / p_previous
                p_drops.append(f"{year}年度（{formatPercent(p_rate)}減）")
    p_groups = (
        ("赤字の年度", p_losses),
        (f"営業利益が{formatPercent(p_drop)}以上減った年度", p_drops),
        ("前の年の営業利益が0以下", p_noBases),
    )
    return [f"{title}：{'・'.join(found)}" for title, found in p_groups if found]


def formatYen(x_figure):
    return markdown.formatFigure(x_figure, figures.YEN)


def formatPercent(x_value):
    p_figure = figures.Figure(x_value, figures.HAS_VALUE)
    return markdown.formatFigure(p_figure, figures.PERCENT)
