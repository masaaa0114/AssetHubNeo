"""会社の区分と理由、優れている点と劣っている点、業種の結論。

005-SPEC-19、005-SPEC-20、005-SPEC-23、005-SPEC-27、005-SPEC-28。
"""

from dataclasses import dataclass

from assethub.evaluate import (
    company_report,
    comparison,
    figures,
    judging,
    markdown,
    rules,
    valuation,
)
from assethub.judge import criteria, qualitative

TARGET = "投資対象"
WAITING = "価格待ち"
REJECTED = "見送り"
UNDETERMINABLE = "判定できない"
UNREADABLE_ASSESSMENT = "定性評価ファイルを読めない"

# これが読めなければ、全社の区分を出さない。
VERDICT_RULE_IDS = ("C-201", "C-203", rules.COMPARISON_FILE)
# B-310 の数に入らない項目（数字を出すだけか、○×を付けない）。
UNGRADED_IDS = frozenset(
    [each.rule_id for each in judging.SHOWN_RULES]
    + [each.rule_id for each in judging.LONG_RULES if not each.isGraded]
)
# 理由に出すフィルター。(①②③の記号, 定性評価の欄)。
FILTERS = (("①", "business"), ("②", "moat"), ("③", "management"))
UNMET_GRADES = ("△", "×", "？")
# 価格が「引っかかった項目」になる価格の区分。
CAUGHT_ZONES = ("ウォッチ", valuation.ABOVE_FAIR_ZONE[0])
# 「引っかかった項目」になる B-310 の結果（安全の×があれば、結果によらず入れる）。
PROBLEM_TOTALS = (judging.NOT_MET, judging.UNDETERMINABLE)
DRAFT_MARK = "未確定の下書き"
# 列の上位側の向き。
BETTER_BY_LABEL = {each.label: each.better for each in comparison.COLUMN_RULES}


@dataclass(frozen=True)
class Provisional:
    """確定がない会社の仮の結果。理由は、出せないときのもの。"""

    # B-310 の結果。
    total: str
    totalReason: str
    # 価格の区分。出せなければ状態。
    zone: str
    zoneReason: str


@dataclass(frozen=True)
class Verdict:
    # 区分。区分のルールを読めなければ None で、reason にその文。
    kind: str | None
    # 確定した5段階評価。
    rating: str | None
    # B-310 を満たさないので、ほかの評価として扱うときの評価。
    treatedAs: str | None
    # 「価格待ち」で対象になる価格（切り捨てる前の打診買い価格）。
    targetPrice: figures.Figure | None
    provisional: Provisional | None
    # 5段階評価か、「判定できない」の理由（spec §3「区分の理由」の1番目）。
    reason: str


def decideVerdict(x_evaluation, x_assessment, x_judgeRules):
    """x_assessment は定性評価（なければ None）。confirmed は検査に通ったもの。"""
    p_confirmed = None if x_assessment is None else x_assessment.confirmed
    p_rating = None
    p_provisional = None
    if p_confirmed is None:
        p_provisional = buildProvisional(x_evaluation)
    else:
        p_rating = qualitative.findValue(p_confirmed, "rating")

    def build(x_kind, x_reason, x_treatedAs=None, x_targetPrice=None):
        return Verdict(
            x_kind, p_rating, x_treatedAs, x_targetPrice, p_provisional, x_reason
        )

    p_unreadable = describeUnreadableRules(x_judgeRules)
    if p_unreadable:
        return build(None, p_unreadable)
    if p_rating is None:
        return build(UNDETERMINABLE, criteria.AWAITING)

    p_investable, p_rejected, _ = listVerdictRules(x_judgeRules)
    p_ratingText = f"5段階評価：{p_rating}"
    if p_rating in p_rejected.names:
        return build(REJECTED, p_ratingText)
    if p_rating not in p_investable.names:
        return build(
            UNDETERMINABLE,
            f"{figures.UNREADABLE_RULE}（context/{rules.PARAMS_FILE}、C-201・C-203）："
            f"{p_ratingText}がどちらにもない",
        )
    p_total = x_evaluation.total.status
    if p_total == judging.NOT_MET:
        p_treatedAs = p_investable.values["unmet_total_as"]
        p_reason = f"{p_ratingText}を {p_treatedAs} として扱う（B-310：{p_total}）"
        return build(REJECTED, p_reason, x_treatedAs=p_treatedAs)
    if p_total != judging.MET:
        return build(UNDETERMINABLE, describeTotal(x_evaluation))
    p_price = x_evaluation.valuation.tentative
    if p_price.status != figures.HAS_VALUE:
        return build(UNDETERMINABLE, f"打診買い価格：{describeFigure(p_price)}")
    # 株価は、切り捨てる前の打診買い価格と比べる（004-SPEC-20）。
    if x_evaluation.saved.latestPrice.close <= p_price.value:
        return build(TARGET, p_ratingText)
    return build(WAITING, p_ratingText, x_targetPrice=p_price)


