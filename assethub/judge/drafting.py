"""下書きの材料の作業ファイル（005-SPEC-09、plan §1.5）。

省くのは作業ファイルの文章だけで、保存した材料は変えない。
"""

import re
import unicodedata

from assethub.judge import extraction, material_store

MDA = "経営者による分析"
# 前の年も載せる部分。
EVERY_YEAR_PARTS = ("事業の内容", "事業等のリスク", "経営方針", MDA)
# 見出しと、その下に載せる保存上の部分。
EVERY_YEAR_SECTIONS = tuple((part, (part,)) for part in EVERY_YEAR_PARTS)
LATEST_ONLY_SECTIONS = (
    ("役員の状況と報酬", ("役員の状況", "役員の報酬")),
    ("大株主の状況", ("大株主の状況",)),
)
SECTIONS = EVERY_YEAR_SECTIONS + LATEST_ONLY_SECTIONS

# 金額の単位。
AMOUNT_UNITS = "兆億万千百円"
# 項目の番号などの後ろに続く文字。数字と、金額の単位は含めない。
FOLLOWING_TEXT = rf"(?=[「『【]|[^\W\d{AMOUNT_UNITS}])"
# NFKC で数字に変わるので、変える前に除く。
CIRCLED_NUMBER = re.compile(r"[①-⑳]" + FOLLOWING_TEXT)
ITEM_NUMBER = re.compile(r"^(?:\(\d{1,2}\)|\d{1,2}[.)])" + FOLLOWING_TEXT)
# 年度、年月日、期。
PERIOD = re.compile(
    r"(?<![\d,.])(?:"
    r"(?:19|20)\d\d/(?:1[0-2]|0?[1-9])(?:/(?:3[01]|[12]\d|0?[1-9]))?(?![\d,.%])"
    r"|(?:(?:19|20)\d\d|(?:令和|平成)(?:\d{1,2}|元))年"
    r"(?:度|\d{1,2}月(?:期|\d{1,2}日)?)?"
    r"|(?:1[0-2]|[1-9])月(?:\d{1,2}日|期|末)"
    r")"
    r"|第\d{1,3}(?:四半)?期"
)
# 注の番号。「受注12億円」のような金額は除かない。
NOTE_NUMBER = re.compile(
    rf"(?:※|\*|(?<![一-鿿])注)\)?\d{{1,2}}(?![\d.%倍{AMOUNT_UNITS}])"
    rf"(?:[,、]\d{{1,2}}(?![\d,.%倍{AMOUNT_UNITS}]))*"
)


def isNumberCell(x_text: str) -> bool:
    """表の欄が数字の欄か。「。」のある欄は文とみなす。"""
    p_text = "".join(x_text.split())
    p_text = unicodedata.normalize("NFKC", CIRCLED_NUMBER.sub("", p_text))
    if "。" in p_text:
        return False
    for pattern in (PERIOD, NOTE_NUMBER, ITEM_NUMBER):
        p_text = pattern.sub("", p_text)
    return re.search(r"\d", p_text) is not None


def isNumberRow(x_line: str) -> bool:
    """数字の欄がある、表の行か。表の外の文には「|」がない。"""
    return "|" in x_line and any(map(isNumberCell, x_line.split("|")))


def buildMaterialText(
    x_code: str,
    x_name: str,
    x_materials: tuple[material_store.YearMaterial, ...],
) -> str:
    """1社の材料の作業ファイルの文章。x_materials は新しい年の順で、1つ以上。

    前の年は、新しい年のどれにもない行だけを載せる。
    """
    p_seenLines = {part: set() for part in EVERY_YEAR_PARTS}
    p_cutLabels = []
    p_body = []
    for index, material in enumerate(x_materials):
        p_label = formatPeriod(material)
        p_body += ["", f"## {p_label}"]
        for heading, parts in SECTIONS if index == 0 else EVERY_YEAR_SECTIONS:
            p_lines = []
            for part in parts:
                p_result = material.parts[part][0]
                if p_result.status != extraction.AVAILABLE:
                    p_name = f"{part}: " if len(parts) > 1 else ""
                    p_lines.append(f"{p_name}{p_result.reason}")
                    continue
                p_found = p_result.content.split("\n")
                if part == MDA:
                    p_kept = [line for line in p_found if not isNumberRow(line)]
                    if len(p_kept) < len(p_found):
                        p_cutLabels.append(p_label)
                    p_found = p_kept
                if part in p_seenLines:
                    p_found = takeUnseenLines(p_found, p_seenLines[part])
                p_lines += p_found
            p_body += ["", f"### {heading}", *(p_lines or ["（載せる行がない）"])]
    p_head = buildHead(x_code, x_name, x_materials, p_cutLabels)
    return "\n".join([*p_head, *p_body]) + "\n"


def takeUnseenLines(x_lines: list[str], x_seenLines: set[str]) -> list[str]:
    """新しい年にない行。x_lines は、次の年からは「ある行」になる。"""
    p_unseen = [line for line in x_lines if line not in x_seenLines]
    x_seenLines.update(x_lines)
    return p_unseen


def buildHead(
    x_code: str,
    x_name: str,
    x_materials: tuple[material_store.YearMaterial, ...],
    x_cutLabels: list[str],
) -> list[str]:
    """見出しと、作業ファイルで省いたもの。"""
    p_omitted = []
    if x_cutLabels:
        p_omitted.append(
            f"- {MDA}の表の、数字の欄がある行（数字の行を省いた）: "
            f"{'、'.join(x_cutLabels)}"
        )
    if len(x_materials) > 1:
        p_older = "、".join(map(formatPeriod, x_materials[1:]))
        p_latestOnly = "、".join(heading for heading, _ in LATEST_ONLY_SECTIONS)
        p_omitted += [
            f"- {'、'.join(EVERY_YEAR_PARTS)}の、新しい年と同じ行: {p_older}",
            f"- {p_latestOnly}: {p_older}",
        ]
    p_head = [f"# 材料: {x_code} {x_name}"]
    if p_omitted:
        p_head += ["", "省いたもの（保存した材料は全文のまま）:", *p_omitted]
    return p_head


def formatPeriod(x_material: material_store.YearMaterial) -> str:
    return f"{x_material.periodEnd.year}年{x_material.periodEnd.month}月期"
