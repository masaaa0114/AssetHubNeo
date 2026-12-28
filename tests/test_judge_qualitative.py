"""005-T-10: 定性評価の欄の定義と検査。005-T-11: 読み書きと下書きの保存。

005-T-12: 確定。005-T-13: `judge save-draft` と `judge confirm` の命令。
"""

import os
from contextlib import closing
from datetime import date
from pathlib import Path

import pytest

from assethub import db
from assethub.judge import cli, qualitative
from tests import evaluate_builders, judge_builders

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


# ここから 005-T-11: 定性評価ファイルの読み書きと下書きの保存。

CODE = "5803"
NOW_TEXT = "2026-12-27T10:30:15+09:00"


def saveWork(x_dataDir, x_content=None, x_code=CODE):
    """下書きの作業ファイルを置く。省けば全部の欄が通る内容。"""
    p_content = judge_builders.buildAssessment() if x_content is None else x_content
    judge_builders.saveYaml(
        judge_builders.getDraftWorkPath(x_dataDir, x_code), p_content
    )


def saveExisting(x_dataDir, x_content, x_code=CODE):
    judge_builders.saveYaml(
        judge_builders.getQualitativePath(x_dataDir, x_code), x_content
    )


def saveDraft(x_dataDir, x_code=CODE):
    p_deps = judge_builders.buildJudgeDeps(x_dataDir)
    return qualitative.saveDraft(p_deps, x_code)


def readSaved(x_dataDir, x_code=CODE):
    return qualitative.readFile(judge_builders.getQualitativePath(x_dataDir, x_code))


def takeSnapshot(x_dir):
    """フォルダの中の全部のファイルの {相対パス: 中身}。"""
    return {
        p_path.relative_to(x_dir).as_posix(): p_path.read_bytes()
        for p_path in x_dir.rglob("*")
        if p_path.is_file()
    }


def test_005_SPEC_11_new_file_is_created_as_draft(tmp_path):
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        judge_builders.saveSectorCompany(
            p_conn, CODE, "架空電工", "非鉄金属", False, False
        )
    saveWork(tmp_path)

    assert saveDraft(tmp_path) == ()

    p_saved = readSaved(tmp_path)
    assert p_saved.code == CODE
    assert p_saved.name == "架空電工"
    assert p_saved.status == "draft"
    assert p_saved.updatedAt == NOW_TEXT
    assert p_saved.confirmedAt == ""
    assert p_saved.confirmedPeriodEnd == ""
    assert p_saved.draft == judge_builders.buildAssessment()
    assert p_saved.confirmed is None


def test_005_SPEC_11_file_has_the_keys_of_the_spec(tmp_path):
    saveWork(tmp_path)

    saveDraft(tmp_path)

    p_text = judge_builders.getQualitativePath(tmp_path, CODE).read_text("utf-8")
    p_keys = [
        p_line.split(":")[0]
        for p_line in p_text.splitlines()
        if not p_line.startswith((" ", "-"))
    ]
    assert p_keys == [
        "code",
        "name",
        "status",
        "updated_at",
        "confirmed_at",
        "confirmed_period_end",
        "draft",
        "confirmed",
    ]
    assert "架空の総評" in p_text


def test_005_SPEC_11_name_is_empty_without_saved_data(tmp_path):
    saveWork(tmp_path)

    assert saveDraft(tmp_path) == ()

    assert readSaved(tmp_path).name == ""
    # 保存データを作らない。
    assert not (tmp_path / "assethub.db").exists()


def test_005_SPEC_11_only_draft_is_replaced(tmp_path):
    p_existing = judge_builders.buildQualitative(CODE)
    saveExisting(tmp_path, p_existing)
    p_work = judge_builders.buildAssessment()
    p_work["rating"] = "C"
    saveWork(tmp_path, p_work)

    assert saveDraft(tmp_path) == ()

    p_saved = readSaved(tmp_path)
    assert p_saved.draft == p_work
    assert p_saved.status == "draft"
    assert p_saved.updatedAt == NOW_TEXT
    assert p_saved.confirmed == p_existing["confirmed"]
    assert p_saved.confirmedAt == p_existing["confirmed_at"]
    assert p_saved.confirmedPeriodEnd == p_existing["confirmed_period_end"]
    # 保存データがなければ、前の社名を残す。
    assert p_saved.name == "架空の会社"


