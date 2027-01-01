"""値と状態と理由を一緒に持つ形と、状態を引き継ぐ計算（004-SPEC-07、08、10、20）。

計算は exactContext の中で呼ぶ。浮動小数点数を使わない。
"""

from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import ROUND_HALF_EVEN, Context, Decimal, localcontext
from operator import truediv

from assethub.data.item_result import HAS_VALUE, MISSING, NEEDS_REVIEW
from assethub.evaluate import rules

# 単位。
YEN = "金額"
PERCENT = "比率"
TIMES = "倍"
YEARS = "年"
COUNT = "回数"
SHARES = "株数"
PRICE = "単価"  # 終値、1株あたり利益
VALUE_PER_SHARE = "1株の価値"  # 円未満を切り捨てる価格
FLAG = "有無"

# 状態。値あり、データ不足、要確認は item_result、値が未定は rules の文字を使う。
UNDECIDED = rules.UNDECIDED
UNCOMPUTABLE = "計算できない"
EXCLUDED = "対象外"
NOT_JUDGED = "判定なし"
UNREADABLE_RULE = "ルールを読み取れない"

# 値がない入力があるとき、結果に引き継ぐ状態（強い順）。
BLOCKING_STATUSES = (MISSING, NEEDS_REVIEW, UNCOMPUTABLE)


@dataclass(frozen=True)
class Gap:
    """足りない項目と年度。"""

    label: str
    year: int
    period_end: date | None
    status: str
    reason: str


@dataclass(frozen=True)
class RowSource:
    """値の元になった1行。"""

    item: str
    row_name: str | None
    amount: Decimal
    doc_id: str | None
    source: str
    fetched_at: datetime


@dataclass(frozen=True)
class Figure:
    """value があるのは status が HAS_VALUE のときだけ。"""

    value: Decimal | str | None
    status: str
    reason: str | None = None
    gaps: tuple[Gap, ...] = ()
    notes: tuple[str, ...] = ()
    sources: tuple[RowSource, ...] = ()


@dataclass(frozen=True)
class Series:
    """1つの数字の推移。points は (年度, Figure) の古い順。"""

    label: str
    unit: str
    points: tuple[tuple[int, Figure], ...]
    problem: str | None = None


def unreadableText(x_problem: rules.RuleProblem) -> str:
    """読めないルールを使う欄に出す文（004-SPEC-04）。"""
    return f"{UNREADABLE_RULE}（context/{x_problem.file}、{x_problem.rule_id}）"


def joinUnique(x_groups):
    """並びをつないで、重なりを除く。順番は保つ。"""
    return tuple(dict.fromkeys(item for group in x_groups for item in group))


def joinGapsAndNotes(x_figures):
    """(gaps, notes)。sources は引き継がない。"""
    return (
        joinUnique(figure.gaps for figure in x_figures),
        joinUnique(figure.notes for figure in x_figures),
    )


def combine(x_function, *x_figures):
    """全部に値があれば x_function の結果。なければ最も強い状態を引き継ぐ。"""
    p_gaps, p_notes = joinGapsAndNotes(x_figures)
    for status in BLOCKING_STATUSES:
        for figure in x_figures:
            if figure.status == status:
                return Figure(None, status, figure.reason, p_gaps, p_notes)
    p_value = x_function(*(figure.value for figure in x_figures))
    return Figure(p_value, HAS_VALUE, gaps=p_gaps, notes=p_notes)


def ratio(x_top, x_bottom, x_year=None):
    """x_top ÷ x_bottom。分母が0以下は計算できない。"""
    p_hasValues = x_top.status == HAS_VALUE and x_bottom.status == HAS_VALUE
    if not p_hasValues or x_bottom.value > 0:
        return combine(truediv, x_top, x_bottom)
    p_prefix = "" if x_year is None else f"{x_year}年度は"
    p_gaps, p_notes = joinGapsAndNotes((x_top, x_bottom))
    return Figure(None, UNCOMPUTABLE, f"{p_prefix}分母が0以下", p_gaps, p_notes)


def exactContext():
    """with で使う。有効桁34、偶数への丸め。"""
    return localcontext(Context(prec=34, rounding=ROUND_HALF_EVEN))


def average(x_figures):
    return combine(lambda *x_values: sum(x_values) / len(x_values), *x_figures)


def isLacking(x_figure):
    """値が取れていないか、確かめが要る。「計算できない」は含めない。"""
    return x_figure.status in (MISSING, NEEDS_REVIEW)


def yearsNote(x_used, x_expected):
    """使った年数が x_expected より少ないときの印。"""
    return (f"{x_used}年で計算",) if x_used < x_expected else ()


def averageAvailable(x_figures):
    """値のある年度だけの平均。1つもなければ、足りない状態のまま（004-SPEC-08）。"""
    p_used = [figure for figure in x_figures if not isLacking(figure)]
    if not p_used:
        return average(x_figures)
    p_average = average(p_used)
    p_notes = (*yearsNote(len(p_used), len(x_figures)), *p_average.notes)
    return replace(p_average, notes=p_notes)


def fitAverageYears(x_count, x_averageYears):
    """伸びを測る平均の年数。年度が足りなければ、最初と最後の1年どうしを比べる。"""
    return x_averageYears if x_count > x_averageYears else 1


def median(x_values):
    """偶数の個数なら中央の2つの平均。"""
    p_sorted = sorted(x_values)
    p_half = len(p_sorted) // 2
    if len(p_sorted) % 2:
        return p_sorted[p_half]
    return (p_sorted[p_half - 1] + p_sorted[p_half]) / 2


def annualGrowth(x_series, x_averageYears):
    """最初と後の x_averageYears 年の平均どうしの、年平均の伸び。

    x_series は値のある年度だけの {年度: Decimal}。
    """
    p_years = sorted(x_series)
    # 年度の数が x_averageYears 以下だと、2つの組が同じになる（中央の年度の差が0）。
    if len(p_years) <= x_averageYears:
        return Figure(None, MISSING, "中央の年度の差が0以下")
    p_groups = (p_years[:x_averageYears], p_years[-x_averageYears:])
    p_first, p_last = (
        sum(x_series[year] for year in group) / x_averageYears for group in p_groups
    )
    if p_first <= 0 or p_last <= 0:
        return Figure(None, UNCOMPUTABLE, f"{x_averageYears}年の平均が0以下")
    p_start, p_end = (median([Decimal(year) for year in group]) for group in p_groups)
    p_growth = (p_last / p_first) ** (1 / (p_end - p_start)) - 1
    return Figure(p_growth, HAS_VALUE)
