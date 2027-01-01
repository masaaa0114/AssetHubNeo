"""3つのルールのファイルを読む（004-SPEC-03、04、05）。呼ぶたびに読み直し、書き込まない。

数値は、yaml.compose で取り出した書かれたままの文字から Decimal か整数にする。
普通の読み方（safe_load）は浮動小数点数を通るので使わない。
読めないことは例外にせず problems に入れ、値を別のもので補わない。
"""

import re
from dataclasses import dataclass
from decimal import Decimal

import yaml

BUFFETT_FILE = "buffett-analysis.md"
COMPARISON_FILE = "rules-comparison.md"
PARAMS_FILE = "rules-params.yaml"

# Rules.get が返す、基準の値が「未定」の番号（004-SPEC-05）。
UNDECIDED = "値が未定"

# ファイル全体が読めないときに出す番号。
ALL_RULES = "全部"

VERSION_UNREADABLE = "版を読み取れない"
UNDECIDED_TEXT = "未定"
VIEWS = ("堀", "安全", "配分")
NULL_TAG = "tag:yaml.org,2002:null"
NUMBER_PATTERN = re.compile(r"[+-]?(?:[0-9]+(?:\.[0-9]*)?|\.[0-9]+)")

# 値の種類。
RATIO = "0以上の比率か倍率"
COUNT = "0以上の整数"
POSITIVE = "1以上の整数"
SIGNED_RATIO = "マイナスもある比率"  # 長期国債利回りだけ（004-SPEC-18 の補足）

# 番号ごとに必要な項目と値の種類（spec §3）。値そのものは持たない。
COMMON_FIELDS = {
    "judge_years": COUNT,
    "pass_years": COUNT,
    "border_years": COUNT,
    "long_years": COUNT,
    "min_long_years": COUNT,
    "average_years": POSITIVE,
    "fallback_years": POSITIVE,
}
RULE_FIELDS = {
    "BS-1": {"min": RATIO},
    "BS-2": {},
    "BS-3": {"max_gap": RATIO},
    "BS-4": {},
    "BS-5": {"max": RATIO},
    "BS-6": {"max_times": RATIO, "min_asset_share": RATIO},
    "BS-7": {},
    "BS-8": {},
    "BS-9": {"max": RATIO},
    "BS-10": {"below": RATIO},
    "BS-11": {},
    "BS-12": {"max_decreases": COUNT},
    "BS-13": {"min": RATIO},
    "BS-14": {"roe_min": RATIO, "debt_ratio_below": RATIO},
    "PL-1": {"min": RATIO},
    "PL-2": {"below": RATIO},
    "PL-3": {},
    "PL-4": {"below": RATIO},
    "PL-5": {"below": RATIO},
    "PL-6": {"above": RATIO},
    "PL-7": {},
    "PL-8": {"loss_share": RATIO, "max_count": COUNT},
    "CF-1": {"above": RATIO},
    "CF-2": {"below": RATIO},
    "CF-3": {"min": RATIO},
    "CF-4": {"min": RATIO},
    "CF-5": {},
    "CF-6": {},
}
SCENARIO_FIELDS = {
    "discount_rate": RATIO,
    "bond_spread": RATIO,
    "growth_cap": RATIO,
    "terminal_growth": RATIO,
}
# 値の種類の代わりに dict があれば、入れ子の項目。
SECTION_FIELDS = {
    "B-310": {"pass_rate": RATIO, "min_judged": COUNT},
    "B-501": {
        "base_years": POSITIVE,
        "forecast_years": POSITIVE,
        "conservative": SCENARIO_FIELDS,
        "standard": SCENARIO_FIELDS,
        "tentative_ratio": RATIO,
        "main_ratio": RATIO,
    },
}
TOP_KEYS = (
    "version",
    "updated",
    "common",
    "excluded_sectors",
    "rules",
    "B-310",
    "B-501",
    "bond_yield",
    # 005 の区分、買収基準、決算の合図。judge.rules が読むので、ここでは読まない
    # （005-SPEC-18）。
    "C-201",
    "C-203",
    "B-450",
    "B-451",
    "B-704",
    "B-705",
    "B-706",
    # 006 の「今が買い時か」と、買い方・利確・撤退。timing.rules が読む（006-SPEC-05）。
    "timing",
    "S-004",
    "S-302",
    "S-401",
    "S-402",
    "S-404",
    "S-406",
    "S-407",
    "S-501",
    "S-505",
    "S-901",
    "S-903",
    "S-906",
    "S-907",
    "S-908",
)


