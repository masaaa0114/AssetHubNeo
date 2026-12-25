"""1社分の保存データを読み、年度ごとの項目と行から取る値を Figure で返す。

004-SPEC-02、06、07、11、21、23、26。
"""

import sqlite3
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path

from assethub.data import debt_schedule, items, store
from assethub.data.extract import DASH, DEBT_SECTION, NO_SECTION, SCHEDULE_SECTIONS
from assethub.data.items import ITEMS
from assethub.evaluate import figures

NOT_LISTED = "一覧にない"
NO_FINANCIALS = "保存した財務がない"
NO_PRICES = "保存した株価がない"
YEAR_NOT_SAVED = "この年度の保存がない"
# 保存した符号を外して、大きさを使う項目。
SPENDING_ITEMS = ("capex", "dividends_paid", "share_buybacks", "interest_expense")

# 有利子負債（plan §1.5、spec §3「有利子負債の出し方」）。
ITEM_MAP = items.load_item_map(Path(items.__file__).with_name("item_map.toml"))
CURRENT_BORROWINGS = (
    "short_term_borrowings",
    "current_portion_of_long_term_borrowings",
)
LONG_TERM_BORROWINGS = "long_term_borrowings"
# 借入の4科目と社債。
BORROWINGS = (
    "short_term_borrowings",
    "commercial_papers",
    "current_portion_of_long_term_borrowings",
    LONG_TERM_BORROWINGS,
    "bonds",
)
LEASE = "lease_obligations"
# 借入の科目が属する区分。True が固定。社債とリースは両方の区分にある。
ITEM_SIDES = {
    **dict.fromkeys((*CURRENT_BORROWINGS, "commercial_papers"), False),
    LONG_TERM_BORROWINGS: True,
}
# 固定負債の区分と、流動と固定に分けない区分。ほかの区分は流動負債。
NONCURRENT_SECTIONS = (
    "jppfs_cor:NoncurrentLiabilities",
    "jpigp_cor:NonCurrentLabilitiesIFRS",
)
UNDIVIDED_SECTIONS = (NO_SECTION, "jppfs_cor:Liabilities", "jpigp_cor:LiabilitiesIFRS")
# 対応表の社債の parts は流動、固定の順。固定負債の行が始まる位置。
NONCURRENT_BOND_START = {"日本基準": 3, "IFRS": 1}
BOND_LINE = "社債の行"
MERGED_LINE = "まとめた行"
LEASE_LINE = "リース負債の行"
LONG_TERM_LEASE = "1年超のリース"
NO_LONG_TERM_LEASE = "長期のリース債務を確かめられない"
NOT_SEPARATED = "まとめた行が流動と固定を分けていない"
NO_NONCURRENT_BOND = "固定負債の社債を確かめられない"

# 棚卸資産と支払利息（plan §1.5、spec 004-SPEC-21、23）。
INVENTORY_ITEMS = ("finished_goods", "work_in_process", "raw_materials")
INVENTORY_LINE = "棚卸資産の行"
INVENTORY_NOTE = "棚卸資産の行を使った"
INTEREST_NAME = "支払利息"
INTEREST_LINE = "支払利息の行"
# 営業活動の区分。小計の前の区分を含む。
OPERATING_SECTIONS = (
    "jppfs_cor:NetCashProvidedByUsedInOperatingActivities",
    "jppfs_cor:SubtotalOpeCF",
    "jpigp_cor:NetCashProvidedByUsedInOperatingActivitiesIFRS",
    "jpigp_cor:SubtotalOpeCFIFRS",
)


class CompanyFailure(Exception):
    """その会社を評価できない。reasons は理由の並び。"""

    def __init__(self, x_reasons: tuple[str, ...]) -> None:
        super().__init__("、".join(x_reasons))
        self.reasons = x_reasons


