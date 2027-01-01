"""XBRL の読み取り結果から、1年度の行を取り出す。

002-SPEC-07、002-SPEC-21、002-SPEC-33、003-SPEC-01、003-SPEC-16、
003-SPEC-17、003-SPEC-19。連結か単体、当期か前期の値を選ぶ。
項目の値は決めない。
"""

import re
from dataclasses import dataclass, replace
from datetime import date, datetime
from decimal import Decimal

from assethub.data.items import ItemMap, normalizeName
from assethub.data.xbrl import Fact, Filing, Period, readTables

# 区分のない行の section。
NO_SECTION = "-"
# 株式の明細と社債の明細の行の section。
SHARE_SECTION = "株式の明細"
BOND_SECTION = "社債の明細"
# 借入金等明細表の行の section。
DEBT_SECTION = "借入金等明細表"
# 明細の行の区分。貸借対照表などの行として扱わない。
SCHEDULE_SECTIONS = (SHARE_SECTION, BOND_SECTION, DEBT_SECTION)
# 明細表がないか読めないことを残す、印の行の要素名。
UNREADABLE_CONCEPT = "unreadable"
# 以下の要素名は、EDINET タクソノミの要素一覧（ESE140114 の「9」）で確かめた。
_SHARE_AXIS = "jpcrp_cor:ClassesOfSharesAxis"
_SHARE_CLASS = "jpcrp_cor:ClassIssuedSharesTotalNumberOfSharesEtc"
# 発行済株式の表の株式数。事業年度末現在の数も、提出日の時点の文脈で書かれる。
_SHARE_COUNTS = (
    "jpcrp_cor:NumberOfIssuedSharesAsOfFiscalYearEndIssuedSharesTotalNumberOfSharesEtc",
    "jpcrp_cor:NumberOfIssuedSharesAsOfFilingDateIssuedSharesTotalNumberOfSharesEtc",
)
# 自己株式等の表。行ごとの値には、行の番号の軸が付く。
_ROW_AXIS = "jpcrp_cor:SequentialNumbersAxis"
_HOLDER_NAME = "jpcrp_cor:NameOfShareholderTreasurySharesEtc"
_HOLDER_TOTAL = "jpcrp_cor:TotalNumberOfSharesHeldTreasurySharesEtc"
# 表紙の提出会社名。
_FILER_NAME = "jpcrp_cor:CompanyNameCoverPage"
# 所有者の名前の後ろに付く注記（"(注)1,2"、"※1" など）。全角は半角にしてから除く。
_HOLDER_NOTE = re.compile(r"(?:(?:\((?:注|※|\*)[^()]*\)|注(?=\d)|[※*])[\d,、.]*)+$")
# 株式の明細（発行済株式の表）の、種類ごとの値。
_SHARE_SCHEDULE = (_SHARE_CLASS, *_SHARE_COUNTS)
# 社債明細表。キーは連結かどうか。
_BOND_SCHEDULES = {
    True: "jpcrp_cor:AnnexedConsolidatedDetailedScheduleOfCorporateBondsTextBlock",
    False: (
        "jpcrp_cor:AnnexedDetailedScheduleOfCorporateBondsFinancialStatementsTextBlock"
    ),
}
# 借入金等明細表（連結は様式第十号、単体は様式第十三号）。キーは連結かどうか。
_DEBT_SCHEDULES = {
    True: "jpcrp_cor:AnnexedConsolidatedDetailedScheduleOfBorrowingsTextBlock",
    False: (
        "jpcrp_cor:AnnexedDetailedScheduleOfBorrowingsFinancialStatementsTextBlock"
    ),
}
# 社債明細表の、銘柄ではない行（合計と注記）。空白を除いた形で比べる。
_NOT_BOND_NAME = re.compile(r"[-―—–‐]*|[小合]?計(\(注.*)?|\(?注.*")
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


