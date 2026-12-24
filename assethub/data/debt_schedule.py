"""借入金等明細表を行に分け、行の名前を項目に当てる。

003-SPEC-01、003-SPEC-02、003-SPEC-17。項目の値は決めない。
"""

import re
import unicodedata
from dataclasses import dataclass

from assethub.data.extract import DASH, DEBT_SECTION, Row
from assethub.data.items import normalizeName
from assethub.data.xbrl import readTableCells

# 読む列の見出し。キーは当期の値（"current"）か前期の値（"prior"）。
_AMOUNT_HEADINGS = {"current": "当期末残高", "prior": "当期首残高"}
# 見出しの、残高の後ろに書かれる単位。
_UNITS = {"(円)": 1, "(千円)": 1_000, "(百万円)": 1_000_000}
# 3桁区切りのある0以上の整数。
_AMOUNT = re.compile(r"\d{1,3}(,\d{3})*", re.ASCII)
# 金額で半角にするのは全角の数字とカンマだけ。NFKC は、注の番号の上付き文字や
# 丸数字（¹、①）まで数字にして、金額とつなげる。
_FULL_WIDTH = str.maketrans("０１２３４５６７８９，", "0123456789,")
# 「－」と数える文字（NFKC の後。全角の「－」は「-」になる）。
_DASHES = frozenset("-\u2010\u2013\u2014\u2015\u2212")
# readTableCells の表の1行。{列の番号: (部品の組, 結合する行数)}。
_Cells = dict[int, tuple[tuple[str, ...], int]]


class UnreadableSchedule(Exception):
    """明細表の全体が読めない。文字は理由。"""


def readSchedule(x_html: str, x_which: str) -> list[Row]:
    """明細表の行。当期の値（"current"）は当期末、前期（"prior"）は当期首の残高。

    読む列のある表をすべて読む。読めないときは UnreadableSchedule。
    """
    p_heading = _AMOUNT_HEADINGS[x_which]
    p_rows = []
    p_hasColumn = False
    for tableNumber, table in enumerate(readTableCells(x_html), start=1):
        p_found = findHeading(table, p_heading)
        if p_found is None:
            continue
        p_hasColumn = True
        p_headingIndex, p_column = p_found
        p_rows.extend(
            readTableRows(table, tableNumber, p_headingIndex, p_column, p_heading)
        )
    if not p_hasColumn:
        raise UnreadableSchedule(f"「{p_heading}」の列がある表がない")
    # 行がないと印の行も残らず、読めた明細表と区別できなくなる。
    if not p_rows:
        raise UnreadableSchedule(f"「{p_heading}」の列に金額の行がない")
    return p_rows


def joinCell(x_row: _Cells, x_column: int) -> str:
    """欄の部品をつないだ文字。欄がなければ空。"""
    return "".join(x_row.get(x_column, ((), 1))[0])


def findHeading(x_table: list[_Cells], x_heading: str) -> tuple[int, int] | None:
    """読む列の見出しの (行の位置, 列の番号)。なければ None。"""
    for i, row in enumerate(x_table):
        for column in row:
            if normalizeName(joinCell(row, column)).startswith(x_heading):
                return i, column
    return None


def readTableRows(
    x_table: list[_Cells],
    x_tableNumber: int,
    x_headingIndex: int,
    x_column: int,
    x_heading: str,
) -> list[Row]:
    """1つの表の、見出しより下の行。"""
    p_headings = x_table[x_headingIndex]
    p_unitText = normalizeName(joinCell(p_headings, x_column))
    p_unit = _UNITS.get(p_unitText.removeprefix(x_heading))
    if p_unit is None:
        raise UnreadableSchedule("単位が分からない")
    # 行の名前は、残高の列より左の欄。
    p_nameEnd = min(
        column
        for column in p_headings
        if normalizeName(joinCell(p_headings, column)).startswith(
            tuple(_AMOUNT_HEADINGS.values())
        )
    )
    # 次の文字のある見出しより左は、読む列の見出しの範囲。
    p_nextColumn = min(
        (
            column
            for column in p_headings
            if column > x_column and joinCell(p_headings, column)
        ),
        default=None,
    )
    p_start = x_headingIndex + p_headings[x_column][1]
    p_rows = []
    for rowNumber, cells in enumerate(x_table[p_start:], start=p_start + 1):
        p_name = "".join(
            joinCell(cells, column) for column in sorted(cells) if column < p_nameEnd
        )
        p_line = classify(p_name)
        # 項目に当たらず、名前のほかが全部空の行（見出しや注記）は読み飛ばす。
        if p_line is None and not any(
            joinCell(cells, column) for column in cells if column >= p_nameEnd
        ):
            continue
        if any(
            joinCell(cells, column)
            for column in cells
            if column > x_column and (p_nextColumn is None or column < p_nextColumn)
        ):
            raise UnreadableSchedule("金額の列が分からない")
        p_value, p_written = readAmount(cells.get(x_column, ((), 1))[0])
        p_rows.append(
            Row(
                section=DEBT_SECTION,
                concept=f"{x_tableNumber}-{rowNumber}",
                is_total=p_line is not None and p_line.item == "total",
                row_name=p_name,
                value=None if p_value is None else p_value * p_unit,
                written=p_written,
                sign=1,
                unit=p_unit,
            )
        )
    return p_rows


def readAmount(x_parts: tuple[str, ...]) -> tuple[int | None, str | None]:
    """金額の欄の (表示の単位での数, None) か、「－」の (None, DASH)。

    部品が2つ以上の欄は、注の番号と金額がつながりうるので、つながずに読めないとする。
    """
    if len(x_parts) == 1:
        p_text = x_parts[0].strip()
        if unicodedata.normalize("NFKC", p_text).strip() in _DASHES:
            return None, DASH
        p_number = p_text.translate(_FULL_WIDTH)
        if _AMOUNT.fullmatch(p_number):
            return int(p_number.replace(",", "")), None
    raise UnreadableSchedule("金額が数値でない")


@dataclass(frozen=True)
class ScheduleLine:
    """明細表の1行が当たる先。"""

    # 002 の項目名か、合計の行の "total"。
    item: str
    # リース債務だけ。"current"（1年内）、"noncurrent"（1年超）、"all"（全額）。
    term: str | None = None


def classify(x_rowName: str) -> ScheduleLine | None:
    """行の名前が当たる項目。どれにも当たらなければ None。

    調べる順に意味がある（コマーシャル・ペーパー、リース、借入金、合計）。
    """
    p_name = normalizeName(x_rowName)
    if "コマーシャル・ペーパー" in p_name:
        return ScheduleLine("commercial_papers")
    if "リース債務" in p_name or "リース負債" in p_name:
        return ScheduleLine("lease_obligations", leaseTerm(p_name))
    if p_name.startswith(
        ("1年以内に返済予定の長期借入金", "1年内返済予定の長期借入金")
    ):
        return ScheduleLine("current_portion_of_long_term_borrowings")
    if p_name.startswith("長期借入金"):
        return ScheduleLine("long_term_borrowings")
    if p_name == "短期借入金":
        return ScheduleLine("short_term_borrowings")
    if p_name in ("合計", "計"):
        return ScheduleLine("total")
    return None


def leaseTerm(x_name: str) -> str:
    """整えた名前から、リース債務の区分を決める。"""
    # 「1年以内に返済予定のものを除く」は、1年超の分。
    if "除" in x_name:
        return "noncurrent"
    if x_name.startswith(("1年以内", "1年内")):
        return "current"
    return "all"