class Unreadable(Exception):
    """1つの番号（か区分）が読めない。文は理由。"""


@dataclass(frozen=True)
class RuleProblem:
    file: str
    rule_id: str
    reason: str


@dataclass(frozen=True)
class RuleValues:
    # 文字は judge.rules の値（評価の記号、B-507 の文）だけ。
    values: dict[str, Decimal | int | str]
    view: tuple[str, ...] = ()
    names: tuple[str, ...] = ()
    date: str | None = None


@dataclass(frozen=True)
class Rules:
    versions: dict[str, str | None]
    text: str | None
    entries: dict[str, RuleValues | RuleProblem | str]
    problems: tuple[RuleProblem, ...] = ()
    unsupported: tuple[str, ...] = ()
    isBondYieldMissing: bool = False

    def get(self, x_ruleId):
        """RuleValues、RuleProblem、UNDECIDED のどれか。知らない番号は KeyError。"""
        return self.entries[x_ruleId]


def readRules(x_contextDir):
    p_versions = {
        file: readDocumentVersion(x_contextDir / file)
        for file in (BUFFETT_FILE, COMPARISON_FILE)
    }
    p_problems = [
        RuleProblem(file, ALL_RULES, VERSION_UNREADABLE)
        for file, version in p_versions.items()
        if version is None
    ]
    p_text = readText(x_contextDir / PARAMS_FILE)
    p_unsupported = []
    try:
        p_top, p_repeated = readMap(composeText(p_text))
    except Unreadable as p_error:
        p_version = None
        p_entries = stopAll(listRuleIds(), p_error, ALL_RULES)
        p_problems += p_entries.values()
    else:
        p_entries = readEntries(p_top, p_repeated, p_unsupported)
        p_version = readParamsVersion(p_top, p_repeated)
        if p_version is None:
            p_problems.append(RuleProblem(PARAMS_FILE, "version", VERSION_UNREADABLE))
        p_problems += [
            entry for entry in p_entries.values() if isinstance(entry, RuleProblem)
        ]
    p_versions[PARAMS_FILE] = p_version
    p_bondYield = p_entries["bond_yield"]
    return Rules(
        versions=p_versions,
        text=p_text,
        entries=p_entries,
        # 同じ番号は1回だけ出す（bond_yield と B-501 は同じ番号になる）。
        problems=tuple(
            {
                (problem.file, problem.rule_id): problem for problem in p_problems
            }.values()
        ),
        unsupported=tuple(p_unsupported),
        isBondYieldMissing=(
            isinstance(p_bondYield, RuleValues) and not p_bondYield.values
        ),
    )


def listRuleIds():
    """Rules.get で聞ける番号の全部。"""
    return [
        *(f"common.{key}" for key in COMMON_FIELDS),
        *RULE_FIELDS,
        "B-306",
        *SECTION_FIELDS,
        "bond_yield",
    ]


def readText(x_path):
    """ファイルの全文。読めなければ None。"""
    try:
        return x_path.read_text(encoding="utf-8-sig")
    except (OSError, UnicodeDecodeError):
        return None


def composeText(x_text):
    """文字を、書かれた形を持つ YAML の節にする。"""
    if x_text is None:
        raise Unreadable("ファイルを読めない")
    try:
        return yaml.compose(x_text)
    except (yaml.YAMLError, RecursionError) as p_error:
        raise Unreadable("YAML として読めない") from p_error


def readDocumentVersion(x_path):
    """文章のルールの、先頭の --- で囲まれた範囲にある version。なければ None。"""
    p_lines = (readText(x_path) or "").splitlines()
    if p_lines[:1] != ["---"]:
        return None
    for line in p_lines[1:]:
        if line == "---":
            break
        if line.startswith("version:"):
            return line.removeprefix("version:").strip() or None
    return None


def readParamsVersion(x_top, x_repeated):
    try:
        p_node = takeChild(x_top, x_repeated, "version")
    except Unreadable:
        return None
    return p_node.value if isFilledScalar(p_node) else None


