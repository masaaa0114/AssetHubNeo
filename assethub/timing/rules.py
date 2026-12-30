"""買い時の判定で使うルールを読む（006-SPEC-19、22、23）。

読み方は 004 の evaluate.rules と同じで、呼ぶたびに読み直し、書き込まない。
読めない項目は RuleProblem、「未定」は UNDECIDED にし、別の値で補わない。
"""

from dataclasses import dataclass

import yaml

from assethub.evaluate import rules as base

RULES_FILE = "rules-sho.md"
# rules-sho.md の行は「ID、区分、ルール」の3つの欄。
ROW_CELLS = 3
# 文を使うルールの番号。
TEXT_IDS = (
    "S-004",
    "S-302",
    "S-401",
    "S-402",
    "S-403",
    "S-404",
    "S-405",
    "S-406",
    "S-407",
    "S-408",
    "S-501",
    "S-503",
    "S-504",
    "S-505",
)

# Finding.status と同じ文字。
UNREADABLE = "ルールを読み取れない"
UNDECIDED = "未定"

# 値の種類。DAYS のほかは、readNumber で読んでから範囲を確かめる。
DAYS = base.POSITIVE
SHARE = "0より大きく1より小さい割合"
MULTIPLE = "0より大きい倍率"
MULTIPLES = "0より大きい倍率の並び"

# timing の下の項目。
TIMING_FIELDS = {
    "moving_average": {"short": DAYS, "middle": DAYS, "long": DAYS},
    "bollinger": {"days": DAYS},
    "rsi": {"days": DAYS},
    "macd": {"fast": DAYS, "slow": DAYS, "signal": DAYS},
    "ichimoku": {"conversion": DAYS, "base": DAYS, "span": DAYS},
    "parabolic": {"step": SHARE, "max": SHARE},
    "band_walk": {
        "window": DAYS,
        "min_days": DAYS,
        "sigma": MULTIPLE,
        "end_sigma": MULTIPLE,
    },
    "dead_cross": {"within": DAYS},
    "peak": {"side_days": DAYS},
    "divergence": {"window": DAYS},
    "signal": {"within": DAYS},
    "stale_price": {"over_days": DAYS},
}
# 番号の項目。
RULE_FIELDS = {
    "S-302": {"ratio_below": MULTIPLE, "high_months": DAYS, "passed_months": DAYS},
    "S-401": {"one_day_drop": SHARE, "three_day_drop": SHARE, "wait_days": DAYS},
    "S-406": {"walk_within": DAYS, "base_days": DAYS},
    "S-407": {"gap_days": DAYS},
    "S-501": {"sigmas": MULTIPLES},
    "S-505": {"short_loss": SHARE},
}
# (小さいほう, 大きいほう, 同じでもよいか)。
ORDERS = {
    "moving_average": (("short", "middle", False), ("middle", "long", False)),
    "macd": (("fast", "slow", False),),
    "band_walk": (("min_days", "window", True),),
    "parabolic": (("step", "max", True),),
}
# timing の項目を使うルールの番号。読めないときに、止まるルールを示す。
USED_BY = {
    "moving_average": ("S-403", "S-405", "S-406", "S-501", "S-503"),
    "bollinger": ("S-402", "S-406", "S-407", "S-501", "S-503"),
    "rsi": ("S-404", "S-407", "S-503"),
    "macd": ("S-406", "S-407"),
    "ichimoku": ("S-501",),
    "parabolic": ("S-406",),
    "band_walk": ("S-402", "S-406", "S-503"),
    "dead_cross": ("S-403", "S-405", "S-503"),
    "peak": ("S-404", "S-407", "S-503"),
    "divergence": ("S-404", "S-503"),
    "signal": ("S-406", "S-407", "S-503"),
}


@dataclass(frozen=True)
class TimingRules:
    versions: dict[str, str | None]
    # 項目の名前（timing の下は、その名前だけ）から、値か、使えない理由。
    entries: dict[str, base.RuleValues | base.RuleProblem | str]
    # 番号から、rules-sho.md の文。読めない番号は入れない。
    texts: dict[str, str]
    problems: tuple[base.RuleProblem, ...] = ()
    unsupported: tuple[str, ...] = ()

    def get(self, x_key):
        """RuleValues、RuleProblem、base.UNDECIDED のどれか。知らない名前は KeyError。"""
        return self.entries[x_key]

    def getText(self, x_ruleId):
        """rules-sho.md の文。読めなければ None。"""
        return self.texts.get(x_ruleId)

    def findStop(self, x_ruleId, *x_keys):
        """x_ruleId の条件を、項目 x_keys で判定できない (状態, 理由)。できれば None。

        根拠の文を示せない条件も、判定しない。
        """
        if x_ruleId not in self.texts:
            return UNREADABLE, describeProblem(RULES_FILE, x_ruleId)
        for key in x_keys:
            p_entry = self.get(key)
            if isinstance(p_entry, base.RuleProblem):
                return UNREADABLE, describeProblem(p_entry.file, x_ruleId)
            if p_entry == base.UNDECIDED:
                return UNDECIDED, f"{getItemName(key)} の{base.UNDECIDED}"
        return None


def describeProblem(x_file, x_ruleId):
    return f"{UNREADABLE}（context/{x_file}、{x_ruleId}）"


def getItemName(x_key):
    """YAML の中での項目の名前。"""
    return f"timing.{x_key}" if x_key in TIMING_FIELDS else x_key


