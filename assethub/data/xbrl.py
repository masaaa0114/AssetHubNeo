"""有価証券報告書の XBRL の ZIP を読む。会計の判断はしない。

002-SPEC-07、002-SPEC-09、002-SPEC-15。ZIP は展開せず、メモリの上で読む。
要素名は「接頭辞:名前」（例 jppfs_cor:Assets）で表す。
"""

import io
import re
import zipfile
import zlib
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from html.parser import HTMLParser
from xml.etree import ElementTree

PUBLIC_DOC = "XBRL/PublicDoc/"
# 新規公開時の有価証券届出書の様式。
REGISTRATION_FORM = "第二号の四様式"

_XBRLI = "{http://www.xbrl.org/2003/instance}"
_XBRLDI = "{http://xbrl.org/2006/xbrldi}"
_LINK = "{http://www.xbrl.org/2003/linkbase}"
_XLINK = "{http://www.w3.org/1999/xlink}"
_XHTML = "{http://www.w3.org/1999/xhtml}"
_INLINE = "{http://www.xbrl.org/2008/inlineXBRL}"
_NIL = "{http://www.w3.org/2001/XMLSchema-instance}nil"
_LANGUAGE = "{http://www.w3.org/XML/1998/namespace}lang"
_LABEL_ROLE = "http://www.xbrl.org/2003/role/label"

# 桁区切りや全角の数字は、数値として読まない。
_INTEGER = re.compile(r"[+-]?\d+", re.ASCII)
_DECIMAL = re.compile(r"[+-]?(\d+\.\d*|\.\d+)", re.ASCII)
_DECIMALS = re.compile(r"-?\d{1,2}", re.ASCII)


class UnreadableFiling(Exception):
    """ZIP や中の XML が読めない、または読むのに要るものがない。"""


@dataclass(frozen=True)
class Context:
    """値の時点か期間と、区分。"""

    # 時点のときは None。
    start: date | None
    end: date
    # (軸, 区分) の並び。区分のない値は空。
    members: tuple[tuple[str, str], ...]


@dataclass(frozen=True)
class Fact:
    """値1件。"""

    concept: str
    context: Context
    # 数値の項目は整数か Decimal。空（「－」を含む）は ""、読めなければ書かれた文字。
    # 数値でない項目は、いつも文字。
    value: int | Decimal | str
    # 表示の単位。
    unit: int | Decimal


@dataclass(frozen=True)
class Period:
    start: date
    end: date


@dataclass(frozen=True)
class Filing:
    facts: tuple[Fact, ...]
    # 計算リンクの role ごとの、{合計: {内訳: 符号}}。
    sections: dict[str, dict[str, dict[str, int]]]
    # (要素名, 文脈) ごとの行の名前。名前の分からない値は入らない。
    row_names: dict[tuple[str, Context], str]
    # 会計基準（"Japan GAAP"、"IFRS" など書類の記載のまま）。記載がなければ None。
    standard: str | None
    consolidated: bool
    current: Period
    # 前期の文脈がなければ None。
    prior: Period | None
    # 前々期。新規公開時の届出書だけが持つ（002-SPEC-34）。
    older: Period | None = None


def read_filing(x_zipBytes: bytes) -> Filing:
    """書類の本文（XBRL/PublicDoc）を読む。監査報告書は読まない。

    読めないときは UnreadableFiling を出す。
    """
    try:
        with zipfile.ZipFile(io.BytesIO(x_zipBytes)) as p_zip:
            return readArchive(p_zip)
    except (
        zipfile.BadZipFile,
        zlib.error,
        ElementTree.ParseError,
        # 暗号化や未対応の圧縮形式。
        RuntimeError,
        NotImplementedError,
        KeyError,
        LookupError,
        ValueError,
    ) as p_err:
        raise UnreadableFiling(f"XBRL を読めない（{type(p_err).__name__}）") from p_err