def extract_year(
    x_filing: Filing,
    x_itemMap: ItemMap,
    x_which: str,
    x_isCorrection: bool = False,
) -> YearRows | None:
    """当期（"current"）、前期（"prior"）、前々期（"older"）の行。値がなければ None。

    訂正（x_isCorrection）は書かれた行だけを重ねるので、
    数値の値がなくても行を返す。
    """
    p_period = {
        "current": x_filing.current,
        "prior": x_filing.prior,
        "older": x_filing.older,
    }[x_which]
    if p_period is None:
        return None
    p_sections = selectSections(x_filing)
    p_concepts = x_itemMap.allConcepts().union(p_sections, *p_sections.values())
    p_companyConcepts = x_itemMap.companyConcepts()
    p_facts = selectFacts(x_filing, p_period, p_concepts, x_itemMap)
    # 会社単位の記載や「－」だけでは、その年度の財務があるとしない。
    if not x_isCorrection and not any(
        fact.value != ""
        for concept, fact in p_facts.items()
        if concept not in p_companyConcepts
    ):
        return None
    p_standard = _STANDARDS.get(x_filing.standard, x_filing.standard)
    return YearRows(
        period_start=p_period.start,
        period_end=p_period.end,
        standard=p_standard,
        consolidated=x_filing.consolidated,
        rows=[
            row
            for fact in p_facts.values()
            for row in buildRows(x_filing, fact, p_sections, x_itemMap)
        ]
        # 株式の明細は提出日の時点の記載なので、当期の年度だけに使う。
        + buildScheduleRows(
            SHARE_SECTION, readShareNames(x_filing) if x_which == "current" else []
        )
        + buildScheduleRows(BOND_SECTION, readBondNames(x_filing, p_period))
        # 借入金等明細表は、日本基準の書類だけで使う（003-SPEC-19）。
        + (
            buildDebtRows(x_filing, x_which, x_isCorrection)
            if p_standard == "日本基準"
            else []
        ),
    )


def buildDebtRows(x_filing: Filing, x_which: str, x_isCorrection: bool) -> list[Row]:
    """借入金等明細表の行。読めなければ、理由を持つ印の行1つ。

    明細表のない訂正は、前の明細表を変えないので、何も返さない。
    """
    # debt_schedule はこのファイルの Row を使うので、先頭で import すると輪になる。
    from assethub.data import debt_schedule

    # 明細表にあるのは、当期末と当期首（前期末）の残高だけ。
    p_html = None if x_which == "older" else findDebtSchedule(x_filing)
    if p_html is None:
        return [] if x_isCorrection else [buildUnreadableRow("明細表がない")]
    try:
        return debt_schedule.readSchedule(p_html, x_which)
    except debt_schedule.UnreadableSchedule as p_err:
        return [buildUnreadableRow(str(p_err))]


def findDebtSchedule(x_filing: Filing) -> str | None:
    """借入金等明細表の HTML。なければ None。

    前期の値も、当期の書類の明細表（当期首残高の列）から読む。
    """
    p_concept = _DEBT_SCHEDULES[x_filing.consolidated]
    return next(
        (
            fact.value
            for fact in x_filing.facts
            if fact.concept == p_concept
            and fact.context.end == x_filing.current.end
            and fact.context.members in ((), _SINGLE)
            and fact.value
        ),
        None,
    )


def buildUnreadableRow(x_reason: str) -> Row:
    """明細表がない、または読めないことを残す印の行。"""
    return Row(
        section=DEBT_SECTION,
        concept=UNREADABLE_CONCEPT,
        is_total=False,
        row_name=None,
        value=None,
        written=x_reason,
        sign=1,
        unit=1,
    )


def readShareNames(x_filing: Filing) -> list[str]:
    """株式の明細の種類の名前。名前の分からない種類があれば、読み取れないので空。"""
    p_names = {}
    for fact in x_filing.facts:
        p_members = fact.context.members
        if (
            fact.concept not in _SHARE_SCHEDULE
            or len(p_members) != 1
            or p_members[0][0] != _SHARE_AXIS
        ):
            continue
        p_names.setdefault(p_members, "")
        if fact.concept == _SHARE_CLASS:
            p_names[p_members] = fact.value
    return list(p_names.values()) if all(p_names.values()) else []


