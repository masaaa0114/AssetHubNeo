"""会社の区分（005-SPEC-19、005-SPEC-20）。"""

from dataclasses import dataclass

from assethub.evaluate import figures, judging, rules
from assethub.judge import criteria, qualitative

TARGET = "投資対象"
WAITING = "価格待ち"
REJECTED = "見送り"
UNDETERMINABLE = "判定できない"

# これが読めなければ、全社の区分を出さない。
VERDICT_RULE_IDS = ("C-201", "C-203", rules.COMPARISON_FILE)
# B-310 の数に入らない項目（数字を出すだけか、○×を付けない）。
UNGRADED_IDS = frozenset(
    [each.rule_id for each in judging.SHOWN_RULES]
    + [each.rule_id for each in judging.LONG_RULES if not each.isGraded]
)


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

    p_entries = [x_judgeRules.get(ruleId) for ruleId in VERDICT_RULE_IDS]
    p_unreadable = criteria.describeUnreadable(p_entries)
    if p_unreadable:
        return build(None, p_unreadable)
    if p_rating is None:
        return build(UNDETERMINABLE, criteria.AWAITING)

    p_investable, p_rejected, _ = p_entries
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
    p_text = f"B-310：{p_status}"
    if p_status == figures.EXCLUDED:
        return f"{p_text}（{criteria.EXCLUDED_BASIS}）"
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
    return "、".join([p_text, *p_lacking])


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