def decideWithoutData(x_judgeRules):
    """保存した財務か株価がない会社の区分。評価も仮の結果もない。"""
    p_unreadable = describeUnreadableRules(x_judgeRules)
    if p_unreadable:
        return Verdict(None, None, None, None, None, p_unreadable)
    return Verdict(UNDETERMINABLE, None, None, None, None, figures.MISSING)


def decideUnreadableAssessment(x_judgeRules):
    """定性評価ファイルを読めない会社の区分。評価も仮の結果もない。"""
    p_unreadable = describeUnreadableRules(x_judgeRules)
    if p_unreadable:
        return Verdict(None, None, None, None, None, p_unreadable)
    return Verdict(UNDETERMINABLE, None, None, None, None, UNREADABLE_ASSESSMENT)


def listVerdictRules(x_judgeRules):
    """VERDICT_RULE_IDS の順のルール。"""
    return [x_judgeRules.get(ruleId) for ruleId in VERDICT_RULE_IDS]


def describeUnreadableRules(x_judgeRules):
    """区分を出せないルールの読み取りの失敗。全部読めれば空。"""
    return criteria.describeUnreadable(listVerdictRules(x_judgeRules))


@dataclass(frozen=True)
class Explanation:
    """区分の理由。spec §3「区分の理由」の順。"""

    reasons: tuple[str, ...]
    # 「見送り」の引っかかった項目。ほかの区分では空。
    caught: tuple[str, ...]


def explainVerdict(x_evaluation, x_assessment, x_verdict, x_criteria, x_signals):
    """x_criteria と x_signals は Finding の並び。区分は変えない。

    x_assessment は定性評価（なければ None）。confirmed は検査に通ったもの。
    """
    p_price = describePrice(x_evaluation, x_verdict)
    p_totalResult = describeTotalResult(x_evaluation)
    p_reasons = (
        x_verdict.reason,
        p_totalResult,
        p_price,
        *listUnmetFilters(x_assessment),
        *(
            f"買収基準 {describeFinding(each)}"
            for each in x_criteria
            if each.status == criteria.NOT_MET
        ),
        *(
            f"決算の合図 {describeFinding(each)}"
            for each in x_signals
            if each.status == criteria.MET
        ),
    )
    p_caught = ()
    if x_verdict.kind == REJECTED:
        p_uncaught = []
        if x_evaluation.valuation.zone not in CAUGHT_ZONES:
            p_uncaught.append(p_price)
        if not hasTotalProblem(x_evaluation.total):
            p_uncaught.append(p_totalResult)
        p_caught = tuple(each for each in p_reasons if each not in p_uncaught)
    return Explanation(p_reasons, p_caught)


def hasTotalProblem(x_total):
    """B-310 の結果が、引っかかった項目になるか。"""
    return x_total.status in PROBLEM_TOTALS or bool(x_total.failedSafety)


