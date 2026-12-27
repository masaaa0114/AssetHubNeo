"""有価証券報告書の1つの書類から、部分を取り出す（005-SPEC-05、plan §1.3）。

通信も保存もしない。文章の文字は変えず、段落と表の行を1行ずつにする。
"""

from dataclasses import dataclass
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
    return {
        part: extractText(x_filing, element) for part, element in TEXT_ELEMENTS.items()
    }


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
