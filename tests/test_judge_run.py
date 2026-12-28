"""005: `judge run` の分析の流れ（`service.runJudge`）と、命令と結果のフォルダ。"""

import ast
import json
import socket
import time
from contextlib import closing
from datetime import date, datetime
from decimal import Decimal
from pathlib import Path
from types import SimpleNamespace

import pytest
from conftest import FakeClock

from assethub import config, db
from assethub.evaluate import markdown, overview_report
from assethub.judge import (
    cli,
    company_report,
    criteria,
    drafting,
    fetching,
    history,
    material_store,
    qualitative,
    sectors,
    service,
    summary_report,
    verdict,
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
    assert "B-703 資本配分と開示：該当しない" in findChapter(p_report, "## 8.")
    assert "（確定）" in findChapter(p_report, "## 8.")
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


def buildLongTexts(x_ending):
    """文章の欄の全部が x_ending で終わる定性評価の中身。合図は該当で2行の根拠。"""
    p_content = buildMarkedContent("文")
    p_content["rating"] = "C"
    for signalId in ("B-703", "B-707"):
        p_content["signals"][signalId] = {
            "applies": "該当",
            "basis": f"{signalId}の1行目\n{signalId}の2行目。",
        }
    for name, field in qualitative.FIELDS.items():
        if field.kind == "文章":
            *p_parents, p_key = name.split(".")
            p_target = p_content
            for parent in p_parents:
                p_target = p_target[parent]
            p_target[p_key] += x_ending
    for p_key in ("strengths", "concerns"):
        p_content["summary"][p_key] = [
            f"{item}{x_ending}" for item in p_content["summary"][p_key]
        ]
    for estimate in p_content["market"]["estimates"]:
        estimate["value"] += x_ending
        estimate["source"] += x_ending
    return p_content


def buildTextDocuments(x_dataDir, x_ending, x_isConfirmed):
    """同じ業種の2社の (会社のレポート, 全体の一覧)。ファイルは実際の形で書く。"""
    p_content = buildLongTexts(x_ending)
    for code in ("5801", "5802"):
        p_file = judge_builders.buildQualitative(code, draft=p_content)
        p_file["confirmed"] = p_content if x_isConfirmed else ""
        qualitative.writeFile(
            judge_builders.getQualitativePath(x_dataDir, code), p_file
        )
    p_run = runJudge(x_dataDir, "5801", "5802")
    p_report = company_report.buildCompanyReport(p_run, p_run.companies[0])
    return p_report, summary_report.buildSummary(p_run)


@pytest.mark.parametrize(
    ("x_isConfirmed", "x_mark"),
    [(True, "（確定）"), (False, "（未確定の下書き）")],
)
def test_005_AC_18_04_005_SPEC_25_a_trailing_newline_of_a_text_adds_no_line(
    tmp_path, x_isConfirmed, x_mark
):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR})
    p_expected = buildTextDocuments(tmp_path, "", x_isConfirmed)

    p_report, p_summary = buildTextDocuments(tmp_path, "\n", x_isConfirmed)

    p_path = judge_builders.getQualitativePath(tmp_path, "5801")
    assert "basis: |\n" in p_path.read_text(encoding="utf-8")
    p_lines = p_report.splitlines()
    for signalId, label in (("B-703", "資本配分と開示"), ("B-707", "増資と借り換え")):
        p_start = p_lines.index(f"  - {signalId} {label}：該当（{signalId}の1行目")
        assert p_lines[p_start + 1] == f"    {signalId}の2行目。）{x_mark}"
    assert (p_report, p_summary) == p_expected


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


ALPHA = judge_builders.buildCompanyMember("Alpha")
BETA = judge_builders.buildCompanyMember("Beta")
GAMMA = judge_builders.buildCompanyMember("Gamma")
SEGMENT_LABELS = {ALPHA: "甲事業", BETA: "乙事業", GAMMA: "丙事業"}
PROFIT_NAME = "セグメント利益"
SINGLE = "jpcrp_cor:DescriptionOfFactThatCompanysBusinessComprisesSingleSegment"


def buildSales(x_member, x_value):
    return judge_builders.buildSegmentFact(judge_builders.SALES, x_value, x_member)


def buildProfit(x_member, x_value):
    return judge_builders.buildSegmentFact(
        "jppfs_cor:OperatingIncome", x_value, x_member, PROFIT_NAME
    )


def saveSegments(x_dataDir, x_year, x_facts):
    p_built = judge_builders.buildSegmentFiling(x_facts, SEGMENT_LABELS)
    judge_builders.saveMaterial(x_dataDir, "5801", x_year, p_built)


def saveNumbers(x_dataDir, x_year, x_facts):
    p_built = judge_builders.buildNumberFiling(x_facts)
    judge_builders.saveMaterial(x_dataDir, "5801", x_year, p_built)


def listChapterLines(x_dataDir, x_start):
    return findChapter(buildReport(x_dataDir), x_start).splitlines()