@dataclass(frozen=True)
class SavedCompany:
    company: store.Company
    # キーは年度（決算期の終了日から3か月を引いた日の西暦年）。
    years: dict[int, store.FinYear]
    # 取引日の古い順。
    prices: list[store.Price]
    latestYear: int
    latestPeriodEnd: date
    # 終値の値がある、最も新しい取引日の株価。
    latestPrice: store.Price

    def item(self, x_year: int, x_item: str) -> figures.Figure:
        """45項目の1つ。値がなければ、状態と理由と足りない項目を持つ。"""
        p_year = self.years.get(x_year)
        p_label = ITEMS[x_item].label
        if p_year is None:
            return buildNoValue(p_label, x_year, None, figures.MISSING, YEAR_NOT_SAVED)
        p_result = p_year.items[x_item]
        if p_result.status != figures.HAS_VALUE:
            return buildNoValue(
                p_label,
                x_year,
                p_year.rows.period_end,
                p_result.status,
                p_result.reason,
            )
        p_value = p_result.value
        if ITEMS[x_item].kind != "flag":
            p_value = Decimal(p_value)
            if x_item in SPENDING_ITEMS:
                p_value = p_value.copy_abs()
        return figures.Figure(p_value, figures.HAS_VALUE)

    def origin(self, x_year: int, x_docId: str | None) -> tuple[str, datetime]:
        """その書類の (取得元, 取得日時)。行がなければ年度のもの。"""
        p_year = self.years[x_year]
        return next(
            (
                (row.source, row.fetched_at)
                for row in p_year.rows.rows
                if row.doc_id == x_docId
            ),
            (p_year.source, p_year.fetched_at),
        )


def buildNoValue(x_label, x_year, x_periodEnd, x_status, x_reason):
    """値がない Figure。足りないものの名前と年度を Gap に持つ。"""
    p_gap = figures.Gap(x_label, x_year, x_periodEnd, x_status, x_reason)
    return figures.Figure(None, x_status, x_reason, gaps=(p_gap,))


def totalDebt(x_saved: SavedCompany, x_year: int) -> figures.Figure:
    """有利子負債。sources は足した項目と行。"""
    p_merged = listMergedLines(x_saved, x_year)
    if not p_merged:
        return addParts(
            [itemPart(x_saved, x_year, item) for item in (*BORROWINGS, LEASE)]
        )
    p_parts = [linePart(x_saved, x_year, row, MERGED_LINE) for row in p_merged]
    p_parts += uncoveredParts(x_saved, x_year, p_merged, BORROWINGS)
    p_parts += uncoveredBondParts(x_saved, x_year, p_merged, x_isNoncurrent=False)
    p_parts += uncoveredBondParts(x_saved, x_year, p_merged, x_isNoncurrent=True)
    if includesLease(p_merged):
        p_parts += uncoveredLeaseParts(x_saved, x_year, p_merged)
    else:
        p_parts += leaseParts(x_saved, x_year)
    return addParts(p_parts)


def longTermDebt(x_saved: SavedCompany, x_year: int) -> figures.Figure:
    """長期の有利子負債。流動と固定が1行にまとまった年度は「データ不足」。"""
    p_merged = listMergedLines(x_saved, x_year)
    if not p_merged:
        p_parts = [itemPart(x_saved, x_year, LONG_TERM_BORROWINGS)]
        p_parts += longTermBondParts(x_saved, x_year)
        return addParts(p_parts + [longTermLeasePart(x_saved, x_year)])
    p_longLines = listLongLines(x_saved, x_year, p_merged)
    if listCurrentLines(x_saved, x_year, p_longLines):
        return buildNoValue(
            "長期の有利子負債",
            x_year,
            x_saved.years[x_year].rows.period_end,
            figures.MISSING,
            NOT_SEPARATED,
        )
    p_parts = [linePart(x_saved, x_year, row, MERGED_LINE) for row in p_longLines]
    p_parts += uncoveredParts(x_saved, x_year, p_merged, (LONG_TERM_BORROWINGS,))
    p_parts += uncoveredBondParts(x_saved, x_year, p_merged, x_isNoncurrent=True)
    # まとめた行が社債を含まない年度。保存した値が「データ不足」なら足さない。
    if (
        not includesBonds(p_merged)
        and x_saved.item(x_year, "bonds").status != figures.MISSING
    ):
        p_parts += longTermBondParts(x_saved, x_year)
    if not includesLease(p_longLines):
        p_parts.append(longTermLeasePart(x_saved, x_year))
    return addParts(p_parts)


