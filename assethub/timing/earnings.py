"""四半期の業績と、会社の予想の履歴（006-SPEC-20、006-SPEC-21）。

公表の種類は doc_type で見分ける。修正の公表も period_type は「FY」になる。
"""

import itertools
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from assethub.evaluate import figures
from assethub.evaluate.figures import HAS_VALUE, MISSING, Figure
from assethub.integrations.jquants import StatementRow
from assethub.timing.conditions import addMonths

# (名前, 累計の項目名)。予想の項目名は、前に FORECASTS の文字が付く。
ITEMS = (
    ("売上高", "sales"),
    ("営業利益", "operating_income"),
    ("経常利益", "ordinary_income"),
    ("純利益", "net_income"),
)
FULL_FORECAST = "forecast_"
HALF_FORECAST = "half_forecast_"
# (決算期の後ろに付ける文字, 予想の種類)。来期の予想は、さらに前に NEXT が付く。
FORECASTS = (("", FULL_FORECAST), (" 第2四半期累計（半期）", HALF_FORECAST))
NEXT = "next_"
ORDINARY = "経常利益"
NOT_APPLICABLE = "該当なし"
JAPANESE_STANDARD = "JP"

RESULTS = "FinancialStatements"
FORECAST_REVISION = "EarnForecastRevision"
FULL_YEAR = "FY"
QUARTERS = {"1Q": 1, "2Q": 2, "3Q": 3, FULL_YEAR: 4}
QUARTERS_IN_YEAR = 4
SHOWN_QUARTERS = 12
FORECAST_MONTHS = 36
MONTHS_IN_YEAR = 12

OTHER_BASIS = "会計基準か連結・単体が違う"


# 四半期の業績


@dataclass(frozen=True)
class QuarterItem:
    label: str
    # その期の初めからの累計。
    cumulative: Figure
    threeMonths: Figure
    # 3か月分の、前の年の同じ四半期との差。
    difference: Figure


@dataclass(frozen=True)
class Quarter:
    label: str
    # 公表がなければ None。
    discDate: date | None
    items: tuple[QuarterItem, ...]


def buildQuarters(x_rows: Sequence[StatementRow]) -> tuple[Quarter, ...]:
    """公表済みの新しい四半期から12個。古い順。公表が抜けた四半期も入れる。"""
    p_latest = pickLatest(x_rows)
    if not p_latest:
        return ()
    p_years = {year for year, _ in p_latest}
    p_oldest = min(p_latest)
    p_keys = [max(p_latest)]
    while len(p_keys) < SHOWN_QUARTERS and p_keys[-1] > p_oldest:
        p_keys.append(stepBack(p_keys[-1], p_years))
    return tuple(buildQuarter(key, p_latest) for key in reversed(p_keys))


def pickLatest(x_rows) -> dict[tuple[int, int], StatementRow]:
    """(決算期の年月, 四半期) ごとの、公表が最も新しい決算。"""
    p_latest = {}
    for row in sorted(x_rows, key=orderOf):
        p_quarter = QUARTERS.get(row.period_type)
        if RESULTS in row.doc_type and p_quarter and row.fy_end:
            p_latest[countMonths(row.fy_end), p_quarter] = row
    return p_latest


def orderOf(x_row: StatementRow):
    return x_row.disc_date, x_row.disc_time, x_row.disc_no


def countMonths(x_date: date) -> int:
    """年月の通し番号。月末の日の違い（うるう年）を見ない。"""
    return x_date.year * MONTHS_IN_YEAR + x_date.month - 1


def describeFiscalYear(x_months: int) -> str:
    p_year, p_month = divmod(x_months, MONTHS_IN_YEAR)
    return f"{p_year}年{p_month + 1}月期"


def describeQuarter(x_key: tuple[int, int]) -> str:
    return f"{describeFiscalYear(x_key[0])} 第{x_key[1]}四半期"


def stepBack(x_key: tuple[int, int], x_years: set[int]) -> tuple[int, int]:
    """1つ前の四半期。決算月を変えた会社は、公表がある前の決算期へ移る。"""
    p_year, p_quarter = x_key
    if p_quarter > 1:
        return p_year, p_quarter - 1
    p_before = p_year - MONTHS_IN_YEAR
    p_closer = [year for year in x_years if p_before < year < p_year]
    return max(p_closer, default=p_before), QUARTERS_IN_YEAR


def buildQuarter(x_key: tuple[int, int], x_latest) -> Quarter:
    p_row = x_latest.get(x_key)
    p_items = []
    for label, name in ITEMS:
        p_yearAgo = (x_key[0] - MONTHS_IN_YEAR, x_key[1])
        p_three = findThreeMonths(x_key, label, name, x_latest)
        p_difference = p_three
        if p_three.status == HAS_VALUE:
            p_difference = subtract(
                p_three,
                p_row,
                findThreeMonths(p_yearAgo, label, name, x_latest),
                x_latest.get(p_yearAgo),
                f"前の年の{describeQuarter(p_yearAgo)}",
            )
        p_items.append(
            QuarterItem(
                label, findCumulative(p_row, label, name), p_three, p_difference
            )
        )
    return Quarter(describeQuarter(x_key), p_row and p_row.disc_date, tuple(p_items))


def findCumulative(x_row: StatementRow | None, x_label: str, x_name: str) -> Figure:
    if x_row is None:
        return Figure(None, MISSING, "公表がない")
    p_value = getattr(x_row, x_name)
    if p_value is not None:
        return Figure(p_value, HAS_VALUE)
    if x_label == ORDINARY and not x_row.doc_type.endswith(f"_{JAPANESE_STANDARD}"):
        return Figure(None, NOT_APPLICABLE)
    return Figure(None, MISSING, "公表に値がない")


