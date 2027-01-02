"""文書を HTML にする（007-SPEC-05〜07）。

画面なしの結果と同じ文書（Markdown）を受け取るので、値は同じになる。
文字はすべてここでエスケープする。計算はしない。
"""

import re
from html import escape

from assethub.screen.glossary import RULE_ID, Note

# 取れていない値の状態。0や空欄と見分けられるように印を付ける。
GAP_PATTERN = re.compile(
    r"(データ不足（契約外）|データ不足|計算できない|判定なし|対象外|値が未定|未定"
    r"|ルールを読み取れない|読み取れない|要確認|判定できない)(?:（(.*)）)?",
    re.DOTALL,
)
RULE_PATTERN = re.compile(rf"(?<![A-Za-z0-9-])({RULE_ID})(?![0-9-])")
# これより長い理由は、アイコンで開く。
SHORT_REASON = 24
# これより長い文は、たたむ。
LONG_TEXT = 160
PREVIEW = 60
# これより長い本文は、項目名の下の行から始める。
INLINE_TEXT = 30
# 数値と、後ろに付く注記。
NUMBER_PATTERN = re.compile(
    r"([+\-−]?)([0-9][0-9,]*(?:\.[0-9]+)?(?:％|%|ポイント|百万円|円|倍|回|年|位)?)"
    r"(（.*）)?",
    re.DOTALL,
)
# 符号がなければプラスを表す項目。ほかの項目の符号のない値には色を付けない。
SIGNED_LABELS = ("割安度",)
TONES = {
    "投資対象": "good",
    "価格待ち": "wait",
    "見送り": "bad",
    "買い時": "good",
    "本命圏": "good",
    "打診圏": "good",
    "適正圏": "wait",
    "様子見": "wait",
    "過熱NG": "bad",
    "待つ": "wait",
    "◎": "good",
    "○": "good",
    "△": "wait",
    "×": "bad",
}