TRICKY_TEXTS = [
    "no",
    "0130",
    "2026-03-31",
    "null",
    "~",
    "# 注記ではない",
    "- 一覧ではない",
    "キー: 値",
    "1行目\n2行目",
    "行末の空白 \n次の行",
    "  先頭の空白",
    "改行で終わる\n",
    "\n改行で始まる",
    "復帰\r\n改行",
    "区切り\u2028の次",
    "別の区切り\x85の次",
    "タブ\t付き",
    "長い文章。" * 40,
]


@pytest.mark.parametrize("x_text", TRICKY_TEXTS)
def test_005_SPEC_11_written_text_is_read_back_unchanged(tmp_path, x_text):
    p_work = judge_builders.buildAssessment()
    p_work["overview"] = x_text
    p_existing = judge_builders.buildQualitative(CODE)
    p_existing["confirmed"]["overview"] = x_text
    saveExisting(tmp_path, p_existing)
    saveWork(tmp_path, p_work)

    assert saveDraft(tmp_path) == ()

    p_saved = readSaved(tmp_path)
    assert p_saved.draft["overview"] == x_text
    assert p_saved.confirmed["overview"] == x_text


@pytest.mark.parametrize("x_text", ["1行目\n2行目", "長い文章。" * 40])
def test_005_SPEC_11_long_text_is_written_as_block(tmp_path, x_text):
    p_work = judge_builders.buildAssessment()
    p_work["overview"] = x_text
    saveWork(tmp_path, p_work)

    saveDraft(tmp_path)

    p_text = judge_builders.getQualitativePath(tmp_path, CODE).read_text("utf-8")
    assert "\n  overview: |-\n" in p_text
    for p_line in x_text.split("\n"):
        assert f"\n    {p_line}\n" in p_text


def test_005_SPEC_11_every_value_is_read_as_text(tmp_path):
    saveExisting(
        tmp_path,
        "\ufeffcode: 0130\n"
        "name: no\n"
        "status: draft\n"
        "updated_at: 2026-12-27\n"
        "confirmed_at:\n"
        "confirmed_period_end: 2026-03-31\n"
        "draft:\n"
        "  overview: 123\n"
        "  rating: yes\n"
        "confirmed:\n",
    )

    p_saved = readSaved(tmp_path)

    assert p_saved.code == "0130"
    assert p_saved.name == "no"
    assert p_saved.updatedAt == "2026-12-27"
    assert p_saved.confirmedAt == ""
    assert p_saved.confirmedPeriodEnd == "2026-03-31"
    assert p_saved.draft == {"overview": "123", "rating": "yes"}
    assert p_saved.confirmed is None


def test_005_SPEC_11_missing_file_is_read_as_none(tmp_path):
    assert readSaved(tmp_path) is None


BROKEN_CONTENTS = [
    "draft: [閉じていない\n",
    "code: 5803\ncode: 5803\n",
    "draft:\n  rating: A\n  rating: B\n",
    "? [a, b]\n: 値\n",
    "- 一覧\n",
    "文章だけ\n",
    "",
    "a: " + "[" * 5000 + "\n",
]


@pytest.mark.parametrize("x_content", BROKEN_CONTENTS)
def test_005_SPEC_11_unreadable_file_raises_with_reason(tmp_path, x_content):
    saveExisting(tmp_path, x_content)

    with pytest.raises(qualitative.UnreadableAssessment) as p_info:
        readSaved(tmp_path)

    assert p_info.value.reason


def test_005_SPEC_11_file_not_in_utf8_is_unreadable(tmp_path):
    p_path = judge_builders.getQualitativePath(tmp_path, CODE)
    p_path.parent.mkdir(parents=True)
    p_path.write_bytes("name: 架空\n".encode("cp932"))

    with pytest.raises(qualitative.UnreadableAssessment):
        readSaved(tmp_path)


def assertNothingChanged(x_dataDir, x_expectedName, x_expectedReason):
    """保存が失敗し、x_expectedName の理由が出て、どのファイルも変わらない。"""
    p_before = takeSnapshot(x_dataDir)

    p_problems = saveDraft(x_dataDir)

    assert [p_problem.name for p_problem in p_problems] == [x_expectedName]
    assert x_expectedReason in p_problems[0].reason
    assert takeSnapshot(x_dataDir) == p_before