def readBondNames(x_filing: Filing, x_period: Period) -> list[str]:
    """その年度の社債明細表の銘柄名。読み取れなければ空。"""
    p_concept = _BOND_SCHEDULES[x_filing.consolidated]
    return [
        name
        for fact in x_filing.facts
        if fact.concept == p_concept
        and fact.context.end == x_period.end
        and fact.context.members in ((), _SINGLE)
        for table in readTables(fact.value)
        for name in readNameColumn(table)
    ]


def readNameColumn(x_table: list[dict[int, tuple[str, int]]]) -> list[str]:
    """表の「銘柄」の列の、合計と注記を除いた文字。列がなければ空。"""
    for i, row in enumerate(x_table):
        for column, (text, height) in row.items():
            if normalizeName(text) in ("銘柄", "銘柄名"):
                p_names = (
                    line.get(column, ("", 1))[0] for line in x_table[i + height :]
                )
                return [
                    name
                    for name in p_names
                    if not _NOT_BOND_NAME.fullmatch(normalizeName(name))
                ]
    return []


def buildScheduleRows(x_section: str, x_names: list[str]) -> list[Row]:
    """明細の行。名前だけを持ち、値は持たない。"""
    return [
        Row(
            section=x_section,
            concept=str(number),
            is_total=False,
            row_name=name,
            value=None,
            written=None,
            sign=1,
            unit=1,
        )
        for number, name in enumerate(x_names, start=1)
    ]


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
    # 決算期末の値がない株式数は、提出日の時点の値を当期の値にする。
    if x_period == x_filing.current:
        for fact in x_filing.facts:
            p_context = fact.context
            if (
                fact.concept in _SHARE_COUNTS
                and p_context.start is None
                and p_context.end > x_period.end
                and p_context.members in ((), _SINGLE)
            ):
                p_facts.setdefault(fact.concept, fact)
    # 自己株式数は表の「計」でなく、提出会社自身の行を使う（「計」は他社の分も含む）。
    p_facts.pop(_HOLDER_TOTAL, None)
    p_ownShares = selectOwnShares(x_filing, x_period)
    if p_ownShares is not None:
        p_facts[_HOLDER_TOTAL] = p_ownShares
    return p_facts


def selectOwnShares(x_filing: Filing, x_period: Period) -> Fact | None:
    """自己株式等の表の、提出会社自身の行の合計。行を見分けられなければ None。"""
    p_filerNames = {
        normalizeHolder(fact.value)
        for fact in x_filing.facts
        if fact.concept == _FILER_NAME
    }
    p_names = {}
    p_totals = {}
    for fact in x_filing.facts:
        p_context = fact.context
        if (
            p_context.start is not None
            or p_context.end != x_period.end
            or [axis for axis, _ in p_context.members] != [_ROW_AXIS]
        ):
            continue
        if fact.concept == _HOLDER_NAME:
            p_names[p_context] = normalizeHolder(fact.value)
        elif fact.concept == _HOLDER_TOTAL:
            p_totals[p_context] = fact
    # 株数があるのに名前のない行は、提出会社の分かもしれない。
    if any(
        fact.value != "" and not p_names.get(context)
        for context, fact in p_totals.items()
    ):
        return None
    p_own = [
        fact
        for context, fact in p_totals.items()
        if p_names.get(context) in p_filerNames
    ]
    if not p_own:
        return None
    p_unreadable = next((fact for fact in p_own if isinstance(fact.value, str)), None)
    if p_unreadable is not None:
        return p_unreadable
    return replace(
        p_own[0],
        value=sum(fact.value for fact in p_own),
        unit=max(fact.unit for fact in p_own),
    )


def normalizeHolder(x_name: str) -> str:
    """会社名を比べる形。空白、全角と半角、㈱、注記の違いをなくす。

    「株式会社」の位置が違えば別の会社なので、位置は変えない。
    """
    p_name = normalizeName(x_name).replace("(株)", "株式会社")
    return _HOLDER_NOTE.sub("", p_name)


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
