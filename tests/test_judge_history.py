"""005: 区分の履歴。verdicts.json を書き、前の実行と比べる。"""

import json
from datetime import datetime, timedelta, timezone
from types import SimpleNamespace

import pytest

from assethub.evaluate import output
from assethub.judge import history

JST = timezone(timedelta(hours=9))
FIRST = datetime(2026, 12, 1, 9, 0, 0, tzinfo=JST)
SECOND = datetime(2026, 12, 2, 9, 0, 0, tzinfo=JST)
THIRD = datetime(2026, 12, 3, 9, 0, 0, tzinfo=JST)
RULES = {"rules-params.yaml": "2", "rules-comparison.md": "1"}
NEW_RULES = {"rules-params.yaml": "3", "rules-comparison.md": "1"}


def buildCompany(x_code, x_kind):
    """区分が x_kind の会社。"""
    p_verdict = SimpleNamespace(kind=x_kind, reason="5段階評価：A")
    return SimpleNamespace(code=x_code, verdict=p_verdict, failureReasons=())


def saveRun(x_runsDir, x_startedAt, x_companies, x_versions=RULES):
    p_text = history.buildVerdictsFile(x_startedAt, x_versions, x_companies)
    return output.writeRun(x_runsDir, x_startedAt, {"verdicts.json": p_text})


def compare(x_runsDir, x_companies, x_versions=RULES, x_startedAt=THIRD):
    return history.compareWithPrevious(x_runsDir, x_startedAt, x_versions, x_companies)


def test_005_AC_25_01_changed_verdict_has_both_times_and_versions(tmp_path):
    saveRun(tmp_path, FIRST, [buildCompany("1001", "投資対象")])

    p_result = compare(
        tmp_path,
        [buildCompany("1001", "価格待ち")],
        x_versions=NEW_RULES,
        x_startedAt=SECOND,
    )

    assert p_result.changes == (
        history.VerdictChange(
            code="1001",
            before="投資対象",
            after="価格待ち",
            beforeStartedAt=FIRST,
            afterStartedAt=SECOND,
            beforeRules=RULES,
            afterRules=NEW_RULES,
        ),
    )
    assert p_result.notice is None
    assert p_result.newCodes == ()
    assert p_result.skipped == {}
    assert p_result.unreadable == {}


def test_005_AC_25_01_verdicts_file_keeps_time_versions_and_kinds():
    p_companies = [
        buildCompany("1001", "判定できない"),
        buildCompany("1002", None),
        SimpleNamespace(code="9999", verdict=None, failureReasons=("一覧にない",)),
    ]

    p_text = history.buildVerdictsFile(FIRST, RULES, p_companies)

    assert json.loads(p_text) == {
        "started_at": "2026-12-01T09:00:00+09:00",
        "rules": RULES,
        "verdicts": {"1001": "判定できない"},
    }


@pytest.mark.parametrize("x_hasFolder", [False, True])
def test_005_AC_25_02_no_previous_run(tmp_path, x_hasFolder):
    p_runsDir = tmp_path / "runs"
    if x_hasFolder:
        p_runsDir.mkdir()

    p_result = compare(p_runsDir, [buildCompany("1001", "投資対象")])

    assert p_result.notice == "比べる前の結果がない"
    assert p_result.changes == ()
    assert p_result.newCodes == ("1001",)


def test_005_AC_25_02_only_some_companies_have_no_previous_run(tmp_path):
    saveRun(tmp_path, FIRST, [buildCompany("1001", "投資対象")])

    p_result = compare(
        tmp_path,
        [buildCompany("1002", "見送り"), buildCompany("1001", "投資対象")],
    )

    assert p_result.newCodes == ("1002",)
    assert p_result.notice == "区分が変わった会社なし"


def test_005_AC_25_03_same_verdicts(tmp_path):
    p_companies = [buildCompany("1001", "投資対象"), buildCompany("1002", "見送り")]
    saveRun(tmp_path, FIRST, p_companies)

    p_result = compare(tmp_path, p_companies)

    assert p_result.notice == "区分が変わった会社なし"
    assert p_result.changes == ()
    assert p_result.newCodes == ()


