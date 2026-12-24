"""借入の5項目を、貸借対照表の行と明細表の行から決める。入出力はしない。

003-SPEC-03、003-SPEC-04、003-SPEC-05、003-SPEC-06、003-SPEC-07、003-SPEC-08、
003-SPEC-09、003-SPEC-10、003-SPEC-11、003-SPEC-12、003-SPEC-13。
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
    IN_MERGED_LINE,
    MISMATCH,
    MISSING,
    UNCONFIRMED_TOTAL,
    UNREADABLE_DEBT_SCHEDULE,
    ZERO_BY_SCHEDULE,
    ItemResult,
    buildBasis,
    findByConcept,
    findMergedRow,
    findRow,
    hasUnknownLine,
    matchesTotal,
    newestDocId,
    rowsBelow,
)
from assethub.data.items import ItemMap, normalizeName

_SHORT = "short_term_borrowings"
_CURRENT = "current_portion_of_long_term_borrowings"
_LONG = "long_term_borrowings"
# 借入の5項目。
_ITEMS = (
    _SHORT,
    "commercial_papers",
    _CURRENT,
    _LONG,
    "lease_obligations",
)
_THREE_BORROWINGS = (_SHORT, _CURRENT, _LONG)
# 対応表にない「借入」の行を探す、負債の区分。銀行は Liabilities だけを持つ。
_LIABILITY_TOTALS = (
    "jppfs_cor:Liabilities",
    "jppfs_cor:CurrentLiabilities",
    "jppfs_cor:NoncurrentLiabilities",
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
    三つの借入金に明細表を使わない年度は、その3項目を decideUnused で決める。
    """
    p_schedule = [row for row in x_rows.rows if row.section == DEBT_SECTION]
    p_lines = [
        row
        for row in x_rows.rows
        if row.section not in SCHEDULE_SECTIONS and row.written != DASH
    ]
    p_balances = {
        item: balanceRows(p_lines, item, x_rows, x_itemMap) for item in _ITEMS
    }
    if any(row.concept == UNREADABLE_CONCEPT for row in p_schedule):
        p_results = decideUnreadable(p_balances, x_results)
    else:
        p_results = decideReadable(p_balances, p_schedule, x_results)
    # 明細表を使わない項目は、明細表で決めた結果を置き換える。
    return p_results | decideUnused(
        p_schedule, p_balances, p_lines, x_itemMap, x_results
    )


def decideReadable(
    x_balances: dict[str, list[Row | None]],
    x_schedule: list[Row],
    x_results: dict[str, ItemResult],
) -> dict[str, ItemResult]:
    """明細表が読めた年度の、借入の5項目の結果。"""
    p_canBeZero = isZeroConfirmed(x_schedule)
    p_results = {}
    for item in _ITEMS:
        p_used = scheduleRows(x_schedule, item)
        p_balance = x_balances[item]
        if any(row is not None for row in p_balance):
            p_results[item] = decideWithBalance(
                p_balance, p_used, x_schedule, p_canBeZero, x_results[item]
            )
        else:
            p_results[item] = decideWithoutBalance(p_used, x_schedule, p_canBeZero)
    # 短期借入金の行に1年内の分が含まれうる年度は、2項目をまとめて決め直す。
    p_shortLine = x_balances[_SHORT][0]
    p_current = scheduleRows(x_schedule, _CURRENT)
    if (
        p_shortLine is not None
        and x_balances[_CURRENT][0] is None
        and hasPositiveAmount(p_current)
    ):
        p_results.update(
            splitShortLine(
                p_shortLine,
                scheduleRows(x_schedule, _SHORT),
                p_current,
                x_schedule,
                x_results[_SHORT],
            )
        )
    return p_results


def decideUnused(
    x_schedule: list[Row],
    x_balances: dict[str, list[Row | None]],
    x_lines: list[Row],
    x_itemMap: ItemMap,
    x_results: dict[str, ItemResult],
) -> dict[str, ItemResult]:
    """明細表を使わない三つの借入金の結果。使える年度は空。

    銀行（003-SPEC-13）は、002 の結果のままにする。まとめた行か知らない借入の行が
    ある年度（003-SPEC-12）は、行がある項目は 002 の結果、ない項目は「データ不足」。
    """
    if isBankSchedule(x_schedule):
        return {item: x_results[item] for item in _THREE_BORROWINGS}
    p_merged = next(
        (row for row in x_lines if set(row.merged_items) & set(_THREE_BORROWINGS)),
        None,
    )
    if p_merged is None and not hasUnknownBorrowingLine(x_lines, x_itemMap):
        return {}
    p_results = {}
    for item in _THREE_BORROWINGS:
        p_holder = findMergedRow(x_lines, item) or p_merged
        if x_balances[item][0] is not None:
            p_results[item] = x_results[item]
        elif p_holder is not None:
            p_reason = f"{IN_MERGED_LINE}{p_holder.row_name}"
            p_results[item] = ItemResult(None, MISSING, p_reason)
        else:
            p_results[item] = unconfirmed()
    return p_results