def readArchive(x_zip: zipfile.ZipFile) -> Filing:
    p_names = sorted(name for name in x_zip.namelist() if name.startswith(PUBLIC_DOC))
    p_instances = [name for name in p_names if name.endswith(".xbrl")]
    if len(p_instances) != 1:
        raise UnreadableFiling(f"XBRL の本体が{len(p_instances)}件")
    p_contexts, p_facts = readInstance(x_zip.read(p_instances[0]))

    p_texts = {fact.concept: fact.value for fact in p_facts}
    p_consolidated = p_texts.get(
        "jpdei_cor:WhetherConsolidatedFinancialStatementsArePreparedDEI"
    )
    if p_consolidated not in ("true", "false"):
        raise UnreadableFiling("連結の有無の記載がない")
    p_current = readPeriod(p_contexts, "CurrentYearDuration")
    p_prior = readPeriod(p_contexts, "Prior1YearDuration")
    p_older = None
    p_form = str(p_texts.get("jpdei_cor:DocumentTypeDEI", ""))
    if p_current is None and p_form.startswith(REGISTRATION_FORM):
        # 届出書は、直近の事業年度を「前期」、その前を「前々期」と書く。
        p_current, p_prior, p_older = (
            readYearPeriod(p_contexts, f"Prior{count}Year") for count in (1, 2, 3)
        )
    if p_current is None:
        raise UnreadableFiling("当期の期間の記載がない")

    p_sections = {}
    for name in p_names:
        if name.endswith("_cal.xml"):
            addSections(p_sections, parseXml(x_zip.read(name)))

    return Filing(
        facts=p_facts,
        sections=p_sections,
        row_names=readRowNames(x_zip, p_names, p_contexts, p_facts),
        standard=p_texts.get("jpdei_cor:AccountingStandardsDEI") or None,
        consolidated=p_consolidated == "true",
        current=p_current,
        prior=p_prior,
        older=p_older,
    )


def readRowNames(
    x_zip: zipfile.ZipFile,
    x_names: list[str],
    x_contexts: dict[str, Context],
    x_facts: tuple[Fact, ...],
) -> dict[tuple[str, Context], str]:
    """値ごとの行の名前。本文の見出しを使い、なければ名称リンクの名前。"""
    p_labels = {}
    p_bodyNames = {}
    for name in x_names:
        if name.endswith("_lab.xml"):
            p_labels.update(readLabels(parseXml(x_zip.read(name))))
        elif name.endswith("_ixbrl.htm"):
            # ファイル名の順（財務諸表が注記より先）で、最初の見出しを使う。
            for concept, contextId, rowName in readRows(parseXml(x_zip.read(name))):
                p_bodyNames.setdefault((concept, x_contexts[contextId]), rowName)

    p_rowNames = {}
    for fact in x_facts:
        p_key = (fact.concept, fact.context)
        p_rowName = p_bodyNames.get(p_key) or p_labels.get(fact.concept)
        if p_rowName:
            p_rowNames[p_key] = p_rowName
    return p_rowNames


class TableReader(HTMLParser):
    """HTML の表を、行ごとの {列の番号: (文字, 結合する行数)} にする。

    結合されたセルは、始まりの行の左端の列にだけ入る。
    """

    def __init__(self):
        super().__init__()
        self.tables = []
        # 読んでいる表（入れ子は後ろに積む）。
        self.openTables = []

    def handle_starttag(self, x_tag, x_attrs):
        if x_tag == "table":
            p_table = {"rows": [], "cell": None, "column": 0, "spans": {}}
            self.openTables.append(p_table)
            self.tables.append(p_table)
            return
        if not self.openTables:
            return
        p_table = self.openTables[-1]
        if x_tag == "tr":
            p_table["rows"].append({})
            p_table["cell"] = None
            p_table["column"] = 0
            # 前の行の結合が、あと何行続くか。
            p_table["spans"] = {
                column: left - 1
                for column, left in p_table["spans"].items()
                if left > 1
            }
        elif x_tag in ("td", "th") and p_table["rows"]:
            p_attributes = dict(x_attrs)
            p_height = readSpan(p_attributes.get("rowspan"))
            while p_table["column"] in p_table["spans"]:
                p_table["column"] += 1
            p_table["cell"] = [[], p_height]
            p_table["rows"][-1][p_table["column"]] = p_table["cell"]
            for i in range(readSpan(p_attributes.get("colspan"))):
                p_table["spans"][p_table["column"]] = p_height
                p_table["column"] += 1

    def handle_endtag(self, x_tag):
        if not self.openTables:
            return
        if x_tag == "table":
            self.openTables.pop()
        elif x_tag in ("td", "th", "tr"):
            self.openTables[-1]["cell"] = None

    def handle_data(self, x_data):
        if self.openTables and self.openTables[-1]["cell"] is not None:
            self.openTables[-1]["cell"][0].append(x_data.strip())


