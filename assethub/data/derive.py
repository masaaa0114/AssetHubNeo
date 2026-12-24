"""年度の行に訂正を重ね、45項目の値・状態・理由・根拠を作る。入出力はしない。

002-SPEC-09、002-SPEC-10、002-SPEC-11、002-SPEC-12、002-SPEC-13、002-SPEC-14、
002-SPEC-15、002-SPEC-16、002-SPEC-17、002-SPEC-32、002-SPEC-33。
"""

import re
from collections.abc import Callable, Hashable
from dataclasses import dataclass, field, replace
from decimal import Decimal

from assethub.data.extract import (
    BOND_SECTION,
    DASH,
    DEBT_SECTION,
    SHARE_SECTION,
    Row,
    YearRows,
)
from assethub.data.items import ITEMS, ItemMap, hasName, normalizeName

# 状態の値。保存も表示もこの文字。
HAS_VALUE = "値あり"
MISSING = "データ不足"
NEEDS_REVIEW = "要確認"
# 根拠の種類。
ZERO_BY_TOTAL = "合計の一致から0"
ADDED_LINE = "足した行"
# 「データ不足」の理由。
NOT_WRITTEN = "書類に記載がない"
UNCONFIRMED_TOTAL = "書類に記載がなく、合計で確かめられない"
UNCONFIRMED_PART = "足す行を確かめられない"
# 後ろに、書類の科目名を続ける。
IN_MERGED_LINE = "まとめた科目に含まれる："
UNREADABLE_SCHEDULE = "明細を読み取れない"
# 明細の行の区分。貸借対照表などの行として扱わず、訂正では丸ごと置き換える。
_SCHEDULE_SECTIONS = (SHARE_SECTION, BOND_SECTION, DEBT_SECTION)
# 株式の種類の名前に付く注記（"(注)1,2"、"※" など）。全角は半角にしてから除く。
_SHARE_NOTE = re.compile(r"\(?[注※*].*")

# 対応表にない名前の行が同じ区分にあると、0と確定できない項目と、その行の名前の語。
_BORROWING_ITEMS = (
    "short_term_borrowings",
    "current_portion_of_long_term_borrowings",
    "long_term_borrowings",
    "bonds",
)
_BORROWING_WORDS = ("借入", "社債")
_DEBT_ITEMS = (*_BORROWING_ITEMS, "lease_obligations")
_DEBT_WORDS = (*_BORROWING_WORDS, "リース")
# 有価証券も、同じ区分の未対応の行で0と確定できない。投資有価証券は別の科目。
_SECURITIES_WORDS = ("有価証券",)
_OTHER_SECURITIES_NAMES = ["投資有価証券"]
# 有形固定資産の取得は、名前にこの語がある未対応の行で0と確定できない。
_CAPEX_WORDS = ("固定資産の取得",)
# 有価証券は、流動資産の区分に加えて、非流動資産の行も見る。
_NONCURRENT_ASSETS = {
    "日本基準": "jppfs_cor:NoncurrentAssets",
    "IFRS": "jpigp_cor:NonCurrentAssetsIFRS",
}

# 合計の確認の式。(名前, 左辺 {項目: 符号}, 右辺の項目)。
_FORMULAS = (
    (
        "資産合計＝負債合計＋純資産合計",
        {"total_liabilities": 1, "net_assets": 1},
        "total_assets",
    ),
    (
        "売上高−売上原価＝売上総利益",
        {"net_sales": 1, "cost_of_sales": -1},
        "gross_profit",
    ),
)


@dataclass(frozen=True)
class Basis:
    """根拠に使った行。値は持たず、区分と要素名で行を指す。"""

    kind: str
    section: str
    # 区分の合計の行は、section と同じ要素名。
    concept: str


@dataclass(frozen=True)
class ItemResult:
    value: int | Decimal | str | None
    status: str
    reason: str | None = None
    unit: int | Decimal = 1
    row_name: str | None = None
    # 合計の一致から0にした根拠と、足した行。
    basis: list[Basis] = field(default_factory=list)
    # 値を取った行の書類 ID。
    doc_id: str | None = None


