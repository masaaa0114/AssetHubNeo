"""「今が買い時か」と、買い方・利確・撤退のルールを読む（006-SPEC-05）。

数値は rules-params.yaml、ルールの文は rules-sho.md。呼ぶたびに読み直し、
書き込まない。読めない番号は別の値で補わず、使った判定だけを止める。
"""

from dataclasses import dataclass
from decimal import Decimal

from assethub.evaluate import figures
from assethub.evaluate import rules as base

SHO_FILE = "rules-sho.md"
# rules-sho.md の表は「ID、区分、ルール」の3つの欄。
ROW_CELLS = 3

PERIOD_FIELDS = {
    "short_days": base.POSITIVE,
    "middle_days": base.POSITIVE,
    "long_days": base.POSITIVE,
    "cross_days": base.POSITIVE,
    "signal_days": base.POSITIVE,
    "pivot_days": base.POSITIVE,
    "high_months": base.POSITIVE,
    "old_days": base.POSITIVE,
    "rsi_days": base.POSITIVE,
    "macd_short_days": base.POSITIVE,
    "macd_long_days": base.POSITIVE,
    "macd_signal_days": base.POSITIVE,
    "sar_step": base.RATIO,
    "sar_max": base.RATIO,
    "cloud_conversion_days": base.POSITIVE,
    "cloud_base_days": base.POSITIVE,
    "cloud_span_days": base.POSITIVE,
}
RULE_FIELDS = {
    "S-004": {"from_month": base.POSITIVE, "to_month": base.POSITIVE},
    "S-302": {"margin_ratio_below": base.RATIO, "months_after_high": base.POSITIVE},
    "S-401": {
        "day_drop": base.RATIO,
        "drop": base.RATIO,
        "window_days": base.POSITIVE,
        "wait_days": base.COUNT,
    },
    "S-402": {
        "sigma": base.RATIO,
        "end_sigma": base.RATIO,
        "touch_days": base.POSITIVE,
        "within_days": base.POSITIVE,
    },
    "S-404": {"within_days": base.POSITIVE},
    "S-406": {"walk_days": base.POSITIVE, "calm_days": base.POSITIVE},
    "S-407": {"gap_days": base.COUNT},
    "S-501": {"sigma_from": base.POSITIVE, "sigma_to": base.POSITIVE},
    "S-505": {"loss_rate": base.RATIO},
    "S-901": {"over": base.RATIO},
    "S-903": {"parts": base.POSITIVE},
    "S-906": {"hold_days": base.POSITIVE},
    "S-907": {"goal": base.RATIO},
    "S-908": {"rsi_over": base.POSITIVE},
}
# 大小が逆だと意味をなさない組（小さいほう, 大きいほう）。
ORDERED_FIELDS = {
    "S-004": ("from_month", "to_month"),
    "S-402": ("touch_days", "within_days"),
    "S-501": ("sigma_from", "sigma_to"),
}
ORDERED_PERIODS = (
    ("short_days", "middle_days"),
    ("middle_days", "long_days"),
    ("macd_short_days", "macd_long_days"),
    ("sar_step", "sar_max"),
)
# 0より大きく1より小さい割合。
FRACTION_FIELDS = ("day_drop", "drop", "loss_rate", "over", "goal")
OUT_OF_RANGE = "値の範囲が合わない"


class Stopped(Exception):
    """判定に要る値がない。status と reason を、その判定の結果にする。"""

    def __init__(self, x_status: str, x_reason: str) -> None:
        super().__init__(x_reason)
        self.status = x_status
        self.reason = x_reason


@dataclass(frozen=True)
class TimingRules:
    entries: dict[str, base.RuleValues | base.RuleProblem | str]
    # {番号: ルールの文}。
    texts: dict[str, str]
    version: str | None
    problems: tuple[base.RuleProblem, ...]

    def number(self, x_ruleId: str, x_field: str) -> Decimal | int:
        """1つの値。読めない、未定なら Stopped。"""
        p_entry = self.entries[x_ruleId]
        if isinstance(p_entry, base.RuleProblem):
            raise Stopped(figures.UNREADABLE_RULE, figures.unreadableText(p_entry))
        if p_entry == base.UNDECIDED:
            raise Stopped(
                figures.UNDECIDED,
                f"{x_ruleId} の {x_field} が未定（{base.PARAMS_FILE}）",
            )
        return p_entry.values[x_field]

    def period(self, x_field: str) -> Decimal | int:
        """timing の1つの値。"""
        return self.number(f"timing.{x_field}", x_field)

    def text(self, x_ruleId: str) -> str:
        """rules-sho.md の文。なければ読めないことを示す文。"""
        return self.texts.get(x_ruleId) or figures.unreadableText(
            base.RuleProblem(SHO_FILE, x_ruleId, "行がない")
        )


