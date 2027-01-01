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
MARGIN_SOURCE = "J-Quants の信用取引週末残高"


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
            "適正・打診・本命価格と25日線から見た、今買ってよい場面かどうか。",
            "上から順に、25日線から決めた割合を超えて上なら過熱NG、本命価格以下なら本命圏、"
            "打診価格以下なら打診圏、適正価格以下なら適正圏、それより上は様子見"
            "（S-901〜S-905）。信用倍率やデッドクロスのサインは参考で、結果を変えない。",
            "data/timing/targets.yaml、context/rules-sho.md の10章",
        ),
        buildNote(
            "アドバイス",
            "結果に合わせた動き方と、登録したメモ（ファンダ、テクニカル）。",
            "S-901〜S-908 と S-505 の文と数値から出す。",
            "data/timing/targets.yaml、context/rules-sho.md の10章",
        ),
        buildNote(
            "価格",
            "最も新しい終値と、買ってよい価格。",
            "適正・打診・本命は、財務からバフェットのルール（B-501）で自動で計算する。"
            "会社ごとに、自分で決めた価格へ切り替えられる。終値はリアルタイムの株価ではない。",
            f"{PRICE_SOURCE}、{EDINET_SOURCE}、data/timing/targets.yaml",
        ),
        buildNote(
            "25日線",
            "直近25取引日の終値の平均と、買ってよい上限。",
            "上限は25日線に S-901 の割合を足した価格。差は（終値÷25日線）−1。",
            PRICE_SOURCE,
        ),
        buildNote(
            "逆指値",
            "その価格で買ったときに、同時に入れる損切りの価格。",
            "それぞれの価格から S-505 の割合を引く。円未満は四捨五入。",
            f"{PRICE_SOURCE}、data/timing/targets.yaml",
        ),
        buildNote(
            "割安度",
            "株価が、財務から計算した適正価格よりどれだけ安いか。マイナスは割高。",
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
            "ROA",
            "会社の全部の資産で、どれだけ利益を出したか。",
            "当期純利益÷資産合計。直近の年度の平均。参考で、判定には使わない。",
            EDINET_SOURCE,
        ),
        buildNote(
            "PER",
            "株価が1年の利益の何倍か。小さいほうが上位。",
            "時価総額÷当期純利益（直近の年度の実績）。会社の予想は使わない。赤字なら"
            "計算できない。",
            f"{EDINET_SOURCE}、{PRICE_SOURCE}",
        ),
        buildNote(
            "PBR",
            "株価が株主のお金の何倍か。小さいほうが上位。",
            "時価総額÷自己資本（直近の年度）。",
            f"{EDINET_SOURCE}、{PRICE_SOURCE}",
        ),
        buildNote(
            "制度信用倍率",
            "制度信用で買っている株数が、売っている株数の何倍か。",
            "買い残÷売り残。週に1回の残高（S-301）。売り残が0なら計算できない。",
            MARGIN_SOURCE,
        ),
        buildNote(
            "一般信用倍率",
            "一般信用で買っている株数が、売っている株数の何倍か。",
            "買い残÷売り残。週に1回の残高。参考で、判定には使わない。",
            MARGIN_SOURCE,
        ),
        buildNote(
            "合算信用倍率",
            "制度信用と一般信用を合わせた、買いの株数が売りの株数の何倍か。",
            "買い残の合計÷売り残の合計。週に1回の残高。参考で、判定には使わない。",
            MARGIN_SOURCE,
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