def test_005_SPEC_11_without_work_file_nothing_changes(tmp_path):
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))

    assertNothingChanged(tmp_path, f"{CODE}-draft.yaml", "作業ファイルがない")


@pytest.mark.parametrize("x_content", ["rating: [\n", "rating: A\nrating: B\n"])
def test_005_SPEC_11_unreadable_work_file_changes_nothing(tmp_path, x_content):
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))
    saveWork(tmp_path, x_content)

    assertNothingChanged(tmp_path, f"{CODE}-draft.yaml", "読めない")


def test_005_SPEC_11_work_file_failing_the_check_changes_nothing(tmp_path):
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))
    p_work = judge_builders.buildAssessment()
    p_work["rating"] = "E"
    saveWork(tmp_path, p_work)

    assertNothingChanged(tmp_path, "rating", "選択肢にない値")


@pytest.mark.parametrize("x_content", ["draft: [\n", "code: 1\ncode: 1\n", ""])
def test_005_SPEC_11_unreadable_existing_file_is_not_overwritten(tmp_path, x_content):
    saveExisting(tmp_path, x_content)
    saveWork(tmp_path)

    assertNothingChanged(tmp_path, f"{CODE}.yaml", "読めない")


@pytest.mark.parametrize("x_code", ["../5803", "58/03", "58\\03", "", "５８０３"])
def test_005_SPEC_11_code_other_than_alphanumerics_touches_no_file(
    tmp_path, monkeypatch, x_code
):
    def failOnAccess(*x_args, **x_kwargs):
        raise AssertionError("ファイルを見に行った")

    p_deps = judge_builders.buildJudgeDeps(tmp_path)
    with monkeypatch.context() as p_patch:
        for name in ("exists", "is_file", "stat", "open", "read_text", "mkdir"):
            p_patch.setattr(Path, name, failOnAccess)
        p_problems = qualitative.saveDraft(p_deps, x_code)

    assert [(p.name, p.reason) for p in p_problems] == [
        (x_code, "証券コードが英数字ではない")
    ]
    assert takeSnapshot(tmp_path) == {}


def test_005_SPEC_11_code_with_letter_is_accepted(tmp_path):
    saveWork(tmp_path, x_code="130A")

    assert saveDraft(tmp_path, "130A") == ()

    assert readSaved(tmp_path, "130A").code == "130A"


def test_005_SPEC_11_write_failure_is_returned_and_changes_nothing(
    tmp_path, monkeypatch
):
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))
    saveWork(tmp_path)

    def failReplace(x_source, x_target):
        raise PermissionError("架空の失敗")

    monkeypatch.setattr(os, "replace", failReplace)

    assertNothingChanged(tmp_path, f"{CODE}.yaml", "書けない")


@pytest.mark.parametrize("x_hasExisting", [False, True])
def test_005_AC_11_03_interrupted_second_draft_leaves_no_partial_file(
    tmp_path, monkeypatch, x_hasExisting
):
    p_codes = ("1001", "1002", "1003")
    for code in p_codes:
        saveWork(tmp_path, x_code=code)
    if x_hasExisting:
        saveExisting(tmp_path, judge_builders.buildQualitative("1002"), "1002")
    assert saveDraft(tmp_path, "1001") == ()
    p_before = takeSnapshot(tmp_path)
    p_writeText = Path.write_text

    def writeHalfThenStop(x_path, x_text, *x_args, **x_kwargs):
        p_writeText(x_path, x_text[: len(x_text) // 2], *x_args, **x_kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as p_patch:
        p_patch.setattr(Path, "write_text", writeHalfThenStop)
        with pytest.raises(KeyboardInterrupt):
            saveDraft(tmp_path, "1002")

    assert takeSnapshot(tmp_path) == p_before
    assert readSaved(tmp_path, "1001").status == "draft"


# ここから 005-T-12: 確定。


def confirm(x_dataDir, x_code=CODE):
    p_deps = judge_builders.buildJudgeDeps(x_dataDir)
    return qualitative.confirm(p_deps, x_code)


def saveDatabase(x_dataDir, x_periodEnds=(), x_code=CODE):
    """一覧の1社と、指定の決算期の財務を保存する。"""
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        judge_builders.saveSectorCompany(
            p_conn, x_code, "架空電工", "非鉄金属", False, False
        )
        for periodEnd in x_periodEnds:
            evaluate_builders.saveYear(p_conn, x_code, periodEnd)


def test_005_AC_12_01_confirm_changes_status_from_draft_to_confirmed(tmp_path):
    saveWork(tmp_path)
    assert saveDraft(tmp_path) == ()
    assert readSaved(tmp_path).status == "draft"

    assert confirm(tmp_path) == ()

    p_saved = readSaved(tmp_path)
    assert p_saved.status == "confirmed"
    assert p_saved.updatedAt == NOW_TEXT
    assert p_saved.draft == judge_builders.buildAssessment()
    assert p_saved.confirmed == judge_builders.buildAssessment()


def test_005_AC_12_01_draft_and_confirmed_are_written_separately(tmp_path):
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE, status="draft"))

    assert confirm(tmp_path) == ()

    # YAML の参照（&、*）になると、draft の直しが confirmed にも効いてしまう。
    p_path = judge_builders.getQualitativePath(tmp_path, CODE)
    p_text = p_path.read_text("utf-8")
    assert "&id" not in p_text
    assert "*id" not in p_text
    p_path.write_text(p_text.replace("rating: A", "rating: D", 1), encoding="utf-8")
    p_saved = readSaved(tmp_path)
    assert p_saved.draft["rating"] == "D"
    assert p_saved.confirmed["rating"] == "A"


