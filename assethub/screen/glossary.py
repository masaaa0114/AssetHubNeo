"""アイコンで開く説明（007-SPEC-06）。

ルールの番号の説明は、context/ の表をそのまま出す。呼ぶたびに読み直す。
"""

import re
from dataclasses import dataclass
from pathlib import Path

from assethub.evaluate import rules as evaluate_rules
from assethub.timing import rules as timing_rules

RULE_FILES = (
    evaluate_rules.BUFFETT_FILE,
    evaluate_rules.COMPARISON_FILE,
    timing_rules.SHO_FILE,
)
RULE_ID = r"(?:BS|PL|CF)-\d{1,2}|[BCS]-\d{3}"
ID_PATTERN = re.compile(RULE_ID)
EDINET_SOURCE = "EDINET の有価証券報告書"
PRICE_SOURCE = "J-Quants の株価"


@dataclass(frozen=True)
class Note:
    """1つの説明。"""

    title: str
    # (見出し, 中身) の並び。
    lines: tuple[tuple[str, str], ...]
    source: str


def buildNote(x_title: str, x_meaning: str, x_formula: str, x_source: str) -> Note:
    return Note(x_title, (("意味", x_meaning), ("計算", x_formula)), x_source)


# {画面の項目名: 説明}。
WORDS = {
    note.title: note
    for note in (
        buildNote(
            "会社の質と価格",
            "投資対象、価格待ち、見送り、判定できない、の4つに分けた結果。",
            "確定した5段階評価と、株価と打診買い価格を比べて決める（C-201〜C-204）。"
            "今が買い時かの結果は使わない。",
            "context/rules-comparison.md",
        ),
        buildNote(
            "今が買い時か",
            "株価の動きと需給から見た、今買ってよい場面かどうか。",
            "見送りの条件（S-402〜S-405）、急落から待つ日数（S-401）の順に見て、"
            "どちらもなく、需給（S-302）と買いのサイン（S-406 か S-407）が"
            "両方そろったときだけ「買い時」。足りなければ「待つ」。"
            "会社の質と価格の結果は使わない。",
            "context/rules-sho.md、context/rules-params.yaml",
        ),
        buildNote(
            "5段階評価",
            "事業、堀、経営陣、財務、価格をまとめた S・A・B・C・D の評価。",
            "定性評価ファイルで人が確定した値。AI の下書きは使わない。",
            "定性評価ファイル（judge confirm で確定）",
        ),
        buildNote(
            "株価",
            "保存した株価のうち、最も新しい取引日の終値。",
            "保存した値のまま。",
            PRICE_SOURCE,
        ),
        buildNote(
            "適正価格",
            "標準の見積もりで計算した、会社の1株の価値。",
            "これから生む利益（オーナー収益）を割引率で今の価値に直し、"
            "株数で割る（B-501）。",
            f"{EDINET_SOURCE}、context/rules-params.yaml",
        ),
        buildNote(
            "打診買い価格",
            "一部だけ買ってよい価格の上限。",
            "標準の見積もりの価値に、B-501 の tentative_ratio を掛ける。",
            f"{EDINET_SOURCE}、context/rules-params.yaml",
        ),
        buildNote(
            "本命価格",
            "本格的に買ってよい価格の上限。",
            "保守的な見積もりの価値に、B-501 の main_ratio を掛ける。",
            f"{EDINET_SOURCE}、context/rules-params.yaml",
        ),
        buildNote(
            "割安度",
            "株価が適正価格よりどれだけ安いか。マイナスは割高。",
            "（適正価格−株価）÷適正価格。",
            f"{EDINET_SOURCE}、{PRICE_SOURCE}",
        ),
        buildNote(
            "ROE",
            "株主のお金で、どれだけ利益を出したか。",
            "当期純利益÷自己資本。直近の年度の平均（BS-14）。",
            EDINET_SOURCE,
        ),
        buildNote(
            "粗利率",
            "価格を決める力と、ほかとの違いの強さ。",
            "売上総利益÷売上高。直近の年度の平均（PL-1）。",
            EDINET_SOURCE,
        ),
        buildNote(
            "営業利益率",
            "本業でどれだけ利益が残るか。",
            "営業利益÷売上高。直近の年度の平均。",
            EDINET_SOURCE,
        ),
        buildNote(
            "純利益率",
            "最後にどれだけ利益が残るか。",
            "当期純利益÷売上高。直近の年度の平均（PL-6）。",
            EDINET_SOURCE,
        ),
        buildNote(
            "負債の重さ",
            "自分のお金に比べて、負債がどれだけあるか。小さいほうが上位。",
            "負債合計÷（純資産＋自己株式の額）。直近の年度（BS-10）。",
            EDINET_SOURCE,
        ),
        buildNote(
            "利益の伸び",
            "当期純利益が1年にどれだけ伸びてきたか。",
            "価格の計算と同じ伸び率（B-501）。",
            EDINET_SOURCE,
        ),
        buildNote(
            "利益の安定",
            "赤字の少なさ。数が少ないほうが上位。",
            "長く見る年数のうち、当期純利益が赤字の年度の数。",
            EDINET_SOURCE,
        ),
        buildNote(
            "現金を生む力",
            "売上のうち、自由に使える現金がどれだけ残るか。",
            "（営業CF＋投資CF）÷売上高。直近の年度の平均。",
            EDINET_SOURCE,
        ),
    )
}


def readNotes(x_contextDir: Path) -> dict[str, Note]:
    """{番号か項目名: 説明}。読めないファイルの番号には、説明を付けない。"""
    p_notes = dict(WORDS)
    for name in RULE_FILES:
        p_text = evaluate_rules.readText(x_contextDir / name)
        p_notes |= readTables(p_text or "", f"context/{name}")
    return p_notes


def readTables(x_text: str, x_source: str) -> dict[str, Note]:
    """最初の欄が番号の行。同じ番号が2回あれば、最初の行。"""
    p_notes = {}
    p_header = ()
    for line in x_text.splitlines():
        if not line.startswith("|"):
            p_header = ()
            continue
        p_cells = [
            cell.strip().replace("**", "").replace("<br>", " ")
            for cell in line.strip().strip("|").split("|")
        ]
        if not p_header:
            p_header = p_cells
        elif ID_PATTERN.fullmatch(p_cells[0]) and len(p_cells) == len(p_header):
            p_lines = tuple(zip(p_header[1:], p_cells[1:], strict=True))
            p_notes.setdefault(p_cells[0], Note(p_cells[0], p_lines, x_source))
    return p_notes
