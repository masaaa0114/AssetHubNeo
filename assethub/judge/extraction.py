"""有価証券報告書の1つの書類から、部分を取り出す（005-SPEC-05、plan §1.3）。

通信も保存もしない。文章の文字は変えず、段落と表の行を1行ずつにする。
"""

import io
import zipfile
from dataclasses import dataclass
from decimal import Decimal
from html.parser import HTMLParser

from assethub.data import xbrl

# 文章の部分の名前と、要素名（末尾の TextBlock を除く）。
TEXT_ELEMENTS = {
    "事業の内容": "DescriptionOfBusiness",
    "事業等のリスク": "BusinessRisks",
    "経営方針": "BusinessPolicyBusinessEnvironmentIssuesToAddressEtc",
    "経営者による分析": (
        "ManagementAnalysisOfFinancialPositionOperatingResultsAndCashFlows"
    ),
    "役員の状況": "InformationAboutOfficers",
    "役員の報酬": "RemunerationForDirectorsAndOtherOfficers",
    "大株主の状況": "MajorShareholders",
}
NUMBER_PARTS = ("事業ごとの業績", "役員報酬の数字", "役員の持株数", "大株主の数字")
PARTS = (*TEXT_ELEMENTS, *NUMBER_PARTS)

SEGMENT_AXIS = "jpcrp_cor:OperatingSegmentsAxis"
# 標準の区分のうち、事業に数えるのはこれだけ（合計、調整額、全社は除く）。
OTHER_MEMBER = (
    "jpcrp_cor:OperatingSegmentsNotIncludedInReportableSegmentsAndOtherRevenue"
    "GeneratingBusinessActivitiesMember"
)
# 外部の顧客への売上高。
SALES_CONCEPTS = frozenset(
    (
        "jpcrp_cor:RevenuesFromExternalCustomers",
        "jpigp_cor:SalesToExternalCustomersIFRS",
        "jpigp_cor:RevenueFromExternalCustomersIFRS",
    )
)
PROFIT_WORDS = ("セグメント利益", "セグメント損失", "セグメント損益")
SINGLE_CONCEPTS = frozenset(
    (
        "jpcrp_cor:DescriptionOfFactThatCompanysBusinessComprisesSingleSegment",
        "jpigp_cor:DescriptionOfFactThatCompanysBusinessComprisesSingleSegmentIFRS",
    )
)

# 役員の区分ごとの報酬の総額と人数。
PAY_AXIS = "jpcrp_cor:CategoriesOfDirectorsAndOtherOfficersAxis"
PAY_FIELDS = {
    "jpcrp_cor:TotalAmountOfRemunerationEtcRemunerationEtc"
    "ByCategoryOfDirectorsAndOtherOfficers": "amount",
    "jpcrp_cor:NumberOfDirectorsAndOtherOfficersRemunerationEtc"
    "ByCategoryOfDirectorsAndOtherOfficers": "people",
}
# 役員の持株数。総会後の案（…Proposal）は使わない。
HOLDING = "jpcrp_cor:NumberOfSharesHeldOrdinarySharesInformationAbout"
HOLDING_CONCEPTS = {
    "役員": f"{HOLDING}DirectorsAndCorporateAuditors",
    "執行役": f"{HOLDING}ExecutiveDirectors",
}
OFFICER_AXIS = "jpcrp_cor:DirectorsAndOtherOfficersAxis"
HOLDER_AXIS = "jpcrp_cor:MajorShareholdersAxis"
HOLDER_FIELDS = {
    "jpcrp_cor:NameMajorShareholders": "name",
    "jpcrp_cor:ShareholdingRatio": "ratio",
}

AVAILABLE = "値あり"
UNAVAILABLE = "取り出せない"

# この印の前後で、段落が切れる。
BLOCK_TAGS = frozenset(
    ("p", "div", "br", "ul", "ol", "li", "table", "caption", "tr", "td", "th")
) | {f"h{level}" for level in range(1, 7)}


