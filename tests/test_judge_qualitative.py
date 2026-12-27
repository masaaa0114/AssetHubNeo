"""005-T-10: 定性評価の欄の定義と検査。"""

import pytest

from assethub.judge import qualitative
from tests import judge_builders

# spec §3「定性評価の欄」の表の順。
FIELD_NAMES = [
    "rating",
    "overview",
    "filters.business.grade",
    "filters.business.reason",
    "filters.moat.grade",
    "filters.moat.reason",
    "filters.management.grade",
    "filters.management.reason",
    "business.model",
    "business.durability",
    "market.position",
    "market.pricing_power",
    "market.estimates",
    "moat.depth",
    "moat.brand.strength",
    "moat.brand.basis",
    "moat.brand.barrier",
    "moat.switching.strength",
    "moat.switching.basis",
    "moat.switching.barrier",
    "moat.network.strength",
    "moat.network.basis",
    "moat.network.barrier",
    "moat.cost.strength",
    "moat.cost.basis",
    "moat.cost.barrier",
    "moat.expansion",
    "moat.erosion",
    "competition.main_area",
    "competition.advantage",
    "finance.comment",
    "finance.management",
    "summary.strengths",
    "summary.concerns",
    "signals.B-703.applies",
    "signals.B-703.basis",
    "signals.B-707.applies",
    "signals.B-707.basis",
]

CHOICES = {
    "rating": ("S", "A", "B", "C", "D"),
    "filters.business.grade": ("◎", "○", "△", "×", "？"),
    "filters.moat.grade": ("◎", "○", "△", "×", "？"),
    "filters.management.grade": ("◎", "○", "△", "×", "？"),
    "moat.depth": ("非常に深い", "深い", "普通", "浅い・なし"),
    "moat.brand.strength": ("強い", "ある", "弱い", "ない"),
    "moat.switching.strength": ("強い", "ある", "弱い", "ない"),
    "moat.network.strength": ("強い", "ある", "弱い", "ない"),
    "moat.cost.strength": ("強い", "ある", "弱い", "ない"),
    "signals.B-703.applies": ("該当", "非該当"),
    "signals.B-707.applies": ("該当", "非該当"),
}

LIST_NAMES = ("market.estimates", "summary.strengths", "summary.concerns")
NOT_FOUND = "調べたが出典が見つからない"


def findParent(x_data, x_name):
    """欄の名前から、(欄を持つ dict, 最後のキー)。"""
    p_keys = x_name.split(".")
    p_parent = x_data
    for key in p_keys[:-1]:
        p_parent = p_parent[key]
    return p_parent, p_keys[-1]


def buildChanged(x_name, x_value):
    """全部の欄がそろった内容の、1つの欄を x_value にしたもの。"""
    p_data = judge_builders.buildAssessment()
    p_parent, p_key = findParent(p_data, x_name)
    p_parent[p_key] = x_value
    return p_data


def listProblems(x_data):
    return [
        (p_problem.name, p_problem.reason)
        for p_problem in qualitative.checkAssessment(x_data)
    ]


def test_005_AC_07_01_complete_assessment_has_no_problem():
    assert qualitative.checkAssessment(judge_builders.buildAssessment()) == ()


def test_005_SPEC_12_fields_are_the_table_of_the_spec():
    assert list(qualitative.FIELDS) == FIELD_NAMES
    p_choices = {
        p_name: p_field.choices
        for p_name, p_field in qualitative.FIELDS.items()
        if p_field.kind == "選択肢"
    }
    assert p_choices == CHOICES
    p_lists = [
        p_name
        for p_name, p_field in qualitative.FIELDS.items()
        if p_field.kind == "一覧"
    ]
    assert p_lists == list(LIST_NAMES)


@pytest.mark.parametrize(
    ("x_name", "x_value"),
    [(p_name, p_value) for p_name, values in CHOICES.items() for p_value in values],
)
def test_005_AC_07_01_every_choice_is_accepted(x_name, x_value):
    assert listProblems(buildChanged(x_name, x_value)) == []


def test_005_AC_07_02_rating_E_is_named():
    p_problems = listProblems(buildChanged("rating", "E"))

    assert p_problems == [("rating", "選択肢にない値")]


@pytest.mark.parametrize("x_name", list(CHOICES))
def test_005_SPEC_12_value_outside_choices_is_named(x_name):
    p_problems = listProblems(buildChanged(x_name, "ほかの値"))

    assert p_problems == [(x_name, "選択肢にない値")]


@pytest.mark.parametrize("x_name", FIELD_NAMES)
def test_005_SPEC_12_missing_field_is_named(x_name):
    p_data = judge_builders.buildAssessment()
    p_parent, p_key = findParent(p_data, x_name)
    del p_parent[p_key]

    assert listProblems(p_data) == [(x_name, "ない")]


@pytest.mark.parametrize("x_value", ["", " 　\n"])
@pytest.mark.parametrize("x_name", [p for p in FIELD_NAMES if p not in LIST_NAMES])
def test_005_SPEC_12_empty_field_is_named(x_name, x_value):
    assert listProblems(buildChanged(x_name, x_value)) == [(x_name, "空")]


def test_005_SPEC_12_not_applicable_text_is_accepted():
    assert listProblems(buildChanged("moat.erosion", "該当なし")) == []


