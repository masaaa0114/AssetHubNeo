"""区分、買収基準、決算の合図のルールを読む（005-SPEC-18、005-SPEC-24）。

読み方は 004 の evaluate.rules と同じで、呼ぶたびに読み直し、書き込まない。
読めない番号は RuleProblem にし、別の値で補わない。
"""

from dataclasses import dataclass

import yaml

from assethub.evaluate import rules as base
from assethub.judge.qualitative import RATING

SAFETY_RULE_ID = "B-507"
# B-507 の行は「ID、区分、ルール」の3つの欄。
SAFETY_ROW_CELLS = 3


@dataclass(frozen=True)
class JudgeRules:
    entries: dict[str, base.RuleValues | base.RuleProblem]

    def get(self, x_ruleId):
        """RuleValues か RuleProblem。知らない番号は KeyError。"""
        return self.entries[x_ruleId]


def readJudgeRules(x_contextDir):
    p_entries = readItems(base.readText(x_contextDir / base.PARAMS_FILE))
    p_entries[SAFETY_RULE_ID] = readSafetyRule(x_contextDir / base.BUFFETT_FILE)
    p_entries[base.COMPARISON_FILE] = readComparisonRule(
        x_contextDir / base.COMPARISON_FILE
    )
    return JudgeRules(p_entries)


def readComparisonRule(x_path):
    """rules-comparison.md。数値は使わず、版が読めるかだけを見る（004-SPEC-04）。"""
    if base.readDocumentVersion(x_path) is None:
        return base.RuleProblem(
            base.COMPARISON_FILE, base.ALL_RULES, base.VERSION_UNREADABLE
        )
    return base.RuleValues({})


def readItems(x_text):
    """rules-params.yaml の7項目。"""
    try:
        p_top, p_repeated = base.readMap(base.composeText(x_text))
    except base.Unreadable as p_error:
        return base.stopAll(ITEM_READERS, p_error)
    return {
        ruleId: base.readEntry(
            ruleId,
            lambda x_id=ruleId, x_read=read: x_read(
                base.takeChild(p_top, p_repeated, x_id), x_id
            ),
        )
        for ruleId, read in ITEM_READERS.items()
    }


def readItemFields(x_node, x_keys, x_ruleId):
    # 知らない項目は使わない。「未対応」の一覧は evaluate の出力だけにある。
    return base.readFields(x_node, x_keys, x_ruleId, [])


def readNumbers(x_kinds):
    """項目が全部数値の番号の読み方。x_kinds は {項目名: 値の種類}。"""

    def read(x_node, x_ruleId):
        p_nodes = readItemFields(x_node, tuple(x_kinds), x_ruleId)
        return base.RuleValues(
            {key: base.readNumber(p_nodes[key], kind) for key, kind in x_kinds.items()}
        )

    return read


def readNames(x_node, x_allowed):
    """1つ以上の名前の並び。どれも x_allowed にある。"""
    p_names = base.readTexts(x_node)
    if not p_names or any(name not in x_allowed for name in p_names):
        raise base.Unreadable("値の形が合わない")
    return p_names


def readInvestable(x_node, x_ruleId):
    """C-201。投資対象になりうる評価と、B-310 が満たさないときに扱う評価。"""
    p_nodes = readItemFields(x_node, ("grades", "unmet_total_as"), x_ruleId)
    p_as = p_nodes["unmet_total_as"]
    if not isinstance(p_as, yaml.ScalarNode) or p_as.value not in RATING.choices:
        raise base.Unreadable("値の形が合わない")
    return base.RuleValues(
        {"unmet_total_as": p_as.value},
        names=readNames(p_nodes["grades"], RATING.choices),
    )


def readRejected(x_node, x_ruleId):
    """C-203。見送りにする評価。"""
    p_nodes = readItemFields(x_node, ("grades",), x_ruleId)
    return base.RuleValues({}, names=readNames(p_nodes["grades"], RATING.choices))


def readRequired(x_node, x_ruleId):
    """B-451。すべて ○ が要る判定の番号。"""
    p_nodes = readItemFields(x_node, ("required",), x_ruleId)
    return base.RuleValues({}, names=readNames(p_nodes["required"], base.RULE_FIELDS))


# 番号ごとの読み方。順は spec §3「rules-params.yaml に足す項目」。
ITEM_READERS = {
    "C-201": readInvestable,
    "C-203": readRejected,
    "B-450": readNumbers({"income_drop": base.RATIO}),
    "B-451": readRequired,
    "B-704": readNumbers(
        {
            "repay_years_over": base.RATIO,
            "debt_ratio_over": base.RATIO,
            "rising_times": base.POSITIVE,
        }
    ),
    "B-705": readNumbers({"consecutive_periods": base.POSITIVE}),
    "B-706": readNumbers({"below": base.RATIO}),
}


def readSafetyRule(x_path):
    """buffett-analysis.md の B-507 の行の、ルールの欄の文。"""

    def stop(x_reason):
        return base.RuleProblem(base.BUFFETT_FILE, SAFETY_RULE_ID, x_reason)

    p_text = base.readText(x_path)
    if p_text is None:
        return stop("ファイルを読めない")
    p_rows = [
        [cell.strip() for cell in line.strip().strip("|").split("|")]
        for line in p_text.splitlines()
        if line.startswith("|")
    ]
    p_found = [row for row in p_rows if row[0] == SAFETY_RULE_ID]
    if not p_found:
        return stop("行がない")
    if len(p_found) > 1:
        return stop("同じ番号か項目が2回書かれている")
    p_cells = p_found[0]
    if len(p_cells) != SAFETY_ROW_CELLS or not p_cells[-1]:
        return stop("値の形が合わない")
    return base.RuleValues({"text": p_cells[-1]})
