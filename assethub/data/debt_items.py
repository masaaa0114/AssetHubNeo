"""借入の5項目を、貸借対照表の行と明細表の行から決める。入出力はしない。

003-SPEC-04、003-SPEC-06、003-SPEC-10。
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
    ItemResult,
    buildBasis,
    findByConcept,
    findRow,
    newestDocId,
)
from assethub.data.items import ItemMap

# 借入の5項目。
_ITEMS = (
    "short_term_borrowings",
    "commercial_papers",
    "current_portion_of_long_term_borrowings",
    "long_term_borrowings",
    "lease_obligations",
)


def deriveDebtItems(
    x_rows: YearRows, x_itemMap: ItemMap, x_results: dict[str, ItemResult]
) -> dict[str, ItemResult]:
    """借入の5項目の結果。x_results は 002 の決まりの45項目の結果。

    貸借対照表に行がない項目は、明細表に金額があれば、その和にする。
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
    p_results = {}
    for item in _ITEMS:
        p_used = scheduleRows(p_schedule, item)
        if hasBalanceLine(p_lines, item, x_rows, x_itemMap) or all(
            row.written is not None for row in p_used
        ):
            p_results[item] = x_results[item]
        else:
            p_results[item] = fromSchedule(p_used)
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