def test_005_AC_13_01_edited_draft_is_confirmed(tmp_path):
    p_content = judge_builders.buildQualitative(CODE, status="draft", confirmed="")
    p_content["draft"]["moat"]["depth"] = "普通"
    saveExisting(tmp_path, p_content)

    assert confirm(tmp_path) == ()

    assert readSaved(tmp_path).confirmed["moat"]["depth"] == "普通"


def test_005_AC_14_01_confirmed_time_remains(tmp_path):
    saveExisting(
        tmp_path,
        judge_builders.buildQualitative(
            CODE, status="draft", confirmed_at="", confirmed_period_end=""
        ),
    )

    assert confirm(tmp_path) == ()

    p_saved = readSaved(tmp_path)
    assert p_saved.confirmedAt == NOW_TEXT
    assert p_saved.updatedAt == NOW_TEXT
    # ほかの項目は変えない。
    assert p_saved.code == CODE
    assert p_saved.name == "架空の会社"


def test_005_SPEC_14_newest_saved_period_end_is_written(tmp_path):
    saveDatabase(tmp_path, (date(2025, 3, 31), date(2026, 3, 31), date(2024, 3, 31)))
    saveExisting(
        tmp_path, judge_builders.buildQualitative(CODE, confirmed_period_end="")
    )

    assert confirm(tmp_path) == ()

    assert readSaved(tmp_path).confirmedPeriodEnd == "2026-03-31"


@pytest.mark.parametrize("x_hasDatabase", [False, True])
def test_005_SPEC_14_period_end_is_empty_without_saved_financials(
    tmp_path, x_hasDatabase
):
    if x_hasDatabase:
        saveDatabase(tmp_path)
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))

    assert confirm(tmp_path) == ()

    assert readSaved(tmp_path).confirmedPeriodEnd == ""
    # 保存データを作らない。
    assert (tmp_path / "assethub.db").exists() == x_hasDatabase


def assertNotConfirmed(x_dataDir, x_expected):
    """確定が失敗し、x_expected の (名前, 理由の一部) が出て、何も変わらない。"""
    p_before = takeSnapshot(x_dataDir)

    p_problems = confirm(x_dataDir)

    assert [p_problem.name for p_problem in p_problems] == [
        p_name for p_name, _ in x_expected
    ]
    for p_problem, (_, p_reason) in zip(p_problems, x_expected, strict=True):
        assert p_reason in p_problem.reason
    assert takeSnapshot(x_dataDir) == p_before


def test_005_AC_14_02_missing_field_is_not_confirmed(tmp_path):
    p_content = judge_builders.buildQualitative(CODE)
    del p_content["draft"]["moat"]["depth"]
    saveExisting(tmp_path, p_content)

    assertNotConfirmed(tmp_path, [("moat.depth", "ない")])
    assert readSaved(tmp_path).confirmed == p_content["confirmed"]


