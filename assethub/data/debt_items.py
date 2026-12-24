"""借入の5項目を、貸借対照表の行と明細表の行から決める。入出力はしない。

003-SPEC-03、003-SPEC-04、003-SPEC-06、003-SPEC-07、003-SPEC-10。
"""

from assethub.data import debt_schedule
from assethub.data.extract import (
    DASH,
    DEBT_SECTION,
    SCHEDULE_SECTIONS,
    UNREADABLE_CONCEPT,
    Row,
    YearRows,
)
from assethub.data.item_result import (
    FROM_SCHEDULE,
    HAS_VALUE,
    MISSING,
    UNCONFIRMED_TOTAL,
    ZERO_BY_SCHEDULE,
    ItemResult,
    buildBasis,
    findByConcept,
    findRow,
    matchesTotal,
    newestDocId,
)
from assethub.data.items import ItemMap, normalizeName

# 借入の5項目。
_ITEMS = (
    "short_term_borrowings",
    "commercial_papers",
    "current_portion_of_long_term_borrowings",
    "long_term_borrowings",
    "lease_obligations",
)
# 名前にこの語がある行は、借入の5項目のどれかかもしれない。
_DEBT_WORDS = ("借入", "リース", "コマーシャル")


def deriveDebtItems(
    x_rows: YearRows, x_itemMap: ItemMap, x_results: dict[str, ItemResult]
) -> dict[str, ItemResult]:
    """借入の5項目の結果。x_results は 002 の決まりの45項目の結果。

    貸借対照表に行がない項目は、明細表に金額があれば、その和にする。
    金額がなければ、明細表で確かめられる場合だけ0にする。
    """
    p_schedule = [row for row in x_rows.rows if row.section == DEBT_SECTION]
    # 明細表が読めない年度は、002 の結果のままにする。
    if any(row.concept == UNREADABLE_CONCEPT for row in p_schedule):
        return {item: x_results[item] for item in _ITEMS}
    p_lines = [
        row
        for row in x_rows.rows
        if row.section not in SCHEDULE_SECTIONS and row.written != DASH
    ]
    p_canBeZero = isZeroConfirmed(p_schedule)
    p_results = {}
    for item in _ITEMS:
        p_used = scheduleRows(p_schedule, item)
        if hasBalanceLine(p_lines, item, x_rows, x_itemMap):
            p_results[item] = x_results[item]
        elif any(row.written is None for row in p_used):
            p_results[item] = fromSchedule(p_used)
        elif p_canBeZero:
            p_results[item] = zeroBySchedule(p_schedule, p_used)
        else:
            p_results[item] = ItemResult(None, MISSING, UNCONFIRMED_TOTAL)
    return p_results


def scheduleRows(x_schedule: list[Row], x_item: str) -> list[Row]:
    """明細表の行のうち、項目に当たる行。リース債務は全部の区分。"""
    p_classified = ((row, debt_schedule.classify(row.row_name)) for row in x_schedule)
    return [
        row for row, line in p_classified if line is not None and line.item == x_item
    ]


def hasBalanceLine(
    x_lines: list[Row], x_item: str, x_rows: YearRows, x_itemMap: ItemMap
) -> bool:
    """貸借対照表に項目の行があるか。x_lines は「－」と明細の行を除いた行。"""
    p_concepts = x_itemMap.concepts(x_item, x_rows.standard, x_rows.consolidated)
    if findRow(x_lines, x_item, p_concepts, x_itemMap) is not None:
        return True
    return any(
        findByConcept(x_lines, slot) is not None
        for slot in x_itemMap.parts(x_item, x_rows.standard)
    )


def fromSchedule(x_used: list[Row]) -> ItemResult:
    """明細表の金額の和。「－」の行は0として、使った行に残す。"""
    return ItemResult(
        sum(row.value for row in x_used if row.written is None),
        HAS_VALUE,
        unit=max(row.unit for row in x_used),
        basis=buildBasis(FROM_SCHEDULE, x_used),
        doc_id=newestDocId(x_used),
    )


def isZeroConfirmed(x_schedule: list[Row]) -> bool:
    """明細表にない項目を0にできるか。

    どの項目か分からない借入の行に金額がなく、すべての表で合計が合う場合。
    """
    if any(isUnknownDebtRow(row) for row in x_schedule):
        return False
    p_tables = {}
    for row in x_schedule:
        # 明細表の行の concept は「表の番号-行の番号」。
        p_tables.setdefault(row.concept.split("-")[0], []).append(row)
    return all(isTotalMatched(table) for table in p_tables.values())


def isUnknownDebtRow(x_row: Row) -> bool:
    """借入やリースの名前なのに、どの項目にも当たらない行に、金額があるか。"""
    return (
        x_row.written is None
        and debt_schedule.classify(x_row.row_name) is None
        and any(word in normalizeName(x_row.row_name) for word in _DEBT_WORDS)
    )


def isTotalMatched(x_table: list[Row]) -> bool:
    """1つの表に「合計」の行があり、金額の行の和と合うか。"""
    p_totals = [row for row in x_table if row.is_total]
    p_parts = [row for row in x_table if not row.is_total and row.written is None]
    return bool(p_totals) and all(matchesTotal(total, p_parts) for total in p_totals)


def zeroBySchedule(x_schedule: list[Row], x_used: list[Row]) -> ItemResult:
    """明細表から0。合計の行、足した行、項目の「－」の行を根拠に残す。"""
    p_rows = [row for row in x_schedule if row.written is None or row in x_used]
    return ItemResult(
        0,
        HAS_VALUE,
        unit=max(row.unit for row in p_rows),
        basis=buildBasis(ZERO_BY_SCHEDULE, p_rows),
        doc_id=newestDocId(p_rows),
    )