def test_005_AC_05_01_the_business_table_shows_the_composition(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    for year in (2025, 2026):
        saveSegments(
            tmp_path,
            year,
            [
                buildSales(ALPHA, 60_000_000_000),
                buildSales(BETA, 40_000_000_000),
                buildProfit(ALPHA, 6_000_000_000),
                buildProfit(BETA, -500_000_000),
            ],
        )

    p_lines = listChapterLines(tmp_path, "## 2.")

    for line in (
        "| 事業 | 数字 | 2025-03-31 | 2026-03-31 |",
        "| 甲事業 | 外部の顧客への売上高 | 60,000百万円 | 60,000百万円 |",
        "| 甲事業 | 利益（セグメント利益） | 6,000百万円 | 6,000百万円 |",
        "| 甲事業 | 利益率 | 10.0％ | 10.0％ |",
        "| 甲事業 | 構成比 | 60.0％ | 60.0％ |",
        "| 乙事業 | 利益（セグメント利益） | -500百万円 | -500百万円 |",
        "| 乙事業 | 利益率 | -1.3％ | -1.3％ |",
        "| 乙事業 | 構成比 | 40.0％ | 40.0％ |",
    ):
        assert line in p_lines


def test_005_AC_05_02_a_missing_value_is_shown_as_not_enough_data(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveSegments(
        tmp_path,
        2025,
        [
            buildSales(ALPHA, 600_000_000),
            buildSales(BETA, None),
            buildProfit(ALPHA, 60_000_000),
            buildProfit(BETA, 5_000_000),
        ],
    )
    saveSegments(
        tmp_path,
        2026,
        [
            buildSales(ALPHA, 600_000_000),
            buildSales(BETA, 0),
            buildProfit(ALPHA, None),
            buildProfit(BETA, 5_000_000),
        ],
    )

    p_lines = listChapterLines(tmp_path, "## 2.")

    # 2025年は乙の売上がなく、2026年は甲の利益がなく、乙の売上が0。
    p_noSales = "データ不足（書類に売上の値がない）"
    p_noProfit = "データ不足（書類に利益の値がない）"
    p_noMargin = "データ不足（売上か利益の値がない）"
    p_noTotal = "データ不足（売上か合計に値がない）"
    for line in (
        f"| 甲事業 | 利益（セグメント利益） | 60百万円 | {p_noProfit} |",
        f"| 甲事業 | 利益率 | 10.0％ | {p_noMargin} |",
        f"| 甲事業 | 構成比 | {p_noTotal} | 100.0％ |",
        f"| 乙事業 | 外部の顧客への売上高 | {p_noSales} | 0百万円 |",
        f"| 乙事業 | 利益率 | {p_noMargin} | 計算できない |",
        f"| 乙事業 | 構成比 | {p_noTotal} | 0.0％ |",
    ):
        assert line in p_lines


def test_005_SPEC_06_a_renamed_business_gets_its_own_row(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveSegments(tmp_path, 2024, [judge_builders.buildSegmentFact(SINGLE, "単一。")])
    saveSegments(tmp_path, 2025, [buildSales(GAMMA, 100_000_000)])
    saveSegments(tmp_path, 2026, [buildSales(ALPHA, 200_000_000)])
    # 事業の区分の有無を確かめられない年度。
    saveSegments(tmp_path, 2023, [])

    p_lines = listChapterLines(tmp_path, "## 2.")

    p_absent = "データ不足（この年度の書類にこの事業がない）"
    p_unknown = (
        "データ不足（書類から取り出せない（データ不足："
        "事業ごとの外部の顧客への売上高も、単一の事業の記載もない））"
    )
    for name, newest, previous in (
        ("甲事業", "200百万円", p_absent),
        ("丙事業", p_absent, "100百万円"),
    ):
        assert (
            f"| {name} | 外部の顧客への売上高 | {p_unknown} | 単一の事業 |"
            f" {previous} | {newest} |"
        ) in p_lines


def test_005_AC_05_03_a_single_business_company_says_so(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveSegments(tmp_path, 2026, [judge_builders.buildSegmentFact(SINGLE, "単一。")])

    p_run = runJudge(tmp_path, "5801")
    p_report = company_report.buildCompanyReport(p_run, p_run.companies[0])

    assert p_run.companies[0].failureReasons == ()
    p_chapter = findChapter(p_report, "## 2.")
    assert "- 2026-03-31：単一の事業" in p_chapter.splitlines()
    assert "データ不足" not in p_chapter


def test_005_AC_05_04_the_table_has_other_and_no_adjustments(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveSegments(
        tmp_path,
        2026,
        [
            buildSales(ALPHA, 600_000_000),
            buildSales(judge_builders.OTHER_MEMBER, 400_000_000),
            buildSales("jpcrp_cor:ReconcilingItemsMember", 999_000_000),
        ],
    )

    p_chapter = findChapter(buildReport(tmp_path), "## 2.")

    p_lines = p_chapter.splitlines()
    assert "| その他 | 外部の顧客への売上高 | 400百万円 |" in p_lines
    assert "| 甲事業 | 構成比 | 60.0％ |" in p_lines
    assert "999" not in p_chapter


@pytest.mark.parametrize("x_chapter", ["## 2.", "## 6."])
def test_005_SPEC_07_without_materials_the_tables_give_the_fetch_command(
    tmp_path, x_chapter
):
    saveData(tmp_path, {"5801": SECTOR})

    p_chapter = findChapter(buildReport(tmp_path), x_chapter)

    assert "データ不足（材料を取得していない）" in p_chapter
    assert "python -m assethub judge fetch 5801" in p_chapter


def test_005_AC_09_02_the_tables_use_the_saved_figures_not_the_texts(tmp_path):
    savePricedData(tmp_path)
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        judge_builders.savePricedCompany(p_conn, "5802", SECTOR)
    p_content = judge_builders.buildAssessment()
    p_content["finance"]["comment"] = "ROE は 99.9％。"
    saveQualitative(tmp_path, "5801", draft=p_content, confirmed=p_content)

    p_run = runJudge(tmp_path, "5801", "5802")
    p_report = company_report.buildCompanyReport(p_run, p_run.companies[0])

    p_chapter = findChapter(p_report, "## 6.")
    assert "ROE は 99.9％。" in p_chapter
    [p_row] = [line for line in p_chapter.splitlines() if line.startswith("| ROE | 1")]
    assert "10.0％" in p_row
    assert "99.9" not in p_row
    assert "### 28項目の判定" in p_chapter
    assert "- B-310（合格ライン）：" in p_chapter
    p_peers = [
        line
        for line in findChapter(p_report, "## 5.").splitlines()
        if line.startswith("| 架空の")
    ]
    assert len(p_peers) == 2
    assert all("| 10.0％ |" in line for line in p_peers)


def test_005_SPEC_25_the_competitor_table_has_each_companys_texts(tmp_path):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR, "8035": OTHER_SECTOR})
    saveQualitative(tmp_path, "5801")

    p_run = runJudge(tmp_path, "5801", "5802", "8035")
    p_report = company_report.buildCompanyReport(p_run, p_run.companies[0])

    p_lines = findChapter(p_report, "## 5.").splitlines()
    assert (
        "| 社名 | 決算期 | 粗利率 | 営業利益率 | ROE | 主力領域・シェア | 競争優位性 |"
    ) in p_lines
    [p_own, p_peer] = [line for line in p_lines if line.startswith("| 架空の")]
    assert p_own.startswith("| 架空の5801社 | 2026-03-31 |")
    assert p_own.endswith("| 架空の領域（確定） | 架空の優位性（確定） |")
    assert p_peer.startswith("| 架空の5802社 |")
    assert p_peer.endswith("| 下書きなし | 下書きなし |")
    # 表があるので、自社の文章は表の列だけに出る。
    assert not [line for line in p_lines if line.startswith("- ")]


def test_005_SPEC_25_without_a_peer_the_own_texts_stay_with_the_notice(tmp_path):
    saveData(tmp_path, {"5801": SECTOR, "8035": OTHER_SECTOR})
    saveQualitative(tmp_path, "5801")

    p_run = runJudge(tmp_path, "5801", "8035")
    p_report = company_report.buildCompanyReport(p_run, p_run.companies[0])

    p_chapter = findChapter(p_report, "## 5.")
    assert "該当なし（同じ業種の指定がない）" in p_chapter
    assert "架空の領域" in p_chapter
    assert "架空の優位性" in p_chapter


def buildOfficerFacts(x_amount, x_shares, x_holder, x_ratio):
    return [
        *judge_builders.buildPayFacts("Directors", x_amount, 5, "取締役"),
        judge_builders.buildHolding(judge_builders.OFFICER_HOLDING, x_shares),
        judge_builders.buildHolding(judge_builders.OFFICER_HOLDING, x_shares, "A"),
        *judge_builders.buildHolderFacts(1, x_holder, x_ratio),
    ]


def test_005_AC_31_01_the_officer_tables_show_the_values_of_the_filing(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveNumbers(
        tmp_path,
        2026,
        buildOfficerFacts(250_000_000, 12_000, "架空信託銀行", "0.1234"),
    )

    p_lines = listChapterLines(tmp_path, "## 6.")

    for line in (
        "| 役員の区分 | 報酬の総額 | 人数 |",
        "| 取締役 | 250百万円 | 5 |",
        "| 役員の区分 | 持株数の合計 |",
        "| 役員 | 12,000株 |",
        "| 大株主 | 持株比率 |",
        "| 架空信託銀行 | 12.34％ |",
    ):
        assert line in p_lines
    assert p_lines.count("- 決算期：2026-03-31、書類 ID：S2026") == 3


@pytest.mark.parametrize(
    ("x_ratio", "x_text"),
    [("0.1", "10.00％"), ("0.0505", "5.05％"), ("0.123450", "12.35％")],
)
def test_005_AC_31_01_a_holding_ratio_has_two_decimal_places(tmp_path, x_ratio, x_text):
    saveData(tmp_path, {"5801": SECTOR})
    saveNumbers(
        tmp_path,
        2026,
        [*judge_builders.buildHolderFacts(1, "架空信託銀行", x_ratio)],
    )

    p_lines = listChapterLines(tmp_path, "## 6.")

    assert f"| 架空信託銀行 | {x_text} |" in p_lines


def test_005_AC_31_02_a_value_that_cannot_be_taken_is_not_zero(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveNumbers(
        tmp_path,
        2026,
        [
            judge_builders.buildHolding(judge_builders.OFFICER_HOLDING, None),
            *judge_builders.buildHolderFacts(1, "架空信託銀行", None),
        ],
    )

    p_lines = listChapterLines(tmp_path, "## 6.")

    p_start = p_lines.index("### 役員の報酬")
    assert (
        "- データ不足（書類から取り出せない（該当の要素がない））"
        in p_lines[p_start : p_lines.index("### 役員の持株数")]
    )
    assert "| 役員 | データ不足（書類に値がない） |" in p_lines
    assert "| 架空信託銀行 | データ不足（書類に値がない） |" in p_lines


def test_005_AC_31_03_only_the_latest_filing_is_shown(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveNumbers(
        tmp_path, 2025, buildOfficerFacts(999_000_000, 777, "前の年の株主", "0.5")
    )
    # 直近の年には報酬の数字がない。前の年で代えない。
    saveNumbers(
        tmp_path,
        2026,
        [*judge_builders.buildHolderFacts(1, "直近の株主", "0.1")],
    )

    p_chapter = findChapter(buildReport(tmp_path), "## 6.")

    assert "直近の株主" in p_chapter
    assert "前の年の株主" not in p_chapter
    assert "999百万円" not in p_chapter
    assert "777株" not in p_chapter
    assert "S2025" not in p_chapter


@pytest.mark.parametrize(
    ("x_total", "x_row"),
    [
        (8_000, "| 役員 | 8,000株 |"),
        (12_000, "| 役員 | 12,000株 |"),
        (
            7_999,
            "| 役員 | 7,999株（個人の合計と合わない、個人の合計：10,000株） |",
        ),
        (
            12_001,
            "| 役員 | 12,001株（個人の合計と合わない、個人の合計：10,000株） |",
        ),
    ],
)
def test_005_SPEC_07_a_total_far_from_the_persons_is_marked(tmp_path, x_total, x_row):
    saveData(tmp_path, {"5801": SECTOR})
    # 個人の合計は10,000株、人数は2人。印の線は差が2,000株を超えるとき。
    saveNumbers(
        tmp_path,
        2026,
        [
            judge_builders.buildHolding(judge_builders.OFFICER_HOLDING, x_total),
            judge_builders.buildHolding(judge_builders.OFFICER_HOLDING, 9_000, "A"),
            judge_builders.buildHolding(judge_builders.OFFICER_HOLDING, 1_000, "B"),
        ],
    )

    assert x_row in listChapterLines(tmp_path, "## 6.")


SIGNAL_IDS = ("B-703", "B-704", "B-705", "B-706", "B-707")


def runReport(x_dataDir, x_code="5801"):
    """(分析した会社, レポート)。"""
    p_run = runJudge(x_dataDir, x_code)
    p_company = p_run.companies[0]
    return p_company, company_report.buildCompanyReport(p_run, p_company)


def listSignalLines(x_report):
    """項目8の合図の行。{番号: 行の並び}。"""
    p_lines = findChapter(x_report, "## 8.").splitlines()
    return {
        ruleId: [line for line in p_lines if line.startswith(f"  - {ruleId} ")]
        for ruleId in SIGNAL_IDS
    }


def saveSafetyRule(x_dataDir, x_text="架空の安全域の目安の文"):
    p_path = x_dataDir / "context" / "buffett-analysis.md"
    p_text = p_path.read_text(encoding="utf-8")
    p_row = f"\n\n| B-507 | 確認 | {x_text} |\n"
    p_path.write_text(p_text + p_row, encoding="utf-8")


def test_005_AC_19_01_item_1_counts_the_criteria_and_item_8_has_the_signals(
    tmp_path,
):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")

    p_company, p_report = runReport(tmp_path)

    p_lines = findChapter(p_report, "## 1.").splitlines()
    assert f"- 買収基準：{criteria.countMet(p_company.criteria)}/6 該当" in p_lines
    for finding in p_company.criteria:
        p_head = f"  - {finding.ruleId} {finding.label}："
        p_shown = [line for line in p_lines if line.startswith(p_head)]
        if finding.status == "該当":
            assert p_shown == []
        else:
            assert p_shown == [f"{p_head}{finding.status}（{finding.basis}）"]
    p_signals = listSignalLines(p_report)
    for finding in p_company.signals:
        [p_line] = p_signals[finding.ruleId]
        assert f"{finding.label}：{finding.status}（{finding.basis}）" in p_line
    p_chapter = findChapter(p_report, "## 8.")
    assert "- 打診買い価格：" in p_chapter
    assert "005 で扱う" not in p_report
    # B-703 と B-707 は、合図として1回だけ出る。
    assert p_chapter.count("B-703") == 1
    assert p_chapter.count("B-707") == 1


def test_005_AC_19_02_a_signal_without_figures_is_not_enough_data(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})

    _, p_report = runReport(tmp_path)

    [p_line] = listSignalLines(p_report)["B-705"]
    assert p_line.startswith("  - B-705 利益剰余金：データ不足（")
    assert "該当なし" not in p_line


def test_005_AC_19_03_unmet_criteria_and_signals_do_not_change_the_verdict(
    tmp_path,
):
    # 落ち込みの線を0にして、横ばいの営業利益を「減った」にする。
    judge_builders.saveJudgeContext(
        tmp_path / "context",
        {"B-450": "{income_drop: 0.0}"},
        {"B-310": "{pass_rate: 0.01, min_judged: 1}"},
    )
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        judge_builders.savePricedCompany(
            p_conn, "5801", SECTOR, {"operating_income": 150_000}
        )
    p_content = buildContent("A")
    p_content["signals"]["B-703"] = {
        "applies": "該当",
        "basis": "架空の根拠\n## 架空の2行目",
    }
    saveQualitative(tmp_path, "5801", draft=p_content, confirmed=p_content)

    p_company, p_report = runReport(tmp_path)

    assert p_company.verdict.kind == "投資対象"
    p_heading = findChapter(p_report, "")
    assert "- 区分：投資対象" in p_heading
    assert "  - 買収基準 #2 安定した収益力：該当しない（" in p_heading
    assert "  - 決算の合図 B-703 資本配分と開示：該当（架空の根拠" in p_heading
    assert "  - #2 安定した収益力：該当しない（" in findChapter(p_report, "## 1.")
    [p_line] = listSignalLines(p_report)["B-703"]
    assert p_line == "  - B-703 資本配分と開示：該当（架空の根拠"
    assert "    ## 架空の2行目）（確定）" in findChapter(p_report, "## 8.")
    # 根拠の2行目は、章の見出しにしない。
    assert listHeadings(p_report) == [*CHAPTERS, *APPENDICES]


def test_005_AC_22_01_two_companies_of_a_sector_show_their_standing(tmp_path):
    # ROE は 10% と 20%。
    savePricedData(tmp_path)
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        judge_builders.savePricedCompany(
            p_conn, "5802", SECTOR, {"net_income": 200_000}
        )

    p_run = runJudge(tmp_path, "5801", "5802")

    for company in p_run.companies:
        p_report = company_report.buildCompanyReport(p_run, company)
        p_heading = findChapter(p_report, "")
        assert "- 区分の理由：" in p_heading
        assert "- 他社より優れている点：" in p_heading
        assert "- 劣っている点：" in p_heading
        p_standing = verdict.describeStanding(
            company.code, p_run.evaluateRun.comparisons
        )
        p_items = [*p_standing.strengths, *p_standing.concerns]
        assert p_items
        for item in p_items:
            p_value = markdown.formatFigure(item.value, item.unit)
            p_median = markdown.formatFigure(item.median, item.unit)
            p_difference = markdown.formatDifference(item.difference, item.unit)
            assert (
                f"  - {item.label}：{p_value}（順位：{item.rank}位、"
                f"中央値：{p_median}、中央値との差：{p_difference}）"
            ) in p_heading.splitlines()


def test_005_AC_22_02_a_company_without_peers_has_nothing_to_compare(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})

    p_heading = findChapter(buildReport(tmp_path), "")

    p_lines = p_heading.splitlines()
    assert "- 他社より優れている点：比べる相手がない" in p_lines
    assert "- 劣っている点：比べる相手がない" in p_lines
    assert "- 区分の理由：" in p_lines


def test_005_AC_29_01_the_safety_margin_guide_does_not_change_the_prices(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    p_before, p_without = runReport(tmp_path)

    saveSafetyRule(tmp_path)
    p_company, p_report = runReport(tmp_path)

    p_lines = findChapter(p_report, "## 8.").splitlines()
    assert "- 安全域の調整の目安（B-507）：架空の安全域の目安の文" in p_lines
    assert "  - フィルター②（確定）：○" in p_lines
    assert "  - 堀の深さ（確定）：深い" in p_lines
    assert listFinance(p_company) == listFinance(p_before)
    assert p_company.verdict == p_before.verdict
    for label in ("- 打診買い価格：", "- 本命価格："):
        [p_old] = [line for line in p_without.splitlines() if line.startswith(label)]
        assert p_old in p_lines


def test_005_AC_29_02_an_unconfirmed_moat_is_not_used(tmp_path):
    savePricedData(tmp_path)
    saveSafetyRule(tmp_path)
    saveQualitative(tmp_path, "5801", status="draft", confirmed="")

    _, p_report = runReport(tmp_path)

    p_lines = findChapter(p_report, "## 8.").splitlines()
    assert "- 安全域の調整の目安（B-507）：架空の安全域の目安の文" in p_lines
    assert "  - フィルター②：確定待ち" in p_lines
    assert "  - 堀の深さ：確定待ち" in p_lines


def test_005_SPEC_24_without_the_B_507_row_the_guide_is_unreadable(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")

    _, p_report = runReport(tmp_path)

    p_line = (
        "- 安全域の調整の目安："
        "ルールを読み取れない（context/buffett-analysis.md、B-507）"
    )
    assert p_line in findChapter(p_report, "## 8.").splitlines()


def test_005_SPEC_25_an_unreadable_assessment_is_not_shown_as_waiting(tmp_path):
    savePricedData(tmp_path)
    judge_builders.saveYaml(
        judge_builders.getQualitativePath(tmp_path, "5801"), "rating: ["
    )

    _, p_report = runReport(tmp_path)

    p_first = findChapter(p_report, "## 1.").splitlines()
    for head in ("#4 経営陣", "#5 シンプルな事業"):
        assert f"  - {head}：読み取れない（定性評価ファイルを読めない）" in p_first
    p_signals = listSignalLines(p_report)
    for ruleId in ("B-703", "B-707"):
        [p_line] = p_signals[ruleId]
        assert "：読み取れない（定性評価ファイルを読めない）" in p_line
    p_chapter = findChapter(p_report, "## 8.")
    assert "  - フィルター②：読み取れない" in p_chapter.splitlines()
    assert "確定待ち" not in p_chapter


SUMMARY_HEADER = (
    "| 証券コード | 社名 | 業種 | 区分 | 5段階評価 | 仮の結果 | 株価 | 打診買い価格 |"
    " 割安度 | 印 | 失敗の理由 |"
)
NO_TARGETS = "このセクターに投資対象なし"


def buildSummaryText(x_dataDir, *x_codes):
    return summary_report.buildSummary(runJudge(x_dataDir, *x_codes))


def listSummaryCells(x_summary, x_code):
    """会社の表の、x_code の行の欄。{列の名前: 文字}。"""
    p_lines = findChapter(x_summary, "## 会社の一覧").splitlines()
    [p_line] = [line for line in p_lines if line.startswith(f"| {x_code} |")]
    p_names, p_cells = (
        line.removeprefix("| ").removesuffix(" |").split(" | ")
        for line in (SUMMARY_HEADER, p_line)
    )
    return dict(zip(p_names, p_cells, strict=True))


def saveVerdicts(x_dataDir, x_folder, x_text):
    p_folder = x_dataDir / "judge" / "runs" / x_folder
    p_folder.mkdir(parents=True)
    (p_folder / "verdicts.json").write_text(x_text, encoding="utf-8")


def test_005_SPEC_29_the_summary_has_the_counts_the_table_and_the_appendix(tmp_path):
    savePricedData(tmp_path)
    saveSafetyRule(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    p_company = runJudge(tmp_path, "5801").companies[0]
    p_close = int(p_company.evaluation.valuation.tentative.value) - 1
    saveClose(tmp_path, "5801", p_close)

    p_summary = buildSummaryText(tmp_path, "5801")

    assert p_summary.startswith("# 全体の一覧\n")
    p_heading = findChapter(p_summary, "").splitlines()
    for line in (
        "- 実行日時：2026-12-27T10:30:15+09:00",
        "- 指定した証券コード：5801",
        "- 成功1件",
        "- 失敗0件",
        "- 読み取りの問題0件",
    ):
        assert line in p_heading
    assert listHeadings(p_summary) == [
        "## 会社の一覧",
        "## 業種ごとの「投資対象」",
        "## 区分の変化",
        "## 取得の命令",
        "## ルールの版と読み取りの問題",
        "## 付記 rules-params.yaml の全文",
    ]
    assert SUMMARY_HEADER in p_summary.splitlines()
    p_cells = listSummaryCells(p_summary, "5801")
    p_valuation = runJudge(tmp_path, "5801").companies[0].evaluation.valuation
    assert p_cells["社名"] == "架空の5801社"
    assert p_cells["業種"] == SECTOR
    assert (p_cells["区分"], p_cells["5段階評価"]) == ("投資対象", "A")
    assert p_cells["仮の結果"] == "-"
    assert p_cells["株価"] == f"{p_close:,}円"
    p_tentative = markdown.formatFigure(p_valuation.tentative, "1株の価値")
    assert p_cells["打診買い価格"].startswith(p_tentative)
    assert "％" in p_cells["割安度"]
    assert (p_cells["印"], p_cells["失敗の理由"]) == ("-", "-")
    p_chapter = findChapter(p_summary, "## ルールの版").splitlines()
    assert any(line.startswith("- ルールの版：") for line in p_chapter)
    assert "- 読み取りの問題なし" in p_chapter
    assert findChapter(p_summary, "## 取得の命令").splitlines()[-1] == "なし"
    p_text = (tmp_path / "context" / "rules-params.yaml").read_text(encoding="utf-8")
    assert f"```yaml\n{p_text.rstrip()}\n```" in findChapter(p_summary, "## 付記")


def test_005_AC_17_01_the_summary_marks_a_newer_period_with_both_dates(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveQualitative(tmp_path, "5801", confirmed_period_end="2025-03-31")

    p_cells = listSummaryCells(buildSummaryText(tmp_path, "5801"), "5801")

    assert (p_cells["区分"], p_cells["5段階評価"]) == ("見送り", "B")
    assert p_cells["印"] == (
        "確定の後に新しい決算がある（確定したときの決算期：2025-03-31、"
        "保存した直近の決算期：2026-03-31）、確定していない新しい下書きがある"
    )


def test_005_AC_23_01_targets_are_ordered_by_discount_with_their_ratings(tmp_path):
    p_priceRule = evaluate_builders.buildPriceRule().replace(
        "tentative_ratio: 0.75", "tentative_ratio: 0.9"
    )
    judge_builders.saveJudgeContext(
        tmp_path / "context",
        x_evaluateChanges={
            "B-310": "{pass_rate: 0.01, min_judged: 1}",
            "B-501": p_priceRule,
        },
    )
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        for code in ("5801", "5802"):
            judge_builders.savePricedCompany(p_conn, code, SECTOR)
    saveConfirmed(tmp_path, "5801", "S")
    saveConfirmed(tmp_path, "5802", "A")
    p_fair = runJudge(tmp_path, "5801").companies[0].evaluation.valuation.fair.value
    saveClose(tmp_path, "5801", round(p_fair * Decimal("0.8")))
    saveClose(tmp_path, "5802", round(p_fair * Decimal("0.6")))

    p_summary = buildSummaryText(tmp_path, "5801", "5802")

    p_lines = findChapter(p_summary, "## 業種ごとの").splitlines()
    assert p_lines[p_lines.index(f"### {SECTOR}") :] == [
        f"### {SECTOR}",
        "",
        "1. 架空の5802社（5802）：5段階評価 A、割安度 40.0％（5年で計算）",
        "2. 架空の5801社（5801）：5段階評価 S、割安度 20.0％（5年で計算）",
    ]
    assert listSummaryCells(p_summary, "5801")["割安度"] == "20.0％（5年で計算）"
    assert NO_TARGETS not in p_summary


def test_005_AC_23_02_a_sector_of_rejected_companies_has_no_targets(tmp_path):
    p_codes = ("5801", "5802", "5803")
    saveData(tmp_path, dict.fromkeys(p_codes, SECTOR))
    for code in p_codes:
        saveConfirmed(tmp_path, code, "C")

    p_summary = buildSummaryText(tmp_path, *p_codes)

    p_lines = findChapter(p_summary, "## 業種ごとの").splitlines()
    assert f"{NO_TARGETS}（{SECTOR}）" in p_lines


def test_005_SPEC_28_a_waiting_sector_is_not_said_to_have_no_targets(tmp_path):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR})
    saveConfirmed(tmp_path, "5801", "C")

    p_summary = buildSummaryText(tmp_path, "5801", "5802")

    assert NO_TARGETS not in p_summary
    assert "## 業種ごとの「投資対象」" not in listHeadings(p_summary)


def test_005_AC_25_02_without_a_previous_result_the_summary_says_so(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})

    p_summary = buildSummaryText(tmp_path, "5801")

    p_lines = findChapter(p_summary, "## 区分の変化").splitlines()
    assert p_lines[2:] == ["比べる前の結果がない"]


def test_005_AC_25_03_unchanged_verdicts_are_said_to_be_unchanged(tmp_path):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR})
    p_first = runJudge(tmp_path, "5801", "5802")
    saveVerdicts(
        tmp_path,
        "2026-12-01_100000",
        history.buildVerdictsFile(
            p_first.evaluateRun.startedAt,
            p_first.evaluateRun.rules.versions,
            p_first.companies,
        ),
    )

    p_summary = buildSummaryText(tmp_path, "5801", "5802")

    p_lines = findChapter(p_summary, "## 区分の変化").splitlines()
    assert p_lines[2:] == ["区分が変わった会社なし"]


def test_005_SPEC_30_changes_new_skipped_and_unreadable_results_are_listed(tmp_path):
    saveData(tmp_path, {"5801": SECTOR, "5802": SECTOR})
    p_content = {
        "started_at": "2026-12-01T10:00:00+09:00",
        "rules": {"rules-params.yaml": "1", "buffett-analysis.md": None},
        "verdicts": {"5801": "投資対象"},
    }
    saveVerdicts(tmp_path, "2026-12-01_100000", json.dumps(p_content))
    saveVerdicts(tmp_path, "2026-12-02_100000", "{")

    p_summary = buildSummaryText(tmp_path, "5801", "5802", "9999")

    p_lines = findChapter(p_summary, "## 区分の変化").splitlines()
    [p_change] = [line for line in p_lines if line.startswith("| 5801 |")]
    assert p_change.startswith(
        "| 5801 | 架空の5801社 | 投資対象 | 判定できない |"
        " 2026-12-01T10:00:00+09:00 | 2026-12-27T10:30:15+09:00 |"
        " rules-params.yaml 1、buffett-analysis.md 版を読み取れない |"
    )
    assert "rules-comparison.md " in p_change
    assert "- 架空の5802社（5802）：前の結果がない" in p_lines
    assert "- 9999：比べない（一覧にない）" in p_lines
    assert (
        "- 読めない前の結果：2026-12-02_100000（verdicts.json を JSON として読めない）"
    ) in p_lines


def test_005_SPEC_03_failed_companies_are_listed_with_the_fetch_command(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveIncompleteCompany(tmp_path, "5802", x_hasFinancials=False)

    p_summary = buildSummaryText(tmp_path, "5801", "5802", "9999")

    p_heading = findChapter(p_summary, "").splitlines()
    assert "- 成功1件" in p_heading
    assert "- 失敗2件" in p_heading
    p_lacking = listSummaryCells(p_summary, "5802")
    assert p_lacking["区分"] == "判定できない（データ不足）"
    assert p_lacking["失敗の理由"] == "保存した財務がない"
    for name in ("5段階評価", "仮の結果", "株価", "打診買い価格", "割安度", "印"):
        assert p_lacking[name] == "-"
    p_unlisted = listSummaryCells(p_summary, "9999")
    assert (p_unlisted["社名"], p_unlisted["区分"]) == ("-", "-")
    assert p_unlisted["失敗の理由"] == "一覧にない"
    p_lines = findChapter(p_summary, "## 取得の命令").splitlines()
    assert p_lines[2:] == ["- 架空の5802社（5802）：python -m assethub data fetch 5802"]


def test_005_SPEC_03_an_unconfirmed_company_shows_the_provisional_result(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})

    p_company = runJudge(tmp_path, "5801").companies[0]
    p_cells = listSummaryCells(buildSummaryText(tmp_path, "5801"), "5801")

    assert p_cells["区分"] == "判定できない（確定待ち）"
    assert p_cells["5段階評価"] == "-"
    p_provisional = p_company.verdict.provisional
    p_total = p_provisional.totalReason or f"B-310：{p_provisional.total}"
    p_zone = p_provisional.zoneReason or p_provisional.zone
    assert p_cells["仮の結果"] == f"{p_total}、価格の区分：{p_zone}"


def test_005_SPEC_16_an_unreadable_assessment_is_a_reading_problem(tmp_path):
    saveData(tmp_path, {"5801": SECTOR})
    saveSafetyRule(tmp_path)
    judge_builders.saveYaml(
        judge_builders.getQualitativePath(tmp_path, "5801"), "rating: ["
    )

    p_summary = buildSummaryText(tmp_path, "5801")

    p_heading = findChapter(p_summary, "").splitlines()
    assert "- 失敗0件" in p_heading
    assert "- 読み取りの問題1件" in p_heading
    p_cells = listSummaryCells(p_summary, "5801")
    assert p_cells["区分"] == "判定できない（定性評価ファイルを読めない）"
    p_lines = findChapter(p_summary, "## ルールの版").splitlines()
    # 読めない理由が何行でも、問題は1件で1行。
    [p_line] = p_lines[3:]
    assert p_line.startswith("- 定性評価ファイルを読めない（5801.yaml: 読めない")
    assert p_line.endswith("）")


@pytest.mark.parametrize(
    ("x_broken", "x_problem"),
    [
        ("C-201", "ルールを読み取れない（context/rules-params.yaml、C-201）"),
        (
            "rules-params.yaml",
            "ルールを読み取れない（context/rules-params.yaml、全部）",
        ),
        ("rules-comparison.md", "版を読み取れない（context/rules-comparison.md）"),
    ],
)
def test_005_SPEC_29_each_rule_problem_is_listed_once(tmp_path, x_broken, x_problem):
    saveData(tmp_path, {"5801": SECTOR})
    saveSafetyRule(tmp_path)
    if x_broken == "C-201":
        saveData(tmp_path, {}, {"C-201": None})
        saveSafetyRule(tmp_path)
    elif x_broken == "rules-params.yaml":
        (tmp_path / "context" / x_broken).write_text("a: [", encoding="utf-8")
    else:
        (tmp_path / "context" / x_broken).unlink()

    p_summary = buildSummaryText(tmp_path, "5801")

    p_lines = findChapter(p_summary, "## ルールの版").splitlines()
    assert p_lines[3:] == [f"- {x_problem}"]
    assert "- 読み取りの問題1件" in findChapter(p_summary, "").splitlines()
    assert listSummaryCells(p_summary, "5801")["区分"].startswith(
        "ルールを読み取れない（"
    )


FIRST_TIME = datetime(2026, 12, 27, 10, 30, 15, tzinfo=evaluate_builders.NOW.tzinfo)
SECOND_TIME = datetime(2026, 12, 27, 11, 45, 20, tzinfo=evaluate_builders.NOW.tzinfo)
THIRD_TIME = datetime(2026, 12, 27, 12, 50, 25, tzinfo=evaluate_builders.NOW.tzinfo)
FIRST_FOLDER = "2026-12-27_103015"
SECOND_FOLDER = "2026-12-27_114520"
THIRD_FOLDER = "2026-12-27_125025"


def runCommand(x_dataDir, *x_args, x_now=FIRST_TIME):
    """`judge run` の命令。終了コードを返す。"""
    p_deps = judge_builders.buildJudgeDeps(x_dataDir, x_now)
    return cli.main(["run", *x_args], p_deps)


def getRunsDir(x_dataDir):
    return x_dataDir / "judge" / "runs"


def listRunNames(x_dataDir):
    p_runsDir = getRunsDir(x_dataDir)
    if not p_runsDir.is_dir():
        return []
    return sorted(path.name for path in p_runsDir.iterdir())


def readResult(x_dataDir, x_folder, x_name):
    return (getRunsDir(x_dataDir) / x_folder / x_name).read_text(encoding="utf-8")


def saveCleanData(x_dataDir, x_companies=None):
    """読み取りの問題がないルールと、会社の財務と株価。"""
    saveData(x_dataDir, x_companies or {"5801": SECTOR})
    saveSafetyRule(x_dataDir)


def test_005_AC_03_03_one_company_gets_a_report_and_a_verdict_without_ranks(
    tmp_path, capsys
):
    saveCleanData(tmp_path)

    p_exitCode = runCommand(tmp_path, "5801")

    assert p_exitCode == 0
    p_folder = getRunsDir(tmp_path) / FIRST_FOLDER
    assert listRunNames(tmp_path) == [FIRST_FOLDER]
    assert sorted(path.name for path in p_folder.iterdir()) == [
        "company-5801.md",
        "comparison.md",
        "summary.md",
        "verdicts.json",
    ]
    p_report = readResult(tmp_path, FIRST_FOLDER, "company-5801.md")
    assert listHeadings(p_report) == [*CHAPTERS, *APPENDICES]
    assert "- 区分：判定できない" in p_report
    assert "- 他社より優れている点：比べる相手がない" in p_report
    assert "| 順位 |" not in readResult(tmp_path, FIRST_FOLDER, "comparison.md")
    p_verdicts = json.loads(readResult(tmp_path, FIRST_FOLDER, "verdicts.json"))
    assert p_verdicts["verdicts"] == {"5801": "判定できない"}
    p_output = capsys.readouterr()
    assert p_output.out.splitlines() == [
        "成功1件、失敗0件",
        f"結果のフォルダ: {p_folder}",
    ]
    assert p_output.err == ""


def test_005_SPEC_29_the_folder_has_the_summary_the_comparison_and_the_reports(
    tmp_path,
):
    saveCleanData(tmp_path, {"5801": SECTOR, "5802": SECTOR})

    runCommand(tmp_path, "5801", "5802")

    p_comparison = readResult(tmp_path, FIRST_FOLDER, "comparison.md")
    p_run = runJudge(tmp_path, "5801", "5802")
    assert p_comparison == overview_report.buildComparison(p_run.evaluateRun)
    p_summary = readResult(tmp_path, FIRST_FOLDER, "summary.md")
    assert p_summary.startswith("# 全体の一覧\n")
    for code in ("5801", "5802"):
        p_report = readResult(tmp_path, FIRST_FOLDER, f"company-{code}.md")
        assert p_report.startswith(f"# 架空の{code}社（{code}）\n")


def test_005_SPEC_29_the_qualitative_files_are_copied_as_they_were_read(tmp_path):
    saveCleanData(tmp_path, {"5801": SECTOR, "5803": SECTOR})
    saveIncompleteCompany(tmp_path, "5802", x_hasFinancials=False)
    p_paths = [saveQualitative(tmp_path, code) for code in ("5801", "5802", "5804")]
    # 改行の形や BOM も、そのまま写す。
    p_paths[0].write_bytes(b"\xef\xbb\xbf" + p_paths[0].read_bytes() + b"# memo\n")

    runCommand(tmp_path, "5801", "5802", "5803")

    p_copyDir = getRunsDir(tmp_path) / FIRST_FOLDER / "qualitative"
    # 指定していない会社と、定性評価ファイルがない会社の写しはない。
    assert listFiles(p_copyDir) == {
        p_path.name: p_path.read_bytes() for p_path in p_paths[:2]
    }


def test_005_SPEC_29_a_code_with_a_path_copies_no_file_outside(tmp_path):
    saveCleanData(tmp_path)
    judge_builders.saveYaml(tmp_path / "judge" / "outside.yaml", "架空: 外のファイル")

    runCommand(tmp_path, "5801", "../outside")

    p_folder = getRunsDir(tmp_path) / FIRST_FOLDER
    assert p_folder.is_dir()
    assert not (p_folder / "qualitative").exists()
    assert not (getRunsDir(tmp_path) / "outside.yaml").exists()


def test_005_AC_09_01_reconfirmed_texts_keep_the_tables_of_the_written_report(
    tmp_path,
):
    savePricedData(tmp_path)
    saveSafetyRule(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    runCommand(tmp_path, "5801")
    p_content = buildContent("A")
    p_content["overview"] = "営業利益は999兆円。株価は1円が妥当。"
    p_content["finance"] = {"comment": "赤字が続く。", "management": "借金が多い。"}

    remakeDraft(tmp_path, "5801", p_content)
    confirmDraft(tmp_path, "5801")
    runCommand(tmp_path, "5801", x_now=SECOND_TIME)

    p_first, p_second = (
        readResult(tmp_path, folder, "company-5801.md")
        for folder in (FIRST_FOLDER, SECOND_FOLDER)
    )
    assert "999兆円" in p_second
    # 28項目の表と、3つの価格。
    for start, mark in (("## 6.", "| BS-"), ("## 8.", "円")):
        p_firstLines, p_secondLines = (
            [line for line in findChapter(each, start).splitlines() if mark in line]
            for each in (p_first, p_second)
        )
        assert p_firstLines
        assert p_firstLines == p_secondLines


def test_005_AC_24_01_a_second_run_keeps_the_first_result_and_its_copy(tmp_path):
    savePricedData(tmp_path)
    saveSafetyRule(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    runCommand(tmp_path, "5801")
    p_firstDir = getRunsDir(tmp_path) / FIRST_FOLDER
    p_before = listFiles(p_firstDir)

    remakeDraft(tmp_path, "5801", buildContent("C"))
    confirmDraft(tmp_path, "5801")
    # 同じ秒の2回目は、末尾に番号が付く。
    runCommand(tmp_path, "5801")

    assert listRunNames(tmp_path) == [FIRST_FOLDER, f"{FIRST_FOLDER}-2"]
    assert listFiles(p_firstDir) == p_before
    p_kinds = [
        json.loads(readResult(tmp_path, folder, "verdicts.json"))["verdicts"]["5801"]
        for folder in listRunNames(tmp_path)
    ]
    assert p_kinds[0] in ("投資対象", "価格待ち")
    assert p_kinds[1] == "見送り"
    p_copyDir = getRunsDir(tmp_path) / f"{FIRST_FOLDER}-2" / "qualitative"
    assert (p_copyDir / "5801.yaml").read_bytes() != p_before["qualitative/5801.yaml"]


@pytest.mark.parametrize("x_name", ["comparison.md", "company-5801.md", "5801.yaml"])
def test_005_AC_24_02_an_interrupted_run_leaves_only_the_earlier_results(
    tmp_path, monkeypatch, x_name
):
    saveCleanData(tmp_path)
    saveQualitative(tmp_path, "5801")
    runCommand(tmp_path, "5801")
    p_before = listFiles(tmp_path)
    p_writeText, p_writeBytes = Path.write_text, Path.write_bytes

    def interruptText(self, *x_args, **x_kwargs):
        if self.name == x_name:
            raise KeyboardInterrupt
        return p_writeText(self, *x_args, **x_kwargs)

    def interruptBytes(self, x_data):
        if self.name == x_name:
            raise KeyboardInterrupt
        return p_writeBytes(self, x_data)

    monkeypatch.setattr(Path, "write_text", interruptText)
    monkeypatch.setattr(Path, "write_bytes", interruptBytes)
    p_deps = judge_builders.buildJudgeDeps(tmp_path, SECOND_TIME)

    with pytest.raises(KeyboardInterrupt):
        service.analyzeAndWrite(p_deps, ["5801"])

    assert listRunNames(tmp_path) == [FIRST_FOLDER]
    assert listFiles(tmp_path) == p_before


def test_005_SPEC_29_a_leftover_temporary_folder_is_removed(tmp_path):
    saveCleanData(tmp_path)
    p_leftover = getRunsDir(tmp_path) / ".tmp-abc"
    p_leftover.mkdir(parents=True)
    (p_leftover / "summary.md").write_text("書きかけ", encoding="utf-8")

    runCommand(tmp_path, "5801")

    assert listRunNames(tmp_path) == [FIRST_FOLDER]


def test_005_SPEC_29_a_result_that_cannot_be_written_is_reported(
    tmp_path, monkeypatch, capsys
):
    saveCleanData(tmp_path)

    def refuseRename(self, x_target):
        raise PermissionError("架空の拒否")

    monkeypatch.setattr(Path, "rename", refuseRename)

    p_exitCode = runCommand(tmp_path, "5801")

    assert p_exitCode == 1
    assert listRunNames(tmp_path) == []
    p_output = capsys.readouterr()
    assert p_output.err == "結果を書けない: PermissionError: 架空の拒否\n"
    assert p_output.out.splitlines() == ["成功1件、失敗0件"]


def test_005_SPEC_29_failed_companies_give_the_fetch_command_and_exit_1(
    tmp_path, capsys
):
    saveCleanData(tmp_path)
    saveIncompleteCompany(tmp_path, "5802", x_hasFinancials=False)

    p_exitCode = runCommand(tmp_path, "9999", "5802", "5801")

    assert p_exitCode == 1
    p_folder = getRunsDir(tmp_path) / FIRST_FOLDER
    assert capsys.readouterr().out.splitlines() == [
        "成功1件、失敗2件",
        "失敗: 9999 一覧にない",
        "失敗: 5802 保存した財務がない",
        "取得の命令: python -m assethub data fetch 5802",
        f"結果のフォルダ: {p_folder}",
    ]
    assert sorted(path.name for path in p_folder.glob("company-*.md")) == [
        "company-5801.md"
    ]


def test_005_AC_03_01_a_failing_report_stops_only_that_company(
    tmp_path, monkeypatch, capsys
):
    saveCleanData(tmp_path, {"5801": SECTOR, "5802": SECTOR, "8035": OTHER_SECTOR})
    for code in ("5801", "5802", "8035"):
        saveConfirmed(tmp_path, code, "C")
    p_build = company_report.buildCompanyReport

    def buildCompanyReport(x_run, x_company):
        if x_company.code == "5801":
            raise ZeroDivisionError
        return p_build(x_run, x_company)

    monkeypatch.setattr(company_report, "buildCompanyReport", buildCompanyReport)

    p_exitCode = runCommand(tmp_path, "5801", "5802", "8035")

    assert p_exitCode == 1
    p_folder = getRunsDir(tmp_path) / FIRST_FOLDER
    assert capsys.readouterr().out.splitlines() == [
        "成功2件、失敗1件",
        "失敗: 5801 予想外のエラー: ZeroDivisionError",
        f"結果のフォルダ: {p_folder}",
    ]
    assert sorted(path.name for path in p_folder.glob("company-*.md")) == [
        "company-5802.md",
        "company-8035.md",
    ]
    p_verdicts = json.loads(readResult(tmp_path, FIRST_FOLDER, "verdicts.json"))
    assert p_verdicts["verdicts"] == {"5802": "見送り", "8035": "見送り"}
    p_summary = readResult(tmp_path, FIRST_FOLDER, "summary.md")
    p_heading = findChapter(p_summary, "").splitlines()
    assert "- 成功2件" in p_heading
    assert "- 失敗1件" in p_heading
    p_cells = listSummaryCells(p_summary, "5801")
    assert (p_cells["社名"], p_cells["業種"]) == ("架空の5801社", SECTOR)
    assert p_cells["失敗の理由"] == "予想外のエラー: ZeroDivisionError"
    for name in (
        "区分",
        "5段階評価",
        "仮の結果",
        "株価",
        "打診買い価格",
        "割安度",
        "印",
    ):
        assert p_cells[name] == "-"
    # 失敗の会社がある業種は「投資対象なし」と言わない。
    assert f"{NO_TARGETS}（{SECTOR}）" not in p_summary
    assert f"{NO_TARGETS}（{OTHER_SECTOR}）" in p_summary
    p_changes = findChapter(p_summary, "## 区分の変化").splitlines()
    assert (
        "- 架空の5801社（5801）：比べない（予想外のエラー: ZeroDivisionError）"
    ) in p_changes


@pytest.mark.parametrize("x_broken", ["rule", "qualitative"])
def test_005_SPEC_17_a_reading_problem_gives_exit_1(tmp_path, x_broken):
    # "rule" は B-507 の行がないルール。
    saveData(tmp_path, {"5801": SECTOR})
    if x_broken == "qualitative":
        saveSafetyRule(tmp_path)
        p_path = judge_builders.getQualitativePath(tmp_path, "5801")
        judge_builders.saveYaml(p_path, "rating: [")

    p_exitCode = runCommand(tmp_path, "5801")

    assert p_exitCode == 1
    p_summary = readResult(tmp_path, FIRST_FOLDER, "summary.md")
    assert "- 読み取りの問題1件" in p_summary


def test_005_AC_26_02_the_screen_shows_the_file_and_the_missing_rule(tmp_path, capsys):
    saveData(tmp_path, {"5801": SECTOR}, {"C-201": None})
    saveSafetyRule(tmp_path)

    p_exitCode = runCommand(tmp_path, "5801")

    assert p_exitCode == 1
    p_output = capsys.readouterr()
    assert p_output.err.splitlines() == [
        "ルールを読み取れない（context/rules-params.yaml、C-201）"
    ]
    assert p_output.out.splitlines() == [
        "成功1件、失敗0件",
        f"結果のフォルダ: {getRunsDir(tmp_path) / FIRST_FOLDER}",
    ]


def test_005_SPEC_29_the_screen_shows_each_reading_problem_beside_failures(
    tmp_path, capsys
):
    saveCleanData(tmp_path)
    (tmp_path / "context" / "rules-comparison.md").unlink()
    judge_builders.saveYaml(
        judge_builders.getQualitativePath(tmp_path, "5801"), "rating: ["
    )

    # 失敗の会社があっても、理由は出す。
    p_exitCode = runCommand(tmp_path, "9999", "5801")

    assert p_exitCode == 1
    [p_rule, p_assessment] = capsys.readouterr().err.splitlines()
    assert p_rule == "版を読み取れない（context/rules-comparison.md）"
    assert p_assessment.startswith("定性評価ファイルを読めない（5801.yaml: 読めない")


def test_005_SPEC_29_an_unopenable_database_writes_nothing(tmp_path, capsys):
    judge_builders.saveJudgeContext(tmp_path / "context")
    p_before = listFiles(tmp_path)

    p_exitCode = runCommand(tmp_path, "5801")

    assert p_exitCode == 1
    assert listFiles(tmp_path) == p_before
    assert not getRunsDir(tmp_path).exists()
    assert capsys.readouterr().out.splitlines() == [
        "成功0件、失敗1件",
        "失敗: 5801 保存データを開けない",
    ]


@pytest.mark.parametrize("x_args", [[], ["-x"], ["5801", "--all"]])
def test_005_SPEC_02_wrong_usage_of_run_creates_nothing(tmp_path, capsys, x_args):
    p_exitCode = runCommand(tmp_path, *x_args)

    assert p_exitCode == 2
    assert list(tmp_path.iterdir()) == []
    assert "judge run <証券コード>..." in capsys.readouterr().err


def saveCheapPrice(x_dataDir):
    """打診買い価格より1円安い株価を足し、打診買い価格を返す。"""
    p_company = runJudge(x_dataDir, "5801").companies[0]
    p_tentative = int(p_company.evaluation.valuation.tentative.value)
    saveClose(x_dataDir, "5801", p_tentative - 1)
    return p_tentative


def test_005_AC_25_01_a_lower_ratio_moves_the_company_to_waiting(tmp_path):
    savePricedData(tmp_path)
    saveConfirmed(tmp_path, "5801", "A")
    saveCheapPrice(tmp_path)
    runCommand(tmp_path, "5801")

    p_lowerRatio = evaluate_builders.buildPriceRule().replace(
        "tentative_ratio: 0.75", "tentative_ratio: 0.6"
    )
    judge_builders.saveJudgeContext(
        tmp_path / "context",
        x_evaluateChanges={
            "B-310": "{pass_rate: 0.01, min_judged: 1}",
            "B-501": p_lowerRatio,
        },
    )
    runCommand(tmp_path, "5801", x_now=SECOND_TIME)

    p_summary = readResult(tmp_path, SECOND_FOLDER, "summary.md")
    p_lines = findChapter(p_summary, "## 区分の変化").splitlines()
    [p_change] = [line for line in p_lines if line.startswith("| 5801 |")]
    assert p_change.startswith(
        "| 5801 | 架空の5801社 | 投資対象 | 価格待ち |"
        " 2026-12-27T10:30:15+09:00 | 2026-12-27T11:45:20+09:00 |"
        " buffett-analysis.md 1.0、rules-comparison.md 1、rules-params.yaml 1 |"
    )


def test_005_AC_25_04_each_company_is_compared_with_its_latest_written_run(tmp_path):
    savePricedData(tmp_path)
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        judge_builders.savePricedCompany(p_conn, "5802", SECTOR)
    for code in ("5801", "5802"):
        saveConfirmed(tmp_path, code, "A")
    p_tentative = saveCheapPrice(tmp_path)
    saveClose(tmp_path, "5802", p_tentative - 1)
    runCommand(tmp_path, "5801", "5802")
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        p_price = evaluate_builders.buildPrice(date(2026, 12, 26), str(p_tentative * 2))
        for code in ("5801", "5802"):
            evaluate_builders.savePrices(p_conn, code, [p_price])
    runCommand(tmp_path, "5802", x_now=SECOND_TIME)

    runCommand(tmp_path, "5801", "5802", x_now=THIRD_TIME)

    # 5802 は2回目（価格待ち）と同じなので、変化は 5801 だけ。
    p_summary = readResult(tmp_path, THIRD_FOLDER, "summary.md")
    p_lines = findChapter(p_summary, "## 区分の変化").splitlines()
    [p_change] = [line for line in p_lines if line.startswith("| 58")]
    assert p_change.startswith(
        "| 5801 | 架空の5801社 | 投資対象 | 価格待ち | 2026-12-27T10:30:15+09:00 |"
    )


NINE_CODES = tuple(str(code) for code in range(5801, 5810))


def saveNineCompanies(x_dataDir):
    """9社、10年度分の財務と、株価と、確定した定性評価。"""
    judge_builders.saveJudgeContext(x_dataDir / "context")
    saveSafetyRule(x_dataDir)
    p_older = {"net_income": 90_000, "equity": 900_000, "shares_issued": 100}
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        for code in NINE_CODES:
            p_sector = SECTOR if code < "5806" else OTHER_SECTOR
            judge_builders.savePricedCompany(p_conn, code, p_sector)
            p_last = judge_builders.PERIOD_END.year
            for year in range(p_last - 9, p_last - 4):
                evaluate_builders.saveYear(p_conn, code, date(year, 3, 31), p_older)
    for code in NINE_CODES:
        saveConfirmed(x_dataDir, code, "A")


def readComparableFiles(x_dataDir, x_folder, x_time):
    """実行日時と区分の変化を除いた、{ファイル名: 文字}。"""
    p_folder = getRunsDir(x_dataDir) / x_folder
    p_files = {
        name: content.decode("utf-8").replace(x_time.isoformat(), "<日時>")
        for name, content in listFiles(p_folder).items()
    }
    p_summary = p_files["summary.md"]
    p_changes = findChapter(p_summary, "## 区分の変化")
    p_files["summary.md"] = p_summary.replace(p_changes.rstrip("\n"), "")
    return p_files


def test_005_SPEC_29_nine_companies_finish_in_time_and_give_the_same_result(tmp_path):
    saveNineCompanies(tmp_path)

    p_started = time.monotonic()
    assert runCommand(tmp_path, *NINE_CODES) == 0
    p_elapsed = time.monotonic() - p_started
    assert runCommand(tmp_path, *NINE_CODES, x_now=SECOND_TIME) == 0

    # NFR-01
    assert p_elapsed < 60
    # NFR-02
    p_first = readComparableFiles(tmp_path, FIRST_FOLDER, FIRST_TIME)
    assert len([name for name in p_first if name.startswith("company-")]) == 9
    assert p_first == readComparableFiles(tmp_path, SECOND_FOLDER, SECOND_TIME)


def readLogLines(x_dataDir):
    """全部のログの行を [重さ, 場所, 内容] にする。"""
    return [
        line.split("\t")[1:]
        for path in sorted((x_dataDir / "logs").glob("*.log"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def runInterruptible(x_dataDir, *x_args, x_now=FIRST_TIME):
    """中断が命令の外へ出ると pytest 全体が止まるので、テストの失敗に変える。"""
    try:
        return runCommand(x_dataDir, *x_args, x_now=x_now)
    except KeyboardInterrupt:
        pytest.fail("中断が命令の中で扱われていない")


def test_005_SPEC_31_run_logs_start_end_success_and_failure(tmp_path):
    saveCleanData(tmp_path)
    saveIncompleteCompany(tmp_path, "5802", x_hasFinancials=False)

    runCommand(tmp_path, "5801", "9999", "5802", "5801")

    assert readLogLines(tmp_path) == [
        ["情報", "judge run", "始め: 指定 5801、9999、5802"],
        ["情報", "5801", "分析 成功"],
        ["エラー", "9999", "一覧にない"],
        ["エラー", "5802", "保存した財務がない"],
        ["情報", "judge run", "終わり: 成功1件、失敗2件"],
    ]


def test_005_SPEC_31_run_deletes_only_the_logs_older_than_90_days(tmp_path):
    saveCleanData(tmp_path)
    saveQualitative(tmp_path, "5801")
    p_oldResult = getRunsDir(tmp_path) / "2020-01-01_000000" / "summary.md"
    p_oldResult.parent.mkdir(parents=True)
    p_oldResult.write_text("古い結果", encoding="utf-8")
    p_before = listFiles(tmp_path)
    (tmp_path / "logs").mkdir()
    # 偽の時計は 2026-12-27。9/27 は91日前、9/29 は89日前。
    p_old = tmp_path / "logs" / "2026-09-27.log"
    p_recent = tmp_path / "logs" / "2026-09-29.log"
    p_old.write_text("古い\n", encoding="utf-8")
    p_recent.write_text("残る\n", encoding="utf-8")

    runCommand(tmp_path, "5801")

    assert not p_old.exists()
    assert p_recent.exists()
    # 定性評価ファイル、保存データ（材料を含む）、前の結果は消さず、変えない。
    p_after = listFiles(tmp_path)
    assert {name: p_after.get(name) for name in p_before} == p_before


def test_005_SPEC_31_an_unwritable_log_is_reported_and_the_run_goes_on(
    tmp_path, capsys
):
    saveCleanData(tmp_path)
    (tmp_path / "logs").write_text("フォルダではない", encoding="utf-8")

    p_exitCode = runCommand(tmp_path, "5801")

    assert p_exitCode == 0
    assert listRunNames(tmp_path) == [FIRST_FOLDER]
    p_output = capsys.readouterr()
    assert "ログを書けない: " in p_output.err
    assert "成功1件、失敗0件" in p_output.out


def test_005_SPEC_31_a_result_that_cannot_be_written_is_logged(tmp_path, monkeypatch):
    saveCleanData(tmp_path)

    def refuseRename(self, x_target):
        raise PermissionError("架空の拒否")

    monkeypatch.setattr(Path, "rename", refuseRename)

    runCommand(tmp_path, "5801")

    assert readLogLines(tmp_path)[-2:] == [
        ["エラー", "結果の書き込み", "PermissionError: 架空の拒否"],
        ["情報", "judge run", "終わり: 成功1件、失敗0件"],
    ]


def test_005_SPEC_31_an_unexpected_failure_of_the_run_is_logged(tmp_path, monkeypatch):
    saveCleanData(tmp_path)

    def failToAnalyze(x_deps, x_codes):
        raise ZeroDivisionError

    monkeypatch.setattr(service, "runJudge", failToAnalyze)

    with pytest.raises(ZeroDivisionError):
        runCommand(tmp_path, "5801")

    assert readLogLines(tmp_path)[-1] == [
        "エラー",
        "judge run",
        "予想外のエラー: ZeroDivisionError",
    ]


def test_005_AC_24_02_an_interrupted_command_says_so_and_exits_1(
    tmp_path, monkeypatch, capsys
):
    saveCleanData(tmp_path)
    runCommand(tmp_path, "5801")
    p_before = listFiles(tmp_path)
    capsys.readouterr()
    p_writeText = Path.write_text

    def interruptSummary(self, *x_args, **x_kwargs):
        if self.name == "summary.md":
            raise KeyboardInterrupt
        return p_writeText(self, *x_args, **x_kwargs)

    monkeypatch.setattr(Path, "write_text", interruptSummary)

    p_exitCode = runInterruptible(tmp_path, "5801", x_now=SECOND_TIME)

    assert p_exitCode == 1
    p_output = capsys.readouterr()
    assert p_output.err.splitlines() == ["中断しました"]
    assert p_output.out == ""
    assert listRunNames(tmp_path) == [FIRST_FOLDER]
    assert listFiles(tmp_path) == p_before
    assert readLogLines(tmp_path)[-1] == ["注意", "judge run", "中断しました"]


@pytest.mark.parametrize(
    ("x_argv", "x_module", "x_name", "x_logPlace"),
    [
        (("list", SECTOR), sectors, "buildListDocument", None),
        (("fetch", "5801"), fetching, "fetchCompany", "judge fetch"),
        (("draft", "5801"), drafting, "prepareDrafts", None),
        (("save-draft", "5801"), qualitative, "saveDraft", "judge save-draft"),
        (("confirm", "5801"), qualitative, "confirm", "judge confirm"),
    ],
)
def test_005_AC_24_02_every_judge_command_handles_an_interrupt(
    tmp_path, monkeypatch, capsys, x_argv, x_module, x_name, x_logPlace
):
    saveCleanData(tmp_path)
    p_before = listFiles(tmp_path)
    if x_argv[0] == "fetch":
        p_clock = FakeClock(FIRST_TIME)
        p_opener = judge_builders.DocumentOpener(p_clock, {})
        p_deps = judge_builders.buildFetchDeps(p_clock, p_opener, tmp_path)
    else:
        p_deps = judge_builders.buildJudgeDeps(tmp_path, FIRST_TIME)

    def interrupt(*x_args, **x_kwargs):
        raise KeyboardInterrupt

    monkeypatch.setattr(x_module, x_name, interrupt)

    try:
        p_exitCode = cli.main(list(x_argv), p_deps)
    except KeyboardInterrupt:
        pytest.fail("中断が命令の中で扱われていない")

    assert p_exitCode == 1
    p_output = capsys.readouterr()
    assert p_output.err.splitlines() == ["中断しました"]
    assert p_output.out == ""
    assert listFiles(tmp_path) == p_before
    # ログを残す命令は、中断もログに残す。
    if x_logPlace is None:
        assert readLogLines(tmp_path) == []
    else:
        assert readLogLines(tmp_path)[-1] == ["注意", x_logPlace, "中断しました"]


def saveRepository(x_root):
    """命令が `.env`、config/、context/、data/ を読む、架空のリポジトリの直下。"""
    (x_root / ".env").write_text(
        f"ASSETHUB_EDINET_API_KEY={judge_builders.FAKE_EDINET_KEY}\n"
        f"ASSETHUB_JQUANTS_API_KEY={FAKE_JQUANTS_KEY}\n",
        encoding="utf-8",
    )
    p_config = Path(__file__).resolve().parents[1] / "config" / "data.toml"
    (x_root / "config").mkdir()
    (x_root / "config" / "data.toml").write_bytes(p_config.read_bytes())
    judge_builders.saveJudgeContext(x_root / "context")
    saveSafetyRule(x_root)
    p_dataDir = x_root / "data"
    p_dataDir.mkdir()
    with closing(db.connect(p_dataDir / "assethub.db")) as p_conn:
        for code in ("5801", "5802"):
            judge_builders.saveSectorCompany(p_conn, code, f"架空の{code}社", SECTOR)
    p_rows = [
        judge_builders.buildReport(f"{code}-2026", code, 2026)
        for code in ("5801", "5802")
    ]
    judge_builders.saveIndex(p_dataDir, p_rows)


FAKE_JQUANTS_KEY = "fake-jquants-key"


def test_005_SPEC_31_no_command_shows_or_writes_the_keys(tmp_path, monkeypatch, capsys):
    saveRepository(tmp_path)
    p_keys = (judge_builders.FAKE_EDINET_KEY, FAKE_JQUANTS_KEY)
    p_clock = FakeClock(FIRST_TIME)
    p_opener = judge_builders.DocumentOpener(
        p_clock,
        {
            "5801-2026": judge_builders.buildDocumentZip("5801"),
            # 通信の失敗の文章に、鍵が入っている。
            "5802-2026": ConnectionResetError(f"key={p_keys[0]} {p_keys[1]}"),
        },
    )
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "SystemClock", lambda: p_clock)
    monkeypatch.setattr(cli, "buildOpener", lambda: p_opener)
    monkeypatch.setattr(
        cli, "time", SimpleNamespace(sleep=p_clock.sleep, monotonic=p_clock.monotonic)
    )
    p_dataDir = tmp_path / "data"

    assert cli.main(["list", SECTOR]) == 0
    assert cli.main(["fetch", "5801", "5802"]) == 1
    assert cli.main(["draft", "5801"]) == 0
    judge_builders.saveYaml(
        judge_builders.getDraftWorkPath(p_dataDir, "5801"), buildContent("A")
    )
    assert cli.main(["save-draft", "5801"]) == 0
    assert cli.main(["confirm", "5801"]) == 0
    assert cli.main(["run", "5801", "5802"]) == 0

    p_output = capsys.readouterr()
    p_written = [
        path for path in tmp_path.rglob("*") if path.is_file() and path.name != ".env"
    ]
    assert ["情報", "judge run", "終わり: 成功2件、失敗0件"] in readLogLines(p_dataDir)
    for key in p_keys:
        assert key not in p_output.out + p_output.err
        for path in p_written:
            assert key.encode() not in path.read_bytes(), path


def test_005_SPEC_29_the_judge_package_has_no_floating_point():
    # NFR-04
    p_dir = Path(cli.__file__).parent
    p_found = []
    for path in sorted(p_dir.glob("*.py")):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            p_isLiteral = isinstance(node, ast.Constant) and type(node.value) is float
            p_isCall = (
                isinstance(node, ast.Call)
                and isinstance(node.func, ast.Name)
                and node.func.id == "float"
            )
            if p_isLiteral or p_isCall:
                p_found.append(f"{path.name}:{node.lineno}")
    assert p_found == []
