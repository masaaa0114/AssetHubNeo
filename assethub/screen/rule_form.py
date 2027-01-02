"""画面からのルールの変更（007-SPEC-13、14）。

書き換えるのは `context/rules-params.yaml` の、変えた値の文字だけ。
説明の行と並びはそのまま残す。読めなくなる値は保存しない。
"""

import hashlib
import os
import re
import threading
import unicodedata
from dataclasses import dataclass
from datetime import date
from decimal import Decimal
from pathlib import Path

import yaml

from assethub.evaluate import rules as base
from assethub.judge import rules as judge_rules
from assethub.judge import sectors
from assethub.timing import rules as timing_rules

PERCENT = "%"
LIST = "、で区切る"
TEXT = "記号"
DATE = "例 2026-12-25"
UNDECIDED = base.UNDECIDED_TEXT
MAX_LENGTH = 300
MAX_DIGITS = 15
LIST_ITEM = re.compile(r"[\w・-]+")
LIST_SEPARATOR = re.compile(r"[\s、,]+")
WRONG_NUMBER = "数字で入れる"
LOCK = threading.Lock()


@dataclass(frozen=True)
class Field:
    """1つの入力欄。path は rules-params.yaml の中の場所。"""

    path: tuple[str, ...]
    label: str
    unit: str

    @property
    def name(self) -> str:
        return ".".join(self.path)

    @property
    def ruleId(self) -> str:
        """説明と、読み取りの問題に使う番号。"""
        return self.path[1] if self.path[0] == "rules" else self.path[0]


@dataclass(frozen=True)
class Group:
    title: str
    fields: tuple[Field, ...]


@dataclass(frozen=True)
class RuleFile:
    """読んだ時点のファイル。"""

    text: str
    digest: str
    hasBom: bool
    # {欄の名前: 画面に出す文字か、読めない理由}。
    values: dict[str, str]
    missing: dict[str, str]
    version: str


@dataclass(frozen=True)
class SaveResult:
    """保存した変更か、保存しなかった理由。"""

    changes: tuple[str, ...] = ()
    # {欄の名前: 理由}。
    errors: dict[str, str] | None = None
    problem: str | None = None

    @property
    def isSaved(self) -> bool:
        return not self.errors and self.problem is None


def listFields(x_path: tuple[str, ...], *x_rows: tuple[str, str, str]):
    return tuple(Field((*x_path, key), label, unit) for key, label, unit in x_rows)


def listScenario(x_key: str, x_name: str) -> tuple[Field, ...]:
    return listFields(
        ("B-501", x_key),
        ("discount_rate", f"{x_name}：割引率", PERCENT),
        ("bond_spread", f"{x_name}：国債利回りへの上乗せ", PERCENT),
        ("growth_cap", f"{x_name}：伸び率の上限", PERCENT),
        ("terminal_growth", f"{x_name}：予測期間の後の伸び率", PERCENT),
    )


