"""企業の詳細の、信用倍率のグラフと一覧（007-SPEC-23）。

1つのグラフの上の段に3つの倍率の線、下の段に残高の棒を置き、日付の軸を共有する。
目盛りの違う値を、同じ段に重ねない。
"""

import json
from decimal import Decimal
from html import escape

from assethub.evaluate import figures, markdown
from assethub.screen.markup import fold
from assethub.timing import judging, margins

# {選ぶ期間: 月数}。はじめは DEFAULT_MONTHS。
PERIODS = {"3か月": 3, "6か月": 6, "1年": 12}
DEFAULT_MONTHS = 6
NAMES = ("制度信用", "一般信用", "合算")
# 色の名前（style.css）。会社や期間が変わっても、同じ種類は同じ色。
TONES = ("standard", "general", "total")

# グラフの大きさ（viewBox の単位）。
WIDTH = 960
LEFT, RIGHT = 64, 872
LINE_TOP, LINE_BOTTOM = 14, 214
BAR_TOP, BAR_BOTTOM = 246, 366
DATE_Y = 388
HEIGHT = 400
# 右端の名前どうしと、日付の文字どうしの、重ならない間隔。
LABEL_SPACE = 17
DATE_SPACE = 66


def buildSection(x_company) -> str:
    """信用残高の札。保存した残高がなければ空。"""
    p_data = x_company.data
    if p_data is None or not p_data.margins:
        return ""
    p_evaluation = x_company.evaluation
    p_saved = None if p_evaluation is None else p_evaluation.saved
    p_last = p_data.margins[-1].margin_date
    p_all = margins.buildHistory(
        p_data, p_saved, judging.addMonths(p_last, -max(PERIODS.values()))
    )
    p_buttons, p_panes = [], []
    for label, months in PERIODS.items():
        p_days = [
            each for each in p_all if each.day >= judging.addMonths(p_last, -months)
        ]
        p_first = " data-first" if months == DEFAULT_MONTHS else ""
        p_buttons.append(
            f'<button type="button" role="tab" data-pane="{months}"{p_first}>'
            f"{label}</button>"
        )
        p_panes.append(
            f'<div class="pane" role="tabpanel" data-pane="{months}">'
            f"{buildChart(p_days)}{buildTable(p_days)}</div>"
        )
    p_title = "信用倍率と信用残高の推移"
    p_body = (
        f'<div class="tabs" role="tablist" aria-label="期間">{"".join(p_buttons)}</div>'
        f"{''.join(p_panes)}"
    )
    return (
        '<section class="card tabbed margins" id="margins">'
        f"{fold(p_title, f'<h2>{p_title}</h2>', p_body)}</section>"
    )


# グラフ


def buildChart(x_days: list[margins.MarginDay]) -> str:
    p_step = Decimal(RIGHT - LEFT) / len(x_days)
    p_places = [
        LEFT + p_step * (index + Decimal("0.5")) for index in range(len(x_days))
    ]
    p_label = (
        f"信用倍率の推移。{x_days[0].day}から{x_days[-1].day}まで。"
        "値は下の一覧にある。左右の矢印キーで日付を動かせる"
    )
    return (
        f'<div class="margin-chart">{buildLegend(x_days[-1])}'
        '<div class="plot" tabindex="0">'
        f'<svg viewBox="0 0 {WIDTH} {HEIGHT}" role="img" aria-label="{p_label}">'
        f"{buildLines(x_days, p_places)}{buildBars(x_days, p_places, p_step)}"
        f"{buildDates(x_days, p_places)}"
        f'<line class="cursor" x1="{number(p_places[-1])}" x2="{number(p_places[-1])}"'
        f' y1="{LINE_TOP}" y2="{BAR_BOTTOM}"/>'
        f"{buildHits(x_days, p_step)}</svg></div></div>"
    )


def buildLegend(x_day: margins.MarginDay) -> str:
    """凡例。値は指した日のもので、はじめは最後の日。"""
    p_items = "".join(
        f'<li><span class="key {tone}"></span>{name}<b>{ratio}</b>'
        f"<small>{balance}</small></li>"
        for tone, name, (ratio, balance) in zip(
            TONES, NAMES, describeDay(x_day), strict=True
        )
    )
    return f'<div class="legend"><b class="day">{x_day.day}</b><ul>{p_items}</ul></div>'


