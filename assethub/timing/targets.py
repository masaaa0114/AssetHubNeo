"""自分で決めた価格とメモを読む（006-SPEC-19）。

`data/timing/targets.yaml` を呼ぶたびに読み直す。書き込むのは画面だけ（007-SPEC-22）。
1社の書き方の誤りは、その会社だけを止める。
"""

from dataclasses import dataclass, field
from datetime import date
from decimal import Decimal
from pathlib import Path

from assethub.evaluate import rules as base

TARGETS_FILE = "data/timing/targets.yaml"
# 安い順。(項目, 画面とレポートの名前)。
PRICE_FIELDS = (("main", "本命"), ("tentative", "打診"), ("fair", "適正"))
TEXT_FIELDS = ("category", "fundamental", "technical")
# 判定に使う価格の選び方。書いていなければ、財務から自動で計算した価格を使う。
MODE_FIELD = "mode"
AUTOMATIC = "auto"
MANUAL = "manual"


@dataclass(frozen=True)
class Target:
    """1社の、価格とメモ。"""

    fair: Decimal
    tentative: Decimal
    main: Decimal
    # 価格を決めた日。この後に分割があれば、価格を使えない。
    day: date
    category: str = ""
    fundamental: str = ""
    technical: str = ""
    # 自動で計算した価格より、この価格を優先するか。
    isManual: bool = False


@dataclass(frozen=True)
class Targets:
    # {証券コード: 価格か、読めない理由}。
    entries: dict[str, Target | str] = field(default_factory=dict)
    # ファイルの全体が読めない理由。
    problem: str | None = None

    def get(self, x_code: str) -> Target | str | None:
        """価格、読めない理由、登録がなければ None。"""
        return self.problem or self.entries.get(x_code)

    def listProblems(self) -> list[str]:
        if self.problem is not None:
            return [self.problem]
        return [each for each in self.entries.values() if isinstance(each, str)]


def readTargets(x_dataDir: Path) -> Targets:
    p_path = x_dataDir / "timing" / "targets.yaml"
    if not p_path.exists():
        return Targets()
    return parseTargets(base.readText(p_path))


def parseTargets(x_text: str | None) -> Targets:
    """x_text はファイルの全文。読めなければ None。"""
    try:
        p_node = base.composeText(x_text)
        # 中身が説明の行だけなら、登録がない。
        if p_node is None:
            return Targets()
        p_nodes, p_repeated = base.readMap(p_node)
    except base.Unreadable as p_error:
        return Targets(problem=describeProblem(None, p_error))
    return Targets(
        {code.upper(): readEntry(p_nodes, p_repeated, code) for code in p_nodes}
    )


def describeProblem(x_code: str | None, x_reason: object) -> str:
    p_place = TARGETS_FILE if x_code is None else f"{TARGETS_FILE}、{x_code}"
    return f"登録した価格を読めない（{p_place}：{x_reason}）"


def readEntry(x_nodes, x_repeated, x_code: str) -> Target | str:
    try:
        p_nodes, p_repeated = base.readMap(base.takeChild(x_nodes, x_repeated, x_code))
        p_names = [name for name, _label in PRICE_FIELDS]
        p_unknown = [
            key
            for key in p_nodes
            if key not in (*p_names, "date", MODE_FIELD, *TEXT_FIELDS)
        ]
        if p_unknown:
            raise base.Unreadable(f"知らない項目 {'、'.join(p_unknown)}")
        p_prices = {
            name: Decimal(
                base.readNumber(base.takeChild(p_nodes, p_repeated, name), base.RATIO)
            )
            for name in p_names
        }
        if not 0 < p_prices["main"] <= p_prices["tentative"] <= p_prices["fair"]:
            raise base.Unreadable("本命 ≦ 打診 ≦ 適正 の順になっていない")
        p_texts = {
            name: readLine(base.takeChild(p_nodes, p_repeated, name))
            for name in TEXT_FIELDS
            if name in p_nodes
        }
        p_day = readLine(base.takeChild(p_nodes, p_repeated, "date"))
        p_mode = AUTOMATIC
        if MODE_FIELD in p_nodes:
            p_mode = readLine(base.takeChild(p_nodes, p_repeated, MODE_FIELD))
        if p_mode not in (AUTOMATIC, MANUAL):
            raise base.Unreadable(f"{MODE_FIELD} は {AUTOMATIC} か {MANUAL} と書く")
        return Target(
            **p_prices, day=readDay(p_day), **p_texts, isManual=p_mode == MANUAL
        )
    except base.Unreadable as p_error:
        return describeProblem(x_code, p_error)


def readLine(x_node) -> str:
    """1行の文。改行は空白にする。"""
    if base.isNull(x_node):
        return ""
    if not base.isFilledScalar(x_node):
        raise base.Unreadable("値の形が合わない")
    return " ".join(x_node.value.split())


def readDay(x_text: str) -> date:
    try:
        return date.fromisoformat(x_text)
    except ValueError:
        raise base.Unreadable("date は 2026-12-30 の形で書く") from None