@dataclass(frozen=True)
class PartResult:
    """部分1つの結果。取り出せないときの content は None。"""

    status: str
    reason: str
    content: str | dict | None


def extractParts(x_filing: xbrl.Filing, x_zip: bytes) -> dict[str, PartResult]:
    """部分の名前ごとの結果。"""
    p_parts = {
        part: extractText(x_filing, element) for part, element in TEXT_ELEMENTS.items()
    }
    p_parts["事業ごとの業績"] = extractSegments(x_filing, x_zip)
    p_parts["役員報酬の数字"] = extractPay(x_filing)
    p_parts["役員の持株数"] = extractHoldings(x_filing)
    p_parts["大株主の数字"] = extractHolders(x_filing)
    return p_parts


def extractPay(x_filing: xbrl.Filing) -> PartResult:
    """当年の役員の区分ごとの、報酬の総額と人数（005-SPEC-07）。

    区分は行の名前で、「うち」の行も書類のまま。足し算しない。
    """
    p_rows = {}
    for fact in x_filing.facts:
        p_member = findMember(fact.context, PAY_AXIS)
        if (
            fact.concept not in PAY_FIELDS
            or p_member is None
            or (fact.context.start, fact.context.end)
            != (x_filing.current.start, x_filing.current.end)
        ):
            continue
        p_row = p_rows.setdefault(
            p_member, {"category": None, "amount": None, "people": None}
        )
        p_rowName = x_filing.row_names.get((fact.concept, fact.context))
        p_row["category"] = p_row["category"] or p_rowName
        p_row[PAY_FIELDS[fact.concept]] = toDecimalText(fact.value)
    if any(row["category"] is None for row in p_rows.values()):
        return buildUnavailable("区分の名前がない")
    return buildRows(list(p_rows.values()))


def extractHoldings(x_filing: xbrl.Filing) -> PartResult:
    """役員の持株数の書類の合計と、個人の合計と人数（005-SPEC-07）。"""
    p_rows = []
    for group, concept in HOLDING_CONCEPTS.items():
        p_facts = [fact for fact in x_filing.facts if fact.concept == concept]
        p_totals = [fact.value for fact in p_facts if not fact.context.members]
        p_people = {
            p_member: fact.value
            for fact in p_facts
            if (p_member := findMember(fact.context, OFFICER_AXIS)) is not None
        }
        if not p_totals and not p_people:
            continue
        p_numbers = [value for value in p_people.values() if not isinstance(value, str)]
        # 「－」は持株なし。読めない値があれば、合計を作らない。
        p_unreadable = any(
            isinstance(value, str) and value for value in p_people.values()
        )
        p_rows.append(
            {
                "group": group,
                "total": toDecimalText(p_totals[0]) if p_totals else None,
                "people_total": (
                    None if p_unreadable or not p_numbers else str(sum(p_numbers))
                ),
                "people_count": str(len(p_people)) if p_people else None,
            }
        )
    return buildRows(p_rows)


def extractHolders(x_filing: xbrl.Filing) -> PartResult:
    """大株主の No1〜No10 の、名前と持株比率（005-SPEC-07）。

    時点は、決算期の末日より後の基準日のこともあるので、日付では絞らない。
    """
    p_members = [f"jpcrp_cor:No{i}MajorShareholdersMember" for i in range(1, 11)]
    p_found = {}
    for fact in x_filing.facts:
        p_member = findMember(fact.context, HOLDER_AXIS)
        if fact.concept not in HOLDER_FIELDS or p_member not in p_members:
            continue
        p_row = p_found.setdefault(p_member, {"name": None, "ratio": None})
        p_field = HOLDER_FIELDS[fact.concept]
        p_row[p_field] = (
            fact.value or None if p_field == "name" else toDecimalText(fact.value)
        )
    return buildRows([p_found[member] for member in p_members if member in p_found])


def buildRows(x_rows: list[dict]) -> PartResult:
    """行の並びの結果。行がなければ「取り出せない」。"""
    if not x_rows:
        return buildUnavailable("該当の要素がない")
    return PartResult(AVAILABLE, "", {"rows": x_rows})