def test_005_SPEC_15_without_file_nothing_is_created(tmp_path):
    assertNotConfirmed(tmp_path, [(f"{CODE}.yaml", "ファイルがない")])


@pytest.mark.parametrize("x_content", ["draft: [\n", "code: 1\ncode: 1\n", ""])
def test_005_SPEC_15_unreadable_file_is_not_changed(tmp_path, x_content):
    saveExisting(tmp_path, x_content)

    assertNotConfirmed(tmp_path, [(f"{CODE}.yaml", "読めない")])


@pytest.mark.parametrize("x_content", ["code: 5803\n", "code: 5803\ndraft:\n"])
def test_005_SPEC_15_without_draft_nothing_changes(tmp_path, x_content):
    saveExisting(tmp_path, x_content)

    assertNotConfirmed(tmp_path, [(f"{CODE}.yaml", "draft がない")])


def test_005_SPEC_14_unreadable_saved_data_changes_nothing(tmp_path):
    (tmp_path / "assethub.db").write_text("SQLite ではない" * 100, encoding="utf-8")
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))

    assertNotConfirmed(tmp_path, [("assethub.db", "読めない")])


def test_005_SPEC_15_write_failure_is_returned_and_changes_nothing(
    tmp_path, monkeypatch
):
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))

    def failReplace(x_source, x_target):
        raise PermissionError("架空の失敗")

    monkeypatch.setattr(os, "replace", failReplace)

    assertNotConfirmed(tmp_path, [(f"{CODE}.yaml", "書けない")])


@pytest.mark.parametrize("x_code", ["../5803", "58\\03", "", "５８０３"])
def test_005_SPEC_15_code_other_than_alphanumerics_is_rejected(tmp_path, x_code):
    p_problems = confirm(tmp_path, x_code)

    assert [(p.name, p.reason) for p in p_problems] == [
        (x_code, "証券コードが英数字ではない")
    ]
    assert takeSnapshot(tmp_path) == {}


@pytest.mark.parametrize("x_failure", ["check", "interrupt"])
def test_005_AC_15_02_failed_redraft_keeps_confirmed(tmp_path, monkeypatch, x_failure):
    saveWork(tmp_path)
    assert saveDraft(tmp_path) == ()
    assert confirm(tmp_path) == ()
    p_work = judge_builders.buildAssessment()
    p_work["rating"] = "C"

    if x_failure == "check":
        del p_work["overview"]
        saveWork(tmp_path, p_work)
        assert saveDraft(tmp_path) != ()
    else:
        saveWork(tmp_path, p_work)

        def stopWriting(x_path, x_text, *x_args, **x_kwargs):
            raise KeyboardInterrupt

        with monkeypatch.context() as p_patch:
            p_patch.setattr(Path, "write_text", stopWriting)
            with pytest.raises(KeyboardInterrupt):
                saveDraft(tmp_path)

    assert readSaved(tmp_path).confirmed["rating"] == "A"


# ここから 005-T-13: `judge save-draft` と `judge confirm` の命令。


def runCommand(x_dataDir, *x_argv):
    return cli.main(list(x_argv), judge_builders.buildJudgeDeps(x_dataDir))


def getLogPath(x_dataDir, x_day="2026-12-27"):
    return x_dataDir / "logs" / f"{x_day}.log"


def readLog(x_dataDir):
    """ログの行を (重さ, 場所, 内容) にする。"""
    p_text = getLogPath(x_dataDir).read_text("utf-8")
    return [tuple(p_line.split("\t")[1:]) for p_line in p_text.splitlines()]


def test_005_AC_12_01_commands_save_draft_and_confirm(tmp_path, capsys):
    saveWork(tmp_path)

    assert runCommand(tmp_path, "save-draft", CODE) == 0
    assert readSaved(tmp_path).status == "draft"
    p_path = judge_builders.getQualitativePath(tmp_path, CODE)
    assert str(p_path) in capsys.readouterr().out

    assert runCommand(tmp_path, "confirm", CODE) == 0

    p_saved = readSaved(tmp_path)
    assert p_saved.status == "confirmed"
    assert p_saved.updatedAt == NOW_TEXT
    p_captured = capsys.readouterr()
    assert str(p_path) in p_captured.out
    assert p_captured.err == ""