def describeDay(x_day: margins.MarginDay) -> list[tuple[str, str]]:
    """種類ごとの (倍率, 買い残と売り残)。"""
    return [
        (toTimes(ratio), f"買い {toCount(buy)}／売り {toCount(sell)}")
        for ratio, (buy, sell) in zip(x_day.ratios, x_day.balances, strict=True)
    ]


def buildHits(x_days, x_step: Decimal) -> str:
    """指した日を見つけるための、見えない帯。"""
    return "".join(
        f'<rect class="hit" x="{number(LEFT + x_step * index)}" y="0"'
        f' width="{number(x_step)}" height="{HEIGHT}" data-day="{each.day}"'
        f' data-values="{escape(json.dumps(describeDay(each), ensure_ascii=False))}"/>'
        for index, each in enumerate(x_days)
    )


def buildLines(x_days, x_places) -> str:
    """上の段。値のない日は線を切る。"""
    p_values = [
        [
            ratio.value if ratio.status == figures.HAS_VALUE else None
            for ratio in (day.ratios[kind] for day in x_days)
        ]
        for kind in range(len(TONES))
    ]
    p_ticks = listTicks(max((v for line in p_values for v in line if v), default=1))

    def place(x_value):
        return LINE_BOTTOM - (LINE_BOTTOM - LINE_TOP) * x_value / p_ticks[-1]

    p_parts = [buildGrid(p_ticks, place, "倍")]
    p_ends = []
    for tone, name, values in zip(TONES, NAMES, p_values, strict=True):
        p_path, p_isDrawing = [], False
        for x, value in zip(x_places, values, strict=True):
            if value is not None:
                p_command = "L" if p_isDrawing else "M"
                # 前後に値がない日も、丸い端の点として見える。
                p_path.append(f"{p_command}{number(x)} {number(place(value))}")
                if not p_isDrawing:
                    p_path.append("h0")
            p_isDrawing = value is not None
        p_parts.append(f'<path class="line {tone}" d="{"".join(p_path)}"/>')
        if values[-1] is not None:
            p_y = place(values[-1])
            p_ends.append((p_y, name))
            p_parts.append(
                f'<circle class="end {tone}" cx="{number(x_places[-1])}"'
                f' cy="{number(p_y)}" r="4"/>'
            )
    # 右端の名前は、重ならないように下へずらす。下にはみ出す分は全体を上げる。
    p_labels = []
    for y, name in sorted(p_ends):
        p_low = p_labels[-1][0] + LABEL_SPACE if p_labels else Decimal(0)
        p_labels.append((max(y, p_low), name))
    p_over = max(Decimal(0), p_labels[-1][0] - LINE_BOTTOM) if p_labels else 0
    p_parts += [
        f'<text class="name" x="{RIGHT + 8}" y="{number(y - p_over + 4)}">{name}</text>'
        for y, name in p_labels
    ]
    return "".join(p_parts)


def buildBars(x_days, x_places, x_step: Decimal) -> str:
    """下の段。0の線から上が買い残、下が売り残。制度と一般を積む。"""
    p_sides = [
        [
            [day.balances[kind][side] or Decimal(0) for kind in range(2)]
            for day in x_days
        ]
        for side in range(2)
    ]
    p_top, p_bottom = (max(sum(each) for each in side) for side in p_sides)
    p_ticks = listTicks((p_top or 1) / 10000, 2)
    # 売り残も、買い残と同じ縮尺で描く。
    p_scale = (BAR_BOTTOM - BAR_TOP) / (p_ticks[-1] * 10000 + p_bottom)
    p_zero = BAR_TOP + p_ticks[-1] * 10000 * p_scale
    p_parts = [
        buildGrid(p_ticks, lambda x_value: p_zero - x_value * 10000 * p_scale, "万株"),
        f'<text class="name" x="{RIGHT + 8}" y="{BAR_TOP + 12}">↑ 買い残</text>',
        f'<text class="name" x="{RIGHT + 8}" y="{BAR_BOTTOM}">↓ 売り残</text>',
    ]
    p_width = x_step * Decimal("0.72")
    for x, buys, sells in zip(x_places, *p_sides, strict=True):
        for values, direction in ((buys, -1), (sells, 1)):
            p_edge = p_zero
            for tone, value in zip(TONES, values, strict=False):
                p_height = value * p_scale
                p_start = p_edge - p_height if direction < 0 else p_edge
                p_edge += direction * p_height
                if p_height:
                    p_parts.append(
                        f'<rect class="bar {tone}" x="{number(x - p_width / 2)}"'
                        f' y="{number(p_start)}" width="{number(p_width)}"'
                        f' height="{number(p_height)}"/>'
                    )
    return "".join(p_parts)