def readSpan(x_text: str | None) -> int:
    """rowspan と colspan。読めない値は1。"""
    p_isNumber = x_text is not None and x_text.isascii() and x_text.isdigit()
    return max(int(x_text), 1) if p_isNumber else 1


def readTables(x_html: str) -> list[list[dict[int, tuple[str, int]]]]:
    """テキストブロックの中の表。"""
    return [
        [
            {
                column: ("".join(parts), height)
                for column, (parts, height) in row.items()
            }
            for row in table
        ]
        for table in readTableCells(x_html)
    ]


def readTableCells(
    x_html: str,
) -> list[list[dict[int, tuple[tuple[str, ...], int]]]]:
    """readTables と同じ並びの表。文字はつながず、空でない部品の組にする。"""
    p_reader = TableReader()
    p_reader.feed(x_html)
    p_reader.close()
    return [
        [
            {
                column: (tuple(piece for piece in pieces if piece), height)
                for column, (pieces, height) in row.items()
            }
            for row in table["rows"]
        ]
        for table in p_reader.tables
    ]


def parseXml(x_content: bytes) -> ElementTree.Element:
    # 標準の ElementTree は外部の参照を読みに行かない。
    # 実体の展開の攻撃は、同梱の expat（2.4.1 以後）が止める。
    return ElementTree.fromstring(x_content)


def readInstance(x_content: bytes) -> tuple[dict[str, Context], tuple[Fact, ...]]:
    """(文脈 ID ごとの文脈, 値の並び)。"""
    p_parser = ElementTree.iterparse(io.BytesIO(x_content), events=("start-ns",))
    # 要素の名前空間を、書類に書かれた接頭辞に戻すための表。
    p_prefixes = {}
    for _, (prefix, uri) in p_parser:
        p_prefixes[uri] = prefix
    p_root = p_parser.root
    p_contexts = {
        element.get("id"): readContext(element)
        for element in p_root.iter(f"{_XBRLI}context")
    }
    p_facts = []
    for element in p_root:
        p_contextId = element.get("contextRef")
        if p_contextId is None:
            continue
        p_uri, p_localName = element.tag[1:].split("}")
        p_value, p_unit = readValue(element)
        p_facts.append(
            Fact(
                f"{p_prefixes[p_uri]}:{p_localName}",
                p_contexts[p_contextId],
                p_value,
                p_unit,
            )
        )
    return p_contexts, tuple(p_facts)


def readContext(x_element: ElementTree.Element) -> Context:
    p_instant = x_element.findtext(f"{_XBRLI}period/{_XBRLI}instant")
    if p_instant is None:
        p_start = toDate(x_element.findtext(f"{_XBRLI}period/{_XBRLI}startDate"))
        p_end = toDate(x_element.findtext(f"{_XBRLI}period/{_XBRLI}endDate"))
    else:
        p_start, p_end = None, toDate(p_instant)
    p_members = []
    for element in x_element.iter():
        if element.tag in (f"{_XBRLDI}explicitMember", f"{_XBRLDI}typedMember"):
            p_member = "".join(text.strip() for text in element.itertext())
            p_members.append((element.get("dimension"), p_member))
    return Context(p_start, p_end, tuple(sorted(p_members)))


def toDate(x_text: str | None) -> date:
    return date.fromisoformat((x_text or "").strip())


def readValue(
    x_element: ElementTree.Element,
) -> tuple[int | Decimal | str, int | Decimal]:
    """(値, 表示の単位)。"""
    p_text = "" if x_element.get(_NIL) == "true" else (x_element.text or "").strip()
    # unitRef があるのは数値の項目だけ。
    if x_element.get("unitRef") is None:
        return p_text, 1
    p_unit = readUnit(x_element.get("decimals"))
    if _INTEGER.fullmatch(p_text):
        return int(p_text), p_unit
    if _DECIMAL.fullmatch(p_text):
        return Decimal(p_text), p_unit
    return p_text, p_unit


