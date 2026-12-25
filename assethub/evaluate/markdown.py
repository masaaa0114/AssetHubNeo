"""文書の表示の丸めと単位、表（004-SPEC-19、29）。

丸めるのは表示だけ。判定、順位、区分は丸める前の値で決める。
"""

from decimal import ROUND_DOWN, ROUND_HALF_UP, Decimal

from assethub.data import result
from assethub.data.item_result import HAS_VALUE
from assethub.evaluate import figures

# 単位ごとの (小数点をずらす桁数, 小数の桁数, 丸め方, 後ろに付ける文字)。
FORMATS = {
    figures.YEN: (-6, 0, ROUND_HALF_UP, "百万円"),
    figures.PERCENT: (2, 1, ROUND_HALF_UP, "％"),
    figures.TIMES: (0, 2, ROUND_HALF_UP, "倍"),
    figures.YEARS: (0, 2, ROUND_HALF_UP, "年"),
    figures.SHARES: (0, 0, ROUND_HALF_UP, "株"),
    figures.VALUE_PER_SHARE: (0, 0, ROUND_DOWN, "円"),
    figures.PRICE: (0, None, ROUND_HALF_UP, "円"),
    figures.COUNT: (0, None, ROUND_HALF_UP, "回"),
}
# 小数の桁数が None の単位は値のまま出し、これより細かいときだけ丸める。
MAX_KEPT_PLACES = 2
# 比率どうしの差の単位。
POINT = "ポイント"


def formatFigure(x_figure: figures.Figure, x_unit: str) -> str:
    """値がなければ状態の文字。有無の値は、保存した文字のまま。"""
    if x_figure.status != HAS_VALUE:
        return x_figure.status
    if x_unit == figures.FLAG:
        return x_figure.value
    p_suffix = FORMATS[x_unit][-1]
    return f"{roundForUnit(x_figure.value, x_unit):,f}{p_suffix}"


def formatDifference(x_figure: figures.Figure, x_unit: str) -> str:
    """符号つきの差。比率の差は「ポイント」。"""
    if x_figure.status != HAS_VALUE:
        return x_figure.status
    p_suffix = POINT if x_unit == figures.PERCENT else FORMATS[x_unit][-1]
    return f"{roundForUnit(x_figure.value, x_unit):+,f}{p_suffix}"


def roundForUnit(x_value: Decimal, x_unit: str) -> Decimal:
    """表示する桁にそろえた数。"""
    p_shift, p_places, p_rounding, _ = FORMATS[x_unit]
    with figures.exactContext():
        p_value = x_value.scaleb(p_shift)
        if p_places is None:
            p_places = min(-p_value.as_tuple().exponent, MAX_KEPT_PLACES)
        p_rounded = p_value.quantize(Decimal(1).scaleb(-p_places), rounding=p_rounding)
    # 丸めて0になった負の値は「-0」にしない。
    return p_rounded if p_rounded else p_rounded.copy_abs()


def joinBlocks(x_blocks: list[list[str]]) -> str:
    """行のまとまりをつないだ文書。まとまりの間は1行空ける。"""
    return "\n\n".join("\n".join(block) for block in x_blocks) + "\n"


def buildTable(x_header, x_rows) -> list[str]:
    """見出し、区切り、行。None の欄は「-」。"""
    p_lines = [x_header, ["---"] * len(x_header), *x_rows]
    return [result.tableLine(line, ()) for line in p_lines]