def inventories(x_saved: SavedCompany, x_year: int) -> figures.Figure:
    """3科目の合計。そろわない年度は、3科目を全部含む行の値。"""
    p_total = addParts([itemPart(x_saved, x_year, item) for item in INVENTORY_ITEMS])
    if p_total.status == figures.HAS_VALUE:
        return p_total
    p_row = next(
        (
            row
            for row in listBalanceLines(x_saved, x_year)
            if set(INVENTORY_ITEMS) <= set(row.merged_items)
        ),
        None,
    )
    if p_row is None:
        return p_total
    p_line = linePart(x_saved, x_year, p_row, INVENTORY_LINE)
    if p_line.status != figures.HAS_VALUE:
        return p_line
    return replace(p_line, notes=(INVENTORY_NOTE,))


def interestExpense(x_saved: SavedCompany, x_year: int) -> figures.Figure:
    """損益計算書の値。なければ営業活動の区分の「支払利息」の行の大きさ。"""
    p_item = itemPart(x_saved, x_year, "interest_expense")
    p_year = x_saved.years.get(x_year)
    if p_item.status == figures.HAS_VALUE or p_year is None:
        return p_item
    p_rows = listInterestRows(p_year)
    if not p_rows:
        return p_item
    return addParts(
        [linePart(x_saved, x_year, absoluteRow(row), INTEREST_LINE) for row in p_rows]
    )


def listInterestRows(x_year: store.FinYear) -> list:
    """営業活動の区分の「支払利息」の行。同じ要素名の行は1つにする。"""
    p_rows = {
        row.concept: row
        for row in x_year.rows.rows
        if row.section in OPERATING_SECTIONS
        and row.written != DASH
        and row.row_name is not None
        and items.normalizeName(row.row_name) == INTEREST_NAME
    }
    return list(p_rows.values())


def absoluteRow(x_row):
    """符号を外した行。数値でない行はそのまま。"""
    if x_row.value is None:
        return x_row
    return replace(x_row, value=abs(x_row.value))


def addParts(x_parts: list[figures.Figure]) -> figures.Figure:
    """足し合わせる値の合計。全部に値があるときだけ、sources をつなぐ。"""
    p_total = figures.combine(lambda *x_values: sum(x_values, Decimal(0)), *x_parts)
    if p_total.status != figures.HAS_VALUE:
        return p_total
    p_sources = tuple(source for part in x_parts for source in part.sources)
    return replace(p_total, sources=p_sources)


def listBalanceLines(x_saved: SavedCompany, x_year: int) -> list:
    """明細と「－」を除いた行。同じ要素名の行は1つにする。"""
    p_year = x_saved.years.get(x_year)
    if p_year is None:
        return []
    p_lines = {
        row.concept: row
        for row in p_year.rows.rows
        if row.section not in SCHEDULE_SECTIONS and row.written != DASH
    }
    return list(p_lines.values())


def listMergedLines(x_saved: SavedCompany, x_year: int) -> list:
    """借入の科目か社債を2つ以上含む行。"""
    return [
        row
        for row in listBalanceLines(x_saved, x_year)
        if len(set(row.merged_items) & set(BORROWINGS)) >= 2
    ]


def findSide(x_saved: SavedCompany, x_year: int, x_concept: str) -> bool | None:
    """要素の行の区分。固定は True、流動は False。区分で決まらなければ None。"""
    p_sides = {
        row.section in NONCURRENT_SECTIONS
        for row in x_saved.years[x_year].rows.rows
        if row.concept == x_concept
        and row.section not in (*UNDIVIDED_SECTIONS, *SCHEDULE_SECTIONS)
    }
    return p_sides.pop() if len(p_sides) == 1 else None


