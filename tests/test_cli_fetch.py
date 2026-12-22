"""命令から結果ファイルまでの通し。"""

import os
import shutil
import subprocess
import sys
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from builders import buildBar, buildCompany, buildPage

from assethub import config, db
from assethub.clock import JST
from assethub.data import derive, documents, extract, result, store
from assethub.data.raw_files import RawFiles
from assethub.integrations import edinet, jquants

# isort: off
from assethub import __main__ as entry
from assethub.data import cli, service

# isort: on

ROOT = Path(__file__).resolve().parents[1]
FAKE_KEY = "fake key/+|1"
MASTER_URL = "https://api.jquants.com/v2/equities/master"


def buildDeps(x_clock, x_opener, x_dataDir, x_jquantsKey=FAKE_KEY):
    """偽の時計と通信を使う、命令の部品一式。EDINET の鍵は持たない。"""
    p_settings = config.Settings(
        edinet_api_key=None,
        jquants_api_key=x_jquantsKey,
        edinet_interval=3,
        jquants_interval=2,
        retry_waits=(5, 15, 45),
        rate_limit_wait=65,
        timeout=30,
        data_dir=x_dataDir,
    )
    return service.Deps(p_settings, x_clock, x_opener, x_clock.sleep, x_clock.monotonic)


@pytest.fixture
def deps(fakeClock, fakeOpener, dataDir):
    return buildDeps(fakeClock, fakeOpener, dataDir)


def saveCompanies(x_dataDir, x_clock, x_companies):
    """前の実行で保存した一覧を作る。"""
    p_conn = db.connect(x_dataDir / "assethub.db")
    store.save_companies(p_conn, x_companies, x_clock.now())
    p_conn.close()


def loadCompanies(x_dataDir):
    p_conn = db.connect(x_dataDir / "assethub.db")
    p_companies = store.load_companies(p_conn)
    p_conn.close()
    return p_companies


def readResult(x_dataDir):
    """1回の実行で作られた結果ファイルの中身。"""
    [p_path] = (x_dataDir / "results").iterdir()
    return readSections(p_path)


def readLog(x_dataDir, x_clock):
    """今日のログの、行ごとの（重さ, 場所, 内容）。"""
    p_path = x_dataDir / "logs" / f"{x_clock.now().date().isoformat()}.log"
    p_lines = p_path.read_text(encoding="utf-8").splitlines()
    return [tuple(line.split("\t")[1:]) for line in p_lines]


def test_002_AC_01_01_list_saves_companies_with_source_and_time(
    deps, fakeClock, fakeOpener, dataDir
):
    p_first = buildPage(
        [
            buildCompany("13010", "架空水産", "水産・農林業"),
            buildCompany("80350", "架空電子", "電気機器"),
        ],
        "next",
    )
    p_second = buildPage([buildCompany("99990", "架空工業", "機械")])
    fakeOpener.reply(200, p_first)
    fakeOpener.reply(200, p_second)

    p_run = service.run_list(deps)

    p_companies = loadCompanies(dataDir)
    assert {
        code: (company.name, company.sector33, company.source)
        for code, company in p_companies.items()
    } == {
        "1301": ("架空水産", "水産・農林業", "J-Quants"),
        "8035": ("架空電子", "電気機器", "J-Quants"),
        "9999": ("架空工業", "機械", "J-Quants"),
    }
    assert all(c.fetched_at == fakeClock.now() for c in p_companies.values())
    assert p_run.command == "list"
    assert p_run.failures == []
    assert p_run.missingSettings == []
    assert [request.full_url for request in fakeOpener.requests] == [
        MASTER_URL,
        f"{MASTER_URL}?pagination_key=next",
    ]
    p_rawPaths = sorted((dataDir / "raw" / "jquants").iterdir())
    assert [path.name.split("_", 1)[1] for path in p_rawPaths] == [
        "master_all_1.json",
        "master_all_2.json",
    ]
    assert [path.read_bytes() for path in p_rawPaths] == [p_first, p_second]
    assert readResult(dataDir)["一覧の取得"][2:] == ["| 成功 | - |"]
    assert readLog(dataDir, fakeClock) == [
        ("情報", "data list", "始め"),
        ("情報", "企業の一覧", "成功 3社"),
        ("情報", "data list", "終わり: 成功1件、失敗0件"),
    ]