def test_005_AC_07_01_confirm_command_accepts_complete_file(tmp_path):
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE, status="draft"))

    assert runCommand(tmp_path, "confirm", CODE) == 0

    assert readSaved(tmp_path).confirmed == judge_builders.buildAssessment()


def test_005_AC_11_03_first_company_remains_after_interrupted_second(
    tmp_path, monkeypatch
):
    p_codes = ("1001", "1002", "1003")
    for code in p_codes:
        saveWork(tmp_path, x_code=code)
    assert runCommand(tmp_path, "save-draft", "1001") == 0
    p_qualitativeDir = tmp_path / "judge" / "qualitative"
    p_before = takeSnapshot(p_qualitativeDir)
    p_writeText = Path.write_text

    def writeHalfThenStop(x_path, x_text, *x_args, **x_kwargs):
        if x_path.suffix != ".tmp":
            return p_writeText(x_path, x_text, *x_args, **x_kwargs)
        p_writeText(x_path, x_text[: len(x_text) // 2], *x_args, **x_kwargs)
        raise KeyboardInterrupt

    with monkeypatch.context() as p_patch:
        p_patch.setattr(Path, "write_text", writeHalfThenStop)
        # 命令は中断を受けて、終了コード1にする（005-AC-24-02、005-SPEC-31 の補足）。
        assert runCommand(tmp_path, "save-draft", "1002") == 1

    assert takeSnapshot(p_qualitativeDir) == p_before
    assert list(p_before) == ["1001.yaml"]


@pytest.mark.parametrize("x_command", ["save-draft", "confirm"])
@pytest.mark.parametrize(
    "x_args", [[], ["5803", "9433"], ["5803", "5803"], ["--all"], ["5803", "-f"]]
)
def test_005_SPEC_02_wrong_arguments_exit_2_and_create_nothing(
    tmp_path, capsys, x_command, x_args
):
    saveWork(tmp_path)
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))
    p_before = takeSnapshot(tmp_path)

    assert runCommand(tmp_path, x_command, *x_args) == 2

    p_err = capsys.readouterr().err
    assert "使い方" in p_err
    assert f"judge {x_command} <証券コード>" in p_err
    assert takeSnapshot(tmp_path) == p_before
    assert not (tmp_path / "logs").exists()


def test_005_SPEC_11_check_failure_shows_work_file_field_and_reason(tmp_path, capsys):
    p_work = judge_builders.buildAssessment()
    p_work["rating"] = "E"
    p_work["summary"]["concerns"] = ["点", " ", "点"]
    saveWork(tmp_path, p_work)

    assert runCommand(tmp_path, "save-draft", CODE) == 1

    p_captured = capsys.readouterr()
    assert p_captured.out == ""
    assert p_captured.err.splitlines() == [
        f"{CODE}-draft.yaml rating: 選択肢にない値",
        f"{CODE}-draft.yaml summary.concerns[2]: 空",
    ]
    assert not judge_builders.getQualitativePath(tmp_path, CODE).exists()


def test_005_SPEC_15_check_failure_shows_file_field_and_reason(tmp_path, capsys):
    p_content = judge_builders.buildQualitative(CODE)
    p_content["draft"]["market"]["estimates"][0]["source"] = ""
    saveExisting(tmp_path, p_content)

    assert runCommand(tmp_path, "confirm", CODE) == 1

    assert capsys.readouterr().err.splitlines() == [
        f"{CODE}.yaml market.estimates[1].source: 推定の値に出典がない"
    ]


@pytest.mark.parametrize(
    ("x_command", "x_line"),
    [
        ("save-draft", f"{CODE}-draft.yaml: 作業ファイルがない"),
        ("confirm", f"{CODE}.yaml: 定性評価ファイルがない"),
    ],
)
def test_005_SPEC_15_file_failure_shows_file_name_once(
    tmp_path, capsys, x_command, x_line
):
    assert runCommand(tmp_path, x_command, CODE) == 1

    assert capsys.readouterr().err.splitlines() == [x_line]


