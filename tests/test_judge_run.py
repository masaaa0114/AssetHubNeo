"""005: `judge run` の分析の流れ（`service.runJudge`）。"""

import json
import socket
from contextlib import closing
from datetime import date
from decimal import Decimal

import pytest

from assethub import config, db
from assethub.judge import (
    company_report,
    criteria,
    material_store,
    qualitative,
    service,
)
from tests import evaluate_builders, judge_builders

SECTOR = "非鉄金属"
OTHER_SECTOR = "電気機器"


def saveData(x_dataDir, x_companies, x_ruleChanges=None):
    """ルールのファイルと、{証券コード: 業種} の会社の財務と株価を保存する。"""
    judge_builders.saveJudgeContext(x_dataDir / "context", x_ruleChanges)
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        for code, sector in x_companies.items():
            judge_builders.saveSectorCompany(p_conn, code, f"架空の{code}社", sector)


def saveIncompleteCompany(x_dataDir, x_code, **x_options):
    """一覧にはあるが、財務か株価がない会社。"""
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        judge_builders.saveSectorCompany(
            p_conn, x_code, f"架空の{x_code}社", SECTOR, **x_options
        )


def saveQualitative(x_dataDir, x_code, **x_overrides):
    p_path = judge_builders.getQualitativePath(x_dataDir, x_code)
    p_content = judge_builders.buildQualitative(x_code, **x_overrides)
    judge_builders.saveYaml(p_path, p_content)
    return p_path


def runJudge(x_dataDir, *x_codes):
    p_deps = judge_builders.buildJudgeDeps(x_dataDir)
    return service.runJudge(p_deps, list(x_codes))


def findCompany(x_run, x_code):
    return next(each for each in x_run.companies if each.code == x_code)


def refuseConnection(*x_args, **x_kwargs):
    raise AssertionError("通信してはいけない")


def listFiles(x_dir):
    """{相対パス: 中身}。"""
    return {
        path.relative_to(x_dir).as_posix(): path.read_bytes()
        for path in x_dir.rglob("*")
        if path.is_file() and path.parent.name != "logs"
    }


def savePricedData(x_dataDir, x_code="5801"):
    """B-310 を満たし、打診買い価格が出る会社。"""
    judge_builders.saveJudgeContext(
        x_dataDir / "context",
        x_evaluateChanges={"B-310": "{pass_rate: 0.01, min_judged: 1}"},
    )
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        judge_builders.savePricedCompany(p_conn, x_code, SECTOR)


def saveClose(x_dataDir, x_code, x_close):
    """より新しい取引日の株価を足す。"""
    p_price = evaluate_builders.buildPrice(date(2026, 12, 25), str(x_close))
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        evaluate_builders.savePrices(p_conn, x_code, [p_price])


def buildContent(x_rating):
    """定性評価の中身。5段階評価だけを指定する。"""
    return {**judge_builders.buildAssessment(), "rating": x_rating}


def saveConfirmed(x_dataDir, x_code, x_rating):
    """下書きと確定が同じ内容の定性評価ファイル。"""
    return saveQualitative(
        x_dataDir,
        x_code,
        draft=buildContent(x_rating),
        confirmed=buildContent(x_rating),
    )


def remakeDraft(x_dataDir, x_code, x_content):
    """下書きの作業ファイルを作り直して保存する。"""
    p_path = judge_builders.getDraftWorkPath(x_dataDir, x_code)
    judge_builders.saveYaml(p_path, x_content)
    p_deps = judge_builders.buildJudgeDeps(x_dataDir)
    assert service.runSaveDraft(p_deps, x_code) == ()


def confirmDraft(x_dataDir, x_code):
    p_deps = judge_builders.buildJudgeDeps(x_dataDir)
    assert service.runConfirm(p_deps, x_code) == ()


def listFinance(x_company):
    """財務の判定と、3つの価格。"""
    p_valuation = x_company.evaluation.valuation
    return (
        x_company.evaluation.judgements,
        x_company.evaluation.total,
        p_valuation.fair,
        p_valuation.tentative,
        p_valuation.main,
    )