def notWritten() -> ItemResult:
    return ItemResult(None, MISSING, NOT_WRITTEN)


def overlay(x_rows: YearRows, x_correction: YearRows) -> YearRows:
    """訂正の書類の行を重ねる。引数は変えない。

    後に提出された書類の行だけが置き換えるので、重ねる順が違っても同じになる。
    """
    p_lines = [
        row
        for row in x_rows.rows + x_correction.rows
        if row.section not in _SCHEDULE_SECTIONS
    ]
    # 値は要素名ごと、行の置き場所（区分）は区分と要素名ごとに、新しいものを残す。
    p_values = newestByKey(p_lines, lambda x_row: x_row.concept)
    p_places = newestByKey(p_lines, lambda x_row: (x_row.section, x_row.concept))
    p_merged = [
        # 計算リンクのない訂正でも、区分の中の行の値を置き換える。
        replace(
            p_values[row.concept],
            section=row.section,
            is_total=row.is_total,
            sign=row.sign,
        )
        for row in p_places.values()
    ]
    # 明細は丸ごと置き換える。明細のない書類は、前の明細を変えない。
    for section in _SCHEDULE_SECTIONS:
        p_schedules = [
            [row for row in year.rows if row.section == section]
            for year in (x_rows, x_correction)
        ]
        p_merged += max(
            filter(None, p_schedules),
            key=lambda x_schedule: filingOrder(x_schedule[0]),
            default=[],
        )
    return replace(x_rows, rows=p_merged)


def newestByKey(x_rows: list[Row], x_key: Callable[[Row], Hashable]) -> dict:
    """キーごとの、提出が最も新しい行。並びはキーが最初に現れた順。"""
    p_newest = {}
    for row in x_rows:
        p_key = x_key(row)
        if p_key not in p_newest or filingOrder(row) > filingOrder(p_newest[p_key]):
            p_newest[p_key] = row
    return p_newest


def filingOrder(x_row: Row) -> tuple:
    """行の書類の提出の順。提出日時が同じなら書類 ID の順。"""
    return (x_row.submitted_at is not None, x_row.submitted_at, x_row.doc_id)


def derive_items(x_rows: YearRows, x_itemMap: ItemMap) -> dict[str, ItemResult]:
    """45項目の名前ごとの結果。並びは ITEMS の順。"""
    # 「－」の行は、記載がないものと同じ。
    p_recorded = [row for row in x_rows.rows if row.written != DASH]
    # 明細の行は値を持たないので、項目を探す対象にしない。
    p_lines = [row for row in p_recorded if row.section not in _SCHEDULE_SECTIONS]
    p_results = {}
    for item, definition in ITEMS.items():
        p_concepts = x_itemMap.concepts(item, x_rows.standard, x_rows.consolidated)
        p_row = findRow(p_lines, item, p_concepts, x_itemMap)
        p_slots = x_itemMap.parts(item, x_rows.standard)
        p_partRows = [findByConcept(p_lines, slot) for slot in p_slots]
        p_merged = findMergedRow(p_lines, item)
        if p_row is not None:
            p_results[item] = buildResult(p_row, definition.kind)
        elif any(p_partRows):
            p_results[item] = addParts(p_lines, item, p_slots, p_partRows, x_itemMap)
        elif p_merged is not None:
            p_reason = f"{IN_MERGED_LINE}{p_merged.row_name}"
            p_results[item] = ItemResult(None, MISSING, p_reason)
        else:
            p_results[item] = confirmZero(p_lines, item, x_rows.standard, x_itemMap)
    # 有無の2項目は科目の行がないので、明細の行から判定し直す。
    p_results["has_preferred_shares"] = judgePreferredShares(p_recorded)
    p_results["has_subordinated_bonds"] = judgeSubordinatedBonds(
        p_recorded, p_results["bonds"]
    )
    checkFormulas(p_results)
    return p_results