GROUPS = (
    Group(
        "今が買い時か・損切り・利確",
        (
            *listFields(
                ("S-901",), ("over", "25日線からこの割合を超えたら過熱NG", PERCENT)
            ),
            *listFields(("S-903",), ("parts", "打診圏で買う量（何分の1か）", "分の1")),
            *listFields(("S-505",), ("loss_rate", "損切り（買値から下）", PERCENT)),
            *listFields(("S-906",), ("hold_days", "買ってから売らない日数", "日")),
            *listFields(("S-907",), ("goal", "半分を利確する（買値から上）", PERCENT)),
            *listFields(("S-908",), ("rsi_over", "RSI がこれを超えたら警告", "")),
            *listFields(
                ("S-501",),
                ("sigma_from", "利確の目安にする σ（ここから）", "σ"),
                ("sigma_to", "利確の目安にする σ（ここまで）", "σ"),
            ),
        ),
    ),
    Group(
        "参考のサイン",
        (
            *listFields(
                ("S-004",),
                ("from_month", "年の後半の始まり", "月"),
                ("to_month", "年の後半の終わり", "月"),
            ),
            *listFields(
                ("S-302",),
                ("margin_ratio_below", "信用倍率がこれより低い", "倍"),
                ("months_after_high", "高値からたった月数", "か月"),
            ),
            *listFields(
                ("S-401",),
                ("day_drop", "1日の下落", PERCENT),
                ("drop", "数日間の下落", PERCENT),
                ("window_days", "下落を測る日数", "日"),
                ("wait_days", "その後に待つ日数", "日"),
            ),
            *listFields(
                ("S-402",),
                ("sigma", "バンドウォークとみなす σ", "σ"),
                ("end_sigma", "終わりとみなす σ", "σ"),
                ("touch_days", "σ に届いた日数", "日"),
                ("within_days", "調べる日数", "日"),
            ),
            *listFields(
                ("S-404",), ("within_days", "ダイバージェンスの2つの山を探す日数", "日")
            ),
            *listFields(
                ("S-406",),
                ("walk_days", "バンドウォークを探す日数", "日"),
                ("calm_days", "日柄調整の日数", "日"),
            ),
            *listFields(
                ("S-407",), ("gap_days", "2つのサインを「ほぼ同時」とみなす差", "日")
            ),
        ),
    ),
    Group(
        "株価の線と期間",
        listFields(
            ("timing",),
            ("short_days", "短い移動平均線", "日"),
            ("middle_days", "中くらいの移動平均線", "日"),
            ("long_days", "長い移動平均線", "日"),
            ("cross_days", "デッドクロスを探す日数", "日"),
            ("signal_days", "サインを「今」とみなす日数", "日"),
            ("pivot_days", "山とみなす前後の日数", "日"),
            ("high_months", "高値を探す月数", "か月"),
            ("old_days", "株価が古いとみなす日数（これを超えたら）", "日"),
            ("rsi_days", "RSI の日数", "日"),
            ("macd_short_days", "MACD の短い日数", "日"),
            ("macd_long_days", "MACD の長い日数", "日"),
            ("macd_signal_days", "MACD のシグナルの日数", "日"),
            ("sar_step", "パラボリックの加速の刻み", ""),
            ("sar_max", "パラボリックの加速の上限", ""),
            ("cloud_conversion_days", "一目均衡表の転換線", "日"),
            ("cloud_base_days", "一目均衡表の基準線と先行", "日"),
            ("cloud_span_days", "一目均衡表の先行スパンB", "日"),
        ),
    ),
    Group(
        "価格の計算",
        (
            *listFields(
                ("bond_yield",),
                ("value", "長期国債の利回り", PERCENT),
                ("date", "利回りの日付", DATE),
            ),
            *listFields(
                ("B-501",),
                ("base_years", "伸び率を測る年数", "年"),
                ("forecast_years", "予測する年数", "年"),
                ("tentative_ratio", "打診買い価格（適正価格に対して）", PERCENT),
                ("main_ratio", "本命価格（適正価格に対して）", PERCENT),
            ),
            *listScenario("conservative", "保守的"),
            *listScenario("standard", "標準"),
        ),
    ),
    Group(
        "財務の合格ライン",
        (
            *listFields(("rules", "BS-1"), ("min", "これ以上", "倍")),
            *listFields(("rules", "BS-3"), ("max_gap", "差の上限", PERCENT)),
            *listFields(("rules", "BS-5"), ("max", "これ以下", "倍")),
            *listFields(
                ("rules", "BS-6"),
                ("max_times", "増え方の上限", "倍"),
                ("min_asset_share", "総資産に占める割合の下限", PERCENT),
            ),
            *listFields(("rules", "BS-9"), ("max", "これ以下", "年")),
            *listFields(("rules", "BS-10"), ("below", "これより小さい", PERCENT)),
            *listFields(("rules", "BS-12"), ("max_decreases", "減ってよい回数", "回")),
            *listFields(("rules", "BS-13"), ("min", "これ以上", PERCENT)),
            *listFields(
                ("rules", "BS-14"),
                ("roe_min", "ROE がこれ以上", PERCENT),
                ("debt_ratio_below", "負債資本比率がこれより小さい", PERCENT),
            ),
            *listFields(("rules", "PL-1"), ("min", "これ以上", PERCENT)),
            *listFields(("rules", "PL-2"), ("below", "これより小さい", PERCENT)),
            *listFields(("rules", "PL-4"), ("below", "これより小さい", PERCENT)),
            *listFields(("rules", "PL-5"), ("below", "これより小さい", PERCENT)),
            *listFields(("rules", "PL-6"), ("above", "これより大きい", PERCENT)),
            *listFields(
                ("rules", "PL-8"),
                ("loss_share", "大きな損失とみなす割合", PERCENT),
                ("max_count", "あってよい回数", "回"),
            ),
            *listFields(("rules", "CF-1"), ("above", "これより大きい", "円")),
            *listFields(("rules", "CF-2"), ("below", "これより小さい", PERCENT)),
            *listFields(("rules", "CF-3"), ("min", "これ以上", "倍")),
            *listFields(("rules", "CF-4"), ("min", "これ以上", "倍")),
            *listFields(
                ("B-310",),
                ("pass_rate", "合格率がこれ以上", PERCENT),
                ("min_judged", "判定できた項目の数がこれ以上", "個"),
            ),
            *listFields(
                ("common",),
                ("judge_years", "数える直近の年数", "年"),
                ("pass_years", "○になる年数", "年"),
                ("border_years", "△になる年数", "年"),
                ("long_years", "長く見る年数", "年"),
                ("min_long_years", "長く見るときに最低限要る年数", "年"),
                ("average_years", "伸びを測る平均の年数", "年"),
                ("fallback_years", "比較で5年分がないときの年数", "年"),
            ),
        ),
    ),
    Group(
        "会社の区分・買収基準・決算の合図",
        (
            *listFields(
                ("C-201",),
                ("grades", "投資対象か価格待ちにする評価", LIST),
                ("unmet_total_as", "合格率を満たさないときに扱う評価", TEXT),
            ),
            *listFields(("C-203",), ("grades", "見送りにする評価", LIST)),
            *listFields(("B-450",), ("income_drop", "営業利益の減り方", PERCENT)),
            *listFields(("B-451",), ("required", "○が要る項目", LIST)),
            *listFields(
                ("B-704",),
                ("repay_years_over", "長期負債が純利益のこの年数を超えた", "年"),
                ("debt_ratio_over", "負債資本比率がこれを超えた", PERCENT),
                ("rising_times", "続けて上がった回数", "回"),
            ),
            *listFields(("B-705",), ("consecutive_periods", "続いた決算の数", "回")),
            *listFields(("B-706",), ("below", "これより小さい", "倍")),
            *listFields(("excluded_sectors",), ("names", "判定から外す業種", LIST)),
        ),
    ),
)
FIELDS = tuple(field for group in GROUPS for field in group.fields)