def test_005_AC_09_01_rewritten_texts_keep_the_judgements_and_prices(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    p_before = runJudge(tmp_path, "5801").companies[0]
    p_content = buildContent("A")
    p_content["overview"] = "営業利益は999兆円。株価は1円が妥当。"
    p_content["finance"] = {"comment": "赤字が続く。", "management": "借金が多い。"}

    remakeDraft(tmp_path, "5801", p_content)
    confirmDraft(tmp_path, "5801")
    p_after = runJudge(tmp_path, "5801").companies[0]

    assert p_after.assessment.confirmed["overview"] == p_content["overview"]
    assert listFinance(p_after) == listFinance(p_before)
    assert p_after.verdict == p_before.verdict


def test_005_AC_15_01_a_new_draft_does_not_replace_the_confirmed_rating(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")

    remakeDraft(tmp_path, "5801", buildContent("C"))
    p_company = runJudge(tmp_path, "5801").companies[0]

    assert p_company.verdict.rating == "A"
    assert p_company.verdict.kind in ("投資対象", "価格待ち")
    assert p_company.assessment.confirmed["rating"] == "A"
    assert p_company.hasNewDraft


def test_005_AC_15_03_a_reconfirmed_draft_is_used(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    remakeDraft(tmp_path, "5801", buildContent("C"))

    confirmDraft(tmp_path, "5801")
    p_company = runJudge(tmp_path, "5801").companies[0]

    assert (p_company.verdict.kind, p_company.verdict.rating) == ("見送り", "C")
    assert not p_company.hasNewDraft


@pytest.mark.parametrize(
    "x_overrides",
    [
        {"draft": ""},
        {"status": "draft", "confirmed": "", "confirmed_period_end": ""},
    ],
)
def test_005_SPEC_16_no_new_draft_without_a_draft_and_a_confirmation(
    tmp_path, x_overrides
):
    saveData(tmp_path, {"5801": SECTOR})
    saveQualitative(tmp_path, "5801", **x_overrides)

    assert not runJudge(tmp_path, "5801").companies[0].hasNewDraft


def test_005_AC_16_01_new_prices_are_combined_with_the_confirmed_rating(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    p_tentative = runJudge(tmp_path, "5801").companies[0].evaluation.valuation.tentative

    saveClose(tmp_path, "5801", int(p_tentative.value) - 1)
    p_cheap = runJudge(tmp_path, "5801").companies[0]
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        p_price = evaluate_builders.buildPrice(
            date(2026, 12, 26), str(int(p_tentative.value) * 2)
        )
        evaluate_builders.savePrices(p_conn, "5801", [p_price])
    p_expensive = runJudge(tmp_path, "5801").companies[0]

    assert (p_cheap.verdict.kind, p_cheap.verdict.rating) == ("投資対象", "A")
    assert (p_expensive.verdict.kind, p_expensive.verdict.rating) == ("価格待ち", "A")


def test_005_AC_26_01_a_changed_ratio_moves_the_verdict_without_code_changes(
    tmp_path,
):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    p_tentative = runJudge(tmp_path, "5801").companies[0].evaluation.valuation.tentative
    # 0.75 の価格より安く、0.70 の価格より高い株価。
    saveClose(tmp_path, "5801", int(p_tentative.value * Decimal("0.96")))
    p_before = runJudge(tmp_path, "5801").companies[0]

    p_path = tmp_path / "context" / "rules-params.yaml"
    p_text = p_path.read_text(encoding="utf-8")
    p_changed = p_text.replace("tentative_ratio: 0.75", "tentative_ratio: 0.70")
    p_path.write_text(p_changed, encoding="utf-8")
    p_after = runJudge(tmp_path, "5801").companies[0]

    assert p_before.verdict.kind == "投資対象"
    assert p_after.verdict.kind == "価格待ち"
    assert p_after.verdict.targetPrice.value < p_tentative.value


def test_005_AC_17_01_a_newer_period_than_the_confirmed_one_is_marked(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveQualitative(tmp_path, "5801", confirmed_period_end="2026-03-31")
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        evaluate_builders.saveYear(p_conn, "5801", date(2027, 3, 31))

    p_company = runJudge(tmp_path, "5801").companies[0]

    assert p_company.verdict.rating == "B"
    assert p_company.verdict.kind == "見送り"
    assert p_company.newPeriodMark == service.NewPeriodMark(
        date(2026, 3, 31), date(2027, 3, 31)
    )


@pytest.mark.parametrize("x_periodEnd", ["2026-03-31", "", "2027-03-31"])
def test_005_AC_17_02_no_mark_without_a_newer_period(tmp_path, x_periodEnd):
    saveData(tmp_path, {"5801": SECTOR})
    saveQualitative(tmp_path, "5801", confirmed_period_end=x_periodEnd)

    p_company = runJudge(tmp_path, "5801").companies[0]

    assert p_company.verdict.rating == "B"
    assert p_company.newPeriodMark is None


def buildBrokenRating():
    return {**judge_builders.buildAssessment(), "rating": "E"}


@pytest.mark.parametrize(
    ("x_content", "x_reason"),
    [
        ("rating: [", "読めない"),
        ("- 一覧\n", "項目の組ではない"),
        (
            judge_builders.buildQualitative("5801", confirmed=buildBrokenRating()),
            "confirmed の rating: 選択肢にない値",
        ),
        (
            judge_builders.buildQualitative("5801", confirmed="書きかけ"),
            "confirmed の rating: ない",
        ),
        (
            judge_builders.buildQualitative("5801", confirmed_period_end="3月"),
            "confirmed_period_end が日付ではない",
        ),
    ],
)
def test_005_AC_12_02_an_unreadable_assessment_stops_only_that_verdict(
    tmp_path, x_content, x_reason
):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR})
    p_path = judge_builders.getQualitativePath(tmp_path, "5801")
    judge_builders.saveYaml(p_path, x_content)
    p_before = p_path.read_bytes()
    saveQualitative(tmp_path, "5802")

    p_run = runJudge(tmp_path, "5801", "5802")

    p_company = findCompany(p_run, "5801")
    assert (p_company.verdict.kind, p_company.verdict.reason) == (
        "判定できない",
        "定性評価ファイルを読めない",
    )
    assert p_company.verdict.rating is None
    assert p_company.verdict.provisional is None
    assert p_company.assessmentProblem.startswith("5801.yaml: ")
    assert x_reason in p_company.assessmentProblem
    assert p_company.assessment is None
    assert p_company.failureReasons == ()
    assert p_company.evaluation.judgements
    assert (len(p_company.criteria), len(p_company.signals)) == (6, 5)
    assert p_company.newPeriodMark is None
    assert not p_company.hasNewDraft
    assert p_path.read_bytes() == p_before
    p_other = findCompany(p_run, "5802")
    assert p_other.verdict.rating == "B"
    assert p_other.assessmentProblem is None


def test_005_SPEC_17_unreadable_verdict_rules_come_first(tmp_path):
    saveData(tmp_path, {"5801": SECTOR}, {"C-201": None})
    judge_builders.saveYaml(
        judge_builders.getQualitativePath(tmp_path, "5801"), "rating: ["
    )

    p_company = runJudge(tmp_path, "5801").companies[0]

    assert p_company.verdict.kind is None
    assert "C-201" in p_company.verdict.reason
    assert p_company.assessmentProblem.startswith("5801.yaml: ")


def test_005_AC_02_01_a_saved_company_gets_no_fetch_guidance(tmp_path):
    saveData(tmp_path, {"8035": OTHER_SECTOR})

    p_company = findCompany(runJudge(tmp_path, "8035"), "8035")

    assert p_company.fetchCommand() is None
    assert p_company.failureReasons == ()
    assert p_company.evaluation is not None
    assert (p_company.name, p_company.sector) == ("架空の8035社", OTHER_SECTOR)


@pytest.mark.parametrize(
    ("x_options", "x_reasons"),
    [
        ({"x_hasFinancials": False}, ("保存した財務がない",)),
        ({"x_hasPrices": False}, ("保存した株価がない",)),
    ],
)
def test_005_AC_02_02_a_company_without_saved_data_gets_the_fetch_command(
    tmp_path, monkeypatch, x_options, x_reasons
):
    saveData(tmp_path, {"5801": SECTOR})
    saveIncompleteCompany(tmp_path, "5802", **x_options)
    monkeypatch.setattr(socket.socket, "connect", refuseConnection)

    p_run = runJudge(tmp_path, "5802", "5801")

    p_company = findCompany(p_run, "5802")
    assert p_company.fetchCommand() == "python -m assethub data fetch 5802"
    assert p_company.failureReasons == x_reasons
    assert (p_company.verdict.kind, p_company.verdict.reason) == (
        "判定できない",
        "データ不足",
    )
    assert p_company.evaluation is None
    assert (p_company.materials, p_company.criteria, p_company.signals) == ((), (), ())
    assert findCompany(p_run, "5801").evaluation is not None


def test_005_AC_03_01_companies_of_different_sectors_all_get_a_verdict(tmp_path):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR, "8035": OTHER_SECTOR})

    p_run = runJudge(tmp_path, "8035", "5801", "5802")

    assert [each.code for each in p_run.companies] == ["8035", "5801", "5802"]
    assert all(each.verdict.kind is not None for each in p_run.companies)
    assert [each.sector for each in p_run.sectors] == [OTHER_SECTOR, SECTOR]
    assert [len(each.criteria) for each in p_run.companies] == [6, 6, 6]
    assert [len(each.signals) for each in p_run.companies] == [5, 5, 5]
    assert [each.sector for each in p_run.evaluateRun.comparisons] == [SECTOR]


def test_005_SPEC_03_a_repeated_code_is_analyzed_once(tmp_path):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR})

    p_run = runJudge(tmp_path, "5802", "5801", "5802")

    assert [each.code for each in p_run.companies] == ["5802", "5801"]