def listLineSides(x_saved: SavedCompany, x_year: int, x_row) -> set[bool]:
    """まとめた行の区分。区分で決まらなければ、含む借入の科目で決める。"""
    p_side = findSide(x_saved, x_year, x_row.concept)
    if p_side is not None:
        return {p_side}
    return {ITEM_SIDES[item] for item in x_row.merged_items if item in ITEM_SIDES}


def listCurrentLines(x_saved: SavedCompany, x_year: int, x_merged: list) -> list:
    """流動負債の分を含むまとめた行。"""
    return [row for row in x_merged if False in listLineSides(x_saved, x_year, row)]


def listLongLines(x_saved: SavedCompany, x_year: int, x_merged: list) -> list:
    """固定負債の分を含むまとめた行。"""
    return [row for row in x_merged if True in listLineSides(x_saved, x_year, row)]


def includesLease(x_lines: list) -> bool:
    return any(LEASE in row.merged_items for row in x_lines)


def uncoveredLeaseParts(x_saved, x_year, x_merged) -> list[figures.Figure]:
    """まとめた行がリース債務を含まない区分（流動・固定）のリース負債の行。"""
    p_sides = (
        (listCurrentLines(x_saved, x_year, x_merged), False),
        (listLongLines(x_saved, x_year, x_merged), True),
    )
    return [
        linePart(x_saved, x_year, row, LEASE_LINE)
        for lines, isNoncurrent in p_sides
        if not includesLease(lines)
        for row in listDebtLines(x_saved, x_year, LEASE, (isNoncurrent,))
    ]


def uncoveredBondParts(
    x_saved, x_year, x_merged, x_isNoncurrent
) -> list[figures.Figure]:
    """社債を含むまとめた行が片方の区分だけの年度の、もう片方の区分の社債の行。

    保存した社債の値は流動と固定の和のことがあるので、行の金額を使う。
    どのまとめた行も社債を含まない年度は、保存した社債が「データ不足」のときだけ、
    その区分の社債の行を足す（値があれば、全体は uncoveredParts が保存した値を、
    長期の分は longTermBondParts が固定負債の行を足す）。
    """
    p_listLines = listLongLines if x_isNoncurrent else listCurrentLines
    p_sideLines = p_listLines(x_saved, x_year, x_merged)
    p_isSavedMissing = x_saved.item(x_year, "bonds").status == figures.MISSING
    if includesBonds(p_sideLines) or not (includesBonds(x_merged) or p_isSavedMissing):
        return []
    return bondLineParts(x_saved, x_year, x_isNoncurrent)


def bondLineParts(x_saved, x_year, x_isNoncurrent) -> list[figures.Figure]:
    """固定負債（x_isNoncurrent が False なら流動負債）の社債の行の値。"""
    return [
        linePart(x_saved, x_year, row, BOND_LINE)
        for row in listBondLines(x_saved, x_year, x_isNoncurrent)
    ]


def longTermBondParts(x_saved: SavedCompany, x_year: int) -> list[figures.Figure]:
    """固定負債の社債。保存した値を流動と固定に分けられなければ「データ不足」。

    保存した値が「データ不足」でも、固定負債の社債の行があればその金額を使う。
    """
    p_bonds = itemPart(x_saved, x_year, "bonds")
    # 値がある（0でない）か「データ不足」なら、固定負債の行を使う。
    p_usesRows = (
        p_bonds.status in (figures.HAS_VALUE, figures.MISSING) and p_bonds.value != 0
    )
    p_noncurrent = bondLineParts(x_saved, x_year, x_isNoncurrent=True)
    if p_usesRows and p_noncurrent:
        return p_noncurrent
    if p_bonds.status != figures.HAS_VALUE or p_bonds.value == 0:
        return [p_bonds]
    if isCurrentBondsOnly(x_saved, x_year, p_bonds.value):
        return []
    return [
        buildNoValue(
            "固定負債の社債",
            x_year,
            x_saved.years[x_year].rows.period_end,
            figures.MISSING,
            NO_NONCURRENT_BOND,
        )
    ]


