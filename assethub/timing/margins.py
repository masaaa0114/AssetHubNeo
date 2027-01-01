"""信用残高の推移（006-SPEC-25）。表示だけに使い、判定には使わない。"""

from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from assethub.evaluate import figures, shares
from assethub.evaluate import saved as evaluate_saved
from assethub.timing import judging, saved


@dataclass(frozen=True)
class MarginDay:
    """1つの申込日。株数と株価は、その日の実際の値（分割をそろえない）。"""

    day: date
    # 制度信用、一般信用、合算の順（saved.MARGIN_KINDS）。(買い残, 売り残)。
    balances: tuple[tuple[Decimal | None, Decimal | None], ...]
    ratios: tuple[figures.Figure, ...]
    # 合算の買い残と売り残が、発行済みの株数に占める割合。
    listedRatios: tuple[figures.Figure, figures.Figure]
    close: Decimal | None
    volume: Decimal | None
    # （合算の買い残−売り残）÷その日の売買高。
    volumeRatio: figures.Figure


def buildHistory(
    x_data: saved.TimingData, x_saved: evaluate_saved.SavedCompany | None, x_start: date
) -> tuple[MarginDay, ...]:
    """x_start からの推移。古い順。x_saved は財務の保存データ（なければ None）。"""
    with figures.exactContext():
        return tuple(
            buildDay(x_data, x_saved, row)
            for row in x_data.margins
            if row.margin_date >= x_start
        )


def buildDay(x_data, x_saved, x_row) -> MarginDay:
    p_day = x_row.margin_date
    p_long, p_short = (toFigure(each) for each in saved.readTotal(x_row))
    p_issued = findIssued(x_saved, p_day)
    p_volume = x_data.volumes.get(p_day)
    return MarginDay(
        p_day,
        tuple(read(x_row) for _label, read in saved.MARGIN_KINDS),
        tuple(judging.divideMargin(x_row, kind) for kind, _ in saved.MARGIN_KINDS),
        (figures.ratio(p_long, p_issued), figures.ratio(p_short, p_issued)),
        x_data.closes.get(p_day),
        p_volume,
        figures.ratio(
            figures.combine(lambda x_buy, x_sell: x_buy - x_sell, p_long, p_short),
            toFigure(p_volume),
        ),
    )


def toFigure(x_value: Decimal | None) -> figures.Figure:
    if x_value is None:
        return figures.Figure(None, figures.MISSING)
    return figures.Figure(x_value, figures.HAS_VALUE)


def findIssued(x_saved, x_day: date) -> figures.Figure:
    """x_day までに終わった最も新しい年度の発行済株式数を、x_day の株数にそろえた数。"""
    p_years = [
        year
        for year, each in (x_saved.years.items() if x_saved is not None else ())
        if each.rows.period_end <= x_day
    ]
    if not p_years:
        return figures.Figure(None, figures.MISSING)
    return shares.sharesIssued(x_saved, max(p_years), x_day)