def test_005_SPEC_14_command_does_not_confirm_with_unreadable_saved_data(
    tmp_path, capsys
):
    (tmp_path / "assethub.db").write_text("SQLite ではない" * 100, encoding="utf-8")
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))
    p_path = judge_builders.getQualitativePath(tmp_path, CODE)
    p_before = p_path.read_bytes()

    assert runCommand(tmp_path, "confirm", CODE) == 1

    assert capsys.readouterr().err.startswith("assethub.db: 読めない")
    assert p_path.read_bytes() == p_before


@pytest.mark.parametrize("x_command", ["save-draft", "confirm"])
def test_005_SPEC_11_command_rejects_code_with_path(tmp_path, capsys, x_command):
    assert runCommand(tmp_path, x_command, "../5803") == 1

    assert capsys.readouterr().err.splitlines() == [
        "../5803: 証券コードが英数字ではない"
    ]
    assert not (tmp_path / "judge").exists()


@pytest.mark.parametrize(
    ("x_command", "x_done"), [("save-draft", "下書きの保存"), ("confirm", "確定")]
)
def test_005_SPEC_31_start_success_and_end_are_logged(tmp_path, x_command, x_done):
    saveWork(tmp_path)
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))

    assert runCommand(tmp_path, x_command, CODE) == 0

    assert readLog(tmp_path) == [
        ("情報", f"judge {x_command}", f"始め: 指定 {CODE}"),
        ("情報", CODE, f"{x_done} 成功"),
        ("情報", f"judge {x_command}", "終わり: 成功1件、失敗0件"),
    ]


@pytest.mark.parametrize(
    ("x_command", "x_fileName"),
    [("save-draft", f"{CODE}-draft.yaml"), ("confirm", f"{CODE}.yaml")],
)
def test_005_SPEC_31_failure_is_logged_with_company_and_reason(
    tmp_path, x_command, x_fileName
):
    p_content = judge_builders.buildAssessment()
    p_content["rating"] = "E"
    saveWork(tmp_path, p_content)
    p_saved = judge_builders.buildQualitative(CODE)
    p_saved["draft"]["rating"] = "E"
    saveExisting(tmp_path, p_saved)

    assert runCommand(tmp_path, x_command, CODE) == 1

    assert readLog(tmp_path)[1:] == [
        ("エラー", CODE, f"{x_fileName} rating: 選択肢にない値"),
        ("情報", f"judge {x_command}", "終わり: 成功0件、失敗1件"),
    ]


@pytest.mark.parametrize(
    ("x_command", "x_target"), [("save-draft", "saveDraft"), ("confirm", "confirm")]
)
def test_005_SPEC_31_unexpected_error_is_logged_with_company(
    tmp_path, monkeypatch, x_command, x_target
):
    def failUnexpectedly(x_deps, x_code):
        raise RuntimeError("架空の失敗")

    monkeypatch.setattr(qualitative, x_target, failUnexpectedly)

    with pytest.raises(RuntimeError):
        runCommand(tmp_path, x_command, CODE)

    assert readLog(tmp_path)[-1] == ("エラー", CODE, "予想外のエラー: RuntimeError")


@pytest.mark.parametrize("x_command", ["save-draft", "confirm"])
def test_005_SPEC_31_logs_older_than_90_days_are_deleted(tmp_path, x_command):
    saveWork(tmp_path)
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE))
    p_oldPath = getLogPath(tmp_path, "2026-09-01")
    p_newPath = getLogPath(tmp_path, "2026-12-01")
    p_oldPath.parent.mkdir(parents=True)
    p_oldPath.write_text("古い\n", encoding="utf-8")
    p_newPath.write_text("新しい\n", encoding="utf-8")

    assert runCommand(tmp_path, x_command, CODE) == 0

    assert not p_oldPath.exists()
    assert p_newPath.exists()


@pytest.mark.parametrize(
    ("x_command", "x_status"), [("save-draft", "draft"), ("confirm", "confirmed")]
)
def test_005_SPEC_31_command_finishes_when_log_cannot_be_written(
    tmp_path, capsys, x_command, x_status
):
    saveWork(tmp_path)
    saveExisting(tmp_path, judge_builders.buildQualitative(CODE, status="ほかの状態"))
    # フォルダの場所にファイルがあるので、ログは書けない。
    (tmp_path / "logs").write_text("", encoding="utf-8")

    assert runCommand(tmp_path, x_command, CODE) == 0

    assert readSaved(tmp_path).status == x_status
    assert "ログを書けない" in capsys.readouterr().err
