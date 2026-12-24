"""0にしてよいかを疑う行を探す。結果の状態は決めない。入出力はしない。

003-SPEC-14（plan §1.5 の条件A・B）。語は item_map.toml の [doubts] に書く。
"""

from collections.abc import Sequence

from assethub.data.extract import Row
from assethub.data.item_result import DEBT_ITEMS, rowsBelow
from assethub.data.items import DoubtRule, ItemMap, hasName, normalizeName

# コマーシャル・ペーパーは、借入金や社債のまとめた行に含まれることもある。
_MERGED_WITH_PAPERS = (
    "short_term_borrowings",
    "current_portion_of_long_term_borrowings",
    "long_term_borrowings",
    "bonds",
)
# 有価証券の語があっても、この名前の行は別の科目。
_OTHER_SECURITIES_NAMES = ["投資有価証券"]
# 有価証券は、流動資産の区分に加えて、非流動資産の行も見る。
_NONCURRENT_ASSETS = {
    "日本基準": "jppfs_cor:NoncurrentAssets",
    "IFRS": "jpigp_cor:NonCurrentAssetsIFRS",
}
# この名前の行は、その行の代わりに、すぐ下の内訳の行を見る。
_SUBTOTAL_NAME = "小計"


def isJapaneseDebtItem(x_item: str, x_standard: str | None) -> bool:
    """日本基準の借入の5項目か。003-SPEC-14 を当てず、002 の確認だけを使う。"""
    return x_standard == "日本基準" and x_item in DEBT_ITEMS


def findDoubtfulLines(
    x_rows: list[Row],
    x_item: str,
    x_total: str,
    x_standard: str | None,
    x_itemMap: ItemMap,
) -> list[Row]:
    """区分の内訳などにある、項目を含むかもしれない行。なければ空。

    x_rows は「－」と明細の行を除いた行、x_total は区分の合計の要素名。
    """
    p_lines = linesToCheck(x_rows, x_item, x_total, x_standard)
    p_rule = x_itemMap.doubts.get(x_item, DoubtRule())
    p_found = [
        row for row in p_lines if isDoubtfulName(row, x_item, x_standard, p_rule)
    ]
    p_found = [
        row for row in p_found if not x_itemMap.isKnownLine(row.concept, row.row_name)
    ]
    if x_item == "commercial_papers":
        p_found += [
            row for row in p_lines if set(row.merged_items) & set(_MERGED_WITH_PAPERS)
        ]
    return p_found


def findOtherAmounts(
    x_rows: list[Row],
    x_item: str,
    x_totals: tuple[str, ...],
    x_standard: str | None,
    x_itemMap: ItemMap,
) -> tuple[list[Row], list[Row]]:
    """区分の知らない行と、別の表の0でない金額の行。両方そろわなければどちらも空。

    x_rows は「－」と明細の行を除いた行、x_totals は項目が属する区分の全部。
    """
    p_unknown = [
        row
        for total in x_totals
        for row in linesToCheck(x_rows, x_item, total, x_standard)
        if not x_itemMap.isKnownLine(row.concept, row.row_name)
    ]
    p_rule = x_itemMap.doubts.get(x_item, DoubtRule())
    p_words = p_rule.amounts.get(x_standard, ())
    p_excepted = p_rule.except_amounts.get(x_standard, ())
    # 数値として読めない行は、value がない。
    p_others = [
        row
        for row in x_rows
        if row.value not in (None, 0) and hasWord(row.row_name, p_words, p_excepted)
    ]
    if not p_unknown or not p_others:
        return [], []
    return p_unknown, p_others


def linesToCheck(
    x_rows: list[Row], x_item: str, x_total: str, x_standard: str | None
) -> list[Row]:
    """条件を当てる行。区分の内訳の行で、項目によっては下の階層まで見る。"""
    # 有形固定資産の取得は、投資活動の下の階層まで見る。
    if x_item == "capex":
        return rowsBelow(x_rows, x_total)
    p_lines = [row for row in x_rows if row.section == x_total and not row.is_total]
    if not isJapaneseDebtItem(x_item, x_standard):
        p_lines = expandSubtotals(x_rows, p_lines)
    if x_item == "securities":
        p_lines += rowsBelow(x_rows, _NONCURRENT_ASSETS.get(x_standard))
    return p_lines


def expandSubtotals(x_rows: list[Row], x_lines: list[Row]) -> list[Row]:
    """x_lines の「小計」の行を、すぐ下の内訳の行に置き換える。"""
    p_found = []
    p_pending = list(x_lines)
    # 見ている間に、「小計」の下の行が後ろに足される。
    for row in p_pending:
        if row.row_name is not None and normalizeName(row.row_name) == _SUBTOTAL_NAME:
            p_pending.extend(
                child
                for child in x_rows
                if child.section == row.concept and not child.is_total
            )
        else:
            p_found.append(row)
    return p_found


def isDoubtfulName(
    x_row: Row, x_item: str, x_standard: str | None, x_rule: DoubtRule
) -> bool:
    """行の名前に、項目の語があり、除く語がないか。"""
    if x_row.row_name is None:
        return False
    if x_item == "securities" and hasName(_OTHER_SECURITIES_NAMES, x_row.row_name):
        return False
    if x_item == "capex" and isIntangibleOnly(x_row.row_name):
        return False
    return hasWord(
        x_row.row_name,
        x_rule.words.get(x_standard, ()),
        x_rule.except_words.get(x_standard, ()),
    )


def hasWord(
    x_rowName: str | None, x_words: Sequence[str], x_excepted: Sequence[str]
) -> bool:
    """行の名前に x_words のどれかがあり、x_excepted のどれもないか。"""
    if x_rowName is None:
        return False
    p_name = normalizeName(x_rowName)
    return any(normalizeName(word) in p_name for word in x_words) and not any(
        normalizeName(word) in p_name for word in x_excepted
    )


def isIntangibleOnly(x_rowName: str) -> bool:
    """行の名前が、無形固定資産だけを指すか。"""
    p_name = normalizeName(x_rowName)
    return "無形固定資産" in p_name and "有形" not in p_name