def describeTotalResult(x_evaluation):
    """B-310 の結果と、×の「安全」の項目。"""
    p_total = x_evaluation.total
    p_text = f"B-310：{p_total.status}"
    if not p_total.failedSafety:
        return p_text
    p_labels = {each.rule_id: each.label for each in x_evaluation.judgements}
    p_failed = "・".join(f"{each} {p_labels[each]}" for each in p_total.failedSafety)
    return f"{p_text}、安全の×：{p_failed}"


def describePrice(x_evaluation, x_verdict):
    """株価と打診買い価格。"""
    p_close = company_report.formatSaved(
        x_evaluation.saved.latestPrice.close, figures.PRICE
    )
    p_tentative = x_evaluation.valuation.tentative
    if p_tentative.status == figures.HAS_VALUE:
        p_value = markdown.formatFigure(p_tentative, figures.VALUE_PER_SHARE)
    else:
        p_value = describeFigure(p_tentative)
    p_label = "打診買い価格"
    if x_verdict.kind == WAITING:
        p_label = "対象になる価格（打診買い価格）"
    return f"株価：{p_close}、{p_label}：{p_value}"


def listUnmetFilters(x_assessment):
    """確定した △、×、？ のフィルター。下書きは使わない。"""
    if x_assessment is None or x_assessment.confirmed is None:
        return []
    p_grades = (
        (mark, qualitative.findValue(x_assessment.confirmed, f"filters.{name}.grade"))
        for mark, name in FILTERS
    )
    return [
        f"フィルター{mark}：{grade}"
        for mark, grade in p_grades
        if grade in UNMET_GRADES
    ]


def describeFinding(x_finding):
    p_text = (
        f"{x_finding.ruleId} {x_finding.label}：{x_finding.status}（{x_finding.basis}）"
    )
    if x_finding.isDraft:
        p_text += f"（{DRAFT_MARK}）"
    return p_text


@dataclass(frozen=True)
class ComparedItem:
    """優れている点か劣っている点の1つ。"""

    label: str
    unit: str
    value: figures.Figure
    rank: int
    median: figures.Figure
    difference: figures.Figure


@dataclass(frozen=True)
class Standing:
    """同じ業種の中の位置。"""

    strengths: tuple[ComparedItem, ...]
    concerns: tuple[ComparedItem, ...]
    # 2つの欄に出す、比べられない理由と順位を出さない理由。
    notes: tuple[str, ...]


def describeStanding(x_code, x_comparisons):
    """x_comparisons は業種ごとの SectorComparison。"""
    p_comparison = next(
        (each for each in x_comparisons if x_code in each.included), None
    )
    # 同じ業種の指定がない会社と対象外の会社は、どの比較にも入らない。
    if p_comparison is None:
        return Standing((), (), (comparison.NOTHING_TO_COMPARE,))
    p_strengths = []
    p_concerns = []
    for column in p_comparison.columns:
        # 値のない項目と、順位を出さない項目は入れない。
        if x_code not in column.ranks:
            continue
        p_item = ComparedItem(
            column.label,
            column.unit,
            column.values[x_code],
            column.ranks[x_code],
            column.median,
            column.differences[x_code],
        )
        p_value, p_median = p_item.value.value, column.median.value
        p_better = BETTER_BY_LABEL[column.label]
        if p_better(p_value, p_median):
            p_strengths.append(p_item)
        elif p_better(p_median, p_value):
            p_concerns.append(p_item)
    # 値のある会社が足りない列は、順位が止まったのではない。
    p_notes = dict.fromkeys(
        column.problem
        for column in p_comparison.columns
        if column.median.status == figures.UNREADABLE_RULE
    )
    return Standing(tuple(p_strengths), tuple(p_concerns), tuple(p_notes))