def isCurrentBondsOnly(x_saved: SavedCompany, x_year: int, x_total: Decimal) -> bool:
    """流動の社債の行だけで、保存した社債の値 x_total になるか。"""
    p_rows = x_saved.years[x_year].rows
    # 流動と固定を分けない行があれば、固定の分が含まれるかもしれない。
    p_undivided = ITEM_MAP.concepts("bonds", p_rows.standard, p_rows.consolidated)
    if any(
        row.concept in p_undivided and findSide(x_saved, x_year, row.concept) is None
        for row in listBalanceLines(x_saved, x_year)
    ):
        return False
    p_current = listBondLines(x_saved, x_year, x_isNoncurrent=False)
    return x_total == sum(row.value or 0 for row in p_current)


def listBondLines(x_saved: SavedCompany, x_year: int, x_isNoncurrent: bool) -> list:
    """固定負債（x_isNoncurrent が False なら流動負債）の社債の行。"""
    return listDebtLines(x_saved, x_year, "bonds", (x_isNoncurrent,))


def includesBonds(x_lines: list) -> bool:
    return any("bonds" in row.merged_items for row in x_lines)


def uncoveredParts(x_saved, x_year, x_merged, x_items) -> list[figures.Figure]:
    """どのまとめた行にも含まれない科目の値。「データ不足」の科目は足さない。

    まとめた行の区分にない借入の科目は、名前に含まれていても行には含まれない。
    """
    p_covered = set()
    for row in x_merged:
        p_sides = listLineSides(x_saved, x_year, row)
        p_covered.update(
            item
            for item in row.merged_items
            if item not in ITEM_SIDES or ITEM_SIDES[item] in p_sides
        )
    p_parts = (
        itemPart(x_saved, x_year, item) for item in x_items if item not in p_covered
    )
    return [part for part in p_parts if part.status != figures.MISSING]


def itemPart(x_saved: SavedCompany, x_year: int, x_item: str) -> figures.Figure:
    """45項目の1つの値と、その出どころ。"""
    p_figure = x_saved.item(x_year, x_item)
    if p_figure.status != figures.HAS_VALUE:
        return p_figure
    p_result = x_saved.years[x_year].items[x_item]
    p_source = figures.RowSource(
        ITEMS[x_item].label,
        p_result.row_name,
        p_figure.value,
        p_result.doc_id,
        *x_saved.origin(x_year, p_result.doc_id),
    )
    return replace(p_figure, sources=(p_source,))


def linePart(x_saved, x_year, x_row, x_label) -> figures.Figure:
    """書類の1行の値と、その出どころ。数値でない行は「要確認」。"""
    # 値のない行は、明細表の「－」（0）か、数値として読めない行。
    if x_row.value is None and x_row.written != DASH:
        return buildNoValue(
            x_row.row_name,
            x_year,
            x_saved.years[x_year].rows.period_end,
            figures.NEEDS_REVIEW,
            f"数値として読めない：{x_row.written}",
        )
    p_amount = Decimal(x_row.value or 0)
    p_source = figures.RowSource(
        x_label,
        x_row.row_name,
        p_amount,
        x_row.doc_id,
        x_row.source,
        x_row.fetched_at,
    )
    return figures.Figure(p_amount, figures.HAS_VALUE, sources=(p_source,))