def test_005_AC_13_02_an_unconfirmed_draft_stays_a_draft_and_waits(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    p_path = saveQualitative(
        tmp_path, "5801", status="draft", confirmed_at="", confirmed=""
    )
    p_before = p_path.read_bytes()

    p_company = findCompany(runJudge(tmp_path, "5801"), "5801")

    assert (p_company.verdict.kind, p_company.verdict.reason) == (
        "判定できない",
        "確定待ち",
    )
    assert p_company.assessment.status == "draft"
    assert p_path.read_bytes() == p_before


def test_005_AC_16_02_an_unconfirmed_company_does_not_take_another_rating(tmp_path):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR})
    saveQualitative(tmp_path, "5801")
    runJudge(tmp_path, "5801", "5802")

    p_run = runJudge(tmp_path, "5801", "5802")

    assert findCompany(p_run, "5801").verdict.rating == "B"
    p_company = findCompany(p_run, "5802")
    assert p_company.assessment is None
    assert p_company.verdict.rating is None
    assert p_company.verdict.reason == "確定待ち"


def test_005_AC_21_01_an_unconfirmed_company_gets_a_provisional_result(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveQualitative(tmp_path, "5801", status="draft", confirmed="")

    p_company = findCompany(runJudge(tmp_path, "5801"), "5801")

    assert p_company.verdict.reason == "確定待ち"
    p_provisional = p_company.verdict.provisional
    assert p_provisional.total == p_company.evaluation.total.status
    assert p_provisional.zone


def test_005_AC_26_02_a_missing_verdict_rule_stops_only_the_verdicts(tmp_path):
    saveData(tmp_path, {"5801": SECTOR}, {"C-201": None})
    saveIncompleteCompany(tmp_path, "5802", x_hasFinancials=False)
    saveQualitative(tmp_path, "5801")

    p_run = runJudge(tmp_path, "5801", "5802")

    for company in p_run.companies:
        assert company.verdict.kind is None
        assert "context/rules-params.yaml、C-201" in company.verdict.reason
    assert findCompany(p_run, "5801").evaluation.judgements
    assert set(p_run.history.skipped) == {"5801", "5802"}


def test_005_SPEC_18_the_rules_are_read_again_on_every_run(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveQualitative(tmp_path, "5801")
    p_first = runJudge(tmp_path, "5801")

    judge_builders.saveJudgeContext(tmp_path / "context", {"C-203": None})
    p_second = runJudge(tmp_path, "5801")

    assert p_first.companies[0].verdict.kind == "見送り"
    assert p_second.companies[0].verdict.kind is None
    assert p_second.judgeRules != p_first.judgeRules


def test_005_AC_28_01_the_run_needs_no_network_and_no_keys(tmp_path, monkeypatch):
    saveData(tmp_path, {"5801": SECTOR})
    monkeypatch.setattr(socket.socket, "connect", refuseConnection)
    monkeypatch.setattr(config, "load_settings", refuseConnection)
    monkeypatch.setattr(config, "dotenv_values", refuseConnection)

    p_run = runJudge(tmp_path, "5801")

    assert p_run.companies[0].failureReasons == ()
    assert p_run.companies[0].verdict.kind == "判定できない"


def test_005_AC_28_02_no_materials_and_no_draft_still_gives_a_result(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    p_before = listFiles(tmp_path)

    p_company = runJudge(tmp_path, "5801").companies[0]

    assert p_company.materials == ()
    assert p_company.assessment is None
    assert p_company.verdict.kind == "判定できない"
    p_assessed = [
        each.status for each in p_company.signals if each.ruleId in ("B-703", "B-707")
    ]
    assert p_assessed == ["下書きなし", "下書きなし"]
    # 取得を始めず、保存データは読むだけで、何も書かない（材料の表も作らない）。
    assert listFiles(tmp_path) == p_before


def test_005_SPEC_03_saved_materials_are_read(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    p_year = judge_builders.buildYearMaterial(2026, {"事業の内容": "架空の事業。"})
    p_document = material_store.MaterialDocument(
        p_year.docId,
        p_year.periodEnd,
        None,
        evaluate_builders.NOW,
        evaluate_builders.NOW,
        {part: result for part, (result, _) in p_year.parts.items()},
    )
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        material_store.saveCompany(p_conn, "5801", [p_document])

    p_company = runJudge(tmp_path, "5801").companies[0]

    assert p_company.materials == (p_year,)


def test_005_SPEC_03_an_unlisted_code_fails_without_a_verdict(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})

    p_run = runJudge(tmp_path, "9999", "5801")

    p_company = findCompany(p_run, "9999")
    assert p_company.verdict is None
    assert p_company.failureReasons == ("一覧にない",)
    assert p_company.fetchCommand() is None
    assert findCompany(p_run, "5801").verdict.kind is not None
    assert p_run.history.skipped == {"9999": "一覧にない"}


def test_005_SPEC_03_an_unexpected_failure_stops_only_that_company(
    tmp_path, monkeypatch
):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR})
    p_judge = criteria.judgeCriteria

    def judgeCriteria(x_evaluation, *x_args):
        if x_evaluation.saved.company.code == "5801":
            raise ZeroDivisionError
        return p_judge(x_evaluation, *x_args)

    monkeypatch.setattr(criteria, "judgeCriteria", judgeCriteria)

    p_run = runJudge(tmp_path, "5801", "5802")

    p_company = findCompany(p_run, "5801")
    assert p_company.verdict is None
    assert p_company.failureReasons == ("予想外のエラー: ZeroDivisionError",)
    assert (p_company.name, p_company.sector) == ("架空の5801社", SECTOR)
    assert findCompany(p_run, "5802").verdict.kind is not None


def test_005_SPEC_03_an_unopenable_database_fails_every_company(tmp_path):
    judge_builders.saveJudgeContext(tmp_path / "context")
    p_before = listFiles(tmp_path)

    p_run = runJudge(tmp_path, "5801", "5802")

    assert [each.code for each in p_run.companies] == ["5801", "5802"]
    for company in p_run.companies:
        assert company.verdict is None
        assert company.failureReasons == ("保存データを開けない",)
    assert listFiles(tmp_path) == p_before


def test_005_SPEC_03_the_run_is_compared_with_the_previous_run(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    p_folder = tmp_path / "judge" / "runs" / "2026-12-01_100000"
    p_folder.mkdir(parents=True)
    p_content = {
        "started_at": "2026-12-01T10:00:00+09:00",
        "rules": {},
        "verdicts": {"5801": "投資対象"},
    }
    (p_folder / "verdicts.json").write_text(json.dumps(p_content), encoding="utf-8")

    p_run = runJudge(tmp_path, "5801")

    [p_change] = p_run.history.changes
    assert (p_change.before, p_change.after) == ("投資対象", "判定できない")
    assert p_change.afterStartedAt == p_run.evaluateRun.startedAt
    assert p_change.afterRules == p_run.evaluateRun.rules.versions


CHAPTERS = [
    "## 1. 総合判定",
    "## 2. 事業のシンプルさと将来性",
    "## 3. 市場シェアと価格決定力",
    "## 4. 経済的な堀",
    "## 5. 競合他社との比較",
    "## 6. 財務の健全性と稼ぐ力",
    "## 7. まとめ",
    "## 8. 買い時の値段",
]
APPENDICES = [
    "## 付記A データ不足の項目と、判定できなくなる項目",
    "## 付記B 使った数字と出どころ",
]
# 文章の欄の名前の先頭と、その文章が出る章。
CHAPTER_OF_FIELD = {
    "overview": "## 1.",
    "filters": "## 1.",
    "business": "## 2.",
    "market": "## 3.",
    "moat": "## 4.",
    "competition": "## 5.",
    "finance": "## 6.",
    "summary": "## 7.",
    "signals": "## 8.",
}


def buildMarkedContent(x_prefix):
    """文章の欄ごとに、欄の名前の入った違う文章を持つ定性評価の中身。"""
    p_content = judge_builders.buildAssessment()
    for name, field in qualitative.FIELDS.items():
        if field.kind == "文章":
            *p_parents, p_key = name.split(".")
            p_target = p_content
            for parent in p_parents:
                p_target = p_target[parent]
            p_target[p_key] = f"{x_prefix}-{name}"
    for p_key in ("strengths", "concerns"):
        p_content["summary"][p_key] = [
            f"{x_prefix}-summary.{p_key}-{number}" for number in (1, 2, 3)
        ]
    return p_content


def listMarkedTexts(x_content):
    """(章, 文章) の組。"""
    p_pairs = []
    for name, field in qualitative.FIELDS.items():
        p_value = qualitative.findValue(x_content, name)
        p_chapter = CHAPTER_OF_FIELD.get(name.split(".")[0])
        if field.kind == "文章":
            p_pairs.append((p_chapter, p_value))
        elif name.startswith("summary."):
            p_pairs.extend((p_chapter, item) for item in p_value)
    return p_pairs


def buildReport(x_dataDir, x_code="5801"):
    p_run = runJudge(x_dataDir, x_code)
    return company_report.buildCompanyReport(p_run, p_run.companies[0])


def listHeadings(x_report):
    return [line for line in x_report.splitlines() if line.startswith("## ")]


def findChapter(x_report, x_start):
    """x_start で始まる見出しの章の文字。見出しが "" なら、章より前。"""
    p_blocks = x_report.split("\n## ")
    if not x_start:
        return p_blocks[0]
    return next(
        f"## {block}" for block in p_blocks[1:] if f"## {block}".startswith(x_start)
    )


def test_005_AC_18_01_the_report_has_the_eight_chapters_with_the_confirmed_texts(
    tmp_path,
):
    savePricedData(tmp_path)
    p_content = buildMarkedContent("確定文")
    # 改行、| 、# のある文章も、書かれた文字のまま。
    p_content["business"]["model"] = "1行目 | 区切り\n## 2行目\n\n4行目\n"
    saveQualitative(tmp_path, "5801", draft=p_content, confirmed=p_content)

    p_report = buildReport(tmp_path)

    assert p_report.startswith("# 架空の5801社（5801）")
    assert listHeadings(p_report) == [*CHAPTERS, *APPENDICES]
    p_heading = findChapter(p_report, "")
    assert "- 分析日：2026-12-27" in p_heading
    assert "- データの年度：" in p_heading
    assert "- 取得元：" in p_heading
    [p_versions] = [
        line for line in p_heading.splitlines() if line.startswith("- ルールの版：")
    ]
    assert "rules-params.yaml " in p_versions
    assert "- 区分：" in p_heading
    assert "仮の結果" not in p_report
    for chapter, text in listMarkedTexts(p_content):
        for line in text.split("\n"):
            assert line in findChapter(p_report, chapter)
    for chapter in CHAPTERS:
        assert "（確定）" in findChapter(p_report, chapter)
    assert "未確定の下書き" not in p_report
    assert "下書きなし" not in p_report
    p_first = findChapter(p_report, "## 1.")
    assert "投資魅力度評価（確定）：A" in p_first
    for mark in ("①", "②", "③"):
        assert f"{mark} " in p_first
    assert "堀の総合評価（確定）：深い" in findChapter(p_report, "## 4.")
    assert "（確定）：ある" in findChapter(p_report, "## 4.")
    assert "（確定）：非該当" in findChapter(p_report, "## 8.")
    assert "### ルールの番号と版" in findChapter(p_report, "## 付記B")


@pytest.mark.parametrize("x_hasData", [True, False])
def test_005_AC_18_02_a_company_without_a_draft_says_so_in_every_chapter(
    tmp_path, x_hasData
):
    if x_hasData:
        savePricedData(tmp_path)
    else:
        saveData(tmp_path, {"5801": SECTOR})

    p_report = buildReport(tmp_path)

    assert listHeadings(p_report) == [*CHAPTERS, *APPENDICES]
    for chapter in CHAPTERS:
        assert "下書きなし" in findChapter(p_report, chapter)
    assert "（確定）" not in p_report
    assert "（未確定の下書き）" not in p_report
    assert "読み取れない" not in findChapter(p_report, "## 2.")
    p_heading = findChapter(p_report, "")
    assert "- 区分：判定できない" in p_heading
    assert "確定待ち" in p_heading
    assert "- 仮の結果：B-310：" in p_heading
    assert "価格の区分" in p_heading


def test_005_AC_18_03_a_rejected_company_has_all_the_chapters(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "C")

    p_report = buildReport(tmp_path)

    assert listHeadings(p_report) == [*CHAPTERS, *APPENDICES]
    p_heading = findChapter(p_report, "")
    assert "- 区分：見送り" in p_heading
    assert "引っかかった項目" in p_heading
    assert "5段階評価：C" in p_heading
    for chapter in CHAPTERS:
        assert "（確定）" in findChapter(p_report, chapter)


def test_005_AC_18_05_an_unconfirmed_draft_is_shown_with_a_mark(tmp_path):
    savePricedData(tmp_path)
    p_content = buildMarkedContent("下書き文")
    saveQualitative(
        tmp_path,
        "5801",
        status="draft",
        confirmed_at="",
        draft=p_content,
        confirmed="",
    )

    p_report = buildReport(tmp_path)

    for chapter, text in listMarkedTexts(p_content):
        assert text in findChapter(p_report, chapter)
    for chapter in CHAPTERS:
        assert "（未確定の下書き）" in findChapter(p_report, chapter)
    assert "（確定）" not in p_report
    assert "確定していない新しい下書きがある" not in p_report


def test_005_AC_15_04_only_the_confirmed_texts_and_one_line_for_a_new_draft(
    tmp_path,
):
    savePricedData(tmp_path)
    p_confirmed = buildMarkedContent("確定文")
    saveQualitative(tmp_path, "5801", draft=p_confirmed, confirmed=p_confirmed)
    remakeDraft(tmp_path, "5801", buildMarkedContent("新しい下書き文"))

    p_report = buildReport(tmp_path)

    assert p_report.count("確定していない新しい下書きがある") == 1
    assert "確定していない新しい下書きがある" in findChapter(p_report, "")
    assert "確定文-business.model" in p_report
    assert "新しい下書き文" not in p_report
    assert "（未確定の下書き）" not in findChapter(p_report, "## 2.")


def test_005_AC_08_01_a_confirmed_estimate_is_shown_with_its_source(tmp_path):
    savePricedData(tmp_path)
    p_content = judge_builders.buildAssessment()
    p_content["market"]["estimates"] = [
        judge_builders.buildEstimate("市場シェア", "3割", "https://example.com/share"),
        judge_builders.buildEstimate("順位", "調べたが出典が見つからない", ""),
        judge_builders.buildEstimate("市場の大きさ", "1兆円", "架空の業界資料"),
    ]
    remakeDraft(tmp_path, "5801", p_content)
    confirmDraft(tmp_path, "5801")

    p_chapter = findChapter(buildReport(tmp_path), "## 3.")

    assert (
        "市場シェア（確定）：3割（推定、出典：https://example.com/share）" in p_chapter
    )
    assert "市場の大きさ（確定）：1兆円（推定、出典：架空の業界資料）" in p_chapter
    p_lines = p_chapter.splitlines()
    assert "- 順位（確定）：調べたが出典が見つからない" in p_lines


def test_005_AC_18_06_the_price_column_shows_the_zone_without_a_symbol(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    p_tentative = runJudge(tmp_path, "5801").companies[0].evaluation.valuation.tentative
    saveClose(tmp_path, "5801", int(p_tentative.value))
    assert runJudge(tmp_path, "5801").companies[0].evaluation.valuation.zone == "買い"

    p_chapter = findChapter(buildReport(tmp_path), "## 1.")

    [p_line] = [line for line in p_chapter.splitlines() if "④ 割安な価格" in line]
    assert p_line.startswith("- ④ 割安な価格：買い（株価：")
    assert "適正価格：" in p_line
    assert "打診買い価格：" in p_line
    assert not set("◎○△×") & set(p_line)


def test_005_SPEC_16_the_report_marks_a_newer_period_with_both_dates(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveQualitative(tmp_path, "5801", confirmed_period_end="2025-03-31")

    p_heading = findChapter(buildReport(tmp_path), "")

    assert "確定の後に新しい決算がある" in p_heading
    assert "2025-03-31" in p_heading
    assert "2026-03-31" in p_heading


def test_005_SPEC_25_an_unreadable_assessment_is_not_shown_as_no_draft(tmp_path):
    savePricedData(tmp_path)
    judge_builders.saveYaml(
        judge_builders.getQualitativePath(tmp_path, "5801"), "rating: ["
    )

    p_report = buildReport(tmp_path)

    assert listHeadings(p_report) == [*CHAPTERS, *APPENDICES]
    for chapter in CHAPTERS:
        assert "読み取れない" in findChapter(p_report, chapter)
    assert "下書きなし" not in p_report
    assert "5801.yaml: 読めない" in findChapter(p_report, "")
    assert "株価：" in findChapter(p_report, "## 1.")


def test_005_SPEC_25_broken_parts_of_a_draft_are_shown_as_no_draft(tmp_path):
    savePricedData(tmp_path)
    p_content = judge_builders.buildAssessment()
    del p_content["business"]
    p_content["moat"] = "書きかけ"
    p_content["summary"] = {"strengths": "書きかけ", "concerns": []}
    p_content["market"]["estimates"] = [
        "書きかけ",
        judge_builders.buildEstimate("順位", "出典のない順位", ""),
    ]
    saveQualitative(tmp_path, "5801", draft=p_content, confirmed="")

    p_report = buildReport(tmp_path)

    for chapter in ("## 2.", "## 3.", "## 4.", "## 7."):
        assert "下書きなし" in findChapter(p_report, chapter)
    # 出典のない値は載せない。
    assert "出典のない順位" not in p_report
    assert "書きかけ" not in p_report