def readUnit(x_decimals: str | None) -> int | Decimal:
    """decimals が -6 なら100万、2 なら 0.01。ないときと INF は1。"""
    if x_decimals is None or not _DECIMALS.fullmatch(x_decimals):
        return 1
    p_places = int(x_decimals)
    return 10**-p_places if p_places <= 0 else Decimal(1).scaleb(-p_places)


def readPeriod(x_contexts: dict[str, Context], x_contextId: str) -> Period | None:
    p_context = x_contexts.get(x_contextId)
    if p_context is None or p_context.start is None:
        return None
    return Period(p_context.start, p_context.end)


def readYearPeriod(x_contexts: dict[str, Context], x_year: str) -> Period | None:
    """事業年度の期間。単体などの区分が付いた文脈しかない年度も読む。"""
    p_ids = [each for each in x_contexts if each.startswith(f"{x_year}Duration")]
    return readPeriod(x_contexts, min(p_ids, key=len)) if p_ids else None


def readLocators(x_link: ElementTree.Element) -> dict[str, str]:
    """リンクの中の目印の名前から、要素名。"""
    p_concepts = {}
    for locator in x_link.findall(f"{_LINK}loc"):
        # 参照先は「…xsd#接頭辞_名前」。名前に _ は入らない。
        p_fragment = locator.get(f"{_XLINK}href").partition("#")[2]
        p_prefix, _, p_localName = p_fragment.rpartition("_")
        p_concepts[locator.get(f"{_XLINK}label")] = f"{p_prefix}:{p_localName}"
    return p_concepts


def addSections(
    x_sections: dict[str, dict[str, dict[str, int]]], x_root: ElementTree.Element
) -> None:
    """計算リンクの内訳と符号を、role ごとに足す。"""
    for link in x_root.findall(f"{_LINK}calculationLink"):
        p_concepts = readLocators(link)
        p_totals = x_sections.setdefault(link.get(f"{_XLINK}role"), {})
        for arc in link.findall(f"{_LINK}calculationArc"):
            if arc.get("use") == "prohibited":
                continue
            p_total = p_concepts[arc.get(f"{_XLINK}from")]
            p_part = p_concepts[arc.get(f"{_XLINK}to")]
            p_sign = -1 if arc.get("weight").startswith("-") else 1
            p_totals.setdefault(p_total, {})[p_part] = p_sign


def readLabels(x_root: ElementTree.Element) -> dict[str, str]:
    """名称リンクの、日本語の標準の名前。"""
    p_labels = {}
    for link in x_root.findall(f"{_LINK}labelLink"):
        p_concepts = readLocators(link)
        p_texts = {
            label.get(f"{_XLINK}label"): (label.text or "").strip()
            for label in link.findall(f"{_LINK}label")
            if label.get(f"{_XLINK}role") == _LABEL_ROLE
            and label.get(_LANGUAGE) == "ja"
        }
        for arc in link.findall(f"{_LINK}labelArc"):
            p_text = p_texts.get(arc.get(f"{_XLINK}to"))
            if p_text:
                p_labels[p_concepts[arc.get(f"{_XLINK}from")]] = p_text
    return p_labels


def readRows(x_root: ElementTree.Element) -> Iterator[tuple[str, str, str]]:
    """本文の表の行の (要素名, 文脈 ID, 見出し)。

    見出しは、値の印を含まない最初の、文字のあるセル。
    """
    for row in x_root.iter(f"{_XHTML}tr"):
        p_cells = [cell for cell in row if cell.tag in (f"{_XHTML}td", f"{_XHTML}th")]
        # 表を入れるための行は使わない（中の表の行を読む）。
        if any(cell.find(f".//{_XHTML}tr") is not None for cell in p_cells):
            continue
        p_heading = None
        p_values = []
        for cell in p_cells:
            p_marks = [
                element for element in cell.iter() if element.tag.startswith(_INLINE)
            ]
            p_values.extend(
                mark for mark in p_marks if mark.tag == f"{_INLINE}nonFraction"
            )
            if not p_marks and p_heading is None:
                p_heading = "".join(text.strip() for text in cell.itertext()) or None
        if p_heading:
            for value in p_values:
                yield value.get("name"), value.get("contextRef"), p_heading