def isBankSchedule(x_schedule: list[Row]) -> bool:
    """借入金が「借用金」で書かれた、銀行の明細表か。"""
    return any(
        row.row_name is not None and "借用金" in normalizeName(row.row_name)
        for row in x_schedule
    )


def hasUnknownBorrowingLine(x_lines: list[Row], x_itemMap: ItemMap) -> bool:
    """負債の区分と下の階層に、対応表にない「借入」の行があるか。"""
    return any(
        hasUnknownLine(rowsBelow(x_lines, total), ("借入",), x_itemMap)
        for total in _LIABILITY_TOTALS
    )


def decideUnreadable(
    x_balances: dict[str, list[Row | None]], x_results: dict[str, ItemResult]
) -> dict[str, ItemResult]:
    """明細表が読めない年度（003-SPEC-11）。

    貸借対照表の行だけでは決まらない項目を「データ不足」にする。
    ほかは 002 の結果（行の値。リース債務は両方の行の和）のままにする。
    """
    p_results = {}
    for item in _ITEMS:
        p_isUndecided = any(row is None for row in x_balances[item])
        # 1年内の行がなければ、短期借入金の行は1年内の分を含むかもしれない。
        if item == _SHORT and x_balances[_CURRENT][0] is None:
            p_isUndecided = True
        p_results[item] = (
            ItemResult(None, MISSING, UNREADABLE_DEBT_SCHEDULE)
            if p_isUndecided
            else x_results[item]
        )
    return p_results


def hasPositiveAmount(x_used: list[Row]) -> bool:
    """明細表の行に、0より大きい金額があるか。"""
    return any(row.written is None and row.value > 0 for row in x_used)


def splitShortLine(
    x_line: Row,
    x_short: list[Row],
    x_current: list[Row],
    x_schedule: list[Row],
    x_result: ItemResult,
) -> dict[str, ItemResult]:
    """短期借入金の行を、明細表の短期と1年内に分ける（003-SPEC-05）。

    「短期＋1年内」と合うかを先に比べ、次に「短期」だけと比べる。
    x_result は短期借入金の 002 の決まりの結果。
    """
    p_current = fromSchedule(x_current)
    # 数値として読めない行は比べず、002 の「要確認」のままにする。
    if x_line.written is not None:
        return {_SHORT: x_result, _CURRENT: p_current}
    if isWithinRounding([x_line], x_short + x_current):
        p_short = shortFromSchedule(x_short, x_current, x_schedule)
        return {_SHORT: p_short, _CURRENT: p_current}
    if isWithinRounding([x_line], x_short):
        return {_SHORT: x_result, _CURRENT: p_current}
    p_mismatch = ItemResult(None, MISSING, MISMATCH)
    return {_SHORT: p_mismatch, _CURRENT: p_mismatch}


def shortFromSchedule(
    x_short: list[Row], x_current: list[Row], x_schedule: list[Row]
) -> ItemResult:
    """分けた後の短期借入金。明細表に金額がなければ0。"""
    # どの項目か分からない借入の行があれば、0にしない（003-SPEC-03）。
    p_isZero = all(row.written is not None for row in x_short)
    if p_isZero and any(isUnknownDebtRow(row) for row in x_schedule):
        return unconfirmed()
    if x_short:
        return fromSchedule(x_short)
    # 短期の行がないので、和に使った1年内の行を、0にした根拠に残す。
    return ItemResult(
        0,
        HAS_VALUE,
        unit=max(row.unit for row in x_current),
        basis=buildBasis(ZERO_BY_SCHEDULE, x_current),
        doc_id=newestDocId(x_current),
    )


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
    p_unknown = [row for row in x_schedule if isUnknownDebtRow(row)]
    # 銀行の「借用金」の内訳の「借入金」は、分からない行としない（003-SPEC-13）。
    if isBankSchedule(x_schedule):
        p_unknown = [
            row for row in p_unknown if normalizeName(row.row_name) != "借入金"
        ]
    if p_unknown:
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