def findMember(x_context: xbrl.Context, x_axis: str) -> str | None:
    """区分が x_axis の1つだけのときの、そのメンバー。"""
    if len(x_context.members) == 1 and x_context.members[0][0] == x_axis:
        return x_context.members[0][1]
    return None


def extractSegments(x_filing: xbrl.Filing, x_zip: bytes) -> PartResult:
    """当年の事業ごとの外部の顧客への売上高と利益（005-SPEC-06）。"""
    p_members = readSegmentValues(x_filing)
    if all(values.get("sales") is None for values in p_members.values()):
        if hasSingleSegment(x_filing):
            return PartResult(AVAILABLE, "", {"single": True, "segments": []})
        return buildUnavailable(
            "データ不足：事業ごとの外部の顧客への売上高も、単一の事業の記載もない"
        )

    p_labels = readMemberNames(x_zip)
    p_segments = []
    for member, values in p_members.items():
        p_name = "その他" if member == OTHER_MEMBER else p_labels.get(member)
        if p_name is None:
            return buildUnavailable("事業の名前がない")
        p_segments.append(
            {
                "name": p_name,
                "sales": values.get("sales"),
                "profit": values.get("profit"),
                "profit_name": values.get("profit_name"),
            }
        )
    return PartResult(AVAILABLE, "", {"single": False, "segments": p_segments})


def readSegmentValues(x_filing: xbrl.Filing) -> dict[str, dict[str, str | None]]:
    """事業のメンバーごとの、当年の値。並びは書類に出る順。"""
    p_members = {}
    for fact in x_filing.facts:
        p_context = fact.context
        if (
            (p_context.start, p_context.end)
            != (x_filing.current.start, x_filing.current.end)
            or len(p_context.members) != 1
            or p_context.members[0][0] != SEGMENT_AXIS
        ):
            continue
        p_member = p_context.members[0][1]
        # 会社独自のメンバーの接頭辞は「…_cor」でない。
        p_isStandard = p_member.partition(":")[0].endswith("_cor")
        if p_isStandard and p_member != OTHER_MEMBER:
            continue
        p_rowName = x_filing.row_names.get((fact.concept, p_context), "")
        p_value = toDecimalText(fact.value)
        if fact.concept in SALES_CONCEPTS:
            p_found = {"sales": p_value}
        elif any(word in p_rowName for word in PROFIT_WORDS):
            p_found = {"profit": p_value, "profit_name": p_rowName}
        else:
            continue
        p_members.setdefault(p_member, {}).update(p_found)
    # 会社独自のメンバーは、外部の顧客への売上高を持つものだけが事業。
    return {
        member: values
        for member, values in p_members.items()
        if member == OTHER_MEMBER or "sales" in values
    }


def toDecimalText(x_value: int | Decimal | str) -> str | None:
    """値は文字の10進数。「－」や読めない値は None。"""
    return None if isinstance(x_value, str) else str(x_value)


def hasSingleSegment(x_filing: xbrl.Filing) -> bool:
    return any(
        fact.concept in SINGLE_CONCEPTS
        and fact.context.end == x_filing.current.end
        and not fact.context.members
        and bool(fact.value)
        for fact in x_filing.facts
    )


def readMemberNames(x_zip: bytes) -> dict[str, str]:
    """名称リンクの日本語名。002 の Filing はメンバーの名前を持たない。"""
    p_names = {}
    with zipfile.ZipFile(io.BytesIO(x_zip)) as p_archive:
        for name in p_archive.namelist():
            if name.startswith(xbrl.PUBLIC_DOC) and name.endswith("_lab.xml"):
                p_names.update(
                    xbrl.readLabels(xbrl.parseXml(p_archive.read(name))),
                )
    return p_names


