"""自分で決めた価格と25日線から、「今が買い時か」を決める（006-SPEC-20〜22、24）。

数値は rules-params.yaml、ルールの文は rules-sho.md の10章。
"""

from dataclasses import dataclass
from decimal import ROUND_HALF_UP, Decimal

from assethub.evaluate import figures
from assethub.timing import judging, saved, targets
from assethub.timing.rules import Stopped, TimingRules

OVERHEATED = "過熱NG"
MAIN = "本命圏"
TENTATIVE = "打診圏"
FAIR = "適正圏"
ABOVE = "様子見"
UNDETERMINABLE = judging.UNDETERMINABLE
NOT_REGISTERED = (
    f"適正・打診・本命価格が登録されていない。{targets.TARGETS_FILE} に書く"
)
# 逆指値を出す価格。
CLOSE_LABEL = "現在値"


@dataclass(frozen=True)
class Entry:
    """1社の「今が買い時か」と、買うときの価格。"""

    result: str
    advice: str
    # 結果を変えない注意。
    warnings: tuple[str, ...]
    target: targets.Target | None
    close: figures.Figure
    middle: figures.Figure
    # 25日線の +10%。
    upper: figures.Figure
    # 25日線からの差の割合。
    gap: figures.Figure
    # (現在値・打診・本命, 逆指値)。
    stops: tuple[tuple[str, figures.Figure], ...]


def judgeEntry(
    x_data: saved.TimingData,
    x_rules: TimingRules,
    x_target: targets.Target | str | None,
) -> Entry:
    with figures.exactContext():
        p_chart = judging.Chart(x_data.bars, x_rules)
        p_target, p_problem = checkTarget(x_data, x_target)

        def middle():
            return p_chart.latest(p_chart.average("middle_days"))

        def upper():
            return middle() * (1 + x_rules.number("S-901", "over"))

        def stopFrom(x_price):
            return roundYen(x_price * (1 - x_rules.number("S-505", "loss_rate")))

        p_close = judging.calculate(lambda: judging.getClose(p_chart))
        p_stops = [
            (
                CLOSE_LABEL,
                judging.calculate(lambda: stopFrom(judging.getClose(p_chart))),
            )
        ]
        if p_target is not None:
            p_stops += [
                (label, judging.calculate(lambda x_price=price: stopFrom(x_price)))
                for label, price in (
                    ("打診", p_target.tentative),
                    ("本命", p_target.main),
                )
            ]
        try:
            p_result, p_advice = decide(
                p_chart, p_target, p_problem, middle(), upper(), p_stops[0][1]
            )
        except Stopped as p_err:
            p_result, p_advice = UNDETERMINABLE, f"{p_err.status}（{p_err.reason}）"
        return Entry(
            result=p_result,
            advice=p_advice,
            warnings=listWarnings(p_chart),
            target=p_target,
            close=p_close,
            middle=judging.calculate(middle),
            upper=judging.calculate(lambda: roundYen(upper())),
            gap=judging.calculate(lambda: judging.getClose(p_chart) / middle() - 1),
            stops=tuple(p_stops),
        )


def checkTarget(
    x_data: saved.TimingData, x_target: targets.Target | str | None
) -> tuple[targets.Target | None, str]:
    """(使える価格, 使えない理由)。"""
    if x_target is None:
        return None, NOT_REGISTERED
    if isinstance(x_target, str):
        return None, x_target
    p_splits = [each.ex_date for each in x_data.splits if each.ex_date > x_target.day]
    if p_splits:
        return None, (
            f"価格を決めた日（{x_target.day}）の後、{p_splits[-1]}に株式の分割・併合が"
            f"あった。{targets.TARGETS_FILE} の価格と date を直す"
        )
    return x_target, ""


def decide(x_chart, x_target, x_problem, x_middle, x_upper, x_stop) -> tuple[str, str]:
    """(結果, アドバイス)。上から順に見て、最初に当たったものにする。"""
    p_rules = x_chart.rules
    p_close = judging.getClose(x_chart)
    p_line = x_chart.lineName("middle_days")
    p_over = f"+{judging.formatPercent(p_rules.number('S-901', 'over'))}"
    if p_close > x_upper:
        p_gap = judging.formatPercent(p_close / x_middle - 1)
        return OVERHEATED, (
            f"購入禁止。{p_line}{p_over}の上限 {judging.formatPrice(roundYen(x_upper))}"
            f"を超えている（{p_line}から+{p_gap}）。押し目を待つ（S-901）"
        )
    if x_target is None:
        return UNDETERMINABLE, x_problem
    if p_close > x_target.fair:
        return ABOVE, (
            f"高値で飛びつかない。{p_line}{p_over}の上限を超えたら買わない（S-905）"
        )
    if p_close > x_target.tentative:
        return FAIR, (
            f"追いかけて買わない。{judging.formatPrice(x_target.tentative)}以下の"
            "押し目を待つ（S-904）"
        )
    if x_stop.status != figures.HAS_VALUE:
        raise Stopped(x_stop.status, x_stop.reason)
    p_stop = judging.formatPrice(x_stop.value)
    p_days = p_rules.number("S-906", "hold_days")
    p_after = f"同時に逆指値 {p_stop}を入れ、{p_days}日間は売らない"
    if p_close > x_target.main:
        p_parts = p_rules.number("S-903", "parts")
        return TENTATIVE, (
            f"{p_line}での反発を確かめて、{p_parts}分の1だけ買ってよい。"
            f"{p_after}（S-903、S-505、S-906）"
        )
    return MAIN, f"分割で買ってよい。{p_after}（S-902、S-505、S-906）"


def listWarnings(x_chart: judging.Chart) -> tuple[str, ...]:
    """RSI の過熱（S-908）。結果は変えない。"""
    try:
        p_limit = x_chart.rules.number("S-908", "rsi_over")
        p_value = x_chart.latest(x_chart.strengths)
    except Stopped as p_err:
        return (f"RSI の過熱を確かめられない：{p_err.reason}",)
    if p_value <= p_limit:
        return ()
    p_text = judging.formatNumber(p_value)
    return (f"RSI が{p_text}で、{p_limit}を超えている。下がるまで買わない（S-908）",)


def roundYen(x_value: Decimal) -> Decimal:
    """円未満を四捨五入する。"""
    return x_value.quantize(Decimal(1), rounding=ROUND_HALF_UP)