class Markup:
    """1つの頁の部品。開く説明を集めておき、頁の終わりに出す。"""

    def __init__(self, x_notes: dict[str, Note]) -> None:
        self.notes = x_notes
        # {id: 中身の HTML}。
        self.tips: dict[str, str] = {}

    def tip(self, x_id: str, x_label: str, x_body: str, x_text: str = "ⓘ") -> str:
        """説明を開くボタン。x_body は HTML。"""
        self.tips[x_id] = x_body
        p_class = "tip" if x_text == "ⓘ" else "tip word"
        return (
            f'<button type="button" class="{p_class}" popovertarget="{escape(x_id)}"'
            f' aria-label="{escape(x_label)}の説明">{escape(x_text)}</button>'
        )

    def noteTip(self, x_key: str, x_text: str = "ⓘ") -> str:
        """項目名か番号の説明。説明がなければ、何も付けない。"""
        p_note = self.notes.get(x_key)
        if p_note is None:
            return "" if x_text == "ⓘ" else escape(x_text)
        p_lines = "".join(
            f"<dt>{escape(name)}</dt><dd>{escape(text)}</dd>"
            for name, text in p_note.lines
        )
        p_body = (
            f"<h3>{escape(p_note.title)}</h3><dl>{p_lines}"
            f"<dt>出どころ</dt><dd>{escape(p_note.source)}</dd></dl>"
        )
        return self.tip(f"note-{x_key}", x_key, p_body, x_text)

    def buildTips(self) -> str:
        return "".join(
            f'<div popover id="{escape(tipId)}" class="note">{body}</div>'
            for tipId, body in self.tips.items()
        )

    def inline(self, x_text: str) -> str:
        """文の中のルールの番号を、説明のボタンにする。"""
        p_parts = RULE_PATTERN.split(x_text)
        return "".join(
            self.noteTip(part, part) if index % 2 else escape(part)
            for index, part in enumerate(p_parts)
        )

    def value(self, x_text: str) -> str:
        """1つの値。取れていない値は、状態と理由を分けて出す。"""
        p_match = GAP_PATTERN.fullmatch(x_text)
        if p_match is not None:
            p_reason = p_match[2]
            p_state = f'<span class="gap">{escape(p_match[1])}</span>'
            if not p_reason:
                return p_state
            if len(p_reason) <= SHORT_REASON:
                return f"{p_state}<small>（{self.inline(p_reason)}）</small>"
            p_id = f"reason-{len(self.tips)}"
            p_body = f"<h3>{escape(p_match[1])}</h3><p>{escape(p_reason)}</p>"
            return p_state + self.tip(p_id, p_match[1], p_body)
        if x_text in TONES:
            return f'<span class="{TONES[x_text]}">{escape(x_text)}</span>'
        if NUMBER_PATTERN.fullmatch(x_text):
            return self.number(x_text)
        if len(x_text) > LONG_TEXT:
            return (
                f'<details class="long"><summary>{escape(x_text[:PREVIEW])}…</summary>'
                f"{self.sentences(x_text)}</details>"
            )
        return self.sentences(x_text)

    def number(self, x_text: str, x_isSigned: bool = False) -> str:
        """数値。プラスとマイナスは色を分け、注記は小さくする。

        x_isSigned は、符号のない値もプラスとして色を付けるか。
        """
        p_match = NUMBER_PATTERN.fullmatch(x_text)
        if p_match is None:
            return self.value(x_text)
        p_sign, p_digits, p_note = p_match.groups()
        p_tone = ""
        # 0 は、どちらの色も付けない。
        if re.search("[1-9]", p_digits):
            if p_sign in ("-", "−"):
                p_tone = " minus"
            elif p_sign or x_isSigned:
                p_tone = " plus"
        p_small = f"<small>{self.inline(p_note)}</small>" if p_note else ""
        return f'<span class="num{p_tone}">{p_sign}{escape(p_digits)}</span>{p_small}'

    def sentences(self, x_text: str) -> str:
        """2つ以上の文は、1文ずつ改行する。"""
        p_sentences = splitSentences(x_text)
        if len(p_sentences) < 2:
            return self.inline(x_text)
        return "".join(
            f'<span class="sentence">{self.inline(each)}</span>' for each in p_sentences
        )

    def labeled(self, x_text: str) -> str:
        """「項目：値」の行。項目名と本文の見た目を分ける。"""
        p_label, p_mark, p_value = x_text.partition("：")
        if not p_mark or len(p_label) > SHORT_REASON * 2:
            return self.value(x_text)
        p_isLong = len(p_value) > INLINE_TEXT and not GAP_PATTERN.fullmatch(p_value)
        p_class = ' class="above"' if p_isLong else ""
        p_body = (
            self.number(p_value, True)
            if p_label in SIGNED_LABELS
            else self.value(p_value)
        )
        return f"<b{p_class}>{self.inline(p_label)}<i>：</i></b>{p_body}"

    def lines(self, x_lines: tuple[str, ...]) -> str:
        """縦に並べる、1つの欄の中身。"""
        p_divs = []
        for line in x_lines:
            p_value = line.partition("：")[2]
            p_match = NUMBER_PATTERN.fullmatch(p_value)
            # 「適正：8,800円」のような行は、項目名を左、数値を右にそろえる。
            p_isPair = p_match is not None and p_match[3] is None
            p_class = ' class="pair"' if p_isPair else ""
            p_divs.append(f"<div{p_class}>{self.labeled(line)}</div>")
        return "".join(p_divs) or "-"

    def table(self, x_rows: list[list[str]]) -> str:
        """x_rows の最初は見出し。"""
        p_head = "".join(f'<th scope="col">{escape(cell)}</th>' for cell in x_rows[0])
        p_body = "".join(
            "<tr>" + "".join(f"<td>{self.value(cell)}</td>" for cell in row) + "</tr>"
            for row in x_rows[1:]
        )
        return (
            '<div class="scroll" tabindex="0"><table>'
            f"<thead><tr>{p_head}</tr></thead><tbody>{p_body}</tbody></table></div>"
        )

    def document(self, x_text: str) -> str:
        """この道具が作る文書の書き方（見出し、箇条書き、表、囲み）だけを読む。"""
        p_parts = []
        p_lines = x_text.splitlines()
        p_index = 0
        while p_index < len(p_lines):
            p_line = p_lines[p_index]
            p_take = takeWhile(p_lines, p_index, classify(p_line))
            p_block = p_lines[p_index : p_index + p_take]
            p_parts.append(self.block(classify(p_line), p_block))
            p_index += p_take
        return "".join(p_parts)

    def block(self, x_kind: str, x_lines: list[str]) -> str:
        if x_kind == "blank":
            return ""
        if x_kind == "code":
            p_code = "\n".join(x_lines[1:-1])
            return f'<pre tabindex="0"><code>{escape(p_code)}</code></pre>'
        if x_kind == "heading":
            p_level = len(x_lines[0]) - len(x_lines[0].lstrip("#"))
            p_text = self.inline(x_lines[0].lstrip("# "))
            return f"<h{p_level}>{p_text}</h{p_level}>"
        if x_kind == "table":
            return self.table([splitRow(line) for line in x_lines if not isRule(line)])
        if x_kind == "list":
            return self.bullets(x_lines)
        return "".join(f"<p>{self.labeled(line)}</p>" for line in x_lines)

    def bullets(self, x_lines: list[str]) -> str:
        """字下げ2つで1段深くなる箇条書き。"""
        p_html = []
        p_depth = -1
        for line in x_lines:
            p_level = (len(line) - len(line.lstrip(" "))) // 2
            p_text = line.strip()
            p_isItem = re.match(r"- |\d+\. ", p_text) is not None
            if not p_isItem:
                # 項目の続きの行。
                p_html.append(f"<br>{self.inline(p_text)}")
                continue
            p_level = min(p_level, p_depth + 1)
            if p_level > p_depth:
                p_html.append("<ul>")
            else:
                p_html.append("</li>" + "</ul></li>" * (p_depth - p_level))
            p_depth = p_level
            p_body = p_text.removeprefix("- ")
            p_class = "" if p_text.startswith("- ") else ' class="number"'
            p_html.append(f"<li{p_class}>{self.labeled(p_body)}")
        return "".join(p_html) + "</li></ul>" * (p_depth + 1)