def getPath(x_contextDir: Path) -> Path:
    return x_contextDir / base.PARAMS_FILE


def readFile(x_contextDir: Path) -> RuleFile:
    """今のファイル。全体が読めなければ base.Unreadable。"""
    try:
        p_bytes = getPath(x_contextDir).read_bytes()
        p_text = p_bytes.decode("utf-8-sig")
    except (OSError, UnicodeDecodeError) as p_err:
        raise base.Unreadable("ファイルを読めない") from p_err
    p_top = base.composeText(p_text)
    p_values = {}
    p_missing = {}
    for field in FIELDS:
        try:
            p_values[field.name] = toShown(field, findNode(p_top, field.path))
        except base.Unreadable as p_err:
            p_missing[field.name] = str(p_err)
    return RuleFile(
        p_text,
        hashlib.sha256(p_bytes).hexdigest(),
        p_bytes.startswith(b"\xef\xbb\xbf"),
        p_values,
        p_missing,
        findNode(p_top, ("version",)).value,
    )


def findNode(x_top, x_path: tuple[str, ...]):
    p_node = x_top
    for key in x_path:
        p_nodes, p_repeated = base.readMap(p_node)
        p_node = base.takeChild(p_nodes, p_repeated, key)
    return p_node


def toShown(x_field: Field, x_node) -> str:
    """ファイルの値を、画面に出す文字にする。"""
    if x_field.unit == LIST:
        return "、".join(base.readTexts(x_node))
    if not isinstance(x_node, yaml.ScalarNode):
        raise base.Unreadable("値の形が合わない")
    if base.isNull(x_node):
        return ""
    if x_field.unit == PERCENT and base.NUMBER_PATTERN.fullmatch(x_node.value):
        return f"{(Decimal(x_node.value) * 100).normalize():f}"
    return x_node.value


def normalize(x_text: str) -> str:
    """全角の数字や記号を半角にする。"""
    return unicodedata.normalize("NFKC", x_text).strip()


