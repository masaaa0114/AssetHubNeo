"""企業の詳細の、項目を縦、年度を横（左が最新）に並べた財務の一覧（007-SPEC-26）。

値は保存した年次の財務のまま。計算はしない。
"""

from html import escape

from assethub.data import documents
from assethub.data.items import ITEMS
from assethub.evaluate import evaluation, figures, markdown
from assethub.evaluate.company_report import ITEM_UNITS
from assethub.screen.markup import Markup, fold

TITLE = "年度ごとの財務データ"
# 少なくとも並べる、直近の年度の数。保存がこれより古ければ、その年度から並べる。
LEAST_YEARS = 5
# まとまりの見出しと、その最初の項目。並びは ITEMS の順。
GROUPS = {
    "cash_and_deposits": "貸借対照表",
    "net_sales": "損益計算書",
    "operating_cf": "キャッシュ・フローと株式",
}
DERIVED_GROUP = "行から取った値（判定に使う合計）"
SOURCES = {
    documents.PRIOR_VALUE: "翌年の報告書から",
    documents.REGISTRATION_VALUE: "上場時の届出書から",
}
MONEY_SUFFIX = "百万円"


def describeYears(x_evaluation: evaluation.Evaluation) -> str:
    """「4年分（2022〜2025年度）」。間が抜けていれば、年度を並べる。

    貸借対照表だけの年度は、損益がないと分かるように書き添える。
    """
    p_saved = x_evaluation.saved
    p_years = sorted(p_saved.years)
    p_isJoined = p_years[-1] - p_years[0] + 1 == len(p_years)
    if len(p_years) > 1 and p_isJoined:
        p_text = f"{p_years[0]}〜{p_years[-1]}年度"
    else:
        p_text = "、".join(f"{year}年度" for year in p_years)
    p_partial = [
        f"{year}年度"
        for year in p_years
        if p_saved.item(year, "net_income").status != figures.HAS_VALUE
    ]
    if p_partial:
        p_text += f"。うち{'、'.join(p_partial)}は当期純利益がない"
    return f"{len(p_years)}年分（{p_text}）"


def buildSection(x_evaluation: evaluation.Evaluation, x_markup: Markup) -> str:
    p_saved = x_evaluation.saved
    p_latest = p_saved.latestYear
    p_first = min(*p_saved.years, p_latest - LEAST_YEARS + 1)
    p_years = range(p_latest, p_first - 1, -1)
    p_heads = "".join(buildHead(p_saved, year) for year in p_years)
    p_rows = []
    for key, item in ITEMS.items():
        if key in GROUPS:
            p_rows.append(buildGroup(GROUPS[key], len(p_years)))
        p_figures = [p_saved.item(year, key) for year in p_years]
        p_rows.append(buildRow(item.label, ITEM_UNITS[item.kind], p_figures, x_markup))
    p_rows.append(buildGroup(DERIVED_GROUP, len(p_years)))
    p_none = figures.Figure(None, figures.MISSING, "この年度の保存がない")
    for series in x_evaluation.derivedValues:
        p_points = dict(series.points)
        p_figures = [p_points.get(year, p_none) for year in p_years]
        p_rows.append(buildRow(series.label, series.unit, p_figures, x_markup))
    p_body = (
        f"<p>{escape(describeYears(x_evaluation))}のデータがある。"
        "金額の単位は百万円。「データ不足」を押すと理由が出る。</p>"
        '<div class="scroll tall" tabindex="0"><table class="matrix years"><thead>'
        f'<tr><th scope="col">項目</th>{p_heads}</tr></thead>'
        f"<tbody>{''.join(p_rows)}</tbody></table></div>"
    )
    p_fold = fold(TITLE, f"<h2>{TITLE}</h2>", p_body)
    return f'<section class="card" id="years">{p_fold}</section>'


def buildHead(x_saved, x_year: int) -> str:
    """年度と、値のある項目の数と、有価証券報告書の当期の値でないときの出どころ。"""
    p_count = sum(
        x_saved.item(x_year, key).status == figures.HAS_VALUE for key in ITEMS
    )
    p_finYear = x_saved.years.get(x_year)
    p_source = "" if p_finYear is None else SOURCES.get(p_finYear.value_kind, "")
    p_note = f"<small>{p_source}</small>" if p_source else ""
    return (
        f'<th scope="col">{x_year}年度<small>{p_count}/{len(ITEMS)}項目</small>'
        f"{p_note}</th>"
    )


def buildGroup(x_title: str, x_count: int) -> str:
    return (
        f'<tr class="group"><th scope="rowgroup">{escape(x_title)}</th>'
        f'<td colspan="{x_count}"></td></tr>'
    )


def buildRow(
    x_label: str, x_unit: str, x_figures: list[figures.Figure], x_markup: Markup
) -> str:
    p_cells = "".join(
        f"<td>{buildCell(figure, x_unit, x_markup)}</td>" for figure in x_figures
    )
    return f'<tr><th scope="row">{escape(x_label)}</th>{p_cells}</tr>'


def buildCell(x_figure: figures.Figure, x_unit: str, x_markup: Markup) -> str:
    p_text = markdown.formatFigure(x_figure, x_unit)
    if x_figure.status == figures.HAS_VALUE:
        return escape(p_text.removesuffix(MONEY_SUFFIX))
    p_reason = x_figure.reason
    if not p_reason:
        return f'<span class="gap">{escape(p_text)}</span>'
    # 同じ理由の欄は、1つの説明を一緒に使う。
    p_body = f"<h3>{escape(p_text)}</h3><p>{escape(p_reason)}</p>"
    p_id = next(
        (tipId for tipId, body in x_markup.tips.items() if body == p_body),
        f"lacking-{len(x_markup.tips)}",
    )
    p_button = x_markup.tip(p_id, p_text, p_body, p_text)
    return f'<span class="gap">{p_button}</span>'
