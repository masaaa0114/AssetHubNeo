"""借入の5項目を、貸借対照表の行と明細表の行から決める。入出力はしない。

003-SPEC-03、003-SPEC-04、003-SPEC-06、003-SPEC-07、003-SPEC-08、003-SPEC-09、
003-SPEC-10。
"""

from dataclasses import replace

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
    ADDED_LINE,
    FROM_SCHEDULE,
    HAS_VALUE,
    MISMATCH,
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
    行がある項目は明細表と比べ、合わなければ「データ不足」にする。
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
        p_balance = balanceRows(p_lines, item, x_rows, x_itemMap)
        if any(row is not None for row in p_balance):
            p_results[item] = decideWithBalance(
                p_balance, p_used, p_schedule, p_canBeZero, x_results[item]
            )
        else:
            p_results[item] = decideWithoutBalance(p_used, p_schedule, p_canBeZero)
    return p_results


def decideWithoutBalance(
    x_used: list[Row], x_schedule: list[Row], x_canBeZero: bool
) -> ItemResult:
    """貸借対照表に行がない項目。明細表の金額か、確かめられれば0。"""
    if any(row.written is None for row in x_used):
        return fromSchedule(x_used)
    if x_canBeZero:
        return zeroBySchedule(x_schedule, x_used)
    return unconfirmed()


def decideWithBalance(
    x_balance: list[Row | None],
    x_used: list[Row],
    x_schedule: list[Row],
    x_canBeZero: bool,
    x_result: ItemResult,
) -> ItemResult:
    """貸借対照表に行がある項目。x_result は 002 の決まりの結果。"""
    p_found = [row for row in x_balance if row is not None]
    # 数値として読めない行は比べず、002 の「要確認」のままにする。
    if any(row.written is not None for row in p_found):
        return x_result
    if x_used and not matchesSchedule(x_balance, x_used):
        return ItemResult(None, MISSING, MISMATCH)
    if len(p_found) == len(x_balance):
        return x_result
    # ここから下は、リース債務の流動か固定の、片方の行だけがある。
    if x_used:
        return fromSchedule(x_used)
    if x_canBeZero:
        return oneSideOnly(p_found, x_schedule)
    return unconfirmed()


def unconfirmed() -> ItemResult:
    return ItemResult(None, MISSING, UNCONFIRMED_TOTAL)


def scheduleRows(x_schedule: list[Row], x_item: str) -> list[Row]:
    """明細表の行のうち、項目に当たる行。リース債務は全部の区分。"""
    p_classified = ((row, debt_schedule.classify(row.row_name)) for row in x_schedule)
    return [
        row for row, line in p_classified if line is not None and line.item == x_item
    ]


def balanceRows(
    x_lines: list[Row], x_item: str, x_rows: YearRows, x_itemMap: ItemMap
) -> list[Row | None]:
    """貸借対照表の項目の行。x_lines は「－」と明細の行を除いた行。

    リース債務は [流動の行, 固定の行]、ほかは [行]。行がなければ None。
    """
    p_slots = x_itemMap.parts(x_item, x_rows.standard)
    if p_slots:
        # 対応表の parts は、流動、固定の順。
        return [findByConcept(x_lines, slot) for slot in p_slots]
    p_concepts = x_itemMap.concepts(x_item, x_rows.standard, x_rows.consolidated)
    return [findRow(x_lines, x_item, p_concepts, x_itemMap)]


def matchesSchedule(x_balance: list[Row | None], x_used: list[Row]) -> bool:
    """貸借対照表の行が、明細表の項目の行と合うか。

    明細表のリース債務が1年内と1年超に分かれていれば区分ごと、
    分かれていなければ、貸借対照表の行の和と全部の行を比べる。
    """
    p_terms = [debt_schedule.classify(row.row_name).term for row in x_used]
    if len(x_balance) == 1 or "all" in p_terms:
        return isWithinRounding([row for row in x_balance if row is not None], x_used)
    return all(
        isWithinRounding(
            [row], [used for used, term in zip(x_used, p_terms) if term == side]
        )
        for row, side in zip(x_balance, ("current", "noncurrent"))
        if row is not None
    )


def isWithinRounding(x_balance: list[Row], x_used: list[Row]) -> bool:
    """貸借対照表の行の和と、明細表の金額の行の和の差が、端数の幅に収まるか。

    明細表の「－」の行は0で、幅の行数に数えない。
    """
    p_total = replace(
        x_balance[0],
        value=sum(row.value for row in x_balance),
        unit=max(row.unit for row in x_balance),
    )
    return matchesTotal(p_total, [row for row in x_used if row.written is None])


def oneSideOnly(x_found: list[Row], x_schedule: list[Row]) -> ItemResult:
    """片方の行の値。もう片方は、合計の合う明細表に行がないので0。"""
    p_confirmed = [row for row in x_schedule if row.written is None]
    p_rows = x_found + p_confirmed
    return ItemResult(
        sum(row.value for row in x_found),
        HAS_VALUE,
        unit=max(row.unit for row in p_rows),
        basis=buildBasis(ADDED_LINE, x_found)
        + buildBasis(ZERO_BY_SCHEDULE, p_confirmed),
        doc_id=newestDocId(p_rows),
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
