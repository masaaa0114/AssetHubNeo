"""005: `judge run` の分析の流れ（`service.runJudge`）。"""

import json
import socket
from contextlib import closing

import pytest

from assethub import config, db
from assethub.judge import criteria, material_store, service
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