def readTimingRules(x_contextDir):
    p_unsupported = []
    p_problems = []
    try:
        p_top, p_repeated = base.readMap(
            base.composeText(base.readText(x_contextDir / base.PARAMS_FILE))
        )
    except base.Unreadable as p_error:
        p_version = None
        p_entries = base.stopAll(
            (*TIMING_FIELDS, *RULE_FIELDS), p_error, base.ALL_RULES
        )
    else:
        p_version = base.readParamsVersion(p_top, p_repeated)
        p_entries = readEntries(p_top, p_repeated, p_unsupported)
    if p_version is None:
        p_problems.append(
            base.RuleProblem(base.PARAMS_FILE, "version", base.VERSION_UNREADABLE)
        )
    p_documentVersion = base.readDocumentVersion(x_contextDir / RULES_FILE)
    p_document = base.readText(x_contextDir / RULES_FILE)
    p_texts, p_textProblems = readTexts(p_document)
    # ファイルを読めないときは、版の問題を重ねて出さない。
    if p_documentVersion is None and p_document is not None:
        p_problems.append(
            base.RuleProblem(RULES_FILE, "version", base.VERSION_UNREADABLE)
        )
    p_problems += p_textProblems
    p_problems += [
        entry for entry in p_entries.values() if isinstance(entry, base.RuleProblem)
    ]
    return TimingRules(
        versions={base.PARAMS_FILE: p_version, RULES_FILE: p_documentVersion},
        entries=p_entries,
        texts=p_texts,
        # ファイル全体が読めないときは、同じ問題を1回だけ出す。
        problems=tuple(dict.fromkeys(p_problems)),
        unsupported=tuple(p_unsupported),
    )


def readTexts(x_document):
    """rules-sho.md の表の行から、({番号: 文}, 読めない番号の問題)。"""
    if x_document is None:
        return {}, [base.RuleProblem(RULES_FILE, base.ALL_RULES, "ファイルを読めない")]
    p_rows = {}
    for line in x_document.splitlines():
        if line.startswith("|"):
            p_cells = [cell.strip() for cell in line.strip().strip("|").split("|")]
            p_rows.setdefault(p_cells[0], []).append(p_cells)
    p_texts = {}
    p_problems = []
    for ruleId in TEXT_IDS:
        try:
            p_texts[ruleId] = pickText(p_rows.get(ruleId, []))
        except base.Unreadable as p_error:
            p_problems.append(base.RuleProblem(RULES_FILE, ruleId, str(p_error)))
    return p_texts, p_problems


def pickText(x_rows):
    if not x_rows:
        raise base.Unreadable("行がない")
    if len(x_rows) > 1:
        raise base.Unreadable("同じ番号の行が2つ以上ある")
    p_cells = x_rows[0]
    if len(p_cells) != ROW_CELLS or not p_cells[-1]:
        raise base.Unreadable("行の形が合わない")
    return p_cells[-1]


def readEntries(x_top, x_repeated, x_unsupported):
    try:
        p_nodes, p_repeated = base.readMap(base.takeChild(x_top, x_repeated, "timing"))
    except base.Unreadable as p_error:
        p_entries = {
            key: base.RuleProblem(
                base.PARAMS_FILE, getShownId(key), f"timing: {p_error}"
            )
            for key in TIMING_FIELDS
        }
    else:
        x_unsupported += [
            f"timing.{key}" for key in p_nodes if key not in TIMING_FIELDS
        ]
        p_entries = {
            key: readItem(p_nodes, p_repeated, key, kinds, x_unsupported)
            for key, kinds in TIMING_FIELDS.items()
        }
    return p_entries | {
        key: readItem(x_top, x_repeated, key, kinds, x_unsupported)
        for key, kinds in RULE_FIELDS.items()
    }


def getShownId(x_key):
    """項目が読めないときに出す番号。使うルールがない項目は、項目の名前。"""
    if x_key in RULE_FIELDS:
        return x_key
    return "、".join(USED_BY.get(x_key, ())) or getItemName(x_key)


def readItem(x_nodes, x_repeated, x_key, x_kinds, x_unsupported):
    """1つの項目。値が1つでも「未定」なら UNDECIDED。"""
    p_name = getItemName(x_key)
    try:
        p_node = base.takeChild(x_nodes, x_repeated, x_key)
        if base.isUndecided(p_node):
            return base.UNDECIDED
        p_children = base.readFields(p_node, tuple(x_kinds), p_name, x_unsupported)
        p_values = {
            name: readValue(p_children[name], kind)
            for name, kind in x_kinds.items()
            if not base.isUndecided(p_children[name])
        }
        checkOrders(x_key, p_values)
    except base.Unreadable as p_error:
        return base.RuleProblem(
            base.PARAMS_FILE, getShownId(x_key), f"{p_name}: {p_error}"
        )
    if len(p_values) < len(x_kinds):
        return base.UNDECIDED
    return base.RuleValues(p_values)


def readValue(x_node, x_kind):
    if x_kind == DAYS:
        return base.readNumber(x_node, DAYS)
    if x_kind == MULTIPLES:
        if not isinstance(x_node, yaml.SequenceNode) or not x_node.value:
            raise base.Unreadable("値の形が合わない")
        return tuple(readValue(item, MULTIPLE) for item in x_node.value)
    p_number = base.readNumber(x_node, base.RATIO)
    if p_number <= 0 or (x_kind == SHARE and p_number >= 1):
        raise base.Unreadable("値の範囲が合わない")
    return p_number


def checkOrders(x_key, x_values):
    for smaller, larger, canBeSame in ORDERS.get(x_key, ()):
        if smaller not in x_values or larger not in x_values:
            continue
        p_gap = x_values[larger] - x_values[smaller]
        if p_gap < 0 or (p_gap == 0 and not canBeSame):
            raise base.Unreadable("値の範囲が合わない")
