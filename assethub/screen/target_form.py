"""企業の詳細の、価格の決め方と、自分で決めた価格の登録（007-SPEC-22）。

`data/timing/targets.yaml` の、変えた値の文字だけを書き換える。ほかの会社と説明の行は
変えない。書く前に判定と同じ読み方で確かめ、前の内容は .bak に残す。
"""

import hashlib
import threading
from dataclasses import dataclass, field, replace
from datetime import date
from decimal import Decimal
from html import escape
from itertools import pairwise
from pathlib import Path

from assethub.evaluate import rules as base
from assethub.screen import rule_form
from assethub.timing import entry, judging, targets

LOCK = threading.Lock()
TITLE = "価格の登録"
MODES = {
    targets.AUTOMATIC: "自動（バフェットのルールで計算）",
    targets.MANUAL: "自分で決めた価格",
}
# 画面に出す順。
PRICES = tuple(reversed(targets.PRICE_FIELDS))
MEMOS = (("fundamental", "ファンダのメモ"), ("technical", "テクニカルのメモ"))
MAX_DIGITS = 12
MAX_MEMO = 1000
HEADER = (
    "# 自分で決めた価格とメモ（rules-sho.md の10章で使う）。直すと、次の表示から使われる。\n"
    "# mode: manual の会社は、自動で計算した価格の代わりに、この価格を使う。\n"
    "# date は価格を決めた日。その後に株式の分割があると、直すまで判定を止める。\n"
)


@dataclass(frozen=True)
class SaveResult:
    # 操作ログに残す、変わったこと。
    changes: tuple[str, ...] = ()
    # {欄の名前: 誤り}。
    errors: dict[str, str] = field(default_factory=dict)
    problem: str | None = None

    @property
    def isSaved(self) -> bool:
        return not self.errors and self.problem is None


def getPath(x_dataDir: Path) -> Path:
    return x_dataDir / "timing" / "targets.yaml"


def readBytes(x_dataDir: Path) -> bytes:
    """今のファイル。なければ空。"""
    p_path = getPath(x_dataDir)
    return p_path.read_bytes() if p_path.exists() else b""


def toDigest(x_bytes: bytes) -> str:
    return hashlib.sha256(x_bytes).hexdigest()


def save(
    x_dataDir: Path,
    x_code: str,
    x_name: str,
    x_inputs: dict[str, str],
    x_today: date,
) -> SaveResult:
    """1つでも誤りがあれば、何も書かない。"""
    with LOCK:
        try:
            p_bytes = readBytes(x_dataDir)
            p_text = p_bytes.decode("utf-8-sig")
        except (OSError, UnicodeDecodeError):
            return SaveResult(problem=f"{targets.TARGETS_FILE} を読めない")
        if x_inputs.get("digest") != toDigest(p_bytes):
            return SaveResult(
                problem="開いた後に、ほかで価格が変わった。画面を開き直してから入れる"
            )
        p_before = targets.parseTargets(p_text)
        if p_before.problem is not None:
            return SaveResult(problem=p_before.problem)
        p_prices, p_errors = readPrices(x_inputs)
        p_memos = {name: " ".join(x_inputs.get(name, "").split()) for name, _ in MEMOS}
        for name, memo in p_memos.items():
            if len(memo) > MAX_MEMO:
                p_errors[name] = f"{MAX_MEMO}文字までで入れる"
        if p_errors:
            return SaveResult(errors=p_errors)
        p_old = p_before.entries.get(x_code)
        p_mode = x_inputs.get(targets.MODE_FIELD, targets.AUTOMATIC)
        if p_mode not in MODES:
            return SaveResult(problem="価格の決め方の指定が違う")
        p_target = replace(
            buildTarget(p_old, p_prices, p_memos, x_today),
            isManual=p_mode == targets.MANUAL,
        )
        if p_target == p_old:
            return SaveResult()
        try:
            p_new = rewrite(p_text, x_code, x_name, p_old, p_target)
            p_after = targets.parseTargets(p_new)
        except base.Unreadable as p_err:
            return SaveResult(problem=f"保存していない。{p_err}")
        # この会社だけが、入れたとおりに変わっているか。
        if p_after.problem is not None or p_after.entries != p_before.entries | {
            x_code: p_target
        }:
            return SaveResult(
                problem=f"保存していない。{targets.TARGETS_FILE} の書き方が特殊で、"
                "書き換えられない。ファイルを直接直す"
            )
        try:
            p_path = getPath(x_dataDir)
            p_path.parent.mkdir(parents=True, exist_ok=True)
            if p_bytes:
                p_path.with_name(f"{p_path.name}.bak").write_bytes(p_bytes)
            rule_form.writeText(p_path, p_new, p_bytes.startswith(b"\xef\xbb\xbf"))
        except OSError as p_err:
            return SaveResult(problem=f"ファイルに書けない：{type(p_err).__name__}")
    return SaveResult(listChanges(p_old, p_target))