def readEntries(x_top, x_repeated, x_unsupported):
    """番号ごとの RuleValues、RuleProblem、UNDECIDED。"""
    x_unsupported += [key for key in x_top if key not in TOP_KEYS]
    p_entries = readCommon(x_top, x_repeated, x_unsupported)
    p_entries |= readRuleSection(x_top, x_repeated, x_unsupported)
    p_entries["B-306"] = readEntry(
        "B-306",
        lambda: readSectors(
            takeChild(x_top, x_repeated, "excluded_sectors"), x_unsupported
        ),
    )
    for rule_id, fields in SECTION_FIELDS.items():
        p_entries[rule_id] = readEntry(
            rule_id,
            lambda x_id=rule_id, x_fields=fields: readSection(
                takeChild(x_top, x_repeated, x_id), x_fields, x_id, x_unsupported
            ),
        )
    # 利回りが読めないときは、価格の番号（B-501）で出す。
    p_entries["bond_yield"] = readEntry(
        "B-501",
        lambda: readBondYield(
            takeChild(x_top, x_repeated, "bond_yield"), x_unsupported
        ),
    )
    return p_entries


def readEntry(x_shownId, x_read):
    """x_read の結果。読めなければ x_shownId の RuleProblem。"""
    try:
        return x_read()
    except Unreadable as p_error:
        return RuleProblem(PARAMS_FILE, x_shownId, str(p_error))


def stopAll(x_ids, x_error, x_shownId=None):
    """x_ids の全部を読めない番号にする。x_shownId がなければ番号ごとに出す。"""
    return {
        rule_id: RuleProblem(PARAMS_FILE, x_shownId or rule_id, str(x_error))
        for rule_id in x_ids
    }


def readCommon(x_top, x_repeated, x_unsupported):
    p_ids = {key: f"common.{key}" for key in COMMON_FIELDS}
    try:
        p_nodes, p_repeated = readMap(takeChild(x_top, x_repeated, "common"))
    except Unreadable as p_error:
        return stopAll(p_ids.values(), p_error)
    x_unsupported += [f"common.{key}" for key in p_nodes if key not in p_ids]
    p_entries = {}
    for key, rule_id in p_ids.items():
        p_entries[rule_id] = readEntry(
            rule_id,
            lambda x_key=key: RuleValues(
                {
                    x_key: readNumber(
                        takeChild(p_nodes, p_repeated, x_key), COMMON_FIELDS[x_key]
                    )
                }
            ),
        )
    checkJudgeYears(p_entries)
    return p_entries


def checkJudgeYears(x_entries):
    """pass_years と border_years の大小が合わないほうを、読めない番号にする。"""
    p_years = {}
    for key in ("judge_years", "pass_years", "border_years"):
        p_entry = x_entries[f"common.{key}"]
        if isinstance(p_entry, RuleValues):
            p_years[key] = p_entry.values[key]
    p_judge = p_years.get("judge_years")
    p_pass = p_years.get("pass_years")
    p_border = p_years.get("border_years")
    p_wrong = []
    if p_judge is not None and p_pass is not None and p_pass > p_judge:
        p_wrong.append("pass_years")
    if p_border is not None and (
        (p_judge is not None and p_border > p_judge)
        or (p_pass is not None and p_border >= p_pass)
    ):
        p_wrong.append("border_years")
    for key in p_wrong:
        p_id = f"common.{key}"
        x_entries[p_id] = RuleProblem(PARAMS_FILE, p_id, "値の範囲が合わない")


def readRuleSection(x_top, x_repeated, x_unsupported):
    try:
        p_nodes, p_repeated = readMap(takeChild(x_top, x_repeated, "rules"))
    except Unreadable as p_error:
        return stopAll(RULE_FIELDS, p_error)
    x_unsupported += [rule_id for rule_id in p_nodes if rule_id not in RULE_FIELDS]
    return {
        rule_id: readEntry(
            rule_id,
            lambda x_id=rule_id: readRule(
                takeChild(p_nodes, p_repeated, x_id), x_id, x_unsupported
            ),
        )
        for rule_id in RULE_FIELDS
    }


def readRule(x_node, x_ruleId, x_unsupported):
    """rules の1つの番号。基準の値が1つでも「未定」なら UNDECIDED。"""
    p_kinds = RULE_FIELDS[x_ruleId]
    p_nodes = readFields(x_node, ("view", *p_kinds), x_ruleId, x_unsupported)
    p_view = readTexts(p_nodes["view"])
    if any(view not in VIEWS for view in p_view):
        raise Unreadable("値の形が合わない")
    p_values = {
        key: readNumber(p_nodes[key], kind)
        for key, kind in p_kinds.items()
        if not isUndecided(p_nodes[key])
    }
    if len(p_values) < len(p_kinds):
        return UNDECIDED
    return RuleValues(p_values, view=p_view)


