"""XBRL の読み取り結果から、1年度の行を取り出す。

002-SPEC-07、002-SPEC-21。連結か単体、当期か前期の値を選ぶ。項目の値は決めない。
"""

from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal

from assethub.data.items import ItemMap
from assethub.data.xbrl import Fact, Filing, Period

# 区分のない行の section。
NO_SECTION = "-"
# 値の書かれていない行の written。
DASH = "－"
_STANDARDS = {"Japan GAAP": "日本基準", "IFRS": "IFRS", "US GAAP": "米国基準"}
_SINGLE = (
    ("jppfs_cor:ConsolidatedOrNonConsolidatedAxis", "jppfs_cor:NonConsolidatedMember"),
)


@dataclass(frozen=True)
class Row:
    """書類の1行。"""

    # 区分の合計の要素名。区分のない行は NO_SECTION。
    section: str
    concept: str
    is_total: bool
    row_name: str | None
    value: int | Decimal | None
    # 数値でないときに書類にある文字（DASH か、読めない文字列）。
    written: str | None
    # 合計に足すなら 1、引くなら -1。
    sign: int
    unit: int | Decimal
    # まとめた行に含まれる項目。
    merged_items: tuple[str, ...] = ()
    # ここから下は、書類を知っている呼び出し側が入れる。
    doc_id: str | None = None
    source: str | None = None
    fetched_at: datetime | None = None
    submitted_at: datetime | None = None


@dataclass(frozen=True)
class YearRows:
    period_start: date
    period_end: date
    # 日本基準、IFRS、米国基準。ほかは書類の記載のまま。
    standard: str | None
    consolidated: bool
    rows: list[Row]


def extract_year(x_filing: Filing, x_itemMap: ItemMap, x_which: str) -> YearRows | None:
    """当期（"current"）か前期（"prior"）の行。値がなければ None。"""
    p_period = {"current": x_filing.current, "prior": x_filing.prior}[x_which]
    if p_period is None:
        return None
    p_sections = selectSections(x_filing)
    p_concepts = x_itemMap.allConcepts().union(p_sections, *p_sections.values())
    p_companyConcepts = x_itemMap.companyConcepts()
    p_facts = selectFacts(x_filing, p_period, p_concepts, x_itemMap)
    # 会社単位の記載や「－」だけでは、その年度の財務があるとしない。
    if not any(
        fact.value != ""
        for concept, fact in p_facts.items()
        if concept not in p_companyConcepts
    ):
        return None
    return YearRows(
        period_start=p_period.start,
        period_end=p_period.end,
        standard=_STANDARDS.get(x_filing.standard, x_filing.standard),
        consolidated=x_filing.consolidated,
        rows=[
            row
            for fact in p_facts.values()
            for row in buildRows(x_filing, fact, p_sections, x_itemMap)
        ],
    )


def selectSections(x_filing: Filing) -> dict[str, dict[str, int]]:
    """連結か単体の計算リンクをまとめた {合計: {内訳: 符号}}。"""
    p_sections = {}
    for role, totals in x_filing.sections.items():
        # 連結の role は、名前に Consolidated が入る。
        if ("Consolidated" in role.rsplit("/", 1)[-1]) != x_filing.consolidated:
            continue
        for total, parts in totals.items():
            p_sections.setdefault(total, {}).update(parts)
    return p_sections


def selectFacts(
    x_filing: Filing,
    x_period: Period,
    x_concepts: set[str],
    x_itemMap: ItemMap,
) -> dict[str, Fact]:
    """要素名ごとの、その年度の値。ほかの区分が付いた値は選ばない。

    x_concepts にない要素名でも、行の名前で項目が分かる行は選ぶ。
    """
    p_side = () if x_filing.consolidated else _SINGLE
    p_companyConcepts = x_itemMap.companyConcepts()
    p_facts = {}
    for fact in x_filing.facts:
        p_context = fact.context
        if (
            p_context.end != x_period.end
            or p_context.start not in (None, x_period.start)
            or (
                fact.concept not in x_concepts
                and not isNamedLine(x_filing, fact, x_itemMap)
            )
        ):
            continue
        p_sides = ((), _SINGLE) if fact.concept in p_companyConcepts else (p_side,)
        if p_context.members in p_sides:
            p_facts.setdefault(fact.concept, fact)
    return p_facts


def balanceName(x_filing: Filing, x_fact: Fact) -> str | None:
    """時点の値の行の名前。名前で項目を決めるのは、貸借対照表の行だけ。"""
    if x_fact.context.start is not None:
        return None
    return x_filing.row_names.get((x_fact.concept, x_fact.context))


def isNamedLine(x_filing: Filing, x_fact: Fact, x_itemMap: ItemMap) -> bool:
    """行の名前で、項目かまとめた行と分かるか。"""
    p_rowName = balanceName(x_filing, x_fact)
    return x_itemMap.itemOfName(p_rowName) is not None or bool(
        x_itemMap.mergedItems(x_fact.concept, p_rowName)
    )


def buildRows(
    x_filing: Filing,
    x_fact: Fact,
    x_sections: dict[str, dict[str, int]],
    x_itemMap: ItemMap,
) -> list[Row]:
    """値1件の行。属する区分ごとと、区分の合計ならその区分の合計の行。"""
    p_places = [
        (total, False, parts[x_fact.concept])
        for total, parts in x_sections.items()
        if x_fact.concept in parts
    ]
    if x_fact.concept in x_sections:
        p_places.append((x_fact.concept, True, 1))
    p_isNumber = not isinstance(x_fact.value, str)
    p_rowName = x_filing.row_names.get(
        (x_fact.concept, x_fact.context)
    ) or x_itemMap.standardNames.get(x_fact.concept)
    # 内訳のある合計は、まとめた行ではない。
    p_mergedItems = (
        ()
        if x_fact.concept in x_sections
        else x_itemMap.mergedItems(x_fact.concept, balanceName(x_filing, x_fact))
    )
    return [
        Row(
            section=section,
            concept=x_fact.concept,
            is_total=isTotal,
            row_name=p_rowName,
            value=x_fact.value if p_isNumber else None,
            written=None if p_isNumber else x_fact.value or DASH,
            sign=sign,
            unit=x_fact.unit,
            merged_items=p_mergedItems,
        )
        for section, isTotal, sign in p_places or [(NO_SECTION, False, 1)]
    ]