def judgePreferredShares(x_rows: list[Row]) -> ItemResult:
    """株式の明細が普通株式だけなら「なし」、他の種類があれば「あり」。"""
    p_lines = [row for row in x_rows if row.section == SHARE_SECTION]
    if not p_lines:
        return ItemResult(None, MISSING, UNREADABLE_SCHEDULE)
    p_hasOther = any(
        _SHARE_NOTE.sub("", normalizeName(row.row_name)) != "普通株式"
        for row in p_lines
    )
    return buildFlag(p_hasOther, newestDocId(p_lines))


def judgeSubordinatedBonds(x_rows: list[Row], x_bonds: ItemResult) -> ItemResult:
    """社債の明細の銘柄名に「劣後」があれば「あり」、なければ「なし」。

    明細が読めなくても、社債の残高が0と確かめられれば「なし」。
    """
    p_lines = [row for row in x_rows if row.section == BOND_SECTION]
    if p_lines:
        p_exists = any("劣後" in normalizeName(row.row_name) for row in p_lines)
        return buildFlag(p_exists, newestDocId(p_lines))
    if x_bonds.value == 0:
        return buildFlag(False, x_bonds.doc_id)
    return ItemResult(None, MISSING, UNREADABLE_SCHEDULE)


def buildFlag(x_exists: bool, x_docId: str | None) -> ItemResult:
    """有無の項目の値。"""
    return ItemResult("あり" if x_exists else "なし", HAS_VALUE, doc_id=x_docId)


def checkFormulas(x_results: dict[str, ItemResult]) -> None:
    """合計が合わない式の3つの値を、値は変えずに「要確認」にする。"""
    for name, terms, total in _FORMULAS:
        p_items = [*terms, total]
        p_compared = [x_results[item] for item in p_items]
        if any(result.value is None for result in p_compared):
            continue
        p_sum = sum(x_results[item].value * sign for item, sign in terms.items())
        # 式はどちらも、足した項目の数が2。
        p_allowed = max(result.unit for result in p_compared) * 2
        if abs(x_results[total].value - p_sum) <= p_allowed:
            continue
        for item in p_items:
            x_results[item] = replace(
                x_results[item], status=NEEDS_REVIEW, reason=f"合計が合わない：{name}"
            )


def addParts(
    x_rows: list[Row],
    x_item: str,
    x_slots: tuple[tuple[str, ...], ...],
    x_partRows: list[Row | None],
    x_itemMap: ItemMap,
) -> ItemResult:
    """足す行の和。記載のない行は、属する区分で0と確かめられる場合だけ0とする。"""
    p_added = [row for row in x_partRows if row is not None]
    p_unreadable = next((row for row in p_added if row.written is not None), None)
    if p_unreadable is not None:
        return buildResult(p_unreadable, ITEMS[x_item].kind)
    p_missing = [
        x_itemMap.sectionsOfPart(slot)
        for slot, row in zip(x_slots, x_partRows)
        if row is None
    ]
    # 記載のない行が同じ区分に2本以上あっても、区分の確認は1回。
    p_totals = dict.fromkeys(total for totals in p_missing for total in totals)
    p_used, p_failure = confirmSections(x_rows, x_item, tuple(p_totals), x_itemMap)
    # 記載のない行は、まとめた行に含まれるかもしれないので、0にできない。
    p_isHidden = bool(p_missing) and findMergedRow(x_rows, x_item) is not None
    if p_isHidden or not all(p_missing) or p_failure is not None:
        return ItemResult(None, MISSING, UNCONFIRMED_PART)
    p_lines = p_added + p_used
    return ItemResult(
        sum(row.value for row in p_added),
        HAS_VALUE,
        unit=max(row.unit for row in p_lines),
        basis=buildBasis(ADDED_LINE, p_added) + buildBasis(ZERO_BY_TOTAL, p_used),
        doc_id=newestDocId(p_lines),
    )