def readSection(x_node, x_fields, x_ruleId, x_unsupported):
    """B-310 と B-501。入れ子のキーは conservative.discount_rate の形につなぐ。"""
    p_nodes = readFields(x_node, tuple(x_fields), x_ruleId, x_unsupported)
    p_values = {}
    for key, kind in x_fields.items():
        if not isinstance(kind, dict):
            p_values[key] = readNumber(p_nodes[key], kind)
            continue
        p_nested = readSection(p_nodes[key], kind, f"{x_ruleId}.{key}", x_unsupported)
        for name, value in p_nested.values.items():
            p_values[f"{key}.{name}"] = value
        # 割引率は、同じ欄の g2 より大きくないと価値を計算できない。
        if p_nested.values["discount_rate"] <= p_nested.values["terminal_growth"]:
            raise Unreadable("値の範囲が合わない")
    return RuleValues(p_values)


def readSectors(x_node, x_unsupported):
    p_nodes = readFields(x_node, ("names",), "B-306", x_unsupported)
    return RuleValues({}, names=readTexts(p_nodes["names"]))


def readBondYield(x_node, x_unsupported):
    """空欄の value と date は、値なし・日付なしにする。"""
    p_nodes, p_repeated = readMap(x_node)
    x_unsupported += [
        f"bond_yield.{key}" for key in p_nodes if key not in ("value", "date")
    ]
    p_value = takeChild(p_nodes, p_repeated, "value")
    p_values = {} if isNull(p_value) else {"value": readNumber(p_value, SIGNED_RATIO)}
    if "date" not in p_nodes:
        return RuleValues(p_values)
    p_date = takeChild(p_nodes, p_repeated, "date")
    if not isinstance(p_date, yaml.ScalarNode):
        raise Unreadable("値の形が合わない")
    return RuleValues(p_values, date=None if isNull(p_date) else p_date.value or None)


def readFields(x_node, x_keys, x_label, x_unsupported):
    """x_keys の全部の節。知らない項目は「未対応」に足して、読み続ける。"""
    p_nodes, p_repeated = readMap(x_node)
    x_unsupported += [f"{x_label}.{key}" for key in p_nodes if key not in x_keys]
    return {key: takeChild(p_nodes, p_repeated, key) for key in x_keys}


def readMap(x_node):
    """(キーごとの節, 2回以上書かれたキー)。"""
    if not isinstance(x_node, yaml.MappingNode):
        raise Unreadable("値の形が合わない")
    p_nodes = {}
    p_repeated = set()
    for key, node in x_node.value:
        if not isinstance(key, yaml.ScalarNode):
            raise Unreadable("値の形が合わない")
        if key.value in p_nodes:
            p_repeated.add(key.value)
        p_nodes[key.value] = node
    return p_nodes, p_repeated


def takeChild(x_nodes, x_repeated, x_key):
    if x_key in x_repeated:
        raise Unreadable("同じ番号か項目が2回書かれている")
    if x_key not in x_nodes:
        raise Unreadable("必要な項目がない")
    return x_nodes[x_key]


def readTexts(x_node):
    """文字の並び。"""
    if not isinstance(x_node, yaml.SequenceNode) or not all(
        isFilledScalar(item) and item.value != UNDECIDED_TEXT for item in x_node.value
    ):
        raise Unreadable("値の形が合わない")
    return tuple(item.value for item in x_node.value)


def readNumber(x_node, x_kind):
    """引用符なしの10進の表記だけを、種類に合う Decimal か整数にする。"""
    if not isPlainScalar(x_node) or not NUMBER_PATTERN.fullmatch(x_node.value):
        raise Unreadable("値の形が合わない")
    p_number = toNumber(x_node.value)
    if x_kind in (COUNT, POSITIVE) and not isinstance(p_number, int):
        raise Unreadable("値の形が合わない")
    if x_kind != SIGNED_RATIO and p_number < (1 if x_kind == POSITIVE else 0):
        raise Unreadable("値の範囲が合わない")
    return p_number


def isPlainScalar(x_node):
    """引用符や | を使わずに書かれた1つの値。"""
    return isinstance(x_node, yaml.ScalarNode) and x_node.style is None


def isFilledScalar(x_node):
    return isinstance(x_node, yaml.ScalarNode) and not isNull(x_node)


def isNull(x_node):
    """空欄、~、null。"""
    return isinstance(x_node, yaml.ScalarNode) and x_node.tag == NULL_TAG


def isUndecided(x_node):
    return isPlainScalar(x_node) and x_node.value == UNDECIDED_TEXT


def toNumber(x_text):
    """小数点があれば Decimal、なければ整数。"""
    p_number = Decimal(x_text)
    return p_number if "." in x_text else int(p_number)