def test_005_SPEC_12_number_of_sentences_of_overview_is_not_checked():
    assert listProblems(buildChanged("overview", "1。2。3。4。5。")) == []


@pytest.mark.parametrize("x_value", [["項目"], {"key": "値"}])
def test_005_SPEC_12_text_field_with_other_shape_is_named(x_value):
    p_problems = listProblems(buildChanged("overview", x_value))

    assert p_problems == [("overview", "文章ではない")]


@pytest.mark.parametrize("x_count", [3, 4])
@pytest.mark.parametrize("x_name", ["summary.strengths", "summary.concerns"])
def test_005_AC_07_03_three_or_four_points_are_accepted(x_name, x_count):
    assert listProblems(buildChanged(x_name, ["点"] * x_count)) == []


@pytest.mark.parametrize("x_count", [0, 2, 5])
@pytest.mark.parametrize("x_name", ["summary.strengths", "summary.concerns"])
def test_005_AC_07_03_other_counts_are_rejected(x_name, x_count):
    p_problems = listProblems(buildChanged(x_name, ["点"] * x_count))

    assert p_problems == [(x_name, "件数が合わない")]


def test_005_SPEC_12_empty_point_is_named_with_its_position():
    p_problems = listProblems(buildChanged("summary.concerns", ["点", " ", "点"]))

    assert p_problems == [("summary.concerns[2]", "空")]


@pytest.mark.parametrize("x_name", LIST_NAMES)
def test_005_SPEC_12_list_field_written_as_text_is_named(x_name):
    assert listProblems(buildChanged(x_name, "文章")) == [(x_name, "一覧ではない")]
    assert listProblems(buildChanged(x_name, "")) == [(x_name, "空")]


def buildWithEstimate(x_estimate):
    """1件目の推定の値（市場シェア）を x_estimate にした内容。"""
    p_data = judge_builders.buildAssessment()
    p_data["market"]["estimates"][0] = x_estimate
    return p_data


@pytest.mark.parametrize("x_source", ["", "  "])
def test_005_AC_08_02_estimate_without_source_is_named(x_source):
    p_estimate = judge_builders.buildEstimate("市場シェア", x_source=x_source)

    p_problems = listProblems(buildWithEstimate(p_estimate))

    assert p_problems == [("market.estimates[1].source", "推定の値に出典がない")]


def test_005_AC_08_02_estimate_without_source_key_is_named():
    p_estimate = judge_builders.buildEstimate("市場シェア")
    del p_estimate["source"]

    p_problems = listProblems(buildWithEstimate(p_estimate))

    assert p_problems == [("market.estimates[1].source", "推定の値に出典がない")]


def test_005_SPEC_13_source_may_be_empty_when_not_found():
    p_estimate = judge_builders.buildEstimate("市場シェア", NOT_FOUND, "")

    assert listProblems(buildWithEstimate(p_estimate)) == []


@pytest.mark.parametrize("x_kind", ["市場シェア", "順位", "市場の大きさ"])
def test_005_SPEC_13_each_kind_needs_one_estimate(x_kind):
    p_data = judge_builders.buildAssessment()
    p_data["market"]["estimates"] = [
        p_estimate
        for p_estimate in p_data["market"]["estimates"]
        if p_estimate["kind"] != x_kind
    ]

    assert listProblems(p_data) == [
        ("market.estimates", f"件数が合わない（{x_kind}がない）")
    ]


def test_005_SPEC_13_two_estimates_of_one_kind_are_accepted():
    p_data = judge_builders.buildAssessment()
    p_data["market"]["estimates"].append(judge_builders.buildEstimate("順位"))

    assert listProblems(p_data) == []


@pytest.mark.parametrize(
    ("x_key", "x_value", "x_reason"),
    [
        ("kind", "売上", "選択肢にない値"),
        ("kind", "", "空"),
        ("value", "", "空"),
        ("value", None, "ない"),
    ],
)
def test_005_SPEC_13_wrong_item_of_estimate_is_named(x_key, x_value, x_reason):
    p_data = judge_builders.buildAssessment()
    p_estimate = judge_builders.buildEstimate("順位")
    p_data["market"]["estimates"].append(p_estimate)
    if x_value is None:
        del p_estimate[x_key]
    else:
        p_estimate[x_key] = x_value

    assert listProblems(p_data) == [(f"market.estimates[4].{x_key}", x_reason)]


def test_005_SPEC_13_estimate_written_as_text_is_named():
    p_data = judge_builders.buildAssessment()
    p_data["market"]["estimates"].append("順位は1位")

    assert listProblems(p_data) == [("market.estimates[4]", "項目の組ではない")]


def test_005_SPEC_12_all_problems_are_returned_in_field_order():
    p_data = buildChanged("rating", "E")
    p_data["overview"] = ""
    del p_data["moat"]["depth"]
    p_data["summary"]["strengths"] = ["点", "点"]

    assert listProblems(p_data) == [
        ("rating", "選択肢にない値"),
        ("overview", "空"),
        ("moat.depth", "ない"),
        ("summary.strengths", "件数が合わない"),
    ]


@pytest.mark.parametrize("x_data", [None, "", [], {}])
def test_005_SPEC_12_content_without_fields_names_every_field(x_data):
    assert listProblems(x_data) == [(p_name, "ない") for p_name in FIELD_NAMES]