@dataclass(frozen=True)
class SectorOutcome:
    """業種の結論。"""

    sector: str
    # 「投資対象」の証券コード。割安度の大きい順。
    targets: tuple[str, ...]
    # 「投資対象なし」を出すか。
    hasNoTargets: bool


def concludeSectors(x_companies):
    """x_companies は分析した会社（JudgedCompany）。指定の順。

    業種が分からない会社は、どの業種にも入れない。
    """
    p_sectors = {}
    for company in x_companies:
        if company.sector:
            p_sectors.setdefault(company.sector, []).append(company)
    p_outcomes = []
    for sector, companies in p_sectors.items():
        p_targets = [each for each in companies if kindOf(each) == TARGET]
        # 並べ替えは安定なので、同じ割安度は指定の順。
        p_targets.sort(key=discountOf, reverse=True)
        p_hasNoTargets = all(kindOf(each) == REJECTED for each in companies)
        p_codes = tuple(each.code for each in p_targets)
        p_outcomes.append(SectorOutcome(sector, p_codes, p_hasNoTargets))
    return tuple(p_outcomes)


def kindOf(x_company):
    """区分。出せない失敗の会社は None。"""
    return None if x_company.verdict is None else x_company.verdict.kind


def discountOf(x_company):
    """「投資対象」の会社の割安度。打診買い価格があるので、値が出る。"""
    # 004 の比較の項目の計算。ルールは使わない。
    return comparison.priceDiscount(x_company.evaluation, None).value


def buildProvisional(x_evaluation):
    p_total = x_evaluation.total.status
    p_isDecided = p_total in (judging.MET, judging.NOT_MET)
    p_totalReason = "" if p_isDecided else describeTotal(x_evaluation)
    p_valuation = x_evaluation.valuation
    if p_valuation.zone is not None:
        return Provisional(p_total, p_totalReason, p_valuation.zone, "")
    # 区分が出ないのは、適正価格が出ないとき。
    p_fair = p_valuation.fair
    return Provisional(p_total, p_totalReason, p_fair.status, describeFigure(p_fair))


def describeTotal(x_evaluation):
    """B-310 が出せない理由と、足りない項目と年度。"""
    p_status = x_evaluation.total.status
    if p_status == figures.EXCLUDED:
        return f"B-310：{p_status}（{criteria.EXCLUDED_BASIS}）"
    p_judgements = x_evaluation.judgements
    if p_status == figures.UNREADABLE_RULE:
        # 全部の項目が止まっていなければ、読めないのは B-310 の線。
        if all(each.status == p_status for each in p_judgements):
            p_reasons = figures.joinUnique(each.reasons for each in p_judgements)
            return f"B-310：{'、'.join(p_reasons)}"
        p_problem = rules.RuleProblem(rules.PARAMS_FILE, "B-310", "")
        return f"B-310：{figures.unreadableText(p_problem)}"
    p_lacking = [
        f"{each.rule_id} {each.label}："
        f"{describeState(each.status, each.reasons, each.gaps)}"
        for each in p_judgements
        if each.mark is None
        and each.status != figures.NOT_JUDGED
        and each.rule_id not in UNGRADED_IDS
    ]
    return "、".join([f"B-310：{p_status}", *p_lacking])


def describeFigure(x_figure):
    """値のない数字の、状態と理由と足りない項目。"""
    # ルールを読めないときの理由は、状態の文字を含んでいる。
    if x_figure.status == figures.UNREADABLE_RULE:
        return x_figure.reason
    p_reasons = () if x_figure.reason is None else (x_figure.reason,)
    return describeState(x_figure.status, p_reasons, x_figure.gaps)


def describeState(x_status, x_reasons, x_gaps):
    """「状態（理由、項目 年度）」の形。どちらもなければ状態だけ。"""
    p_gaps = dict.fromkeys(f"{each.label} {each.year}年度" for each in x_gaps)
    p_details = [*x_reasons, *p_gaps]
    if not p_details:
        return x_status
    return f"{x_status}（{'、'.join(p_details)}）"