def readTimingRules(x_contextDir) -> TimingRules:
    p_entries = readEntries(base.readText(x_contextDir / base.PARAMS_FILE))
    p_path = x_contextDir / SHO_FILE
    p_version = base.readDocumentVersion(p_path)
    p_problems = [
        entry for entry in p_entries.values() if isinstance(entry, base.RuleProblem)
    ]
    if p_version is None:
        p_problems.append(
            base.RuleProblem(SHO_FILE, base.ALL_RULES, base.VERSION_UNREADABLE)
        )
    return TimingRules(
        p_entries,
        readRuleTexts(base.readText(p_path)),
        p_version,
        # 同じ番号は1回だけ出す。
        tuple({(each.file, each.rule_id): each for each in p_problems}.values()),
    )


def readEntries(x_text):
    p_ids = [f"timing.{key}" for key in PERIOD_FIELDS]
    try:
        p_top, p_repeated = base.readMap(base.composeText(x_text))
    except base.Unreadable as p_error:
        return base.stopAll([*p_ids, *RULE_FIELDS], p_error, base.ALL_RULES)
    p_entries = {
        ruleId: base.readEntry(
            ruleId,
            lambda x_id=ruleId, x_fields=fields: readRule(
                base.takeChild(p_top, p_repeated, x_id), x_id, x_fields
            ),
        )
        for ruleId, fields in RULE_FIELDS.items()
    }
    return p_entries | readPeriods(p_top, p_repeated, p_ids)


def readPeriods(x_top, x_repeated, x_ids):
    """timing の項目。1つが読めなくても、ほかの項目は使う。"""
    try:
        p_nodes, p_repeated = base.readMap(base.takeChild(x_top, x_repeated, "timing"))
    except base.Unreadable as p_error:
        return base.stopAll(x_ids, p_error, "timing")
    p_entries = {
        f"timing.{key}": base.readEntry(
            f"timing.{key}",
            lambda x_key=key, x_kind=kind: readValues(
                {x_key: base.takeChild(p_nodes, p_repeated, x_key)}, {x_key: x_kind}
            ),
        )
        for key, kind in PERIOD_FIELDS.items()
    }
    p_values = {
        key: p_entries[f"timing.{key}"].values[key]
        for key in PERIOD_FIELDS
        if isinstance(p_entries[f"timing.{key}"], base.RuleValues)
    }
    for pair in ORDERED_PERIODS:
        if (
            all(key in p_values for key in pair)
            and p_values[pair[0]] > p_values[pair[1]]
        ):
            for key in pair:
                p_id = f"timing.{key}"
                p_entries[p_id] = base.RuleProblem(base.PARAMS_FILE, p_id, OUT_OF_RANGE)
    return p_entries


def readRule(x_node, x_ruleId, x_fields):
    p_entry = readValues(
        base.readFields(x_node, tuple(x_fields), x_ruleId, []), x_fields
    )
    if p_entry == base.UNDECIDED:
        return p_entry
    p_values = p_entry.values
    p_small, p_large = ORDERED_FIELDS.get(x_ruleId, (None, None))
    if (p_small and p_values[p_small] > p_values[p_large]) or any(
        not 0 < p_values[field] < 1 for field in FRACTION_FIELDS if field in p_values
    ):
        raise base.Unreadable(OUT_OF_RANGE)
    return p_entry


def readValues(x_nodes, x_fields):
    """1つでも「未定」なら UNDECIDED。"""
    p_values = {
        key: base.readNumber(x_nodes[key], kind)
        for key, kind in x_fields.items()
        if not base.isUndecided(x_nodes[key])
    }
    if len(p_values) < len(x_fields):
        return base.UNDECIDED
    return base.RuleValues(p_values)


def readRuleTexts(x_text) -> dict[str, str]:
    """表の行の {番号: ルールの文}。強調の印は外す。"""
    p_texts = {}
    for line in (x_text or "").splitlines():
        p_cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
        if line.startswith("| S-") and len(p_cells) == ROW_CELLS:
            p_texts[p_cells[0]] = p_cells[-1].replace("**", "")
    return p_texts