def confirmZero(
    x_rows: list[Row], x_item: str, x_standard: str | None, x_itemMap: ItemMap
) -> ItemResult:
    """書類に行がない項目の結果。

    属する区分のすべてで、合計と内訳の和が合えば0にする。
    """
    p_sections = x_itemMap.sections(x_item, x_standard)
    if not p_sections:
        return notWritten()
    p_used, p_failure = confirmSections(x_rows, x_item, p_sections, x_itemMap)
    if p_failure is None and mayHoldDeeper(x_rows, x_item, x_standard, x_itemMap):
        p_failure = UNCONFIRMED_TOTAL
    if p_failure is not None:
        return ItemResult(None, MISSING, p_failure)
    return ItemResult(
        0,
        HAS_VALUE,
        unit=max(row.unit for row in p_used),
        basis=buildBasis(ZERO_BY_TOTAL, p_used),
        doc_id=newestDocId(p_used),
    )


def confirmSections(
    x_rows: list[Row], x_item: str, x_totals: tuple[str, ...], x_itemMap: ItemMap
) -> tuple[list[Row], str | None]:
    """区分ごとの0の確認。確認に使った行と、確かめられない理由（なければ None）。"""
    p_used = []
    p_failure = None
    for total in x_totals:
        p_lines = [row for row in x_rows if row.section == total]
        p_totalRow = next((row for row in p_lines if row.is_total), None)
        # 合計の行がなければ（計算リンクがない場合を含む）、確かめられない。
        if p_totalRow is None:
            p_failure = NOT_WRITTEN
            continue
        p_parts = [row for row in p_lines if not row.is_total]
        if not matchesTotal(p_totalRow, p_parts) or mayHoldBalance(
            x_item, p_parts, x_itemMap
        ):
            return p_used, UNCONFIRMED_TOTAL
        p_used.extend([p_totalRow, *p_parts])
    return p_used, p_failure


def mayHoldDeeper(
    x_rows: list[Row], x_item: str, x_standard: str | None, x_itemMap: ItemMap
) -> bool:
    """区分の内訳の確認では見ない行に、項目の残高を含むかもしれない行があるか。"""
    # 有価証券は、確認に使わない非流動資産を見る。
    if x_item == "securities":
        p_noncurrent = rowsBelow(x_rows, _NONCURRENT_ASSETS.get(x_standard))
        return mayHoldSecurities(p_noncurrent, x_itemMap)
    # 有形固定資産の取得は、投資活動の下の階層まで見る。
    if x_item == "capex":
        p_investing = [
            row
            for total in x_itemMap.sections(x_item, x_standard)
            for row in rowsBelow(x_rows, total)
        ]
        return mayHoldCapex(p_investing, x_itemMap)
    return False


def buildBasis(x_kind: str, x_rows: list[Row]) -> list[Basis]:
    return [Basis(x_kind, row.section, row.concept) for row in x_rows]


def matchesTotal(x_total: Row, x_parts: list[Row]) -> bool:
    """差が「表示の単位×足した項目の数」以内か。単位が違えば大きい方を使う。"""
    p_rows = [x_total, *x_parts]
    if any(row.written is not None for row in p_rows):
        return False
    p_difference = x_total.value - sum(row.value * row.sign for row in x_parts)
    return abs(p_difference) <= max(row.unit for row in p_rows) * len(x_parts)


def mayHoldBalance(x_item: str, x_rows: list[Row], x_itemMap: ItemMap) -> bool:
    """区分の内訳に、項目の残高を含むかもしれない行があるか。"""
    # コマーシャル・ペーパーは、借入金や社債のまとめた行に含まれることもある。
    if x_item == "commercial_papers":
        return any(
            set(row.merged_items) & set(_BORROWING_ITEMS) for row in x_rows
        ) or hasUnknownLine(x_rows, _BORROWING_WORDS, x_itemMap)
    if x_item == "securities":
        return mayHoldSecurities(x_rows, x_itemMap)
    return x_item in _DEBT_ITEMS and hasUnknownLine(x_rows, _DEBT_WORDS, x_itemMap)


