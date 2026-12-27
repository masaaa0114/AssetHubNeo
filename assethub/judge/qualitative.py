"""定性評価の欄の定義と検査（005-SPEC-12、005-SPEC-13）。"""

from dataclasses import dataclass


@dataclass(frozen=True)
class FieldSpec:
    # 文章、選択肢、一覧のどれか。
    kind: str
    # 選択肢の欄の値。推定の値の一覧では、1件の種類（kind）の値。
    choices: tuple[str, ...] = ()
    # 文章の一覧の件数の下限と上限。
    minCount: int = 0
    maxCount: int = 0


@dataclass(frozen=True)
class FieldProblem:
    name: str
    reason: str


TEXT = FieldSpec("文章")
RATING = FieldSpec("選択肢", ("S", "A", "B", "C", "D"))
GRADE = FieldSpec("選択肢", ("◎", "○", "△", "×", "？"))
DEPTH = FieldSpec("選択肢", ("非常に深い", "深い", "普通", "浅い・なし"))
STRENGTH = FieldSpec("選択肢", ("強い", "ある", "弱い", "ない"))
APPLIES = FieldSpec("選択肢", ("該当", "非該当"))
POINTS = FieldSpec("一覧", minCount=3, maxCount=4)
ESTIMATES_NAME = "market.estimates"
ESTIMATES = FieldSpec("一覧", ("市場シェア", "順位", "市場の大きさ"))
# この値の推定は、出典が空でよい。
SOURCE_NOT_FOUND = "調べたが出典が見つからない"

# 欄の名前（「.」で入れ子をたどる）と定義。順は spec §3「定性評価の欄」の表。
FIELDS = {
    "rating": RATING,
    "overview": TEXT,
    "filters.business.grade": GRADE,
    "filters.business.reason": TEXT,
    "filters.moat.grade": GRADE,
    "filters.moat.reason": TEXT,
    "filters.management.grade": GRADE,
    "filters.management.reason": TEXT,
    "business.model": TEXT,
    "business.durability": TEXT,
    "market.position": TEXT,
    "market.pricing_power": TEXT,
    ESTIMATES_NAME: ESTIMATES,
    "moat.depth": DEPTH,
    "moat.brand.strength": STRENGTH,
    "moat.brand.basis": TEXT,
    "moat.brand.barrier": TEXT,
    "moat.switching.strength": STRENGTH,
    "moat.switching.basis": TEXT,
    "moat.switching.barrier": TEXT,
    "moat.network.strength": STRENGTH,
    "moat.network.basis": TEXT,
    "moat.network.barrier": TEXT,
    "moat.cost.strength": STRENGTH,
    "moat.cost.basis": TEXT,
    "moat.cost.barrier": TEXT,
    "moat.expansion": TEXT,
    "moat.erosion": TEXT,
    "competition.main_area": TEXT,
    "competition.advantage": TEXT,
    "finance.comment": TEXT,
    "finance.management": TEXT,
    "summary.strengths": POINTS,
    "summary.concerns": POINTS,
    "signals.B-703.applies": APPLIES,
    "signals.B-703.basis": TEXT,
    "signals.B-707.applies": APPLIES,
    "signals.B-707.basis": TEXT,
}

# 欄がないことを表す値。
MISSING = object()


def checkAssessment(x_data: object) -> tuple[FieldProblem, ...]:
    """draft か confirmed の中身の、通らない欄の全部。空なら検査に通る。"""
    p_problems = []
    for name, field in FIELDS.items():
        p_value = findValue(x_data, name)
        if field.kind == "一覧":
            p_problems.extend(checkList(name, p_value, field))
        else:
            p_problems.extend(checkScalar(name, p_value, field))
    return tuple(p_problems)


def findValue(x_data: object, x_name: str) -> object:
    p_value = x_data
    for key in x_name.split("."):
        if not isinstance(p_value, dict) or key not in p_value:
            return MISSING
        p_value = p_value[key]
    return p_value


def isBlank(x_value: object) -> bool:
    return isinstance(x_value, str) and not x_value.strip()


def checkScalar(x_name: str, x_value: object, x_field: FieldSpec) -> list[FieldProblem]:
    """文章か選択肢の欄1つ。"""
    p_reason = None
    if x_value is MISSING:
        p_reason = "ない"
    elif isBlank(x_value):
        p_reason = "空"
    elif x_field.kind == "選択肢":
        if x_value not in x_field.choices:
            p_reason = "選択肢にない値"
    elif not isinstance(x_value, str):
        p_reason = "文章ではない"
    return [] if p_reason is None else [FieldProblem(x_name, p_reason)]


def checkList(x_name: str, x_value: object, x_field: FieldSpec) -> list[FieldProblem]:
    if x_value is MISSING:
        return [FieldProblem(x_name, "ない")]
    if isBlank(x_value):
        return [FieldProblem(x_name, "空")]
    if not isinstance(x_value, list):
        return [FieldProblem(x_name, "一覧ではない")]
    if x_name == ESTIMATES_NAME:
        return checkEstimates(x_value, x_field.choices)

    p_problems = []
    if not x_field.minCount <= len(x_value) <= x_field.maxCount:
        p_problems.append(FieldProblem(x_name, "件数が合わない"))
    for number, item in enumerate(x_value, start=1):
        p_problems.extend(checkScalar(f"{x_name}[{number}]", item, TEXT))
    return p_problems


def checkEstimates(x_items: list, x_kinds: tuple[str, ...]) -> list[FieldProblem]:
    """推定の値の一覧。3つの種類がそれぞれ1件以上要る。"""
    p_problems = []
    p_foundKinds = []
    for number, item in enumerate(x_items, start=1):
        p_name = f"{ESTIMATES_NAME}[{number}]"
        if not isinstance(item, dict):
            p_problems.append(FieldProblem(p_name, "項目の組ではない"))
            continue
        p_foundKinds.append(item.get("kind"))
        p_problems.extend(checkEstimate(p_name, item, x_kinds))
    p_problems.extend(
        FieldProblem(ESTIMATES_NAME, f"件数が合わない（{p_kind}がない）")
        for p_kind in x_kinds
        if p_kind not in p_foundKinds
    )
    return p_problems


def checkEstimate(
    x_name: str, x_item: dict, x_kinds: tuple[str, ...]
) -> list[FieldProblem]:
    p_kind = x_item.get("kind", MISSING)
    p_value = x_item.get("value", MISSING)
    p_source = x_item.get("source", "")
    p_problems = [
        *checkScalar(f"{x_name}.kind", p_kind, FieldSpec("選択肢", x_kinds)),
        *checkScalar(f"{x_name}.value", p_value, TEXT),
    ]
    p_isNotFound = isinstance(p_value, str) and p_value.strip() == SOURCE_NOT_FOUND
    if not isinstance(p_source, str):
        p_problems.append(FieldProblem(f"{x_name}.source", "文章ではない"))
    elif isBlank(p_source) and not p_isNotFound:
        p_problems.append(FieldProblem(f"{x_name}.source", "推定の値に出典がない"))
    return p_problems