def buildGrid(x_ticks: list[Decimal], x_place, x_unit: str) -> str:
    return "".join(
        f'<line class="grid" x1="{LEFT}" x2="{RIGHT}" y1="{number(x_place(tick))}"'
        f' y2="{number(x_place(tick))}"/><text class="tick" x="{LEFT - 8}"'
        f' y="{number(x_place(tick) + 4)}">{tick:,f}{x_unit if tick else ""}</text>'
        for tick in x_ticks
    )


def buildDates(x_days, x_places) -> str:
    """重ならない間隔で、最後の日から前へ置く。"""
    p_texts = []
    p_last = None
    for day, x in reversed(list(zip(x_days, x_places, strict=True))):
        if p_last is None or p_last - x >= DATE_SPACE:
            p_texts.append(
                f'<text class="date" x="{number(x)}" y="{DATE_Y}">{day.day:%m-%d}</text>'
            )
            p_last = x
    return "".join(p_texts)


def listTicks(x_top: Decimal, x_count: int = 4) -> list[Decimal]:
    """0から x_top を含むまでの、切りのよい目盛り。"""
    p_step = Decimal(x_top) / x_count
    p_unit = Decimal(10) ** p_step.adjusted()
    p_step = next(p_unit * each for each in (1, 2, 5, 10) if p_unit * each >= p_step)
    p_ticks = [Decimal(0)]
    while p_ticks[-1] < x_top:
        p_ticks.append(p_ticks[-1] + p_step)
    return [each.normalize() for each in p_ticks]


def number(x_value: Decimal | int) -> str:
    return f"{Decimal(x_value):.1f}"


# 一覧


def buildTable(x_days: list[margins.MarginDay]) -> str:
    """新しい日が上。残高と割合は、上が買い、下が売り。"""
    p_heads = "".join(
        f'<th scope="col">{name}<small>倍率</small></th>'
        f'<th scope="col">{name}<small>買い／売り（株）</small></th>'
        for name in NAMES
    )
    p_rows = "".join(
        f'<tr><th scope="row">{each.day}</th>'
        + "".join(
            f"<td><b>{toTimes(ratio)}</b></td>{pair(toCount(buy), toCount(sell))}"
            for ratio, (buy, sell) in zip(each.ratios, each.balances, strict=True)
        )
        + pair(*(toText(ratio, figures.PERCENT) for ratio in each.listedRatios))
        + f"<td>{'-' if each.close is None else judging.formatPrice(each.close)}</td>"
        f"<td>{toCount(each.volume)}</td><td>{toTimes(each.volumeRatio)}</td></tr>"
        for each in reversed(x_days)
    )
    return (
        '<div class="scroll margin-list" tabindex="0"><table><thead><tr>'
        f'<th scope="col">日付</th>{p_heads}'
        '<th scope="col">上場比<small>買い／売り</small></th>'
        '<th scope="col">株価</th><th scope="col">売買高<small>株</small></th>'
        '<th scope="col">信用残<small>売買高レシオ</small></th></tr></thead>'
        f"<tbody>{p_rows}</tbody></table></div>"
        '<p class="meta">上場比＝合算の残高÷発行済株式数。信用残売買高レシオ＝'
        "（合算の買い残−売り残）÷その日の売買高。「-」は、値がないか、売り残が0で"
        "計算できない日</p>"
    )


def pair(x_top: str, x_bottom: str) -> str:
    return f"<td><div>{x_top}</div><div>{x_bottom}</div></td>"


def toTimes(x_figure: figures.Figure) -> str:
    return toText(x_figure, figures.TIMES)


def toText(x_figure: figures.Figure, x_unit: str) -> str:
    if x_figure.status != figures.HAS_VALUE:
        return "-"
    return markdown.formatFigure(x_figure, x_unit)


def toCount(x_value: Decimal | None) -> str:
    return "-" if x_value is None else f"{x_value:,.0f}"