def test_005_AC_25_04_each_company_is_compared_with_its_latest_run(tmp_path):
    saveRun(
        tmp_path,
        FIRST,
        [buildCompany("1001", "投資対象"), buildCompany("1002", "投資対象")],
    )
    saveRun(tmp_path, SECOND, [buildCompany("1002", "価格待ち")])

    p_result = compare(
        tmp_path,
        [buildCompany("1001", "見送り"), buildCompany("1002", "見送り")],
    )

    p_found = [
        (each.code, each.before, each.beforeStartedAt) for each in p_result.changes
    ]
    assert p_found == [("1001", "投資対象", FIRST), ("1002", "価格待ち", SECOND)]


def test_005_AC_25_04_runs_of_the_same_second_are_ordered_by_number(tmp_path):
    # 同じ名前の実行には -2、-3 が付く。-10 は -2 より新しい。
    p_kinds = ["投資対象"] * 9 + ["価格待ち"]
    for kind in p_kinds:
        saveRun(tmp_path, FIRST, [buildCompany("1001", kind)])

    p_result = compare(tmp_path, [buildCompany("1001", "見送り")])

    assert [each.before for each in p_result.changes] == ["価格待ち"]


def test_005_AC_25_04_temporary_folders_and_files_are_not_runs(tmp_path):
    saveRun(tmp_path, FIRST, [buildCompany("1001", "投資対象")])
    (tmp_path / f"{output.TEMP_PREFIX}abc").mkdir()
    (tmp_path / "memo.txt").write_text("メモ", encoding="utf-8")

    p_result = compare(tmp_path, [buildCompany("1001", "投資対象")])

    assert p_result.notice == "区分が変わった会社なし"
    assert p_result.unreadable == {}


def test_005_SPEC_30_companies_without_a_verdict_are_skipped_with_reasons(tmp_path):
    saveRun(tmp_path, FIRST, [buildCompany("1001", "投資対象")])
    p_unreadable = SimpleNamespace(kind=None, reason="ルールを読み取れない（C-201）")
    p_companies = [
        SimpleNamespace(code="1001", verdict=p_unreadable, failureReasons=()),
        SimpleNamespace(code="9999", verdict=None, failureReasons=("甲", "乙")),
    ]

    p_result = compare(tmp_path, p_companies)

    assert p_result.skipped == {
        "1001": "ルールを読み取れない（C-201）",
        "9999": "甲、乙",
    }
    assert p_result.changes == ()
    assert p_result.newCodes == ()
    # 前の結果はあるが、比べた会社がないので、どちらの文も出さない。
    assert p_result.notice is None


def buildBrokenText(**x_changes):
    p_content = {
        "started_at": SECOND.isoformat(),
        "rules": RULES,
        "verdicts": {"1001": "見送り"},
        **x_changes,
    }
    return json.dumps(p_content, ensure_ascii=False)


@pytest.mark.parametrize(
    "x_content",
    [
        None,
        b"{",
        b"\xff\xfe",
        b"[]",
        b"{}",
        buildBrokenText(started_at="きのう").encode(),
        buildBrokenText(started_at=1).encode(),
        buildBrokenText(rules=[]).encode(),
        buildBrokenText(verdicts=[]).encode(),
        buildBrokenText(verdicts={"1001": "不明"}).encode(),
        buildBrokenText(verdicts={"1001": ["見送り"]}).encode(),
    ],
)
def test_005_SPEC_30_unreadable_run_is_reported_and_skipped(tmp_path, x_content):
    saveRun(tmp_path, FIRST, [buildCompany("1001", "投資対象")])
    p_broken = tmp_path / SECOND.strftime(output.FOLDER_FORMAT)
    p_broken.mkdir()
    if x_content is not None:
        (p_broken / "verdicts.json").write_bytes(x_content)

    p_result = compare(tmp_path, [buildCompany("1001", "価格待ち")])

    assert list(p_result.unreadable) == [p_broken.name]
    assert p_result.unreadable[p_broken.name].startswith("verdicts.json")
    assert [(each.before, each.beforeStartedAt) for each in p_result.changes] == [
        ("投資対象", FIRST)
    ]
    # 前の結果は変えない。
    p_path = p_broken / "verdicts.json"
    assert (p_path.read_bytes() if p_path.exists() else None) == x_content