def toStored(x_field: Field, x_text: str) -> str:
    """入力を、ファイルに書く文字にする。書けない入力は base.Unreadable。"""
    if len(x_text) > MAX_LENGTH:
        raise base.Unreadable("長すぎる")
    if x_field.unit == LIST:
        return f"[{', '.join(readItems(x_field, x_text))}]"
    if x_field.unit == TEXT:
        if LIST_ITEM.fullmatch(x_text) is None:
            raise base.Unreadable("値の形が合わない")
        return x_text
    if x_field.unit == DATE:
        return readDate(x_text)
    if x_text == UNDECIDED:
        return x_text
    if not x_text and x_field.path == ("bond_yield", "value"):
        return ""
    p_text = x_text.replace(",", "").removesuffix("%").strip()
    if base.NUMBER_PATTERN.fullmatch(p_text) is None or len(p_text) > MAX_DIGITS:
        raise base.Unreadable(WRONG_NUMBER)
    p_number = Decimal(p_text)
    if x_field.unit != PERCENT:
        return f"{p_number:f}"
    # 8 は 0.08、10 は 0.10 と書く。
    return f"{p_number.scaleb(-2):f}"


def readItems(x_field: Field, x_text: str) -> list[str]:
    p_items = [item for item in LIST_SEPARATOR.split(x_text) if item]
    for item in p_items:
        if LIST_ITEM.fullmatch(item) is None:
            raise base.Unreadable(f"使えない文字がある：{item}")
        if x_field.path[0] == "excluded_sectors" and item not in sectors.SECTORS:
            raise base.Unreadable(f"業種の名前が違う：{item}")
    return list(dict.fromkeys(p_items))


def readDate(x_text: str) -> str:
    if not x_text:
        return ""
    try:
        return date.fromisoformat(x_text).isoformat()
    except ValueError:
        raise base.Unreadable("日付は 2026-12-25 の形で入れる") from None


def save(
    x_contextDir: Path, x_inputs: dict[str, str], x_digest: str, x_today: date
) -> SaveResult:
    """変えた欄だけを書く。1つでも誤りがあれば、何も書かない。"""
    with LOCK:
        try:
            p_file = readFile(x_contextDir)
        except base.Unreadable as p_err:
            return SaveResult(problem=f"{base.PARAMS_FILE}：{p_err}")
        if x_digest != p_file.digest:
            return SaveResult(
                problem="開いた後に、ほかでルールが変わった。開き直してからもう一度変える"
            )
        p_changed, p_errors = findChanges(p_file, x_inputs)
        if p_errors:
            return SaveResult(errors=p_errors)
        if not p_changed:
            return SaveResult()
        p_text = replaceValues(p_file, p_changed, x_today)
        p_errors, p_problem = checkText(p_file, p_text, p_changed)
        if p_errors or p_problem:
            return SaveResult(errors=p_errors, problem=p_problem)
        try:
            writeText(getPath(x_contextDir), p_text, p_file.hasBom)
        except OSError as p_err:
            return SaveResult(problem=f"ファイルに書けない：{type(p_err).__name__}")
    return SaveResult(
        tuple(
            f"{field.ruleId} {field.label}："
            f"{addUnit(field, p_file.values[field.name])} → "
            f"{addUnit(field, toWritten(field, stored))}"
            for field, stored in p_changed.items()
        )
    )


def addUnit(x_field: Field, x_shown: str) -> str:
    if not x_shown:
        return "空"
    if x_field.unit in (LIST, TEXT, DATE) or x_shown == UNDECIDED:
        return x_shown
    return f"{x_shown}{x_field.unit}"


def toWritten(x_field: Field, x_stored: str) -> str:
    """書く文字が、画面でどう出るか。"""
    return toShown(x_field, yaml.compose(x_stored or "~"))


def findChanges(
    x_file: RuleFile, x_inputs: dict[str, str]
) -> tuple[dict[Field, str], dict[str, str]]:
    """({変えた欄: 書く文字}, {欄の名前: 誤り})。送られていない欄は変えない。"""
    p_changed = {}
    p_errors = {}
    for field in FIELDS:
        if field.name not in x_inputs or field.name not in x_file.values:
            continue
        p_shown = x_file.values[field.name]
        p_input = normalize(x_inputs[field.name])
        if p_input == normalize(p_shown):
            continue
        try:
            p_stored = toStored(field, p_input)
        except base.Unreadable as p_err:
            p_errors[field.name] = str(p_err)
            continue
        if not isSame(toWritten(field, p_stored), p_shown):
            p_changed[field] = p_stored
    return p_changed, p_errors