def extractText(x_filing: xbrl.Filing, x_element: str) -> PartResult:
    p_concept = f"jpcrp_cor:{x_element}TextBlock"
    p_html = next(
        (
            fact.value
            for fact in x_filing.facts
            if fact.concept == p_concept and not fact.context.members
        ),
        None,
    )
    if p_html is None:
        return buildUnavailable("該当の要素がない")
    p_text = toText(p_html)
    if not p_text:
        return buildUnavailable("要素に文章がない")
    return PartResult(AVAILABLE, "", p_text)


def buildUnavailable(x_detail: str) -> PartResult:
    return PartResult(UNAVAILABLE, f"書類から取り出せない（{x_detail}）", None)


def toText(x_html: str) -> str:
    """段落を1行、表の行を「|」区切りの1行にする。"""
    p_reader = TextReader()
    p_reader.feed(x_html)
    p_reader.close()
    p_reader.endParagraph()
    return "\n".join(p_reader.lines)


class TextReader(HTMLParser):
    """欄の中身は、段落（文字）と、中の表の行（欄の並び）を順に持つ。"""

    def __init__(self):
        super().__init__()
        self.lines = []
        self.pieces = []
        # 読んでいる表（入れ子は後ろに積む）。
        self.tables = []

    def handle_starttag(self, x_tag, x_attrs):
        if x_tag in BLOCK_TAGS:
            self.endParagraph()
        if x_tag == "table":
            self.tables.append({"row": None, "cell": None})
        elif self.tables and x_tag == "tr":
            self.endRow()
            self.tables[-1]["row"] = []
        elif self.tables and x_tag in ("td", "th"):
            p_table = self.tables[-1]
            if p_table["row"] is not None:
                p_table["cell"] = []
                p_table["row"].append(p_table["cell"])

    def handle_endtag(self, x_tag):
        if x_tag in BLOCK_TAGS:
            self.endParagraph()
        if not self.tables:
            return
        if x_tag in ("td", "th"):
            self.tables[-1]["cell"] = None
        elif x_tag == "tr":
            self.endRow()
        elif x_tag == "table":
            self.endRow()
            self.tables.pop()

    def handle_data(self, x_data):
        # 改行は HTML の書き方のためのもので、文章の文字ではない。
        self.pieces.append(x_data.replace("\r", "").replace("\n", ""))

    def findOpenCell(self):
        return next(
            (
                table["cell"]
                for table in reversed(self.tables)
                if table["cell"] is not None
            ),
            None,
        )

    def endParagraph(self):
        p_text = "".join(self.pieces).strip(" \t")
        self.pieces = []
        if not p_text.strip():
            return
        p_cell = self.findOpenCell()
        if p_cell is None:
            self.lines.append(p_text)
        else:
            p_cell.append(p_text)

    def endRow(self):
        p_table = self.tables[-1]
        p_row = p_table["row"]
        p_table["row"] = p_table["cell"] = None
        if p_row is None or not any(p_row):
            return
        # 閉じた行の欄は外してあるので、見つかるのは外の表の欄。
        p_outerCell = self.findOpenCell()
        if p_outerCell is None:
            self.addRow(p_row)
        else:
            p_outerCell.append(p_row)

    def addRow(self, x_row):
        p_filled = [cell for cell in x_row if cell]
        # 中の表を入れるための枠の表は、中の行をそのまま行にする。
        if len(p_filled) == 1 and any(isinstance(item, list) for item in p_filled[0]):
            for item in p_filled[0]:
                if isinstance(item, list):
                    self.addRow(item)
                else:
                    self.lines.append(item)
            return
        p_line = "|".join(joinCell(cell) for cell in x_row)
        # 欄が1つでも、表の行と分かるようにする。
        self.lines.append(p_line if len(x_row) > 1 else f"{p_line}|")


def joinCell(x_cell: list) -> str:
    """欄の段落と中の表の行を、空白でつないで1つにする。"""
    p_texts = (
        item if isinstance(item, str) else " ".join(filter(None, map(joinCell, item)))
        for item in x_cell
    )
    return " ".join(p_texts)
