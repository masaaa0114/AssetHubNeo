"""006: `timing` の命令、判定の流れ、結果の文書（006-SPEC-05〜07、11、18、22〜25）。"""

import socket
from datetime import date
from decimal import Decimal

import pytest

from assethub import __main__ as entry
from assethub import config
from assethub.timing import cli, service
from assethub.timing.guides import Position
from tests import evaluate_builders, test_timing_fetch
from tests import timing_builders as builders

CODE = "8035"


def runCommand(x_deps, *x_args):
    return entry.main(["timing", *x_args], x_deps)


def listCreated(x_dataDir):
    """命令が作るもの（結果とログ）。"""
    return [
        path for name in ("timing", "logs") for path in (x_dataDir / name).glob("**/*")
    ]


# 命令の書き方


@pytest.mark.parametrize(
    ("x_args", "x_reason"),
    [
        pytest.param([], "証券コード", id="006_AC_05_02"),
        pytest.param(["--buy", "8035=1000"], "証券コード", id="only_option"),
        pytest.param([CODE, "--sell", "8035=1"], "--sell", id="unknown"),
        pytest.param([CODE, "--buy"], "--buy", id="no_value"),
        pytest.param([CODE, "--buy", "1000"], "コード=値", id="no_code"),
        pytest.param([CODE, "8035=1000"], "コード=値", id="no_option"),
        pytest.param([CODE, "--buy", "5803=1000"], "5803", id="other_company"),
        pytest.param(
            [CODE, "--buy", "8035=1", "--buy", "8035=2"], "2回", id="repeated"
        ),
        pytest.param([CODE, "--buy", "8035=0"], "--buy", id="006_AC_22_02_zero"),
        pytest.param([CODE, "--buy", "8035=-1"], "--buy", id="006_AC_22_02_minus"),
        pytest.param([CODE, "--buy", "8035=abc"], "--buy", id="006_AC_22_02_text"),
        pytest.param([CODE, "--buy", "8035=1e3"], "--buy", id="exponent"),
        pytest.param([CODE, "--buy", "8035=NaN"], "--buy", id="nan"),
        pytest.param([CODE, "--buy", "8035="], "--buy", id="empty"),
        pytest.param([CODE, "--line", "8035=0"], "--line", id="006_AC_22_03"),
        pytest.param([CODE, "--term", "8035=中期"], "短期", id="term"),
    ],
)
def test_006_AC_05_02_and_22_02_wrong_usage_creates_nothing(
    tmp_path, capsys, x_args, x_reason
):
    p_deps = builders.buildRunDeps(tmp_path)

    assert runCommand(p_deps, *x_args) == 2

    p_error = capsys.readouterr().err
    assert x_reason in p_error
    assert cli.USAGE in p_error
    assert listCreated(tmp_path) == []


def test_006_AC_22_01_options_are_read_for_each_company():
    p_command = cli.parseArguments(
        [
            *("8035", "--buy", "8035=1000.5", "5803", "--term", "8035=短期"),
            *("--line", "8035=950", "--buy", "5803=20", "--term", "5803=長期"),
        ]
    )

    assert p_command.codes == ["8035", "5803"]
    assert p_command.positions == {
        "8035": Position(Decimal("1000.5"), "短期", Decimal(950)),
        "5803": Position(Decimal(20), "長期", None),
    }


def test_006_SPEC_05_timing_is_in_the_usage_of_the_program(capsys):
    assert entry.main([]) == 2

    assert "python -m assethub timing" in capsys.readouterr().err


# 判定の流れ


def runTiming(x_deps, *x_codes, x_positions=None):
    return service.runTiming(x_deps, list(x_codes), x_positions or {})


def test_006_AC_05_01_companies_are_judged_without_the_network(tmp_path, monkeypatch):
    p_codes = ["8035", "5803", "9433"]
    p_deps = builders.buildRunDeps(tmp_path)
    for code in p_codes:
        builders.saveRunCompany(tmp_path, code)
    p_calls = []

    def fail(*x_args, **x_kwargs):
        p_calls.append(x_args)
        raise OSError("通信も .env も使わない")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    monkeypatch.setattr(socket.socket, "connect", fail)
    monkeypatch.setattr(config, "load_settings", fail)
    p_before = (tmp_path / "assethub.db").read_bytes()

    # 同じコードは最初の1回だけ。
    p_run = runTiming(p_deps, "8035", "5803", "8035", "9433")

    assert [each.company.code for each in p_run.companies] == p_codes
    assert p_run.failures == ()
    assert p_calls == []
    assert (tmp_path / "assethub.db").read_bytes() == p_before
    [p_first, *_] = p_run.companies
    assert p_first.series.judgeDate == builders.LAST_DAY
    assert p_first.verdict.kind in ("買い時", "待つ", "見送り")
    assert p_first.isStale is False


