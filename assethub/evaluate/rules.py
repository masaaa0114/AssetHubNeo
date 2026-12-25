"""3つのルールのファイルを読む（004-SPEC-03）。呼ぶたびに読み直し、書き込まない。

数値は、yaml.compose で取り出した書かれたままの文字から Decimal か整数にする。
普通の読み方（safe_load）は浮動小数点数を通るので使わない。
"""

from dataclasses import dataclass
from decimal import Decimal

import yaml

BUFFETT_FILE = "buffett-analysis.md"
COMPARISON_FILE = "rules-comparison.md"
PARAMS_FILE = "rules-params.yaml"


@dataclass(frozen=True)
class RuleProblem:
    file: str
    rule_id: str
    reason: str


@dataclass(frozen=True)
class RuleValues:
    values: dict[str, Decimal | int]
    view: tuple[str, ...] = ()
    names: tuple[str, ...] = ()
    date: str | None = None


@dataclass(frozen=True)
class Rules:
    versions: dict[str, str | None]
    text: str | None
    entries: dict[str, RuleValues]
    problems: tuple[RuleProblem, ...] = ()
    unsupported: tuple[str, ...] = ()

    def get(self, x_ruleId):
        return self.entries[x_ruleId]


def readRules(x_contextDir):
    p_text = (x_contextDir / PARAMS_FILE).read_text(encoding="utf-8-sig")
    p_root = toMap(yaml.compose(p_text))
    p_versions = {
        BUFFETT_FILE: readDocumentVersion(x_contextDir / BUFFETT_FILE),
        COMPARISON_FILE: readDocumentVersion(x_contextDir / COMPARISON_FILE),
        PARAMS_FILE: p_root["version"].value,
    }
    return Rules(versions=p_versions, text=p_text, entries=readEntries(p_root))


def readDocumentVersion(x_path):
    """文章のルールの、先頭の --- で囲まれた範囲にある version。なければ None。"""
    p_lines = x_path.read_text(encoding="utf-8-sig").splitlines()
    if p_lines[:1] != ["---"]:
        return None
    for line in p_lines[1:]:
        if line == "---":
            break
        if line.startswith("version:"):
            return line.removeprefix("version:").strip()
    return None


def readEntries(x_root):
    """番号ごとの値。"""
    p_entries = {
        f"common.{p_key}": RuleValues({p_key: toNumber(p_node.value)})
        for p_key, p_node in toMap(x_root["common"]).items()
    }
    for rule_id, node in toMap(x_root["rules"]).items():
        p_fields = toMap(node)
        p_view = toTexts(p_fields.pop("view"))
        p_entries[rule_id] = RuleValues(flattenNumbers(p_fields), view=p_view)
    p_sectors = toTexts(toMap(x_root["excluded_sectors"])["names"])
    p_entries["B-306"] = RuleValues({}, names=p_sectors)
    for rule_id in ("B-310", "B-501"):
        p_entries[rule_id] = RuleValues(flattenNumbers(toMap(x_root[rule_id])))
    p_entries["bond_yield"] = readBondYield(toMap(x_root["bond_yield"]))
    return p_entries


def readBondYield(x_fields):
    """空欄の value と date は、値なし・日付なしにする。"""
    p_value = x_fields["value"].value
    p_values = {"value": toNumber(p_value)} if p_value else {}
    return RuleValues(p_values, date=x_fields["date"].value or None)


def flattenNumbers(x_fields, x_prefix=""):
    """入れ子のキーは conservative.discount_rate の形につなぐ。"""
    p_values = {}
    for key, node in x_fields.items():
        if isinstance(node, yaml.MappingNode):
            p_values.update(flattenNumbers(toMap(node), f"{x_prefix}{key}."))
        else:
            p_values[x_prefix + key] = toNumber(node.value)
    return p_values


def toMap(x_node):
    return {p_key.value: p_value for p_key, p_value in x_node.value}


def toTexts(x_node):
    return tuple(p_item.value for p_item in x_node.value)


def toNumber(x_text):
    """小数点があれば Decimal、なければ整数。"""
    return Decimal(x_text) if "." in x_text else int(x_text)
