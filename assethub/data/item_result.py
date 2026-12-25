"""項目の結果の形と、状態と理由、行を探す・比べる関数。入出力はしない。

derive と、derive が呼ぶファイルが使う。
"""

from dataclasses import dataclass, field
from decimal import Decimal

from assethub.data.extract import Row
from assethub.data.items import ItemMap, normalizeName

# 状態の値。保存も表示もこの文字。
HAS_VALUE = "値あり"
MISSING = "データ不足"
NEEDS_REVIEW = "要確認"
# 根拠の種類。
ZERO_BY_TOTAL = "合計の一致から0"
ADDED_LINE = "足した行"
FROM_SCHEDULE = "明細表の金額"
ZERO_BY_SCHEDULE = "明細表から0"
DOUBTFUL_LINE = "確かめられない行"
OTHER_AMOUNT = "別の表の金額"
# 借入の5項目。日本基準では、明細表も使って決める。
DEBT_ITEMS = (
    "short_term_borrowings",
    "commercial_papers",
    "current_portion_of_long_term_borrowings",
    "long_term_borrowings",
    "lease_obligations",
)
# 「データ不足」の理由。
NOT_WRITTEN = "書類に記載がない"
UNCONFIRMED_TOTAL = "書類に記載がなく、合計で確かめられない"
UNCONFIRMED_PART = "足す行を確かめられない"
MISMATCH = "明細表と貸借対照表の金額が合わない"
UNREADABLE_DEBT_SCHEDULE = "明細表を読み取れない"
# 後ろに、書類の科目名を続ける。
IN_MERGED_LINE = "まとめた科目に含まれる："
UNREADABLE_SCHEDULE = "明細を読み取れない"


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


def buildBasis(x_kind: str, x_rows: list[Row]) -> list[Basis]:
    return [Basis(x_kind, row.section, row.concept) for row in x_rows]


def matchesTotal(x_total: Row, x_parts: list[Row]) -> bool:
    """差が「表示の単位×足した項目の数」以内か。単位が違えば大きい方を使う。"""
    p_rows = [x_total, *x_parts]
    if any(row.written is not None for row in p_rows):
        return False
    p_difference = x_total.value - sum(row.value * row.sign for row in x_parts)
    return abs(p_difference) <= max(row.unit for row in p_rows) * len(x_parts)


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