def readPrices(
    x_inputs: dict[str, str],
) -> tuple[dict[str, Decimal], dict[str, str]]:
    """({項目: 価格}, {項目: 誤り})。"""
    p_prices, p_errors = {}, {}
    for name, _label in PRICES:
        p_text = rule_form.normalize(x_inputs.get(name, ""))
        p_text = p_text.replace(",", "").removesuffix("円").strip()
        if not p_text:
            p_errors[name] = "3つとも入れる"
        elif (
            len(p_text) > MAX_DIGITS
            or not base.NUMBER_PATTERN.fullmatch(p_text)
            or Decimal(p_text) <= 0
        ):
            p_errors[name] = "0より大きい数字で入れる"
        else:
            p_prices[name] = Decimal(p_text)
    for (high, highLabel), (low, lowLabel) in pairwise(PRICES):
        if high in p_prices and low in p_prices and p_prices[low] > p_prices[high]:
            p_errors[low] = f"{lowLabel}は、{highLabel}以下にする"
    return p_prices, p_errors


def buildTarget(x_old, x_prices, x_memos, x_today: date) -> targets.Target:
    """価格を変えたときだけ、決めた日を今日にする。"""
    p_isOld = isinstance(x_old, targets.Target)
    p_isSame = p_isOld and all(
        getattr(x_old, name) == price for name, price in x_prices.items()
    )
    return targets.Target(
        **x_prices,
        day=x_old.day if p_isSame else x_today,
        category=x_old.category if p_isOld else "",
        **x_memos,
    )


def listChanges(x_old, x_new: targets.Target) -> tuple[str, ...]:
    """価格の前と後。メモは、変えたことだけ。"""
    p_changes = []
    p_wasManual = getattr(x_old, "isManual", False)
    if p_wasManual != x_new.isManual:
        p_from, p_to = (
            MODES[targets.MANUAL if each else targets.AUTOMATIC]
            for each in (p_wasManual, x_new.isManual)
        )
        p_changes.append(f"価格の決め方：{p_from} → {p_to}")
    for name, label in PRICES:
        p_after = getattr(x_new, name)
        p_before = getattr(x_old, name, None)
        if p_before != p_after:
            p_from = "なし" if p_before is None else judging.formatPrice(p_before)
            p_changes.append(f"{label}：{p_from} → {judging.formatPrice(p_after)}")
    p_changes += [
        f"{label}を変えた"
        for name, label in MEMOS
        if (getattr(x_old, name, None) or "") != getattr(x_new, name)
    ]
    return tuple(p_changes)