def saveListed(x_dataDir, x_code, x_bars=(), x_hasRange=True):
    """一覧にあり、指定の株価だけを持つ会社。"""
    with evaluate_builders.openSavedDb(x_dataDir) as p_conn:
        evaluate_builders.saveCompany(p_conn, x_code)
        if x_bars:
            builders.saveBars(p_conn, x_code, x_bars, x_hasRange)


def test_006_AC_06_02_company_without_prices_names_the_command(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    saveListed(tmp_path, "1301")
    saveListed(tmp_path, "1302", builders.buildBars([None, None]))
    saveListed(tmp_path, "1303", builders.buildWaveBars(), False)
    builders.saveRunCompany(tmp_path)

    p_run = runTiming(p_deps, "1301", "9999", "1302", "1303", CODE)

    p_reasons = {each.code: each.reasons for each in p_run.failures}
    assert p_reasons == {
        code: (reason, f"python -m assethub data fetch {code} で取り込む")
        for code, reason in {
            "1301": "保存した株価がない",
            "9999": "一覧にない",
            "1302": "保存した株価がない",
            "1303": "高値と安値がまだ取り込まれていない",
        }.items()
    }
    assert [each.company.code for each in p_run.companies] == [CODE]


def test_006_SPEC_06_saved_data_without_the_new_columns_names_the_command(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    with evaluate_builders.openSavedDb(tmp_path) as p_conn:
        test_timing_fetch.dropBarColumns(p_conn)

    [p_failure] = runTiming(p_deps, CODE).failures

    assert p_failure.reasons[0] == "高値と安値がまだ取り込まれていない"


def test_006_SPEC_06_unopened_saved_data_fails_every_company(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)

    p_run = runTiming(p_deps, "8035", "5803")

    assert p_run.companies == ()
    assert [each.reasons for each in p_run.failures] == [("保存データを開けない",)] * 2


def test_006_SPEC_06_company_without_financials_is_still_judged(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    saveListed(tmp_path, "1301", builders.buildWaveBars())

    [p_company] = runTiming(p_deps, "1301").companies

    assert p_company.verdict.kind in ("買い時", "待つ", "見送り")
    assert p_company.priceGuide.zoneReason == "保存した財務がない"
    # 006-AC-13-02: 貸株注意喚起が取れなくても、会社は失敗にならない。
    assert p_company.conditions.supply[2].status == "データ不足"


def test_006_SPEC_06_unexpected_error_of_one_company_does_not_stop_the_others(
    tmp_path, monkeypatch
):
    p_deps = builders.buildRunDeps(tmp_path)
    for code in ("8035", "5803"):
        builders.saveRunCompany(tmp_path, code)
    p_original = service.conditions.judgeAll
    p_calls = []

    def failFirst(*x_args):
        p_calls.append(x_args)
        if len(p_calls) == 1:
            raise RuntimeError("壊れた")
        return p_original(*x_args)

    monkeypatch.setattr(service.conditions, "judgeAll", failFirst)

    p_run = runTiming(p_deps, "8035", "5803")

    assert [each.reasons for each in p_run.failures] == [
        ("予想外のエラー: RuntimeError",)
    ]
    assert [each.company.code for each in p_run.companies] == ["5803"]


@pytest.mark.parametrize(("x_day", "x_isStale"), [(17, False), (16, True)])
def test_006_AC_07_02_old_prices_are_marked(tmp_path, x_day, x_isStale):
    p_now = builders.RUN_TIME.replace(day=24)
    p_deps = builders.buildRunDeps(tmp_path, p_now)
    p_bars = builders.buildWaveBars(x_last=date(2026, 12, x_day))
    builders.saveRunCompany(tmp_path, x_bars=p_bars)

    [p_company] = runTiming(p_deps, CODE).companies

    assert p_company.isStale is x_isStale
    assert p_company.series.judgeDate == date(2026, 12, x_day)