def isSame(x_left: str, x_right: str) -> bool:
    """8 と 8.0 は同じ値。"""
    if all(base.NUMBER_PATTERN.fullmatch(each) for each in (x_left, x_right)):
        return Decimal(x_left) == Decimal(x_right)
    return x_left == x_right


def replaceValues(x_file: RuleFile, x_changed: dict[Field, str], x_today: date) -> str:
    """変えた値と、版、更新日の文字だけを置き換えた全文。"""
    p_top = base.composeText(x_file.text)
    p_new = [
        (findNode(p_top, field.path), stored) for field, stored in x_changed.items()
    ]
    if x_file.version.isdecimal():
        p_new.append((findNode(p_top, ("version",)), str(int(x_file.version) + 1)))
    try:
        p_new.append((findNode(p_top, ("updated",)), x_today.isoformat()))
    except base.Unreadable:
        pass
    p_text = x_file.text
    # 前の位置がずれないように、後ろから置き換える。
    for node, stored in sorted(
        p_new, key=lambda x_pair: x_pair[0].start_mark.index, reverse=True
    ):
        p_start, p_end = node.start_mark.index, node.end_mark.index
        # 空欄の値は長さがないので、「:」との間に空白を足す。
        p_space = " " if p_start == p_end else ""
        p_text = p_text[:p_start] + p_space + stored + p_text[p_end:]
    return p_text


def checkText(
    x_file: RuleFile, x_text: str, x_changed: dict[Field, str]
) -> tuple[dict[str, str], str | None]:
    """書く前に、プログラムと同じ読み方で確かめる。({欄の名前: 誤り}, 全体の誤り)。"""
    p_before = listProblems(x_file.text)
    p_found = {
        ruleId: reason
        for ruleId, reason in listProblems(x_text).items()
        if p_before.get(ruleId) != reason
    }
    p_errors = {
        field.name: p_found[problemId]
        for field in x_changed
        for problemId in (field.ruleId, field.name, "B-501", "B-306")
        if problemId in p_found and isConcerned(field, problemId)
    }
    if p_errors or p_found:
        p_ids = "、".join(p_found)
        return p_errors, f"保存していない。値の範囲か組み合わせが合わない（{p_ids}）"
    # 変えた欄だけが、入れたとおりに変わっているか。
    p_top = base.composeText(x_text)
    for field in FIELDS:
        if field.name in x_file.missing:
            continue
        p_expected = x_file.values[field.name]
        if field in x_changed:
            p_expected = toWritten(field, x_changed[field])
        if toShown(field, findNode(p_top, field.path)) != p_expected:
            return {}, f"保存していない。{field.ruleId} を書き換えられない"
    return {}, None


def isConcerned(x_field: Field, x_problemId: str) -> bool:
    """利回りは B-501、外す業種は B-306 の問題として出る。"""
    p_alias = {"bond_yield": "B-501", "excluded_sectors": "B-306"}
    return x_problemId in (
        x_field.ruleId,
        x_field.name,
        p_alias.get(x_field.path[0]),
    )


def listProblems(x_text: str) -> dict[str, str]:
    """{番号: 読めない理由}。評価、判定、買い時の3つの読み方で確かめる。"""
    try:
        p_top, p_repeated = base.readMap(base.composeText(x_text))
    except base.Unreadable as p_err:
        return {base.ALL_RULES: str(p_err)}
    p_entries = (
        base.readEntries(p_top, p_repeated, [])
        | judge_rules.readItems(x_text)
        | timing_rules.readEntries(x_text)
    )
    return {
        each.rule_id: each.reason
        for each in p_entries.values()
        if isinstance(each, base.RuleProblem)
    }


def writeText(x_path: Path, x_text: str, x_hasBom: bool) -> None:
    """途中で止まっても壊れないように、別の名前で書いてから入れ替える。"""
    p_temporary = x_path.with_name(f"{x_path.name}.tmp")
    try:
        p_temporary.write_bytes(x_text.encode("utf-8-sig" if x_hasBom else "utf-8"))
        os.replace(p_temporary, x_path)
    finally:
        p_temporary.unlink(missing_ok=True)