def fold(x_key: str, x_heading: str, x_body: str, x_extra: str = "") -> str:
    """見出しを押すとたためる項目（007-SPEC-27）。初めは開いておく。

    x_heading、x_body、x_extra（見出しの行の右端に置く部品）は HTML。
    x_key は、閉じたことをブラウザが覚えるときの名前。
    """
    return (
        f'<details class="fold" data-fold="{escape(x_key)}" open>'
        f"<summary>{x_heading}{x_extra}</summary>{x_body}</details>"
    )


def splitSentences(x_text: str) -> list[str]:
    """「。」で分けた文。かっこの中では分けない。"""
    p_found = []
    p_start = p_depth = 0
    for index, letter in enumerate(x_text):
        if letter in "（(「":
            p_depth += 1
        elif letter in "）)」":
            p_depth = max(p_depth - 1, 0)
        elif letter == "。" and p_depth == 0:
            p_found.append(x_text[p_start : index + 1])
            p_start = index + 1
    p_found.append(x_text[p_start:])
    return [each.strip() for each in p_found if each.strip()]


def classify(x_line: str) -> str:
    p_text = x_line.strip()
    if not p_text:
        return "blank"
    if p_text.startswith("```"):
        return "code"
    if re.match(r"#{1,6} ", p_text):
        return "heading"
    if p_text.startswith("|"):
        return "table"
    if re.match(r"- |\d+\. ", p_text):
        return "list"
    return "text"


def takeWhile(x_lines: list[str], x_start: int, x_kind: str) -> int:
    """x_start から始まるまとまりの行数。"""
    if x_kind in ("blank", "heading"):
        return 1
    if x_kind == "code":
        for index in range(x_start + 1, len(x_lines)):
            if x_lines[index].strip() == "```":
                return index - x_start + 1
        return len(x_lines) - x_start
    p_end = x_start + 1
    while p_end < len(x_lines):
        p_line = x_lines[p_end]
        # 字下げした行は、箇条書きの続き。
        p_isRest = x_kind == "list" and p_line.startswith("  ") and p_line.strip()
        if classify(p_line) != x_kind and not p_isRest:
            break
        p_end += 1
    return p_end - x_start


def splitRow(x_line: str) -> list[str]:
    """表の1行。`\\|` は欄の区切りではない。"""
    p_cells = re.split(r"(?<!\\)\|", x_line.strip().removeprefix("|"))
    return [cell.strip().replace(r"\|", "|") for cell in p_cells[:-1]]


def isRule(x_line: str) -> bool:
    return set(x_line) <= set("|- ") and "---" in x_line


def splitSections(x_text: str) -> tuple[str, list[tuple[str, str]]]:
    """(最初の見出しより前, [(`##` の見出し, 中身)])。`#` の題は外す。"""
    p_head = []
    p_sections = []
    p_current = p_head
    p_isCode = False
    for line in x_text.splitlines():
        if line.startswith("```"):
            p_isCode = not p_isCode
        if line.startswith("## ") and not p_isCode:
            p_current = []
            p_sections.append((line[3:], p_current))
        elif not (line.startswith("# ") and p_current is p_head):
            p_current.append(line)
    return "\n".join(p_head), [(title, "\n".join(lines)) for title, lines in p_sections]
