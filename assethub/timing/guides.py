"""買い方、利確、撤退の目安と、S-004 の注意書き（006-SPEC-12、13、15〜17、19）。

どれも、買い時の区分には影響しない。
"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from assethub.evaluate import figures, rules, saved, valuation
from assethub.timing.bars import PriceSeries
from assethub.timing.conditions import MISSING, describeMonths, findHigh
from assethub.timing.indicators import Column, Indicators
from assethub.timing.rules import RULES_FILE, TimingRules, describeProblem

SHORT = "短期"
LONG = "長期"
TERMS = (SHORT, LONG)

TARGET_RULE = "S-501"
LOSS_RULE = "S-505"
LONG_RULE = "S-504"
SEASON_RULE = "S-004"
# S-004 を出す最初の月。12月まで出す。
SEASON_START_MONTH = 7


# 買い方


@dataclass(frozen=True)
class GuidePrice:
    label: str
    ruleId: str
    figure: figures.Figure


@dataclass(frozen=True)
class PriceGuide:
    """分割買いの価格。zone がないときは zoneReason に理由。"""

    prices: tuple[GuidePrice, ...]
    zone: str | None
    zoneReason: str | None
    zoneRule: str | None


def buildPriceGuide(x_saved: saved.SavedCompany, x_rules: rules.Rules) -> PriceGuide:
    """`evaluate` と同じ計算の、3つの価格と価格の区分。安い順。"""
    with figures.exactContext():
        p_valuation = valuation.valueCompany(x_saved, x_rules)
    return PriceGuide(
        (
            GuidePrice("本命価格", "B-502", p_valuation.main),
            GuidePrice("打診買い価格", "B-504", p_valuation.tentative),
            GuidePrice("適正価格", "B-501", p_valuation.fair),
        ),
        p_valuation.zone,
        p_valuation.zoneReason,
        p_valuation.zoneRule,
    )


def buildMissingPriceGuide(x_reasons: tuple[str, ...]) -> PriceGuide:
    """財務がないなどで、価格を計算できない会社。"""
    return PriceGuide((), None, "、".join(x_reasons), None)


# 利確


@dataclass(frozen=True)
class Target:
    """利確の目安の1つ。price がないときは reason に理由。"""

    label: str
    price: Decimal | None
    # 今の終値からの差の割合。
    gap: Decimal | None = None
    reason: str | None = None
    ruleId: str = TARGET_RULE

    @property
    def isPassed(self) -> bool:
        """今の終値が、もう届いているか。"""
        return self.gap is not None and self.gap <= 0


def buildTargets(
    x_series: PriceSeries, x_indicators: Indicators, x_rules: TimingRules
) -> tuple[Target, ...]:
    """価格の低い順。価格がない目安は最後。"""
    p_judge = len(x_series.days) - 1
    # (名前, 価格, 理由)。
    p_found = []

    def addColumn(x_label, x_column: Column):
        p_reason = x_column.explain(p_judge)
        p_found.append((x_label, x_column.values[p_judge], p_reason))

    def isStopped(x_label, *x_keys):
        p_stop = x_rules.findStop(TARGET_RULE, *x_keys)
        if p_stop:
            p_found.append((x_label, None, p_stop))
        return p_stop is not None

    if not isStopped("25日線", "moving_average"):
        addColumn(f"{x_indicators.middle.need}日線", x_indicators.middle)
    if not isStopped("雲", "ichimoku"):
        addColumn("雲の下限", x_indicators.cloudBottom)
        addColumn("雲の上限", x_indicators.cloudTop)
    if not isStopped("+Nσ", TARGET_RULE, "bollinger"):
        p_center = x_indicators.center.values[p_judge]
        p_sigma = x_indicators.sigma.values[p_judge]
        p_reason = x_indicators.sigma.explain(p_judge)
        for times in x_rules.get(TARGET_RULE).values["sigmas"]:
            p_price = None if p_reason else p_center + times * p_sigma
            p_found.append((f"+{times}σ", p_price, p_reason))
    if not isStopped("直近の高値", "S-302"):
        p_months = x_rules.get("S-302").values["high_months"]
        p_high, p_reason = findHigh(x_series, p_months)
        p_label = f"直近{describeMonths(p_months)}の高値"
        p_found.append((p_label, p_high and p_high.high, p_reason))
    p_targets = [buildTarget(*each, x_series.close) for each in p_found]
    return (
        *sorted(
            (each for each in p_targets if each.price is not None),
            key=lambda x_each: x_each.price,
        ),
        *(each for each in p_targets if each.price is None),
    )


def buildTarget(x_label, x_price, x_reason, x_close: Decimal) -> Target:
    """x_reason は、株価が足りない理由の文字か、findStop の (状態, 理由)。"""
    if x_price is not None:
        return Target(x_label, x_price, x_price / x_close - 1)
    if isinstance(x_reason, tuple):
        return Target(x_label, None, reason=x_reason[1])
    return Target(x_label, None, reason=f"{MISSING}（{x_reason}）")


# 撤退


@dataclass(frozen=True)
class Position:
    """命令で指定した、1社の買値、短期か長期か、根拠のライン。"""

    buyPrice: Decimal | None = None
    term: str | None = None
    linePrice: Decimal | None = None


@dataclass(frozen=True)
class ExitLine:
    label: str
    ruleId: str
    price: Decimal
    # 判定日の終値が下回っているか。
    isBelow: bool


@dataclass(frozen=True)
class ExitGuide:
    lines: tuple[ExitLine, ...]
    messages: tuple[str, ...]


def buildExitGuide(
    x_code: str, x_position: Position, x_close: Decimal, x_rules: TimingRules
) -> ExitGuide:
    p_messages = []
    if x_position.buyPrice is None:
        p_messages.append(f"買値の指定がない（--buy {x_code}=<価格>）")
    if x_position.term is None:
        p_messages.append(
            f"短期か長期の指定がない（--term {x_code}={SHORT} か "
            f"--term {x_code}={LONG}）"
        )
    if x_position.term == LONG:
        p_messages += describeLongTerm(x_position, x_rules)
    if x_position.term != SHORT or x_position.buyPrice is None:
        return ExitGuide((), tuple(p_messages))
    p_prices = []
    p_stop = x_rules.findStop(LOSS_RULE, LOSS_RULE)
    if p_stop:
        p_messages.append(p_stop[1])
    else:
        p_loss = x_rules.get(LOSS_RULE).values["short_loss"]
        p_prices.append(("買値からの撤退ライン", x_position.buyPrice * (1 - p_loss)))
    if x_position.linePrice is not None:
        p_prices.append(("根拠にしたライン", x_position.linePrice))
    return ExitGuide(
        tuple(
            ExitLine(label, LOSS_RULE, price, x_close < price)
            for label, price in p_prices
        ),
        tuple(p_messages),
    )


def describeLongTerm(x_position: Position, x_rules: TimingRules) -> list[str]:
    p_text = describeRule(LONG_RULE, x_rules)
    p_messages = [f"長期は割合の撤退ラインなし（{p_text}）"]
    if x_position.linePrice is not None:
        p_messages.append("--line の価格は、長期では使わない")
    return p_messages


# S-004


def buildSeasonNote(x_today: date, x_rules: TimingRules) -> str | None:
    """7月1日〜12月31日だけに出す注意書き。"""
    if x_today.month < SEASON_START_MONTH:
        return None
    return describeRule(SEASON_RULE, x_rules)


def describeRule(x_ruleId: str, x_rules: TimingRules) -> str:
    """番号とルールの文。読めなければ、読めないこと。"""
    p_text = x_rules.getText(x_ruleId)
    if p_text is None:
        return describeProblem(RULES_FILE, x_ruleId)
    return f"{x_ruleId}：{p_text}"