def test_002_AC_01_02_fetch_error_keeps_saved_list_and_reports_reason(
    deps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    p_saved = loadCompanies(dataDir)
    fakeClock.advance(60)
    for _ in range(4):
        fakeOpener.reply(500, b"{}")

    p_run = service.run_list(deps)

    p_reason = "J-Quants の取得に失敗: HTTP 500"
    assert loadCompanies(dataDir) == p_saved
    assert p_run.failures == [result.Failure(result.LIST_TARGET, p_reason, "J-Quants")]
    p_sections = readResult(dataDir)
    assert p_sections["一覧の取得"][2:] == [f"| 失敗 | {p_reason} |"]
    assert p_sections["失敗"][2:] == [f"| 企業の一覧 | J-Quants | - | {p_reason} |"]
    assert readLog(dataDir, fakeClock) == [
        ("情報", "data list", "始め"),
        ("エラー", "企業の一覧", p_reason),
        ("情報", "data list", "終わり: 成功0件、失敗1件"),
    ]
    assert not (dataDir / "raw" / "jquants").exists()


def test_002_SPEC_01_empty_list_keeps_saved_companies(
    deps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    p_saved = loadCompanies(dataDir)
    fakeClock.advance(60)
    fakeOpener.reply(200, buildPage([]))

    p_run = service.run_list(deps)

    p_reason = "J-Quants の取得に失敗: 一覧が0件"
    assert loadCompanies(dataDir) == p_saved
    assert p_run.failures == [result.Failure(result.LIST_TARGET, p_reason, "J-Quants")]
    assert readResult(dataDir)["一覧の取得"][2:] == [f"| 失敗 | {p_reason} |"]
    assert readLog(dataDir, fakeClock) == [
        ("情報", "data list", "始め"),
        ("エラー", "企業の一覧", p_reason),
        ("情報", "data list", "終わり: 成功0件、失敗1件"),
    ]


def test_002_AC_01_01_data_list_command_saves_and_shows_counts_and_path(
    deps, fakeOpener, dataDir, capsys
):
    fakeOpener.reply(200, buildPage([buildCompany("13010", "架空水産")]))

    p_code = entry.main(["data", "list"], deps)

    assert p_code == 0
    assert loadCompanies(dataDir)["1301"].name == "架空水産"
    [p_path] = (dataDir / "results").iterdir()
    p_captured = capsys.readouterr()
    assert p_captured.out.splitlines() == [
        "成功1件、失敗0件",
        f"結果ファイル: {p_path}",
    ]
    assert p_captured.err == ""


def test_002_SPEC_31_failed_list_command_exits_with_1(
    deps, fakeOpener, dataDir, capsys
):
    for _ in range(4):
        fakeOpener.reply(500, b"{}")

    p_code = cli.main(["list"], deps)

    assert p_code == 1
    [p_path] = (dataDir / "results").iterdir()
    assert capsys.readouterr().out.splitlines() == [
        "成功0件、失敗1件",
        f"結果ファイル: {p_path}",
    ]


def test_002_SPEC_27_command_shows_missing_setting(
    fakeClock, fakeOpener, dataDir, capsys
):
    p_deps = buildDeps(fakeClock, fakeOpener, dataDir, x_jquantsKey=None)

    p_code = cli.main(["list"], p_deps)

    assert p_code == 1
    assert fakeOpener.requests == []
    p_lines = capsys.readouterr().out.splitlines()
    assert p_lines[:2] == [
        "足りない設定：ASSETHUB_JQUANTS_API_KEY",
        "成功0件、失敗1件",
    ]


def test_002_SPEC_31_unwritable_result_file_is_shown_and_data_remains(
    deps, fakeClock, fakeOpener, dataDir, capsys
):
    dataDir.mkdir()
    # フォルダの場所にファイルを置いて、結果ファイルを書けなくする。
    (dataDir / "results").write_bytes(b"")
    fakeOpener.reply(200, buildPage([buildCompany("13010")]))

    p_code = cli.main(["list"], deps)

    assert p_code == 1
    assert list(loadCompanies(dataDir)) == ["1301"]
    p_captured = capsys.readouterr()
    assert p_captured.out.splitlines() == ["成功1件、失敗0件"]
    assert p_captured.err.splitlines() == ["結果ファイルを書けない: FileExistsError"]
    assert readLog(dataDir, fakeClock)[-1] == (
        "エラー",
        "結果ファイル",
        "結果ファイルを書けない: FileExistsError",
    )


@pytest.mark.parametrize(
    "x_argv",
    [
        [],
        ["data"],
        ["other", "list"],
        ["data", "unknown"],
        ["data", "list", "1301"],
        ["data", "fetch"],
        ["data", "fetch", "--refetch"],
        ["data", "fetch", "--unknown", "1301"],
    ],
)
def test_002_SPEC_03_wrong_command_shows_usage_and_does_nothing(
    deps, fakeOpener, dataDir, capsys, x_argv
):
    p_code = entry.main(x_argv, deps)

    assert p_code == 2
    assert fakeOpener.requests == []
    assert not dataDir.exists()
    assert "使い方" in capsys.readouterr().err


def test_002_SPEC_03_wrong_command_does_not_read_settings(monkeypatch):
    def failToBuild():
        raise AssertionError("設定を読んではいけません")

    monkeypatch.setattr(cli, "buildDeps", failToBuild)

    assert cli.main(["unknown"]) == 2


def test_002_SPEC_31_python_m_assethub_returns_the_exit_code():
    # 書き方の誤りだけを動かす（本物の .env を読まず、通信もしない）。
    p_result = subprocess.run(
        [sys.executable, "-m", "assethub", "data"],
        cwd=ROOT,
        env={**os.environ, "PYTHONIOENCODING": "utf-8"},
        capture_output=True,
        encoding="utf-8",
        check=False,
    )

    assert p_result.returncode == 2
    assert "使い方: python -m assethub data list" in p_result.stderr


def test_002_AC_01_01_command_reads_env_and_config_under_the_root(
    monkeypatch, tmp_path, fakeOpener, capsys
):
    (tmp_path / ".env").write_text(
        f"ASSETHUB_JQUANTS_API_KEY='{FAKE_KEY}'\n", encoding="utf-8"
    )
    (tmp_path / "config").mkdir()
    shutil.copy(ROOT / "config" / "data.toml", tmp_path / "config" / "data.toml")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    monkeypatch.setattr(cli, "buildOpener", lambda: fakeOpener)
    fakeOpener.reply(200, buildPage([buildCompany("13010")]))

    p_code = cli.main(["list"])

    assert p_code == 0
    assert list(loadCompanies(tmp_path / "data")) == ["1301"]
    assert fakeOpener.requests[0].get_header("X-api-key") == FAKE_KEY
    assert fakeOpener.timeouts == [30]
    assert "成功1件、失敗0件" in capsys.readouterr().out


def test_002_SPEC_26_save_error_is_reported_as_save_failure(
    deps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    p_saved = loadCompanies(dataDir)
    p_conn = db.connect(dataDir / "assethub.db")
    p_conn.execute(
        "CREATE TRIGGER block_company BEFORE INSERT ON company"
        " BEGIN SELECT RAISE(ABORT, 'blocked'); END"
    )
    p_conn.close()
    fakeOpener.reply(200, buildPage([buildCompany("99990")]))

    p_run = service.run_list(deps)

    assert loadCompanies(dataDir) == p_saved
    [p_failure] = p_run.failures
    assert (p_failure.target, p_failure.side) == (result.LIST_TARGET, "保存")
    assert p_failure.reason.startswith("保存に失敗")
    assert readResult(dataDir)["一覧の取得"][2].startswith("| 失敗 | 保存に失敗")


def test_002_SPEC_27_missing_jquants_key_calls_nothing(fakeClock, fakeOpener, dataDir):
    p_deps = buildDeps(fakeClock, fakeOpener, dataDir, x_jquantsKey=None)

    p_run = service.run_list(p_deps)

    assert fakeOpener.requests == []
    assert p_run.missingSettings == ["ASSETHUB_JQUANTS_API_KEY"]
    assert p_run.failures == [
        result.Failure(
            result.LIST_TARGET,
            "足りない設定：ASSETHUB_JQUANTS_API_KEY",
            "J-Quants",
        )
    ]
    assert readResult(dataDir)["足りない設定"][2:] == ["| ASSETHUB_JQUANTS_API_KEY |"]


def test_002_SPEC_24_run_deletes_old_raw_files_and_logs_first(
    deps, fakeClock, fakeOpener, dataDir
):
    p_old = fakeClock.now() - timedelta(days=92)
    p_oldRaw = dataDir / "raw" / "jquants" / f"{p_old:%Y%m%dT%H%M%S}_master_all_1.json"
    p_oldLog = dataDir / "logs" / f"{p_old.date().isoformat()}.log"
    for path in (p_oldRaw, p_oldLog):
        path.parent.mkdir(parents=True)
        path.write_bytes(b"{}")
    # 取得に失敗する実行でも、始めの削除は行う。
    for _ in range(4):
        fakeOpener.reply(500, b"{}")

    service.run_list(deps)

    assert not p_oldRaw.exists()
    assert not p_oldLog.exists()


PRICES_URL = "https://api.jquants.com/v2/equities/bars/daily"


def replyList(x_opener, *x_companies):
    """一覧の応答を1頁分登録する。"""
    x_opener.reply(200, buildPage(list(x_companies)))


def replyPrices(x_opener, x_code, *x_dates):
    """1社の株価の応答を1頁分登録する。"""
    p_bars = [buildBar(f"{x_code}0", day) for day in x_dates]
    x_opener.reply(200, buildPage(p_bars))


def loadPrices(x_dataDir, x_code):
    p_conn = db.connect(x_dataDir / "assethub.db")
    p_prices = store.load_prices(p_conn, x_code)
    p_conn.close()
    return p_prices


def test_002_AC_01_03_fetch_updates_the_list_first(
    deps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    fakeClock.advance(60)
    replyList(fakeOpener, buildCompany("13010", "架空水産", "食料品"))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(deps, ["1301"], False)

    assert loadCompanies(dataDir)["1301"].sector33 == "食料品"
    assert [request.full_url for request in fakeOpener.requests] == [
        MASTER_URL,
        f"{PRICES_URL}?code=1301",
    ]
    assert p_run.command == "fetch"
    assert p_run.failures == []
    # 一覧の呼び出しと株価の呼び出しの間も、設定の秒数を空ける。
    assert fakeOpener.startTimes[1] - fakeOpener.startTimes[0] >= 2


def test_002_AC_02_02_unknown_code_fails_and_the_other_company_is_saved(
    deps, fakeClock, fakeOpener, dataDir, capsys
):
    replyList(fakeOpener, buildCompany("13010"))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_code = entry.main(["data", "fetch", "9999", "1301"], deps)

    assert p_code == 1
    assert [price.trade_date for price in loadPrices(dataDir, "1301")] == [
        date(2026, 12, 21)
    ]
    assert len(fakeOpener.requests) == 2
    p_sections = readResult(dataDir)
    assert p_sections["企業ごと"][2:] == [
        "| 9999 | 失敗 | 保存なし | 保存なし | - |",
        "| 1301 | 成功 | 保存なし | 2026-12-21 | - |",
    ]
    assert p_sections["失敗"][2:] == ["| 9999 | - | - | 一覧にない |"]
    assert capsys.readouterr().out.splitlines()[0] == "成功1件、失敗1件"
    assert ("エラー", "9999", "一覧にない") in readLog(dataDir, fakeClock)


def test_002_AC_02_03_fetch_one_company_shows_its_result(
    deps, fakeClock, fakeOpener, dataDir, capsys
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyPrices(fakeOpener, "1301", "2026-12-18", "2026-12-21")

    p_code = entry.main(["data", "fetch", "1301"], deps)

    assert p_code == 0
    p_sections = readResult(dataDir)
    assert p_sections["実行"][2].endswith("| 取得 | 1301 |")
    assert p_sections["企業ごと"][2:] == ["| 1301 | 成功 | 保存なし | 2026-12-21 | - |"]
    [p_path] = (dataDir / "results").iterdir()
    assert capsys.readouterr().out.splitlines() == [
        "成功1件、失敗0件",
        f"結果ファイル: {p_path}",
    ]
    p_rawPaths = (dataDir / "raw" / "jquants").iterdir()
    assert sorted(path.name.split("_", 1)[1] for path in p_rawPaths) == [
        "master_all_1.json",
        "prices_1301_1.json",
    ]
    assert readLog(dataDir, fakeClock) == [
        ("情報", "data fetch", "始め"),
        ("情報", "企業の一覧", "成功 2社"),
        ("情報", "1301", "株価 成功 2日"),
        ("情報", "data fetch", "終わり: 成功1件、失敗0件"),
    ]


def test_002_SPEC_03_companies_are_fetched_in_order_and_only_once(
    deps, fakeOpener, dataDir, capsys
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyPrices(fakeOpener, "8035", "2026-12-21")
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_code = cli.main(["fetch", "8035", "1301", "8035"], deps)

    assert p_code == 0
    assert [request.full_url for request in fakeOpener.requests[1:]] == [
        f"{PRICES_URL}?code=8035",
        f"{PRICES_URL}?code=1301",
    ]
    p_sections = readResult(dataDir)
    assert p_sections["実行"][2].endswith("| 8035 1301 |")
    assert [row.split(" | ")[0] for row in p_sections["企業ごと"][2:]] == [
        "| 8035",
        "| 1301",
    ]
    assert capsys.readouterr().out.splitlines()[0] == "成功2件、失敗0件"


def test_002_AC_10_01_second_fetch_gets_prices_again(
    deps, fakeClock, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyPrices(fakeOpener, "1301", "2026-12-21")
    service.run_fetch(deps, ["1301"], False)
    fakeClock.advance(24 * 60 * 60)
    replyList(fakeOpener, buildCompany("13010"))
    p_bars = [
        buildBar("13010", "2026-12-21"),
        buildBar("13010", "2026-12-22", 1100, 550, 0.5),
    ]
    fakeOpener.reply(200, buildPage(p_bars))

    p_run = service.run_fetch(deps, ["1301"], False)

    assert fakeOpener.requests[-1].full_url == f"{PRICES_URL}?code=1301"
    p_latest = loadPrices(dataDir, "1301")[-1]
    assert (
        p_latest.trade_date,
        p_latest.close,
        p_latest.adj_close,
        p_latest.adj_factor,
        p_latest.fetched_at.date(),
    ) == (
        date(2026, 12, 22),
        Decimal(1100),
        Decimal(550),
        Decimal("0.5"),
        fakeClock.now().date(),
    )
    assert readSections(p_run.resultPath)["企業ごと"][2:] == [
        "| 1301 | 成功 | 保存なし | 2026-12-22 | - |"
    ]


def test_002_SPEC_27_unexpected_error_in_fetch_is_logged_as_fetch(
    deps, fakeClock, fakeOpener, dataDir
):
    fakeOpener.fail(RuntimeError("壊れた"))

    p_code = cli.main(["fetch", "1301"], deps)

    assert p_code == 1
    assert readLog(dataDir, fakeClock)[-1] == (
        "エラー",
        "data fetch",
        "予想外のエラー: RuntimeError: 壊れた",
    )


def buildPrice(x_clock, x_tradeDate, x_close=Decimal(1000), x_adjClose=Decimal(500)):
    """保存してある1日分の株価。None の値は「データ不足・値が空」。"""
    p_values = {"close": x_close, "adj_close": x_adjClose, "adj_factor": Decimal(1)}
    p_fields = {}
    for name, value in p_values.items():
        p_isEmpty = value is None
        p_fields[name] = value
        p_fields[f"{name}_status"] = store.MISSING if p_isEmpty else store.HAS_VALUE
        p_fields[f"{name}_reason"] = store.EMPTY_REASON if p_isEmpty else None
    return store.Price(
        trade_date=x_tradeDate,
        source=store.JQUANTS_SOURCE,
        fetched_at=x_clock.now(),
        **p_fields,
    )


def buildRun(x_clock, x_command="fetch", **x_fields):
    p_fields = {
        "codes": [],
        "companies": [],
        "failures": [],
        "missingSettings": [],
    }
    p_fields.update(x_fields)
    return result.RunResult(startedAt=x_clock.now(), command=x_command, **p_fields)


def readSections(x_path):
    """見出し（##）ごとの、空でない行。"""
    p_sections = {}
    p_current = None
    for line in x_path.read_text(encoding="utf-8").splitlines():
        if line.startswith("## "):
            p_current = p_sections.setdefault(line[3:], [])
        elif line and p_current is not None:
            p_current.append(line)
    return p_sections


def test_002_AC_02_03_one_company_appears_in_result_file(fakeClock, dataDir):
    p_prices = [
        buildPrice(fakeClock, date(2026, 12, 21)),
        buildPrice(fakeClock, date(2026, 12, 18)),
    ]
    p_run = buildRun(
        fakeClock,
        codes=["1301"],
        companies=[result.CompanyResult("1301", True, p_prices)],
    )

    p_path = result.writeResult(p_run, dataDir, [])

    assert p_path == dataDir / "results" / "20261222T100000_fetch.md"
    assert readSections(p_path) == {
        "実行": [
            "| 実行日時 | 命令の種類 | 指定した証券コード |",
            "| --- | --- | --- |",
            "| 2026-12-22T10:00:00+09:00 | 取得 | 1301 |",
        ],
        "一覧の取得": [
            "| 成否 | 理由 |",
            "| --- | --- |",
            "| 成功 | - |",
        ],
        "企業ごと": [
            "| 証券コード | 成否 | 保存されている年度 | 株価の最新の取引日 | 注意 |",
            "| --- | --- | --- | --- | --- |",
            "| 1301 | 成功 | 保存なし | 2026-12-21 | - |",
        ],
        "失敗": ["なし"],
        "データ不足・要確認": ["なし"],
        "足りない設定": ["なし"],
    }


def test_002_SPEC_31_failures_and_missing_items_are_listed(fakeClock, dataDir):
    p_prices = [
        buildPrice(fakeClock, date(2026, 12, 18), x_close=None, x_adjClose=None)
    ]
    p_run = buildRun(
        fakeClock,
        "refetch",
        codes=["1301", "9999"],
        companies=[
            result.CompanyResult("1301", False, p_prices),
            result.CompanyResult("9999", False, []),
        ],
        failures=[
            result.Failure(result.LIST_TARGET, "J-Quants の取得に失敗", "J-Quants"),
            result.Failure("9999", "一覧にない"),
        ],
        missingSettings=["ASSETHUB_EDINET_API_KEY"],
    )

    p_sections = readSections(result.writeResult(p_run, dataDir, []))

    assert p_sections["実行"][2].endswith("| 取り直し | 1301 9999 |")
    assert p_sections["一覧の取得"][2:] == ["| 失敗 | J-Quants の取得に失敗 |"]
    assert p_sections["企業ごと"][2:] == [
        "| 1301 | 失敗 | 保存なし | 2026-12-18 | - |",
        "| 9999 | 失敗 | 保存なし | 保存なし | - |",
    ]
    assert p_sections["失敗"] == [
        "| 対象 | 失敗した側 | 失敗した年度 | 理由 |",
        "| --- | --- | --- | --- |",
        "| 企業の一覧 | J-Quants | - | J-Quants の取得に失敗 |",
        "| 9999 | - | - | 一覧にない |",
    ]
    assert p_sections["データ不足・要確認"] == [
        "| 証券コード | 決算期または取引日 | 項目 | 状態 | 理由 |",
        "| --- | --- | --- | --- | --- |",
        "| 1301 | 2026-12-18 | 終値 | データ不足 | 値が空 |",
        "| 1301 | 2026-12-18 | 調整後終値 | データ不足 | 値が空 |",
    ]
    assert p_sections["足りない設定"] == [
        "| 項目の名前 |",
        "| --- |",
        "| ASSETHUB_EDINET_API_KEY |",
    ]


def test_002_SPEC_31_each_run_makes_a_new_file(fakeClock, dataDir):
    p_first = result.writeResult(buildRun(fakeClock, "list"), dataDir, [])
    p_firstText = p_first.read_text(encoding="utf-8")
    p_later = buildRun(fakeClock, "list", missingSettings=["ASSETHUB_JQUANTS_API_KEY"])

    p_second = result.writeResult(p_later, dataDir, [])
    p_third = result.writeResult(p_later, dataDir, [])

    assert [p_first.name, p_second.name, p_third.name] == [
        "20261222T100000_list.md",
        "20261222T100000_list_2.md",
        "20261222T100000_list_3.md",
    ]
    assert p_first.read_text(encoding="utf-8") == p_firstText


def test_002_SPEC_27_result_file_hides_keys_and_keeps_table_shape(fakeClock, dataDir):
    p_reason = f"失敗 {FAKE_KEY}\nfake%20key%2F%2B%7C1 a|b"
    p_run = buildRun(
        fakeClock,
        codes=[FAKE_KEY],
        failures=[result.Failure("1301", p_reason, "J-Quants")],
    )

    p_path = result.writeResult(p_run, dataDir, [FAKE_KEY, None])

    p_sections = readSections(p_path)
    assert p_sections["実行"][2].endswith("| *** |")
    assert p_sections["失敗"][2:] == [r"| 1301 | J-Quants | - | 失敗 *** *** a\|b |"]
    assert "fake" not in p_path.read_text(encoding="utf-8")


MISSING_KEY_REASON = "足りない設定：ASSETHUB_JQUANTS_API_KEY"


def replyFourTimes(x_opener, x_status=500, x_body=b"{}"):
    """1回の呼び出しと再試行3回の、すべてを失敗にする。"""
    for _ in range(4):
        x_opener.reply(x_status, x_body)


def savePrices(x_dataDir, x_clock, x_code, x_tradeDate):
    """前の実行で保存した株価を作る。"""
    p_row = jquants.PriceRow(x_tradeDate, Decimal(1000), Decimal(500), Decimal(1))
    p_conn = db.connect(x_dataDir / "assethub.db")
    store.save_prices(p_conn, x_code, [p_row], x_clock.now())
    p_conn.close()


def test_002_AC_24_01_no_saved_list_and_list_error_fails_all_companies(
    deps, fakeClock, fakeOpener, dataDir, capsys
):
    replyFourTimes(fakeOpener)

    p_code = cli.main(["fetch", "1301", "8035"], deps)

    assert p_code == 1
    assert [request.full_url for request in fakeOpener.requests] == [MASTER_URL] * 4
    p_sections = readResult(dataDir)
    p_listReason = "J-Quants の取得に失敗: HTTP 500"
    assert p_sections["一覧の取得"][2:] == [f"| 失敗 | {p_listReason} |"]
    assert p_sections["企業ごと"][2:] == [
        "| 1301 | 失敗 | 保存なし | 保存なし | - |",
        "| 8035 | 失敗 | 保存なし | 保存なし | - |",
    ]
    assert p_sections["失敗"][2:] == [
        f"| 企業の一覧 | J-Quants | - | {p_listReason} |",
        "| 1301 | - | - | 企業の一覧がない |",
        "| 8035 | - | - | 企業の一覧がない |",
    ]
    assert capsys.readouterr().out.splitlines()[0] == "成功0件、失敗3件"
    assert ("エラー", "8035", "企業の一覧がない") in readLog(dataDir, fakeClock)


def test_002_AC_24_02_saved_list_is_used_when_list_fetch_fails(
    deps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(deps, ["1301"], False)

    assert fakeOpener.requests[-1].full_url == f"{PRICES_URL}?code=1301"
    assert [price.trade_date for price in loadPrices(dataDir, "1301")] == [
        date(2026, 12, 21)
    ]
    assert [failure.target for failure in p_run.failures] == [result.LIST_TARGET]
    assert readResult(dataDir)["企業ごと"][2:] == [
        "| 1301 | 成功 | 保存なし | 2026-12-21 | - |"
    ]


def test_002_SPEC_01_company_only_in_the_saved_list_is_fetched(
    deps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    replyList(fakeOpener, buildCompany("80350"))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(deps, ["1301"], False)

    assert p_run.failures == []
    assert len(loadPrices(dataDir, "1301")) == 1


def test_002_AC_10_02_price_error_keeps_saved_prices_and_shows_latest_date(
    deps, fakeClock, fakeOpener, dataDir
):
    savePrices(dataDir, fakeClock, "1301", date(2026, 12, 18))
    p_saved = loadPrices(dataDir, "1301")
    fakeClock.advance(60)
    replyList(fakeOpener, buildCompany("13010"))
    replyFourTimes(fakeOpener)

    p_run = service.run_fetch(deps, ["1301"], False)

    p_reason = "J-Quants の取得に失敗: HTTP 500"
    assert loadPrices(dataDir, "1301") == p_saved
    assert p_run.failures == [result.Failure("1301", p_reason, "J-Quants")]
    p_sections = readResult(dataDir)
    assert p_sections["企業ごと"][2:] == ["| 1301 | 失敗 | 保存なし | 2026-12-18 | - |"]
    assert p_sections["失敗"][2:] == [f"| 1301 | J-Quants | - | {p_reason} |"]
    assert ("エラー", "1301", p_reason) in readLog(dataDir, fakeClock)


def test_002_AC_13_02_price_fetch_stops_after_four_calls_and_next_company_runs(
    deps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "8035", "2026-12-21")

    p_run = service.run_fetch(deps, ["1301", "8035"], False)

    assert [request.full_url for request in fakeOpener.requests[1:]] == [
        *[f"{PRICES_URL}?code=1301"] * 4,
        f"{PRICES_URL}?code=8035",
    ]
    p_sections = readResult(dataDir)
    assert p_sections["企業ごと"][2:] == [
        "| 1301 | 失敗 | 保存なし | 保存なし | - |",
        "| 8035 | 成功 | 保存なし | 2026-12-21 | - |",
    ]
    assert p_sections["失敗"][2:] == [
        "| 1301 | J-Quants | - | J-Quants の取得に失敗: HTTP 500 |"
    ]
    assert p_run.successCount == 1


def test_002_AC_16_02_out_of_plan_is_reported_and_processing_continues(
    deps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    p_body = b'{"message": "This API is not available on your subscription."}'
    replyFourTimes(fakeOpener, 403, p_body)
    replyPrices(fakeOpener, "8035", "2026-12-21")

    service.run_fetch(deps, ["1301", "8035"], False)

    p_sections = readResult(dataDir)
    assert p_sections["失敗"][2:] == [
        "| 1301 | J-Quants | - | J-Quants の取得に失敗: プランの範囲外（HTTP 403） |"
    ]
    assert p_sections["企業ごと"][-1] == "| 8035 | 成功 | 保存なし | 2026-12-21 | - |"


def test_002_SPEC_26_price_save_error_fails_only_that_company(
    deps, fakeClock, fakeOpener, dataDir
):
    savePrices(dataDir, fakeClock, "1301", date(2026, 12, 18))
    p_saved = loadPrices(dataDir, "1301")
    p_conn = db.connect(dataDir / "assethub.db")
    p_conn.execute(
        "CREATE TRIGGER block_price BEFORE INSERT ON price WHEN NEW.code = '1301'"
        " BEGIN SELECT RAISE(ABORT, 'blocked'); END"
    )
    p_conn.close()
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyPrices(fakeOpener, "1301", "2026-12-21")
    replyPrices(fakeOpener, "8035", "2026-12-21")

    p_run = service.run_fetch(deps, ["1301", "8035"], False)

    assert loadPrices(dataDir, "1301") == p_saved
    assert len(loadPrices(dataDir, "8035")) == 1
    assert p_run.failures == [
        result.Failure("1301", "保存に失敗: IntegrityError", "保存")
    ]
    assert readResult(dataDir)["企業ごと"][2:] == [
        "| 1301 | 失敗 | 保存なし | 2026-12-18 | - |",
        "| 8035 | 成功 | 保存なし | 2026-12-21 | - |",
    ]


def test_002_SPEC_04_raw_file_error_fails_only_that_company(
    deps, fakeOpener, dataDir, monkeypatch
):
    p_save = RawFiles.saveResponse

    def failFor1301(self, x_kind, x_code, x_page, x_content):
        if x_code == "1301":
            raise PermissionError("書けない")
        return p_save(self, x_kind, x_code, x_page, x_content)

    monkeypatch.setattr(RawFiles, "saveResponse", failFor1301)
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyPrices(fakeOpener, "1301", "2026-12-21")
    replyPrices(fakeOpener, "8035", "2026-12-21")

    p_run = service.run_fetch(deps, ["1301", "8035"], False)

    assert p_run.failures == [
        result.Failure("1301", "保存に失敗: PermissionError", "保存")
    ]
    assert loadPrices(dataDir, "1301") == []
    assert len(loadPrices(dataDir, "8035")) == 1


def test_002_AC_14_03_fetch_without_jquants_key_calls_nothing(
    fakeClock, fakeOpener, dataDir, capsys
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    p_deps = buildDeps(fakeClock, fakeOpener, dataDir, x_jquantsKey=None)

    p_code = cli.main(["fetch", "1301", "9999"], p_deps)

    assert p_code == 1
    assert fakeOpener.requests == []
    assert capsys.readouterr().out.splitlines()[0] == MISSING_KEY_REASON
    p_sections = readResult(dataDir)
    assert p_sections["足りない設定"][2:] == ["| ASSETHUB_JQUANTS_API_KEY |"]
    assert p_sections["一覧の取得"][2:] == [f"| 失敗 | {MISSING_KEY_REASON} |"]
    assert p_sections["失敗"][2:] == [
        f"| 企業の一覧 | J-Quants | - | {MISSING_KEY_REASON} |",
        f"| 1301 | J-Quants | - | {MISSING_KEY_REASON} |",
        "| 9999 | - | - | 一覧にない |",
    ]


def test_002_SPEC_02_missing_key_without_saved_list_fails_all_companies(
    fakeClock, fakeOpener, dataDir
):
    p_deps = buildDeps(fakeClock, fakeOpener, dataDir, x_jquantsKey=None)

    p_run = service.run_fetch(p_deps, ["1301"], False)

    assert fakeOpener.requests == []
    assert p_run.failures[1:] == [result.Failure("1301", "企業の一覧がない")]


def buildDocumentRow(x_docId, x_code, x_periodEnd, x_hasXbrl=True):
    """書類一覧の有価証券報告書の1行。"""
    return edinet.DocumentRow(
        x_docId,
        f"E{x_code}0",
        f"{x_code}0",
        "120",
        None,
        date(x_periodEnd.year - 1, 4, 1),
        x_periodEnd,
        datetime(x_periodEnd.year, 6, 25, 10, 0, tzinfo=JST),
        x_hasXbrl,
        False,
        True,
    )


def buildYearRows(x_periodEnd, x_rows=()):
    p_start = date(x_periodEnd.year - 1, 4, 1)
    return extract.YearRows(p_start, x_periodEnd, "日本基準", True, list(x_rows))


def saveYear(x_dataDir, x_clock, x_code, x_periodEnd, x_items):
    """前の実行で保存した年度を作る。値のある項目は入れない。"""
    p_report = buildDocumentRow(f"S{x_code}{x_periodEnd.year}", x_code, x_periodEnd)
    p_plan = documents.YearPlan(
        x_periodEnd, documents.CURRENT_VALUE, p_report, [], False
    )
    p_conn = db.connect(x_dataDir / "assethub.db")
    store.save_year(
        p_conn, x_code, p_plan, buildYearRows(x_periodEnd), x_items, x_clock.now()
    )
    p_conn.close()


def buildFinYear(x_clock, x_periodEnd, x_items):
    return store.FinYear(
        buildYearRows(x_periodEnd),
        x_items,
        documents.CURRENT_VALUE,
        "S100TEST",
        x_clock.now(),
        store.EDINET_SOURCE,
        x_clock.now(),
    )


def test_002_AC_02_01_result_file_shows_success_and_saved_years_of_two_companies(
    deps, fakeClock, fakeOpener, dataDir
):
    for periodEnd in (date(2025, 3, 31), date(2026, 3, 31)):
        saveYear(dataDir, fakeClock, "1301", periodEnd, {})
    saveYear(
        dataDir,
        fakeClock,
        "8035",
        date(2026, 3, 31),
        {"operating_income": derive.notWritten()},
    )
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyPrices(fakeOpener, "1301", "2026-12-21")
    replyPrices(fakeOpener, "8035", "2026-12-21")

    p_run = service.run_fetch(deps, ["1301", "8035"], False)

    p_sections = readSections(p_run.resultPath)
    assert p_sections["企業ごと"][2:] == [
        "| 1301 | 成功 | 2026-03-31 2025-03-31 | 2026-12-21 | - |",
        "| 8035 | 成功 | 2026-03-31 | 2026-12-21 | - |",
    ]
    assert p_sections["データ不足・要確認"][2:] == [
        "| 8035 | 2026-03-31 | 営業利益 | データ不足 | 書類に記載がない |"
    ]


def test_002_SPEC_31_all_missing_and_review_items_of_saved_years_are_listed(
    fakeClock, dataDir
):
    p_newItems = {
        "operating_income": derive.ItemResult(
            None, derive.NEEDS_REVIEW, "数値として読めない：1,000"
        ),
        "net_sales": derive.ItemResult(100, derive.HAS_VALUE),
        "cash_and_deposits": derive.notWritten(),
    }
    p_years = [
        buildFinYear(fakeClock, date(2026, 3, 31), p_newItems),
        buildFinYear(fakeClock, date(2014, 3, 31), {"eps": derive.notWritten()}),
    ]
    p_prices = [buildPrice(fakeClock, date(2026, 12, 21), x_close=None)]
    p_company = result.CompanyResult("1301", True, p_prices, p_years)
    p_run = buildRun(fakeClock, codes=["1301"], companies=[p_company])

    p_sections = readSections(result.writeResult(p_run, dataDir, []))

    assert p_sections["データ不足・要確認"][2:] == [
        "| 1301 | 2026-03-31 | 現金及び預金 | データ不足 | 書類に記載がない |",
        "| 1301 | 2026-03-31 | 営業利益 | 要確認 | 数値として読めない：1,000 |",
        "| 1301 | 2014-03-31 | 1株あたり利益 | データ不足 | 書類に記載がない |",
        "| 1301 | 2026-12-21 | 終値 | データ不足 | 値が空 |",
    ]


def test_002_SPEC_05_failure_shows_the_side_and_the_failed_year(fakeClock, dataDir):
    p_failure = result.Failure(
        "1301", "EDINET の取得に失敗: HTTP 500", "EDINET", date(2025, 3, 31)
    )
    p_run = buildRun(fakeClock, failures=[p_failure])

    p_sections = readSections(result.writeResult(p_run, dataDir, []))

    assert p_sections["失敗"][2:] == [
        "| 1301 | EDINET | 2025-03-31 | EDINET の取得に失敗: HTTP 500 |"
    ]


def test_002_AC_05_02_value_without_document_id_is_not_saved_and_reason_is_shown(
    fakeClock, dataDir
):
    p_periodEnd = date(2026, 3, 31)
    p_row = extract.Row(
        extract.NO_SECTION, "c:NetSales", False, "売上高", 100, None, 1, 1
    )
    p_report = buildDocumentRow("S100TEST", "1301", p_periodEnd)
    p_plan = documents.YearPlan(
        p_periodEnd, documents.CURRENT_VALUE, p_report, [], False
    )
    p_items = {"net_sales": derive.ItemResult(100, derive.HAS_VALUE)}
    p_conn = db.connect(dataDir / "assethub.db")

    with pytest.raises(store.MissingDocumentId) as p_info:
        store.save_year(
            p_conn,
            "1301",
            p_plan,
            buildYearRows(p_periodEnd, [p_row]),
            p_items,
            fakeClock.now(),
        )

    assert store.load_years(p_conn, "1301") == []
    p_conn.close()
    p_failure = result.missingIdFailure(p_info.value, p_periodEnd)
    p_company = result.CompanyResult("1301", False, [])
    p_run = buildRun(fakeClock, companies=[p_company], failures=[p_failure])
    p_sections = readSections(result.writeResult(p_run, dataDir, []))
    assert p_sections["失敗"][2:] == [
        "| 1301 | 保存 | 2026-03-31 | 書類 ID がない: 売上高, 行:売上高 |"
    ]


def test_002_SPEC_17_four_notices_are_shown_with_period_and_document(
    fakeClock, dataDir
):
    p_periodEnd = date(2026, 3, 31)
    p_notices = [
        documents.Notice(documents.NO_XBRL_REPORT, p_periodEnd, "S100AAAA"),
        documents.Notice(documents.NO_XBRL_CORRECTION, p_periodEnd, "S100BBBB"),
        documents.Notice(documents.WITHDRAWN_SOURCE, p_periodEnd, "S100CCCC"),
        documents.Notice(documents.UNKNOWN_PARENT, None, "S100DDDD"),
    ]
    p_company = result.CompanyResult("1301", True, [], notices=p_notices)
    p_run = buildRun(fakeClock, companies=[p_company])

    p_sections = readSections(result.writeResult(p_run, dataDir, []))

    p_texts = [
        "有価証券報告書に読めるデータがない（決算期 2026-03-31、書類 ID S100AAAA）",
        "訂正報告書に読めるデータがない（決算期 2026-03-31、書類 ID S100BBBB）",
        "元の書類が取り下げられた（決算期 2026-03-31、書類 ID S100CCCC）",
        "訂正の元の書類が分からない（書類 ID S100DDDD）",
    ]
    p_cell = " / ".join(p_texts)
    assert p_sections["企業ごと"][2:] == [
        f"| 1301 | 成功 | 保存なし | 保存なし | {p_cell} |"
    ]
    assert p_run.successCount == 1


def test_002_SPEC_05_notice_of_a_report_without_xbrl_does_not_fail_the_company(
    deps, fakeClock, fakeOpener, dataDir, capsys
):
    p_report = buildDocumentRow("S100AAAA", "1301", date(2026, 3, 31), False)
    p_conn = db.connect(dataDir / "assethub.db")
    documents.saveDay(p_conn, date(2026, 12, 21), [p_report], fakeClock.now())
    p_conn.close()
    replyList(fakeOpener, buildCompany("13010"))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_code = cli.main(["fetch", "1301"], deps)

    assert p_code == 0
    assert capsys.readouterr().out.splitlines()[0] == "成功1件、失敗0件"
    p_notice = (
        "有価証券報告書に読めるデータがない（決算期 2026-03-31、書類 ID S100AAAA）"
    )
    assert readResult(dataDir)["企業ごと"][2:] == [
        f"| 1301 | 成功 | 保存なし | 2026-12-21 | {p_notice} |"
    ]
