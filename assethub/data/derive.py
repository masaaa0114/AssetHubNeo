"""年度の行から、45項目の値・状態・理由を作る。入出力はしない。

002-SPEC-09、002-SPEC-11、002-SPEC-15。
"""

from dataclasses import dataclass, field
from decimal import Decimal

from assethub.data.extract import DASH, Row, YearRows
from assethub.data.items import ITEMS, ItemMap

# 状態の値。保存も表示もこの文字。
HAS_VALUE = "値あり"
MISSING = "データ不足"
NEEDS_REVIEW = "要確認"


@dataclass(frozen=True)
class ItemResult:
    value: int | Decimal | str | None
    status: str
    reason: str | None = None
    unit: int | Decimal = 1
    row_name: str | None = None
    # 合計の一致から0にした根拠と、足した行。
    basis: list = field(default_factory=list)
    # 値を取った行の書類 ID。
    doc_id: str | None = None


def derive_items(x_rows: YearRows, x_itemMap: ItemMap) -> dict[str, ItemResult]:
    """45項目の名前ごとの結果。並びは ITEMS の順。"""
    # 「－」の行は、記載がないものと同じ。
    p_recorded = [row for row in x_rows.rows if row.written != DASH]
    p_results = {}
    for item, definition in ITEMS.items():
        p_concepts = x_itemMap.concepts(item, x_rows.standard, x_rows.consolidated)
        p_row = findRow(p_recorded, item, p_concepts, x_itemMap)
        p_results[item] = buildResult(p_row, definition.kind)
    return p_results


def findRow(
    x_rows: list[Row], x_item: str, x_concepts: tuple[str, ...], x_itemMap: ItemMap
) -> Row | None:
    """項目を表す行。要素名の優先順で探し、なければ行の名前で探す。"""
    for concept in x_concepts:
        for row in x_rows:
            if row.concept == concept:
                return row
    # 会社独自の要素の行は、要素名では引けない。
    return next(
        (row for row in x_rows if x_itemMap.itemOfName(row.row_name) == x_item),
        None,
    )


def buildResult(x_row: Row | None, x_kind: str) -> ItemResult:
    """1行で表す項目の結果。"""
    if x_row is None:
        return ItemResult(None, MISSING, "書類に記載がない")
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