def findThreeMonths(x_key, x_label: str, x_name: str, x_latest) -> Figure:
    """累計から、同じ期の前の四半期の累計を引いた3か月分。"""
    p_year, p_quarter = x_key
    p_row = x_latest.get(x_key)
    p_figure = findCumulative(p_row, x_label, x_name)
    if p_quarter == 1 or p_figure.status != HAS_VALUE:
        return p_figure
    p_before = (p_year, p_quarter - 1)
    p_beforeRow = x_latest.get(p_before)
    return subtract(
        p_figure,
        p_row,
        findCumulative(p_beforeRow, x_label, x_name),
        p_beforeRow,
        f"{describeQuarter(p_before)}の累計",
    )


def subtract(x_figure, x_row, x_other: Figure, x_otherRow, x_otherName) -> Figure:
    """x_figure には値がある。引けなければ「データ不足」と理由。"""
    if x_otherRow is None:
        return Figure(None, MISSING, f"{x_otherName}がない")
    if getBasis(x_row) != getBasis(x_otherRow):
        return Figure(None, MISSING, f"{x_otherName}と{OTHER_BASIS}")
    if x_other.status != HAS_VALUE:
        return Figure(None, MISSING, f"{x_otherName}を出せない")
    with figures.exactContext():
        return Figure(x_figure.value - x_other.value, HAS_VALUE)


def getBasis(x_row: StatementRow) -> str:
    """連結か単体かと、会計基準。種類の文字の、決算の名前より後ろ。"""
    return x_row.doc_type.partition(RESULTS)[2]


# 会社の予想の履歴


@dataclass(frozen=True)
class ForecastItem:
    label: str
    # 予想がなければ None。
    value: Decimal | None
    # 同じ決算期の前の公表の予想。
    before: Decimal | None
    # 前の公表から変わったか。最初の公表は、変わったと数えない。
    isChanged: bool

    @property
    def difference(self) -> Decimal | None:
        if self.value is None or self.before is None:
            return None
        return self.value - self.before


@dataclass(frozen=True)
class ForecastEntry:
    discDate: date
    kind: str
    items: tuple[ForecastItem, ...]


@dataclass(frozen=True)
class ForecastYear:
    """1つの決算期の、通期か半期の予想。公表日の順。"""

    label: str
    entries: tuple[ForecastEntry, ...]


def buildForecasts(
    x_rows: Sequence[StatementRow], x_today: date
) -> tuple[ForecastYear, ...]:
    """直近3年の公表を、対象の決算期ごとに、通期、半期の順。予想がないものは入れない。"""
    p_start = addMonths(x_today, -FORECAST_MONTHS)
    p_years = {}
    for row in sorted(x_rows, key=orderOf):
        p_target = findTarget(row)
        if p_target is not None:
            p_year, p_prefix = p_target
            p_years.setdefault(p_year, []).append((row, p_prefix))
    p_found = []
    for year, rows in sorted(p_years.items()):
        for suffix, kind in FORECASTS:
            p_rows = rows
            if kind == HALF_FORECAST:
                p_rows = itertools.takewhile(
                    lambda x_pair: not isHalfOver(*x_pair), rows
                )
            p_entries = buildEntries(p_rows, kind, p_start)
            if p_entries:
                p_label = f"{describeFiscalYear(year)}{suffix}"
                p_found.append(ForecastYear(p_label, p_entries))
    return tuple(p_found)


def isHalfOver(x_row: StatementRow, x_prefix: str) -> bool:
    """第2四半期か第3四半期の決算か。その後は、半期の予想の欄が空になる。"""
    return RESULTS in x_row.doc_type and x_row.period_type in ("2Q", "3Q")


def buildEntries(x_rows, x_kind: str, x_start: date) -> tuple[ForecastEntry, ...]:
    """x_start より後の公表。1つの決算期に予想が1件もなければ空。"""
    p_disclosures = [
        (row, tuple(getattr(row, f"{prefix}{x_kind}{name}") for _, name in ITEMS))
        for row, prefix in x_rows
    ]
    if all(value is None for _, values in p_disclosures for value in values):
        return ()
    p_entries = []
    p_before = None
    for row, values in p_disclosures:
        if row.disc_date > x_start:
            p_entries.append(buildEntry(row, values, p_before))
        p_before = values
    return tuple(p_entries)


def findTarget(x_row: StatementRow) -> tuple[int, str] | None:
    """(対象の決算期の年月, 予想の項目名の前に付く文字)。業績予想を含まない公表は None。

    本決算の公表は、来期の予想を使う。
    """
    p_isResults = RESULTS in x_row.doc_type
    if x_row.fy_end is None or not (p_isResults or FORECAST_REVISION in x_row.doc_type):
        return None
    if p_isResults and x_row.period_type == FULL_YEAR:
        p_year = (
            countMonths(x_row.fy_end) + MONTHS_IN_YEAR
            if x_row.next_fy_end is None
            else countMonths(x_row.next_fy_end)
        )
        return p_year, NEXT
    return countMonths(x_row.fy_end), ""


def buildEntry(x_row: StatementRow, x_values, x_before) -> ForecastEntry:
    p_items = tuple(
        ForecastItem(
            label,
            value,
            None if x_before is None else x_before[index],
            x_before is not None and x_before[index] != value,
        )
        for index, ((label, *_), value) in enumerate(zip(ITEMS, x_values, strict=True))
    )
    return ForecastEntry(x_row.disc_date, describeKind(x_row), p_items)


def describeKind(x_row: StatementRow) -> str:
    if FORECAST_REVISION in x_row.doc_type:
        return "業績予想の修正"
    p_quarter = QUARTERS.get(x_row.period_type)
    return f"第{p_quarter}四半期の決算" if p_quarter else "決算"
