"""会社の買収基準（005-SPEC-21）。"""

from dataclasses import dataclass
from decimal import Decimal

from assethub.evaluate import figures, indicators, judging, markdown, rules
from assethub.judge import qualitative

MET = "該当"
NOT_MET = "該当しない"
AWAITING = "確定待ち"
EXCLUDED_BASIS = "対象外の業種"

# 確定したフィルターで決める基準が、該当になる判定。
MET_GRADES = ("◎", "○")


@dataclass(frozen=True)
class Finding:
    """買収基準か決算の合図の1つ。basis は状態の根拠。"""

    ruleId: str
    label: str
    status: str
    basis: str
    # 未確定の下書きの内容。
    isDraft: bool = False


def judgeCriteria(x_evaluation, x_assessment, x_rules, x_judgeRules):
    """番号の順の6つ。

    x_assessment は定性評価（なければ None）。confirmed は検査に通ったもの。
    """
    p_confirmed = None if x_assessment is None else x_assessment.confirmed
    return (
        judgeScale(x_evaluation),
        judgeStability(x_evaluation, x_rules, x_judgeRules),
        judgeLowDebt(x_evaluation, x_judgeRules),
        judgeFilter("#4", "経営陣", "フィルター③", "management", p_confirmed),
        judgeFilter("#5", "シンプルな事業", "フィルター①", "business", p_confirmed),
        judgePrice(x_evaluation),
    )


def countMet(x_findings):
    """「〇/6 該当」の〇。判定しない #1 は数に入らない。"""
    return sum(each.status == MET for each in x_findings)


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
        return build(figures.EXCLUDED, EXCLUDED_BASIS)
    p_entries = (
        x_rules.get("B-306"),
        x_judgeRules.get("B-450"),
        x_rules.get("common.long_years"),
        x_rules.get("common.min_long_years"),
    )
    p_unreadable = describeUnreadable(p_entries)
    if p_unreadable:
        return build(figures.UNREADABLE_RULE, p_unreadable)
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


def describeUnreadable(x_entries):
    """読めないルールを並べた文。全部読めれば空。"""
    return "、".join(
        figures.unreadableText(each)
        for each in x_entries
        if isinstance(each, rules.RuleProblem)
    )


def judgeLowDebt(x_evaluation, x_judgeRules):
    """#3。B-451 の項目がすべて ○ か。×か△があれば、分からない項目があっても決まる。"""

    def build(x_status, x_basis):
        return Finding("#3", "借金をほとんど使わずに高い ROE", x_status, x_basis)

    if x_evaluation.isExcluded:
        return build(figures.EXCLUDED, EXCLUDED_BASIS)
    p_entry = x_judgeRules.get("B-451")
    if isinstance(p_entry, rules.RuleProblem):
        return build(figures.UNREADABLE_RULE, figures.unreadableText(p_entry))
    p_byId = {each.rule_id: each for each in x_evaluation.judgements}
    p_items = [p_byId[name] for name in p_entry.names]
    p_failed = [
        f"{each.rule_id}（{each.mark}）"
        for each in p_items
        if each.mark not in (None, judging.PASSED)
    ]
    if p_failed:
        return build(NOT_MET, f"○でない項目：{'・'.join(p_failed)}")
    p_unknown = [each for each in p_items if each.mark is None]
    if p_unknown:
        return build(*describeUnknown(p_unknown))
    return build(MET, f"{'、'.join(p_entry.names)} がすべて○")


def describeUnknown(x_judgements):
    """印のない項目があって決まらない基準の (状態, 根拠)。"""
    p_statuses = {each.status for each in x_judgements}
    if figures.UNREADABLE_RULE in p_statuses:
        p_reasons = figures.joinUnique(each.reasons for each in x_judgements)
        return figures.UNREADABLE_RULE, "、".join(p_reasons)
    p_texts = [f"{each.rule_id}（{each.status}）" for each in x_judgements]
    return decideUnknownStatus(p_statuses), f"分からない項目：{'・'.join(p_texts)}"


def decideUnknownStatus(x_statuses):
    """分からない値の状態の集まりから、基準と合図の状態を決める。"""
    # 「値が未定」などは「データ不足」にまとめる（005 spec の3値の扱い）。
    p_isReview = x_statuses == {figures.NEEDS_REVIEW}
    return figures.NEEDS_REVIEW if p_isReview else figures.MISSING


def judgeFilter(x_ruleId, x_label, x_filterName, x_field, x_confirmed):
    """#4、#5。確定したフィルターが ◎ か ○ なら該当。"""
    if x_confirmed is None:
        return Finding(x_ruleId, x_label, AWAITING, "確定した定性評価がない")
    p_grade = qualitative.findValue(x_confirmed, f"filters.{x_field}.grade")
    p_status = MET if p_grade in MET_GRADES else NOT_MET
    return Finding(x_ruleId, x_label, p_status, f"確定した{x_filterName}：{p_grade}")


def judgePrice(x_evaluation):
    """#6。3つの価格が出れば該当。出ない理由を問わず、出なければ該当しない。"""
    p_valuation = x_evaluation.valuation
    p_prices = (
        ("適正価格", p_valuation.fair),
        ("打診買い価格", p_valuation.tentative),
        ("本命価格", p_valuation.main),
    )
    # 3つの価格は、一緒に出るか、同じ理由で一緒に出ないかのどちらか。
    p_fair = p_valuation.fair
    if p_fair.status == figures.HAS_VALUE:
        p_status = MET
        p_basis = "、".join(
            f"{name}：{markdown.formatFigure(price, figures.VALUE_PER_SHARE)}"
            for name, price in p_prices
        )
    else:
        p_status = NOT_MET
        p_basis = f"3つの価格を出せない：{p_fair.status}"
        if p_fair.reason:
            p_basis += f"（{p_fair.reason}）"
    return Finding("#6", "価格", p_status, p_basis)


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
    # ルールの値は、小数点なしで書かれると整数になる。
    p_figure = figures.Figure(Decimal(x_value), figures.HAS_VALUE)
    return markdown.formatFigure(p_figure, figures.PERCENT)