def mayHoldSecurities(x_rows: list[Row], x_itemMap: ItemMap) -> bool:
    """投資有価証券でない、対応表にない有価証券の行があるか。"""
    p_rows = [
        row for row in x_rows if not hasName(_OTHER_SECURITIES_NAMES, row.row_name)
    ]
    return hasUnknownLine(p_rows, _SECURITIES_WORDS, x_itemMap)


def mayHoldCapex(x_rows: list[Row], x_itemMap: ItemMap) -> bool:
    """無形固定資産だけでない、対応表にない固定資産の取得の行があるか。"""
    p_rows = [row for row in x_rows if not isIntangibleOnly(row.row_name)]
    return hasUnknownLine(p_rows, _CAPEX_WORDS, x_itemMap)


def isIntangibleOnly(x_rowName: str | None) -> bool:
    """行の名前が、無形固定資産だけを指すか。"""
    if x_rowName is None:
        return False
    p_name = normalizeName(x_rowName)
    return "無形固定資産" in p_name and "有形" not in p_name


def rowsBelow(x_rows: list[Row], x_total: str | None) -> list[Row]:
    """区分の内訳と、その内訳の行が区分であれば、下の階層の内訳。"""
    p_found = []
    p_totals = [x_total]
    # 見ている間に、下の階層の区分が後ろに足される。
    for total in p_totals:
        for row in x_rows:
            if row.section == total and not row.is_total:
                p_found.append(row)
                if row.concept not in p_totals:
                    p_totals.append(row.concept)
    return p_found


def hasUnknownLine(
    x_rows: list[Row], x_words: tuple[str, ...], x_itemMap: ItemMap
) -> bool:
    """名前に x_words のどれかがある、対応表にない行があるか。"""
    return any(
        row.row_name is not None
        and any(word in normalizeName(row.row_name) for word in x_words)
        and not x_itemMap.isKnownLine(row.concept, row.row_name)
        for row in x_rows
    )


def newestDocId(x_rows: list[Row]) -> str | None:
    """提出が最も新しい行の書類 ID。提出日時のない行は、ある行より古いとする。"""
    return max(
        x_rows, key=lambda x_row: (x_row.submitted_at is not None, x_row.submitted_at)
    ).doc_id


def findRow(
    x_rows: list[Row], x_item: str, x_concepts: tuple[str, ...], x_itemMap: ItemMap
) -> Row | None:
    """項目を表す行。要素名の優先順で探し、なければ行の名前で探す。"""
    p_row = findByConcept(x_rows, x_concepts)
    if p_row is not None:
        return p_row
    # 会社独自の要素の行は、要素名では引けない。
    return next(
        (row for row in x_rows if x_itemMap.itemOfName(row.row_name) == x_item),
        None,
    )


def findMergedRow(x_rows: list[Row], x_item: str) -> Row | None:
    """項目が含まれる、最初のまとめた行。"""
    return next((row for row in x_rows if x_item in row.merged_items), None)


def findByConcept(x_rows: list[Row], x_concepts: tuple[str, ...]) -> Row | None:
    """要素名の優先順で、最初に見つかる行。"""
    for concept in x_concepts:
        for row in x_rows:
            if row.concept == concept:
                return row
    return None


def buildResult(x_row: Row | None, x_kind: str) -> ItemResult:
    """1行で表す項目の結果。"""
    if x_row is None:
        return notWritten()
    if x_row.written is not None:
        return ItemResult(
            None,
            NEEDS_REVIEW,
            f"数値として読めない：{x_row.written}",
            x_row.unit,
            x_row.row_name,
            doc_id=x_row.doc_id,
        )
    p_value = Decimal(x_row.value) if x_kind == "decimal" else x_row.value
    return ItemResult(
        p_value,
        HAS_VALUE,
        unit=x_row.unit,
        row_name=x_row.row_name,
        doc_id=x_row.doc_id,
    )