def rewrite(x_text: str, x_code: str, x_name: str, x_old, x_new) -> str:
    """変わった値だけを置き換えた全文。新しい会社は、最後に足す。"""
    p_break = "\r\n" if "\r\n" in x_text else "\n"
    p_values = {
        **{name: f"{getattr(x_new, name):f}" for name, _label in PRICES},
        "date": x_new.day.isoformat(),
        **{name: quote(getattr(x_new, name)) for name, _label in MEMOS},
        targets.MODE_FIELD: targets.MANUAL if x_new.isManual else targets.AUTOMATIC,
    }
    p_top = base.composeText(x_text)
    p_entry = None
    if p_top is not None:
        p_nodes = base.readMap(p_top)[0]
        p_entry = next(
            (node for key, node in p_nodes.items() if key.upper() == x_code), None
        )
    if p_entry is None:
        p_lines = [
            f"{quote(x_code)}:  # {' '.join(x_name.split())}",
            *(
                f"  {name}: {value}"
                for name, value in p_values.items()
                if value != "''"
            ),
        ]
        p_head = x_text or HEADER.replace("\n", p_break)
        if not p_head.endswith("\n"):
            p_head += p_break
        return p_head + p_break.join(p_lines) + p_break
    p_children = base.readMap(p_entry)[0]
    # (始まり, 終わり, 入れる文字)。
    p_edits = []
    p_added = []
    for name, value in p_values.items():
        p_attribute = {"date": "day", targets.MODE_FIELD: "isManual"}.get(name, name)
        if getattr(x_old, p_attribute, None) == getattr(x_new, p_attribute):
            continue
        if name not in p_children:
            if value != "''":
                p_added.append(f"{name}: {value}")
            continue
        p_start, p_end = (
            mark.index
            for mark in (p_children[name].start_mark, p_children[name].end_mark)
        )
        p_space = " " if p_start == p_end else ""
        p_edits.append((p_start, p_end, p_space + value))
    if p_added:
        p_mark = p_entry.start_mark
        if p_entry.flow_style:
            p_edits.append(
                (p_mark.index + 1, p_mark.index + 1, ", ".join(p_added) + ", ")
            )
        else:
            p_indent = p_break + " " * p_mark.column
            p_edits.append(
                (p_mark.index, p_mark.index, p_indent.join(p_added) + p_indent)
            )
    p_text = x_text
    # 前の位置がずれないように、後ろから置き換える。
    for start, end, value in sorted(p_edits, reverse=True):
        p_text = p_text[:start] + value + p_text[end:]
    return p_text


def quote(x_text: str) -> str:
    """YAML の、1重の引用符の文字。"""
    return "'" + x_text.replace("'", "''") + "'"


def buildForm(x_dataDir: Path, x_code: str, x_target, x_entry: entry.Entry) -> str:
    """x_target は、登録した価格か、読めない理由か、None。

    登録がなければ、計算した価格を初めの値にする。計算もできなければ、開いておく。
    """
    try:
        p_digest = toDigest(readBytes(x_dataDir))
    except OSError:
        p_digest = ""
    p_isRegistered = isinstance(x_target, targets.Target)
    p_shown = x_target if p_isRegistered else x_entry.target
    p_isManual = x_target.isManual if p_isRegistered else x_entry.target is None
    p_note = "「自分で決めた価格」を選ぶと、自動で計算した価格の代わりに判定に使う"
    if p_isRegistered:
        p_note += f"。決めた日：{x_target.day}（価格を変えると今日の日付になる）"
    elif x_target is not None:
        p_note = x_target

    def buildInput(x_name, x_label, x_mode):
        p_value = getattr(p_shown, x_name) if p_shown is not None else ""
        p_text = f"{p_value:f}" if isinstance(p_value, Decimal) else p_value
        return (
            f'<label>{x_label}<input name="{x_name}"{x_mode} value="{escape(p_text)}">'
            f'<em data-error="{x_name}"></em></label>'
        )

    p_modes = "".join(
        f'<label class="check"><input type="radio" name="{targets.MODE_FIELD}"'
        f' value="{mode}"{" checked" if p_isManual == (mode == targets.MANUAL) else ""}>'
        f"{label}</label>"
        for mode, label in MODES.items()
    )
    p_prices = "".join(
        buildInput(name, f"{label}（円）", ' inputmode="decimal"')
        for name, label in PRICES
    )
    p_memos = "".join(
        buildInput(name, label, f' maxlength="{MAX_MEMO}"') for name, label in MEMOS
    )
    p_open = " open" if x_entry.target is None else ""
    p_now = f"：{x_entry.source}" if x_entry.source else ""
    return (
        f'<details class="card target" id="target"{p_open}>'
        f"<summary>価格の決め方とメモを変える{p_now}</summary>"
        f'<p class="meta">{escape(p_note)}</p>'
        '<form method="post" action="/targets" autocomplete="off">'
        f'<input type="hidden" name="code" value="{escape(x_code)}">'
        f'<input type="hidden" name="digest" value="{p_digest}">'
        f'<div class="target-modes">{p_modes}</div>'
        f'<div class="target-prices">{p_prices}</div>'
        f'<div class="target-memos">{p_memos}</div>'
        '<p class="result" role="alert"></p>'
        '<button class="main">保存する</button></form></details>'
    )