def listDebtLines(
    x_saved: SavedCompany, x_year: int, x_item: str, x_sides: tuple[bool, ...]
) -> list:
    """社債かリース債務の、x_sides の区分（True が固定）の行。

    対応表の要素名の行が対象。区分は行の section で決め、決まらなければ
    足す行の並び（流動、固定の順）で決める。
    """
    p_year = x_saved.years.get(x_year)
    if p_year is None:
        return []
    p_standard = p_year.rows.standard
    p_start = NONCURRENT_BOND_START.get(p_standard) if x_item == "bonds" else 1
    p_tableSides = {
        concept: index >= p_start
        for index, slot in enumerate(ITEM_MAP.parts(x_item, p_standard))
        for concept in slot
    }
    p_single = ITEM_MAP.concepts(x_item, p_standard, p_year.rows.consolidated)
    p_lines = []
    for row in listBalanceLines(x_saved, x_year):
        if row.concept not in p_tableSides and row.concept not in p_single:
            continue
        p_side = findSide(x_saved, x_year, row.concept)
        if p_side is None:
            p_side = p_tableSides.get(row.concept)
        if p_side in x_sides:
            p_lines.append(row)
    return p_lines


def leaseParts(x_saved: SavedCompany, x_year: int) -> list[figures.Figure]:
    """流動と固定のリース負債の行。なければ保存したリース債務の値。"""
    p_lines = listDebtLines(x_saved, x_year, LEASE, (False, True))
    if not p_lines:
        return [itemPart(x_saved, x_year, LEASE)]
    return [linePart(x_saved, x_year, row, LEASE_LINE) for row in p_lines]


def longTermLeasePart(x_saved: SavedCompany, x_year: int) -> figures.Figure:
    """固定負債の行、明細表の1年超の行、リース債務が0の順で確かめる。"""
    p_lines = listDebtLines(x_saved, x_year, LEASE, (True,))
    p_year = x_saved.years.get(x_year)
    if not p_lines and p_year is not None:
        p_lines = [row for row in p_year.rows.rows if isLongTermLeaseSchedule(row)]
    if p_lines:
        return addParts(
            [linePart(x_saved, x_year, row, LONG_TERM_LEASE) for row in p_lines]
        )
    p_lease = itemPart(x_saved, x_year, LEASE)
    if p_year is None or p_lease.value == 0:
        return p_lease
    return buildNoValue(
        "長期のリース債務",
        x_year,
        p_year.rows.period_end,
        figures.MISSING,
        NO_LONG_TERM_LEASE,
    )


def isLongTermLeaseSchedule(x_row) -> bool:
    """借入金等明細表の、1年超のリースの行か。"""
    if x_row.section != DEBT_SECTION or x_row.row_name is None:
        return False
    p_line = debt_schedule.classify(x_row.row_name)
    return p_line == debt_schedule.ScheduleLine(LEASE, "noncurrent")


def fiscalYear(x_periodEnd: date) -> int:
    """決算期の終了日から3か月を引いた日の西暦年。"""
    return x_periodEnd.year if x_periodEnd.month > 3 else x_periodEnd.year - 1


def loadCompany(
    x_conn: sqlite3.Connection, x_companies: dict[str, store.Company], x_code: str
) -> SavedCompany:
    """1社の保存データ。評価できなければ CompanyFailure。"""
    p_company = x_companies.get(x_code)
    if p_company is None:
        raise CompanyFailure((NOT_LISTED,))
    # load_years は新しい順。古い順に入れて、同じ年度は終了日が新しい方を残す。
    p_years = {
        fiscalYear(year.rows.period_end): year
        for year in reversed(store.load_years(x_conn, x_code))
    }
    p_prices = store.load_prices(x_conn, x_code)
    p_latestPrice = next(
        (price for price in reversed(p_prices) if price.close is not None), None
    )
    p_reasons = []
    if not p_years:
        p_reasons.append(NO_FINANCIALS)
    if p_latestPrice is None:
        p_reasons.append(NO_PRICES)
    if p_reasons:
        raise CompanyFailure(tuple(p_reasons))
    p_latestYear = max(p_years)
    return SavedCompany(
        p_company,
        p_years,
        p_prices,
        p_latestYear,
        p_years[p_latestYear].rows.period_end,
        p_latestPrice,
    )
