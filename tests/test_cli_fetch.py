"""命令から結果ファイルまでの通し。"""

import os
import re
import shutil
import sqlite3
import subprocess
import sys
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import pytest
from builders import (
    buildBar,
    buildBondSchedule,
    buildCompany,
    buildDebtRow,
    buildDebtSchedule,
    buildDebtTable,
    buildDocument,
    buildDocumentList,
    buildFact,
    buildPage,
    buildScheduleTable,
    buildShareClass,
    buildWithdrawalNotice,
    buildXbrlZip,
    buildZip,
)
from conftest import FakeResponse

from assethub import config, db
from assethub.clock import JST
from assethub.data import derive, documents, extract, items, result, store, xbrl
from assethub.data.raw_files import RawFiles
from assethub.integrations import edinet, jquants
from assethub.logs import DayLog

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


class NoNewDocumentsOpener:
    """EDINET の書類一覧には0件で答え、ほかの呼び出しは x_opener に渡す。"""

    def __init__(self, x_opener):
        self.opener = x_opener

    def open(self, x_request, timeout=None):
        if x_request.full_url.startswith(f"{edinet.BASE_URL}/documents.json"):
            return FakeResponse(200, buildDocumentList([]), "application/json")
        return self.opener.open(x_request, timeout=timeout)


@pytest.fixture
def priceDeps(fakeClock, fakeOpener, dataDir):
    """株価を確かめる命令の部品。

    1301 と 8035 の有価証券報告書は取得済みで、EDINET の呼び出しは記録しない。
    """
    markScanned(dataDir, fakeClock, date(2026, 12, 20))
    seedReports(
        dataDir,
        fakeClock,
        buildDocumentRow("SEED1301", "1301", date(2026, 3, 31)),
        buildDocumentRow("SEED8035", "8035", date(2026, 3, 31)),
    )
    p_deps = buildDeps(fakeClock, NoNewDocumentsOpener(fakeOpener), dataDir)
    # J-Quants の間隔を確かめるテストのために、EDINET の呼び出しでは時計を進めない。
    p_settings = replace(p_deps.settings, edinet_api_key=EDINET_KEY, edinet_interval=0)
    return replace(p_deps, settings=p_settings)


def seedReports(x_dataDir, x_clock, *x_reports):
    """前の実行で索引に入り、取得済みになった書類を作る。"""
    p_conn = db.connect(x_dataDir / "assethub.db")
    documents.saveDay(p_conn, date(2026, 12, 20), list(x_reports), x_clock.now())
    with db.transaction(p_conn):
        p_conn.executemany(
            "UPDATE edinet_document SET fetched_at = ? WHERE doc_id = ?",
            [(x_clock.now().isoformat(), report.doc_id) for report in x_reports],
        )
    p_conn.close()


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
        # --refetch は fetch だけの指定（002-AC-18-01、002-SPEC-31）。
        ["data", "list", "--refetch"],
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
    priceDeps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    fakeClock.advance(60)
    replyList(fakeOpener, buildCompany("13010", "架空水産", "食料品"))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(priceDeps, ["1301"], False)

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
    priceDeps, fakeClock, fakeOpener, dataDir, capsys
):
    replyList(fakeOpener, buildCompany("13010"))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_code = entry.main(["data", "fetch", "9999", "1301"], priceDeps)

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
    priceDeps, fakeClock, fakeOpener, dataDir, capsys
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyPrices(fakeOpener, "1301", "2026-12-18", "2026-12-21")

    p_code = entry.main(["data", "fetch", "1301"], priceDeps)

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
        ("情報", "書類一覧", "成功 2日 0件"),
        ("情報", "1301", "財務 成功 書類0件 0年度"),
        ("情報", "1301", "株価 成功 2日"),
        ("情報", "data fetch", "終わり: 成功1件、失敗0件"),
    ]


def test_002_SPEC_03_companies_are_fetched_in_order_and_only_once(
    priceDeps, fakeOpener, dataDir, capsys
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyPrices(fakeOpener, "8035", "2026-12-21")
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_code = cli.main(["fetch", "8035", "1301", "8035"], priceDeps)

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
    priceDeps, fakeClock, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyPrices(fakeOpener, "1301", "2026-12-21")
    service.run_fetch(priceDeps, ["1301"], False)
    fakeClock.advance(24 * 60 * 60)
    replyList(fakeOpener, buildCompany("13010"))
    p_bars = [
        buildBar("13010", "2026-12-21"),
        buildBar("13010", "2026-12-22", 1100, 550, 0.5),
    ]
    fakeOpener.reply(200, buildPage(p_bars))

    p_run = service.run_fetch(priceDeps, ["1301"], False)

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
    finDeps, fakeClock, fakeOpener, dataDir, capsys
):
    replyFourTimes(fakeOpener)

    p_code = cli.main(["fetch", "1301", "8035"], finDeps)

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
    priceDeps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(priceDeps, ["1301"], False)

    assert fakeOpener.requests[-1].full_url == f"{PRICES_URL}?code=1301"
    assert [price.trade_date for price in loadPrices(dataDir, "1301")] == [
        date(2026, 12, 21)
    ]
    assert [failure.target for failure in p_run.failures] == [result.LIST_TARGET]
    assert readResult(dataDir)["企業ごと"][2:] == [
        "| 1301 | 成功 | 保存なし | 2026-12-21 | - |"
    ]


def test_002_SPEC_01_company_only_in_the_saved_list_is_fetched(
    priceDeps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    replyList(fakeOpener, buildCompany("80350"))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(priceDeps, ["1301"], False)

    assert p_run.failures == []
    assert len(loadPrices(dataDir, "1301")) == 1


def test_002_AC_10_02_price_error_keeps_saved_prices_and_shows_latest_date(
    priceDeps, fakeClock, fakeOpener, dataDir
):
    savePrices(dataDir, fakeClock, "1301", date(2026, 12, 18))
    p_saved = loadPrices(dataDir, "1301")
    fakeClock.advance(60)
    replyList(fakeOpener, buildCompany("13010"))
    replyFourTimes(fakeOpener)

    p_run = service.run_fetch(priceDeps, ["1301"], False)

    p_reason = "J-Quants の取得に失敗: HTTP 500"
    assert loadPrices(dataDir, "1301") == p_saved
    assert p_run.failures == [result.Failure("1301", p_reason, "J-Quants")]
    p_sections = readResult(dataDir)
    assert p_sections["企業ごと"][2:] == ["| 1301 | 失敗 | 保存なし | 2026-12-18 | - |"]
    assert p_sections["失敗"][2:] == [f"| 1301 | J-Quants | - | {p_reason} |"]
    assert ("エラー", "1301", p_reason) in readLog(dataDir, fakeClock)


def test_002_AC_13_02_price_fetch_stops_after_four_calls_and_next_company_runs(
    priceDeps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "8035", "2026-12-21")

    p_run = service.run_fetch(priceDeps, ["1301", "8035"], False)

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
    priceDeps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    p_body = b'{"message": "This API is not available on your subscription."}'
    replyFourTimes(fakeOpener, 403, p_body)
    replyPrices(fakeOpener, "8035", "2026-12-21")

    service.run_fetch(priceDeps, ["1301", "8035"], False)

    p_sections = readResult(dataDir)
    assert p_sections["失敗"][2:] == [
        "| 1301 | J-Quants | - | J-Quants の取得に失敗: プランの範囲外（HTTP 403） |"
    ]
    assert p_sections["企業ごと"][-1] == "| 8035 | 成功 | 保存なし | 2026-12-21 | - |"


def test_002_SPEC_26_price_save_error_fails_only_that_company(
    priceDeps, fakeClock, fakeOpener, dataDir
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

    p_run = service.run_fetch(priceDeps, ["1301", "8035"], False)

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
    priceDeps, fakeOpener, dataDir, monkeypatch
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

    p_run = service.run_fetch(priceDeps, ["1301", "8035"], False)

    assert p_run.failures == [
        result.Failure("1301", "保存に失敗: PermissionError", "保存")
    ]
    assert loadPrices(dataDir, "1301") == []
    assert len(loadPrices(dataDir, "8035")) == 1


def test_002_AC_14_03_fetch_without_jquants_key_calls_nothing(
    priceDeps, fakeClock, fakeOpener, dataDir, capsys
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    p_settings = replace(priceDeps.settings, jquants_api_key=None)
    p_deps = replace(priceDeps, settings=p_settings)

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
    priceDeps, fakeClock, fakeOpener, dataDir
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
    # 保存済みの年度の出どころは、本物と同じく書類の索引にある。
    seedReports(
        dataDir,
        fakeClock,
        buildDocumentRow("S13012025", "1301", date(2025, 3, 31)),
        buildDocumentRow("S13012026", "1301", date(2026, 3, 31)),
        buildDocumentRow("S80352026", "8035", date(2026, 3, 31)),
    )
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyPrices(fakeOpener, "1301", "2026-12-21")
    replyPrices(fakeOpener, "8035", "2026-12-21")

    p_run = service.run_fetch(priceDeps, ["1301", "8035"], False)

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
    finDeps, fakeClock, fakeOpener, dataDir, capsys
):
    p_report = buildDocumentRow("S100AAAA", "1301", date(2026, 3, 31), False)
    p_conn = db.connect(dataDir / "assethub.db")
    documents.saveDay(p_conn, date(2026, 12, 21), [p_report], fakeClock.now())
    p_conn.close()
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_code = cli.main(["fetch", "1301"], finDeps)

    assert p_code == 0
    assert capsys.readouterr().out.splitlines()[0] == "成功1件、失敗0件"
    p_notice = (
        "有価証券報告書に読めるデータがない（決算期 2026-03-31、書類 ID S100AAAA）"
    )
    assert readResult(dataDir)["企業ごと"][2:] == [
        f"| 1301 | 成功 | 保存なし | 2026-12-21 | {p_notice} |"
    ]


# ここから財務の通し（002-T-32）。
EDINET_KEY = "fake-edinet-key"
CURRENT_END = date(2026, 3, 31)
PRIOR_END = date(2025, 3, 31)


@pytest.fixture
def finDeps(fakeClock, fakeOpener, dataDir):
    """EDINET の鍵もある命令の部品。書類一覧は、前日と当日だけが未取得。"""
    markScanned(dataDir, fakeClock, date(2026, 12, 20))
    p_deps = buildDeps(fakeClock, fakeOpener, dataDir)
    p_settings = replace(p_deps.settings, edinet_api_key=EDINET_KEY)
    return replace(p_deps, settings=p_settings)


def markScanned(x_dataDir, x_clock, x_lastDay):
    """x_lastDay までの書類一覧は、前の実行で見終わったことにする。"""
    p_conn = db.connect(x_dataDir / "assethub.db")
    p_day = documents.firstDay(x_clock.now().date())
    with db.transaction(p_conn):
        while p_day <= x_lastDay:
            p_conn.execute(
                "INSERT INTO edinet_scan (file_date, scanned_at) VALUES (?, ?)",
                (p_day.isoformat(), x_clock.now().isoformat()),
            )
            p_day += timedelta(days=1)
    p_conn.close()


def buildReport(x_docId, x_code, x_year=2026, x_parentId=None):
    """書類一覧の、x_year の3月期の有価証券報告書。x_parentId があれば、その訂正。"""
    p_month = "06" if x_parentId is None else "08"
    return buildDocument(
        x_docId,
        edinetCode=f"E{x_code}0",
        secCode=f"{x_code}0",
        docTypeCode="120" if x_parentId is None else "130",
        parentDocID=x_parentId,
        periodStart=f"{x_year - 1}-04-01",
        periodEnd=f"{x_year}-03-31",
        submitDateTime=f"{x_year}-{p_month}-25 15:00",
    )


def buildJapanZip(x_base=1000, x_yearsBack=0, x_columns=("CurrentYear", "Prior1Year")):
    """日本基準の書類。前期の値は、当期より100小さい（単位は百万円）。

    x_columns は、値を書く列（当期、前期）。
    """
    p_facts = []
    p_offsets = {"CurrentYear": 0, "Prior1Year": -100}
    for context in x_columns:
        p_value = (x_base + p_offsets[context]) * 1_000_000
        p_facts.append(buildFact("jppfs_cor:Assets", p_value, f"{context}Instant"))
        p_facts.append(
            buildFact("jppfs_cor:NetSales", p_value * 2, f"{context}Duration")
        )
    return buildXbrlZip(p_facts, x_yearsBack=x_yearsBack)


def buildIfrsZip():
    """IFRS の書類。"""
    p_facts = [
        buildFact("jpigp_cor:AssetsIFRS", 5_000_000_000),
        buildFact("jpigp_cor:AssetsIFRS", 4_000_000_000, "Prior1YearInstant"),
        buildFact("jpigp_cor:RevenueIFRS", 7_000_000_000, "CurrentYearDuration"),
        buildFact("jpigp_cor:RevenueIFRS", 6_000_000_000, "Prior1YearDuration"),
    ]
    return buildXbrlZip(p_facts, x_standard="IFRS")


def replyDocumentLists(x_opener, *x_documents):
    """前日の一覧に x_documents、当日の一覧は0件。"""
    for results in (list(x_documents), []):
        x_opener.reply(200, buildDocumentList(results))


def replyZip(x_opener, x_content):
    x_opener.reply(200, x_content, "application/octet-stream")


def replyCompany(x_opener, x_code, *x_zips):
    """1社の書類のダウンロードと、株価の応答。"""
    for content in x_zips:
        replyZip(x_opener, content)
    replyPrices(x_opener, x_code, "2026-12-21")


def replyTwoCompanies(x_opener):
    """日本基準の 1301 と、IFRS の 8035。"""
    replyList(x_opener, buildCompany("13010"), buildCompany("80350"))
    replyDocumentLists(
        x_opener, buildReport("S100JPAA", "1301"), buildReport("S100IFRS", "8035")
    )
    replyCompany(x_opener, "1301", buildJapanZip())
    replyCompany(x_opener, "8035", buildIfrsZip())


def loadYears(x_dataDir, x_code):
    p_conn = db.connect(x_dataDir / "assethub.db")
    p_years = store.load_years(p_conn, x_code)
    p_conn.close()
    return p_years


def loadFetchedIds(x_dataDir):
    """取得済みになった書類 ID。"""
    p_conn = db.connect(x_dataDir / "assethub.db")
    p_rows = p_conn.execute(
        "SELECT doc_id FROM edinet_document WHERE fetched_at IS NOT NULL"
    )
    p_ids = sorted(row[0] for row in p_rows)
    p_conn.close()
    return p_ids


def valuesOf(x_year, *x_names):
    return [x_year.items[name].value for name in x_names]


def documentUrls(x_opener):
    """呼び出した書類の URL の、書類 ID。"""
    return [
        request.full_url.split("/documents/")[1].split("?")[0]
        for request in x_opener.requests
        if "/documents/" in request.full_url
    ]


def test_002_AC_02_01_two_companies_are_fetched_with_financials_and_prices(
    finDeps, fakeOpener, dataDir, capsys
):
    replyTwoCompanies(fakeOpener)

    p_code = cli.main(["fetch", "1301", "8035"], finDeps)

    assert p_code == 0
    p_sections = readResult(dataDir)
    assert p_sections["企業ごと"][2:] == [
        "| 1301 | 成功 | 2026-03-31 2025-03-31 | 2026-12-21 | - |",
        "| 8035 | 成功 | 2026-03-31 2025-03-31 | 2026-12-21 | - |",
    ]
    assert "| 1301 | 2026-03-31 | 営業利益 |" in "\\n".join(
        p_sections["データ不足・要確認"]
    )
    assert capsys.readouterr().out.splitlines()[0] == "成功2件、失敗0件"
    assert documentUrls(fakeOpener) == ["S100JPAA", "S100IFRS"]


def test_002_AC_04_01_japanese_and_ifrs_values_match_the_documents(
    finDeps, fakeOpener, dataDir
):
    replyTwoCompanies(fakeOpener)

    service.run_fetch(finDeps, ["1301", "8035"], False)

    p_saved = {
        code: [
            (
                year.rows.period_end,
                year.rows.standard,
                year.value_kind,
                year.doc_id,
                valuesOf(year, "total_assets", "net_sales"),
            )
            for year in loadYears(dataDir, code)
        ]
        for code in ("1301", "8035")
    }
    p_prior = documents.PRIOR_VALUE
    p_current = documents.CURRENT_VALUE
    assert p_saved == {
        "1301": [
            (CURRENT_END, "日本基準", p_current, "S100JPAA", [10**9, 2 * 10**9]),
            (PRIOR_END, "日本基準", p_prior, "S100JPAA", [9 * 10**8, 18 * 10**8]),
        ],
        "8035": [
            (CURRENT_END, "IFRS", p_current, "S100IFRS", [5 * 10**9, 7 * 10**9]),
            (PRIOR_END, "IFRS", p_prior, "S100IFRS", [4 * 10**9, 6 * 10**9]),
        ],
    }


def test_002_AC_03_01_three_companies_all_succeed(finDeps, fakeOpener, dataDir, capsys):
    p_codes = ["1301", "8035", "9433"]
    replyList(fakeOpener, *[buildCompany(f"{code}0") for code in p_codes])
    replyDocumentLists(
        fakeOpener, *[buildReport(f"S100{code}", code) for code in p_codes]
    )
    for code in p_codes:
        replyCompany(fakeOpener, code, buildJapanZip())

    p_code = cli.main(["fetch", *p_codes], finDeps)

    assert p_code == 0
    assert capsys.readouterr().out.splitlines()[0] == "成功3件、失敗0件"
    assert readResult(dataDir)["失敗"] == ["なし"]
    assert [len(loadYears(dataDir, code)) for code in p_codes] == [2, 2, 2]


def test_002_AC_05_01_every_saved_number_has_source_time_and_document(
    finDeps, fakeOpener, dataDir
):
    replyTwoCompanies(fakeOpener)

    service.run_fetch(finDeps, ["1301", "8035"], False)

    p_conn = db.connect(dataDir / "assethub.db")
    for table in ("fin_value", "fin_row"):
        p_rows = p_conn.execute(
            f"SELECT source, fetched_at, doc_id FROM {table} WHERE value IS NOT NULL"
        ).fetchall()
        assert p_rows
        assert all(all(row) and row[0] == "EDINET" for row in p_rows)
    p_prices = p_conn.execute("SELECT source, fetched_at FROM price").fetchall()
    assert p_prices
    assert all(all(row) for row in p_prices)
    p_conn.close()


def test_002_AC_15_01_financials_and_prices_are_both_saved(
    finDeps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildReport("S100JPAA", "1301"))
    replyCompany(fakeOpener, "1301", buildJapanZip())

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert len(loadYears(dataDir, "1301")) == 2
    assert len(loadPrices(dataDir, "1301")) == 1
    assert loadFetchedIds(dataDir) == ["S100JPAA"]


def test_002_AC_17_01_all_numbers_of_successful_years_can_be_read(
    finDeps, fakeOpener, dataDir
):
    replyTwoCompanies(fakeOpener)

    p_run = service.run_fetch(finDeps, ["1301", "8035"], False)

    assert [len(company.years) for company in p_run.companies] == [2, 2]
    for company in p_run.companies:
        assert loadYears(dataDir, company.code) == list(company.years)
        for year in company.years:
            assert len(year.items) == len(items.ITEMS)
            assert all(
                result.value is not None
                for result in year.items.values()
                if result.status == derive.HAS_VALUE
            )


def test_002_SPEC_07_import_counts_are_logged(finDeps, fakeClock, fakeOpener, dataDir):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildReport("S100JPAA", "1301"))
    replyCompany(fakeOpener, "1301", buildJapanZip())

    service.run_fetch(finDeps, ["1301"], False)

    assert readLog(dataDir, fakeClock) == [
        ("情報", "data fetch", "始め"),
        ("情報", "企業の一覧", "成功 1社"),
        ("情報", "書類一覧", "成功 2日 1件"),
        ("情報", "1301", "財務 成功 書類1件 2年度"),
        ("情報", "1301", "株価 成功 1日"),
        ("情報", "data fetch", "終わり: 成功1件、失敗0件"),
    ]


def test_002_SPEC_05_raw_file_is_read_without_download(
    finDeps, fakeClock, fakeOpener, dataDir
):
    p_dayLog = DayLog(dataDir / "logs", fakeClock, [])
    p_rawFiles = RawFiles(dataDir / "raw", fakeClock, p_dayLog)
    p_rawFiles.saveDocument("S100JPAA", buildJapanZip())
    p_obtainedAt = fakeClock.now()
    fakeClock.advance(60)
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildReport("S100JPAA", "1301"))
    replyCompany(fakeOpener, "1301")

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == []
    [p_current, _] = loadYears(dataDir, "1301")
    # 取得日時は、生ファイルを取得した時のもの。
    assert {row.fetched_at for row in p_current.rows.rows} == {p_obtainedAt}


def test_002_SPEC_05_correction_is_applied_before_the_first_save(
    finDeps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(
        fakeOpener,
        buildReport("S100JPAA", "1301"),
        buildReport("S100JPBB", "1301", x_parentId="S100JPAA"),
    )
    # 当期と前期の2年度で、同じ2つの書類を使う。
    replyCompany(fakeOpener, "1301", buildJapanZip(), buildJapanZip(1500))

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S100JPAA", "S100JPBB"]
    p_current, p_prior = loadYears(dataDir, "1301")
    assert valuesOf(p_current, "total_assets") == [15 * 10**8]
    assert valuesOf(p_prior, "total_assets") == [14 * 10**8]
    assert p_current.items["total_assets"].doc_id == "S100JPBB"
    assert loadFetchedIds(dataDir) == ["S100JPAA", "S100JPBB"]
    p_conn = db.connect(dataDir / "assethub.db")
    assert p_conn.execute("SELECT COUNT(*) FROM change_log").fetchone() == (0,)
    p_conn.close()


def test_002_SPEC_08_saved_year_is_not_downloaded_or_changed_again(
    finDeps, fakeClock, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildReport("S100JPAA", "1301"))
    replyCompany(fakeOpener, "1301", buildJapanZip())
    service.run_fetch(finDeps, ["1301"], False)
    p_saved = loadYears(dataDir, "1301")
    fakeClock.advance(60)
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener)
    replyCompany(fakeOpener, "1301")

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S100JPAA"]
    assert loadYears(dataDir, "1301") == p_saved


def test_002_SPEC_05_document_list_error_saves_no_financials_but_prices(
    finDeps, fakeClock, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")
    replyPrices(fakeOpener, "8035", "2026-12-21")

    p_run = service.run_fetch(finDeps, ["1301", "8035"], False)

    p_reason = "EDINET の取得に失敗: HTTP 500"
    assert p_run.failures == [
        result.Failure("1301", p_reason, "EDINET"),
        result.Failure("8035", p_reason, "EDINET"),
    ]
    assert p_run.successCount == 0
    assert loadYears(dataDir, "1301") == []
    assert len(loadPrices(dataDir, "1301")) == 1
    assert ("エラー", "8035", p_reason) in readLog(dataDir, fakeClock)


@pytest.mark.parametrize(
    ("x_replies", "x_reason"),
    [
        (
            [(500, b"{}")] * 4,
            "EDINET の取得に失敗: HTTP 500（書類 ID S100OLD1）",
        ),
        (
            [(200, buildXbrlZip([], x_extraFiles={"XBRL/PublicDoc/b.xbrl": ""}))],
            "書類を読み取れない: XBRL の本体が2件（書類 ID S100OLD1）",
        ),
    ],
)
def test_002_SPEC_05_failed_document_fails_its_years_and_others_are_saved(
    finDeps, fakeClock, fakeOpener, dataDir, capsys, x_replies, x_reason
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(
        fakeOpener,
        buildReport("S100JPAA", "1301"),
        buildReport("S100OLD1", "1301", 2024),
    )
    replyZip(fakeOpener, buildJapanZip())
    for status, body in x_replies:
        fakeOpener.reply(status, body, "application/octet-stream")
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_code = cli.main(["fetch", "1301"], finDeps)

    assert p_code == 1
    # 失敗の件数は、失敗した年度ではなく企業の数。
    assert capsys.readouterr().out.splitlines()[0] == "成功0件、失敗1件"
    p_sections = readResult(dataDir)
    assert p_sections["失敗"][2:] == [
        f"| 1301 | EDINET | 2024-03-31 | {x_reason} |",
        f"| 1301 | EDINET | 2023-03-31 | {x_reason} |",
    ]
    assert p_sections["企業ごと"][2:] == [
        "| 1301 | 失敗 | 2026-03-31 2025-03-31 | 2026-12-21 | - |"
    ]
    assert loadFetchedIds(dataDir) == ["S100JPAA"]
    # 失敗した書類は、1回の実行で取り直さない。
    assert documentUrls(fakeOpener).count("S100OLD1") == len(x_replies)
    assert ("エラー", "1301", f"決算期 2024-03-31 {x_reason}") in readLog(
        dataDir, fakeClock
    )


@pytest.mark.parametrize("x_blocked", [CURRENT_END, PRIOR_END])
def test_002_SPEC_08_document_stays_unfetched_when_one_of_its_years_is_not_saved(
    finDeps, fakeOpener, dataDir, x_blocked
):
    p_conn = db.connect(dataDir / "assethub.db")
    p_conn.execute(
        "CREATE TRIGGER block_year BEFORE INSERT ON fin_year"
        f" WHEN NEW.period_end = '{x_blocked}'"
        " BEGIN SELECT RAISE(ABORT, 'blocked'); END"
    )
    p_conn.close()
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildReport("S100JPAA", "1301"))
    replyCompany(fakeOpener, "1301", buildJapanZip())

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == [
        result.Failure("1301", "保存に失敗: IntegrityError", "保存", x_blocked)
    ]
    assert len(loadYears(dataDir, "1301")) == 1
    assert loadFetchedIds(dataDir) == []
    assert len(loadPrices(dataDir, "1301")) == 1


# ここから10年度の選び方（002-T-33）。
def buildYearReport(x_year, **x_overrides):
    """1301 の x_year の3月期の有価証券報告書。書類 ID は S100 と年。"""
    p_report = buildReport(f"S100{x_year}", "1301", x_year)
    p_report.update(x_overrides)
    return p_report


def buildYearZip(x_year, **x_options):
    """x_year の3月期の書類の中身。"""
    return buildJapanZip(x_yearsBack=2026 - x_year, **x_options)


def replyReports(x_opener, x_reports, x_zips):
    """1301 の一覧、書類一覧、ダウンロード（新しい年度から）、株価の応答。"""
    replyList(x_opener, buildCompany("13010"))
    replyDocumentLists(x_opener, *x_reports)
    replyCompany(x_opener, "1301", *x_zips)


def marchEnds(*x_years):
    return [date(year, 3, 31) for year in x_years]


def savedPeriods(x_dataDir):
    return [year.rows.period_end for year in loadYears(x_dataDir, "1301")]


def originsOf(x_dataDir):
    """保存した年度の (決算期, 値の区分, 出どころの書類 ID)。"""
    return [
        (year.rows.period_end.year, year.value_kind, year.doc_id)
        for year in loadYears(x_dataDir, "1301")
    ]


def test_002_AC_04_02_young_company_saves_only_the_years_in_its_documents(
    finDeps, fakeOpener, dataDir
):
    p_years = [2026, 2025]
    replyReports(
        fakeOpener,
        [buildYearReport(year) for year in p_years],
        [buildYearZip(year) for year in p_years],
    )

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert savedPeriods(dataDir) == marchEnds(2026, 2025, 2024)
    assert readResult(dataDir)["企業ごと"][2:] == [
        "| 1301 | 成功 | 2026-03-31 2025-03-31 2024-03-31 | 2026-12-21 | - |"
    ]


def test_002_AC_04_03_only_the_newest_ten_of_eleven_years_are_saved(
    finDeps, fakeOpener, dataDir
):
    # 10件の書類と、最も古い書類の前期の値で、11年度分。
    p_years = range(2026, 2016, -1)
    replyReports(
        fakeOpener,
        [buildYearReport(year) for year in p_years],
        [buildYearZip(year) for year in p_years],
    )

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert savedPeriods(dataDir) == marchEnds(*p_years)
    assert loadFetchedIds(dataDir) == sorted(f"S100{year}" for year in p_years)


def test_002_SPEC_21_year_without_prior_value_is_not_counted_among_ten(
    finDeps, fakeOpener, dataDir
):
    # 2021年の書類はなく、2022年の書類に前期の値もない。
    p_years = [2026, 2025, 2024, 2023, 2022, 2020, 2019, 2018, 2017]
    p_zips = [
        buildYearZip(year, x_columns=("CurrentYear",))
        if year == 2022
        else buildYearZip(year)
        for year in p_years
    ]
    replyReports(fakeOpener, [buildYearReport(year) for year in p_years], p_zips)

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert savedPeriods(dataDir) == marchEnds(*p_years, 2016)
    # 前期の値がなかった書類も、当期の年度の保存で取得済みになる。
    assert "S1002022" in loadFetchedIds(dataDir)


def test_002_SPEC_21_unreadable_current_value_fails_that_year(
    finDeps, fakeOpener, dataDir
):
    replyReports(
        fakeOpener,
        [buildYearReport(2026)],
        [buildYearZip(2026, x_columns=("Prior1Year",))],
    )

    p_run = service.run_fetch(finDeps, ["1301"], False)

    p_reason = "書類を読み取れない: 当期の値がない（書類 ID S1002026）"
    assert p_run.failures == [
        result.Failure("1301", p_reason, "EDINET", date(2026, 3, 31))
    ]
    assert savedPeriods(dataDir) == marchEnds(2025)
    assert loadFetchedIds(dataDir) == []


def test_002_SPEC_05_report_without_xbrl_is_not_downloaded_and_counts_as_a_year(
    finDeps, fakeOpener, dataDir, capsys
):
    p_years = range(2026, 2016, -1)
    p_reports = [
        buildYearReport(year, xbrlFlag="0" if year == 2024 else "1") for year in p_years
    ]
    p_readable = [year for year in p_years if year != 2024]
    replyReports(fakeOpener, p_reports, [buildYearZip(year) for year in p_readable])

    p_code = cli.main(["fetch", "1301"], finDeps)

    assert p_code == 0
    assert capsys.readouterr().out.splitlines()[0] == "成功1件、失敗0件"
    assert documentUrls(fakeOpener) == [f"S100{year}" for year in p_readable]
    # 読めない年度も10年度の1つに数えるので、2016年は作らない。
    assert savedPeriods(dataDir) == marchEnds(*p_readable)
    p_notice = (
        "有価証券報告書に読めるデータがない（決算期 2024-03-31、書類 ID S1002024）"
    )
    assert readResult(dataDir)["企業ごと"][2].endswith(f"| {p_notice} |")


def test_002_AC_20_01_year_without_a_report_saves_the_next_reports_prior_value(
    finDeps, fakeOpener, dataDir
):
    # 2025年の有価証券報告書は、一覧にない。
    p_years = [2026, 2024]
    replyReports(
        fakeOpener,
        [buildYearReport(year) for year in p_years],
        [buildYearZip(year) for year in p_years],
    )

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert originsOf(dataDir) == [
        (2026, documents.CURRENT_VALUE, "S1002026"),
        (2025, documents.PRIOR_VALUE, "S1002026"),
        (2024, documents.CURRENT_VALUE, "S1002024"),
        (2023, documents.PRIOR_VALUE, "S1002024"),
    ]
    assert valuesOf(loadYears(dataDir, "1301")[1], "total_assets") == [9 * 10**8]


def test_002_AC_20_02_download_error_does_not_fall_back_to_the_prior_value(
    finDeps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildYearReport(2026), buildYearReport(2025))
    replyZip(fakeOpener, buildYearZip(2026))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(finDeps, ["1301"], False)

    p_reason = "EDINET の取得に失敗: HTTP 500（書類 ID S1002025）"
    assert savedPeriods(dataDir) == marchEnds(2026)
    assert (
        result.Failure("1301", p_reason, "EDINET", date(2025, 3, 31)) in p_run.failures
    )
    assert f"| 1301 | EDINET | 2025-03-31 | {p_reason} |" in readResult(dataDir)["失敗"]


# ここから失敗の扱いと片方の失敗（002-T-34）。
NO_REPORT_REASON = "有価証券報告書がない"
MISSING_EDINET_REASON = "足りない設定：ASSETHUB_EDINET_API_KEY"


def test_002_AC_23_01_company_without_any_report_fails_and_the_other_is_saved(
    finDeps, fakeClock, fakeOpener, dataDir, capsys
):
    replyList(fakeOpener, buildCompany("13010"), buildCompany("80350"))
    replyDocumentLists(fakeOpener, buildReport("S100IFRS", "8035"))
    replyPrices(fakeOpener, "1301", "2026-12-21")
    replyCompany(fakeOpener, "8035", buildIfrsZip())

    p_code = cli.main(["fetch", "1301", "8035"], finDeps)

    assert p_code == 1
    assert capsys.readouterr().out.splitlines()[0] == "成功1件、失敗1件"
    p_sections = readResult(dataDir)
    assert p_sections["失敗"][2:] == [f"| 1301 | EDINET | - | {NO_REPORT_REASON} |"]
    assert p_sections["企業ごと"][2:] == [
        "| 1301 | 失敗 | 保存なし | 2026-12-21 | - |",
        "| 8035 | 成功 | 2026-03-31 2025-03-31 | 2026-12-21 | - |",
    ]
    assert loadYears(dataDir, "1301") == []
    p_log = readLog(dataDir, fakeClock)
    assert ("エラー", "1301", NO_REPORT_REASON) in p_log
    assert not [line for line in p_log if line[1] == "1301" and "財務" in line[2]]


def test_002_AC_23_02_company_with_one_report_does_not_fail(
    finDeps, fakeOpener, dataDir
):
    replyReports(fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)])

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert savedPeriods(dataDir) == marchEnds(2026, 2025)


def test_002_SPEC_06_company_with_only_a_withdrawn_report_has_no_report(
    finDeps, fakeOpener, dataDir
):
    p_withdrawal = buildDocument(
        "S100WDRW",
        ordinanceCode=None,
        docTypeCode=None,
        withdrawalStatus="1",
        parentDocID="S1002026",
    )
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildYearReport(2026), p_withdrawal)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == [result.Failure("1301", NO_REPORT_REASON, "EDINET")]
    assert documentUrls(fakeOpener) == []


def test_002_SPEC_06_saved_company_whose_report_is_withdrawn_does_not_fail(
    finDeps, fakeClock, fakeOpener, dataDir
):
    saveYear(dataDir, fakeClock, "1301", CURRENT_END, {})
    p_report = buildDocumentRow("S13012026", "1301", CURRENT_END)
    seedReports(dataDir, fakeClock, p_report)
    p_conn = db.connect(dataDir / "assethub.db")
    with db.transaction(p_conn):
        documents.markWithdrawn(p_conn, p_report.doc_id)
    p_conn.close()
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []


def test_002_AC_03_02_document_error_of_the_second_company_keeps_the_others(
    finDeps, fakeOpener, dataDir
):
    p_codes = ["1301", "8035", "9433"]
    replyList(fakeOpener, *[buildCompany(f"{code}0") for code in p_codes])
    replyDocumentLists(
        fakeOpener, *[buildReport(f"S100{code}", code) for code in p_codes]
    )
    replyCompany(fakeOpener, "1301", buildJapanZip())
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "8035", "2026-12-21")
    replyCompany(fakeOpener, "9433", buildJapanZip())

    service.run_fetch(finDeps, p_codes, False)

    assert [len(loadYears(dataDir, code)) for code in p_codes] == [2, 0, 2]
    p_reason = "EDINET の取得に失敗: HTTP 500（書類 ID S1008035）"
    assert readResult(dataDir)["失敗"][2:] == [
        f"| 8035 | EDINET | 2026-03-31 | {p_reason} |",
        f"| 8035 | EDINET | 2025-03-31 | {p_reason} |",
    ]


def test_002_AC_15_02_edinet_error_saves_prices_and_shows_the_reason(
    finDeps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    service.run_fetch(finDeps, ["1301"], False)

    assert len(loadPrices(dataDir, "1301")) == 1
    assert readResult(dataDir)["失敗"][2:] == [
        "| 1301 | EDINET | - | EDINET の取得に失敗: HTTP 500 |"
    ]


def test_002_AC_15_03_price_error_keeps_the_saved_financials(
    finDeps, fakeClock, fakeOpener, dataDir
):
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildReport("S100JPAA", "1301"))
    replyZip(fakeOpener, buildJapanZip())
    replyFourTimes(fakeOpener)

    service.run_fetch(finDeps, ["1301"], False)

    assert len(loadYears(dataDir, "1301")) == 2
    assert readResult(dataDir)["失敗"][2:] == [
        "| 1301 | J-Quants | - | J-Quants の取得に失敗: HTTP 500 |"
    ]


def test_002_SPEC_28_fetch_without_edinet_key_saves_prices_and_shows_the_setting(
    deps, fakeClock, fakeOpener, dataDir, capsys
):
    replyList(fakeOpener, buildCompany("13010"))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_code = cli.main(["fetch", "1301", "9999"], deps)

    assert p_code == 1
    assert [request.full_url for request in fakeOpener.requests] == [
        MASTER_URL,
        f"{PRICES_URL}?code=1301",
    ]
    assert capsys.readouterr().out.splitlines()[:2] == [
        MISSING_EDINET_REASON,
        "成功0件、失敗2件",
    ]
    assert len(loadPrices(dataDir, "1301")) == 1
    p_sections = readResult(dataDir)
    assert p_sections["足りない設定"][2:] == ["| ASSETHUB_EDINET_API_KEY |"]
    assert p_sections["失敗"][2:] == [
        f"| 1301 | EDINET | - | {MISSING_EDINET_REASON} |",
        "| 9999 | - | - | 一覧にない |",
    ]
    assert ("エラー", "1301", MISSING_EDINET_REASON) in readLog(dataDir, fakeClock)


def test_002_SPEC_05_document_list_is_not_read_when_no_code_is_listed(
    finDeps, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))

    p_run = service.run_fetch(finDeps, ["9999", "8888"], False)

    assert [request.full_url for request in fakeOpener.requests] == [MASTER_URL]
    assert p_run.failures == [
        result.Failure("9999", "一覧にない"),
        result.Failure("8888", "一覧にない"),
    ]


def test_002_AC_05_02_fetch_reports_a_value_without_document_id_and_continues(
    finDeps, fakeClock, fakeOpener, dataDir, monkeypatch
):
    p_derive = derive.derive_items

    def dropDocumentId(x_rows, x_itemMap):
        p_items = p_derive(x_rows, x_itemMap)
        if x_rows.period_end == CURRENT_END:
            p_items["net_sales"] = replace(p_items["net_sales"], doc_id=None)
        return p_items

    monkeypatch.setattr(derive, "derive_items", dropDocumentId)
    replyReports(fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)])

    p_run = service.run_fetch(finDeps, ["1301"], False)

    p_reason = "書類 ID がない: 売上高"
    assert p_run.failures == [result.Failure("1301", p_reason, "保存", CURRENT_END)]
    assert savedPeriods(dataDir) == marchEnds(2025)
    assert loadFetchedIds(dataDir) == []
    assert len(loadPrices(dataDir, "1301")) == 1
    assert readResult(dataDir)["失敗"][2:] == [
        f"| 1301 | 保存 | 2026-03-31 | {p_reason} |"
    ]
    assert ("エラー", "1301", f"決算期 2026-03-31 {p_reason}") in readLog(
        dataDir, fakeClock
    )


def test_002_SPEC_05_four_notices_are_logged_as_warnings(
    finDeps, fakeClock, fakeOpener, dataDir, monkeypatch
):
    p_notices = [
        documents.Notice(documents.NO_XBRL_REPORT, CURRENT_END, "S100AAAA"),
        documents.Notice(documents.NO_XBRL_CORRECTION, CURRENT_END, "S100BBBB"),
        documents.Notice(documents.WITHDRAWN_SOURCE, CURRENT_END, "S100CCCC"),
        documents.Notice(documents.UNKNOWN_PARENT, None, "S100DDDD"),
    ]
    monkeypatch.setattr(documents, "find_notices", lambda x_conn, x_code: p_notices)
    replyReports(fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)])

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert [line for line in readLog(dataDir, fakeClock) if line[0] == "注意"] == [
        ("注意", "1301", result.noticeText(notice)) for notice in p_notices
    ]


# ここから想定外の例外は、その年度だけの失敗にする（002-F-05、002-SPEC-04）。
UNEXPECTED_PLACE = r"assethub/data/service\.py:\d+、発生元 test_cli_fetch\.py:\d+"


def failFirstCall(x_monkeypatch, x_module, x_name, x_error):
    """x_module.x_name の最初の呼び出しだけを、x_error にする。"""
    p_original = getattr(x_module, x_name)
    p_calls = []

    def failOnce(*x_args, **x_options):
        p_calls.append(x_args)
        if len(p_calls) == 1:
            raise x_error
        return p_original(*x_args, **x_options)

    x_monkeypatch.setattr(x_module, x_name, failOnce)
    return p_calls


def replyCorrectedAndOtherCompany(x_opener):
    """訂正がある 1301 と、IFRS の 8035。"""
    replyList(x_opener, buildCompany("13010"), buildCompany("80350"))
    replyDocumentLists(
        x_opener,
        buildReport("S100JPAA", "1301"),
        buildReport("S100JPBB", "1301", x_parentId="S100JPAA"),
        buildReport("S100IFRS", "8035"),
    )
    replyCompany(x_opener, "1301", buildJapanZip(), buildJapanZip(1500))
    replyCompany(x_opener, "8035", buildIfrsZip())


@pytest.mark.parametrize(
    ("x_module", "x_name", "x_side"),
    [
        (extract, "extract_year", "EDINET"),
        (derive, "overlay", "EDINET"),
        (derive, "derive_items", "EDINET"),
        (store, "save_year", "保存"),
    ],
)
def test_002_AC_23_02_unexpected_error_fails_only_that_year(
    finDeps,
    fakeClock,
    fakeOpener,
    dataDir,
    capsys,
    monkeypatch,
    x_module,
    x_name,
    x_side,
):
    replyCorrectedAndOtherCompany(fakeOpener)
    p_error = RuntimeError(f"壊れた {EDINET_KEY} {FAKE_KEY}")
    failFirstCall(monkeypatch, x_module, x_name, p_error)

    p_code = cli.main(["fetch", "1301", "8035"], finDeps)

    assert p_code == 1
    p_screen = capsys.readouterr()
    assert p_screen.out.splitlines()[0] == "成功1件、失敗1件"
    assert savedPeriods(dataDir) == [PRIOR_END]
    assert len(loadYears(dataDir, "8035")) == 2
    assert len(loadPrices(dataDir, "1301")) == 1
    # 失敗した年度で使う書類は、取得済みにしない。
    assert loadFetchedIds(dataDir) == ["S100IFRS"]
    [p_failure] = readResult(dataDir)["失敗"][2:]
    p_pattern = (
        rf"\| 1301 \| {x_side} \| 2026-03-31 \| (予想外のエラー: RuntimeError"
        rf"（書類 ID S100JPAA、S100JPBB、{UNEXPECTED_PLACE}）) \|"
    )
    p_match = re.fullmatch(p_pattern, p_failure)
    assert p_match, p_failure
    p_log = readLog(dataDir, fakeClock)
    assert ("エラー", "1301", f"決算期 2026-03-31 {p_match[1]}") in p_log
    p_outputs = p_screen.out + p_screen.err + str(p_log) + str(readResult(dataDir))
    assert EDINET_KEY not in p_outputs
    assert FAKE_KEY not in p_outputs


def test_002_SPEC_04_unexpected_read_error_fails_the_years_of_that_document(
    finDeps, fakeOpener, dataDir, monkeypatch
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(
        fakeOpener,
        buildReport("S100JPAA", "1301"),
        buildReport("S100OLD1", "1301", 2024),
    )
    replyCompany(fakeOpener, "1301", buildJapanZip(), buildYearZip(2024))
    p_calls = failFirstCall(monkeypatch, xbrl, "read_filing", KeyError("壊れた"))

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert [(row.side, row.period_end) for row in p_run.failures] == [
        ("EDINET", CURRENT_END),
        ("EDINET", PRIOR_END),
    ]
    p_pattern = rf"予想外のエラー: KeyError（書類 ID S100JPAA、{UNEXPECTED_PLACE}）"
    assert all(re.fullmatch(p_pattern, row.reason) for row in p_run.failures)
    assert savedPeriods(dataDir) == marchEnds(2024, 2023)
    assert loadFetchedIds(dataDir) == ["S100OLD1"]
    # 失敗した書類は、1回の実行で読み直さない（書類2件で2回）。
    assert len(p_calls) == 2
    assert p_run.resultPath.exists()


def test_002_SPEC_04_reason_shows_the_file_and_line_of_the_product_code(
    finDeps, fakeOpener, dataDir, monkeypatch
):
    p_derive = derive.derive_items
    # 対応表がないと、計算の中で例外になる。
    monkeypatch.setattr(
        derive, "derive_items", lambda x_rows, x_itemMap: p_derive(x_rows, None)
    )
    replyReports(fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)])

    p_run = service.run_fetch(finDeps, ["1301"], False)

    p_pattern = (
        r"予想外のエラー: AttributeError"
        r"（書類 ID S1002026、assethub/data/derive\.py:\d+）"
    )
    assert len(p_run.failures) == 2
    assert all(re.fullmatch(p_pattern, row.reason) for row in p_run.failures)


@pytest.mark.parametrize(
    ("x_module", "x_name"),
    [(xbrl, "read_filing"), (derive, "derive_items"), (store, "save_year")],
)
def test_002_SPEC_04_interrupt_is_not_turned_into_a_year_failure(
    finDeps, fakeOpener, dataDir, monkeypatch, x_module, x_name
):
    replyReports(fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)])
    failFirstCall(monkeypatch, x_module, x_name, KeyboardInterrupt())

    with pytest.raises(KeyboardInterrupt):
        service.run_fetch(finDeps, ["1301"], False)


# ここからもう一度の実行（002-T-35、002-SPEC-20）。
def replyRerun(x_opener, x_dayLists, x_zips=()):
    """もう一度の実行の応答。x_dayLists は、引き直す日ごとの書類の並び（古い順）。"""
    replyList(x_opener, buildCompany("13010"))
    for results in x_dayLists:
        x_opener.reply(200, buildDocumentList(list(results)))
    replyCompany(x_opener, "1301", *x_zips)


def test_002_AC_11_01_second_run_downloads_no_document(
    finDeps, fakeClock, fakeOpener, dataDir
):
    replyReports(
        fakeOpener,
        [buildYearReport(2026), buildYearReport(2025)],
        [buildYearZip(2026), buildYearZip(2025)],
    )
    service.run_fetch(finDeps, ["1301"], False)
    fakeClock.advance(60)
    replyRerun(fakeOpener, [[], []])
    fakeOpener.requests.clear()

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == []
    assert savedPeriods(dataDir) == marchEnds(2026, 2025, 2024)


def test_002_AC_11_02_only_the_report_submitted_later_that_day_is_downloaded(
    finDeps, fakeClock, fakeOpener, dataDir
):
    replyReports(fakeOpener, [buildYearReport(2025)], [buildYearZip(2025)])
    service.run_fetch(finDeps, ["1301"], False)
    # 前の実行は12月22日の10時。新しい書類は、同じ日の午後の提出。
    p_new = buildYearReport(2026, submitDateTime="2026-12-22 15:00")
    fakeClock.advance(24 * 60 * 60)
    replyRerun(fakeOpener, [[], [p_new], []], [buildYearZip(2026)])
    fakeOpener.requests.clear()

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S1002026"]
    assert savedPeriods(dataDir) == marchEnds(2026, 2025, 2024)
    assert loadFetchedIds(dataDir) == ["S1002025", "S1002026"]


def test_002_AC_11_03_only_the_document_that_failed_is_downloaded_again(
    finDeps, fakeClock, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildYearReport(2026), buildYearReport(2025))
    replyZip(fakeOpener, buildYearZip(2026))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")
    service.run_fetch(finDeps, ["1301"], False)
    assert loadFetchedIds(dataDir) == ["S1002026"]
    fakeClock.advance(60)
    replyRerun(fakeOpener, [[], []], [buildYearZip(2025)])
    fakeOpener.requests.clear()

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S1002025"]
    assert savedPeriods(dataDir) == marchEnds(2026, 2025, 2024)
    assert loadFetchedIds(dataDir) == ["S1002025", "S1002026"]


# 先の年度（当期。先に保存する）だけの失敗と、後の年度（前期）だけの失敗。
@pytest.mark.parametrize("x_blocked", [CURRENT_END, PRIOR_END])
def test_002_SPEC_20_year_that_was_not_saved_is_saved_from_the_raw_file_next_time(
    finDeps, fakeClock, fakeOpener, dataDir, x_blocked
):
    p_conn = db.connect(dataDir / "assethub.db")
    p_conn.execute(
        "CREATE TRIGGER block_year BEFORE INSERT ON fin_year"
        f" WHEN NEW.period_end = '{x_blocked}'"
        " BEGIN SELECT RAISE(ABORT, 'blocked'); END"
    )
    replyReports(fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)])
    service.run_fetch(finDeps, ["1301"], False)
    assert loadFetchedIds(dataDir) == []
    p_conn.execute("DROP TRIGGER block_year")
    p_conn.close()
    fakeClock.advance(60)
    replyRerun(fakeOpener, [[], []])
    fakeOpener.requests.clear()

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == []
    assert savedPeriods(dataDir) == marchEnds(2026, 2025)
    assert loadFetchedIds(dataDir) == ["S1002026"]


def test_002_AC_12_01_after_91_days_raw_file_is_deleted_and_values_remain(
    finDeps, fakeClock, fakeOpener, dataDir
):
    replyReports(fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)])
    service.run_fetch(finDeps, ["1301"], False)
    p_saved = loadYears(dataDir, "1301")
    assert list((dataDir / "raw" / "edinet").iterdir())
    fakeClock.advance(91 * 24 * 60 * 60)
    # 前日（12月21日）から91日後の当日までを引き直す。
    replyRerun(fakeOpener, [[]] * 93)
    fakeOpener.requests.clear()

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert list((dataDir / "raw" / "edinet").iterdir()) == []
    assert documentUrls(fakeOpener) == []
    assert loadYears(dataDir, "1301") == p_saved
    assert [(year.doc_id, valuesOf(year, "total_assets")) for year in p_saved] == [
        ("S1002026", [10**9]),
        ("S1002026", [9 * 10**8]),
    ]


# ここから訂正の通し（002-T-36、002-SPEC-17、002-SPEC-19）。
def buildCorrection(x_docId, x_submitted="2026-08-25 15:00", **x_overrides):
    """S1002026 の訂正報告書。"""
    p_record = buildReport(x_docId, "1301", x_parentId="S1002026")
    p_record.update(submitDateTime=x_submitted, **x_overrides)
    return p_record


def buildCorrectionFacts(x_current=None, x_prior=None):
    """訂正に書かれた値 {要素名: 百万円}。当期の列と前期の列。"""
    p_facts = []
    for column, values in (("CurrentYear", x_current), ("Prior1Year", x_prior)):
        for name, value in (values or {}).items():
            p_period = "Instant" if name == "Assets" else "Duration"
            p_context = f"{column}{p_period}"
            p_facts.append(buildFact(f"jppfs_cor:{name}", value * 1_000_000, p_context))
    return p_facts


def buildCorrectionZip(x_current=None, x_prior=None):
    return buildXbrlZip(buildCorrectionFacts(x_current, x_prior))


def runFirst(x_deps, x_clock, x_opener, x_reports, x_zips):
    """1回目の実行。後の呼び出しだけを確かめられるようにする。"""
    replyReports(x_opener, x_reports, x_zips)
    p_run = service.run_fetch(x_deps, ["1301"], False)
    x_clock.advance(60)
    x_opener.requests.clear()
    return p_run


def runAgain(x_deps, x_opener, x_newDocuments=(), x_zips=()):
    """もう一度の実行。前日の一覧に x_newDocuments が出る。"""
    replyRerun(x_opener, [x_newDocuments, []], x_zips)
    return service.run_fetch(x_deps, ["1301"], False)


def savedValues(x_dataDir, *x_names):
    """決算期の年ごとの値。"""
    return {
        year.rows.period_end.year: valuesOf(year, *x_names)
        for year in loadYears(x_dataDir, "1301")
    }


def loadChanges(x_dataDir):
    """項目の履歴の (項目, 決算期, 書類 ID, 前の値, 後の値)。行の履歴は除く。"""
    p_conn = db.connect(x_dataDir / "assethub.db")
    p_rows = p_conn.execute(
        "SELECT item, target, origin, old_value, new_value FROM change_log"
        " WHERE item NOT LIKE '行:%' ORDER BY target DESC, item"
    ).fetchall()
    p_conn.close()
    return p_rows


def countChanges(x_dataDir):
    p_conn = db.connect(x_dataDir / "assethub.db")
    p_count = p_conn.execute("SELECT COUNT(*) FROM change_log").fetchone()[0]
    p_conn.close()
    return p_count


def test_002_AC_09_03_correction_replaces_the_saved_sales_and_leaves_history(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)]
    )
    p_before = fakeClock.now()

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildCorrectionZip({"NetSales": 2500})],
    )

    assert p_run.failures == []
    # 元の書類は取り直さない。
    assert documentUrls(fakeOpener) == ["S100COR1"]
    assert savedValues(dataDir, "net_sales", "total_assets") == {
        2026: [25 * 10**8, 10**9],
        2025: [18 * 10**8, 9 * 10**8],
    }
    p_current = loadYears(dataDir, "1301")[0]
    assert p_current.items["net_sales"].doc_id == "S100COR1"
    assert p_current.doc_id == "S1002026"
    assert loadChanges(dataDir) == [
        ("net_sales", "2026-03-31", "S100COR1", "2000000000", "2500000000")
    ]
    p_conn = db.connect(dataDir / "assethub.db")
    p_times = [row[0] for row in p_conn.execute("SELECT changed_at FROM change_log")]
    p_conn.close()
    assert p_times
    for time in p_times:
        assert p_before <= datetime.fromisoformat(time) <= fakeClock.now()
    assert loadFetchedIds(dataDir) == ["S1002026", "S100COR1"]


def test_002_AC_09_04_next_reports_prior_value_does_not_replace_a_saved_year(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2025)], [buildYearZip(2025)]
    )
    p_saved = loadYears(dataDir, "1301")

    # 2026年の書類の前期の値は1400で、保存済みの2025年の1000と違う。
    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildYearReport(2026)],
        [buildYearZip(2026, x_base=1500)],
    )

    assert p_run.failures == []
    assert loadYears(dataDir, "1301")[1:] == p_saved
    assert countChanges(dataDir) == 0


def test_002_SPEC_17_two_corrections_of_a_new_year_are_applied_without_history(
    finDeps, fakeOpener, dataDir
):
    replyReports(
        fakeOpener,
        [
            buildYearReport(2026),
            buildCorrection("S100COR2"),
            buildCorrection("S100COR1", "2026-07-25 15:00"),
        ],
        [
            buildYearZip(2026),
            buildCorrectionZip({"Assets": 1100, "NetSales": 2200}),
            buildCorrectionZip({"NetSales": 2300}),
        ],
    )

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S1002026", "S100COR1", "S100COR2"]
    assert savedValues(dataDir, "total_assets", "net_sales")[2026] == [
        11 * 10**8,
        23 * 10**8,
    ]
    assert countChanges(dataDir) == 0


def test_002_SPEC_17_new_year_is_not_saved_until_its_correction_is_downloaded(
    finDeps, fakeClock, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildYearReport(2026), buildCorrection("S100COR1"))
    replyZip(fakeOpener, buildYearZip(2026))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_first = service.run_fetch(finDeps, ["1301"], False)

    p_reason = "EDINET の取得に失敗: HTTP 500（書類 ID S100COR1）"
    assert p_first.failures == [
        result.Failure("1301", p_reason, "EDINET", CURRENT_END),
        result.Failure("1301", p_reason, "EDINET", PRIOR_END),
    ]
    assert loadYears(dataDir, "1301") == []
    fakeClock.advance(60)
    fakeOpener.requests.clear()

    p_run = runAgain(
        finDeps, fakeOpener, x_zips=[buildCorrectionZip({"NetSales": 2500})]
    )

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S100COR1"]
    assert savedValues(dataDir, "net_sales")[2026] == [25 * 10**8]
    assert countChanges(dataDir) == 0


def test_002_SPEC_17_failed_older_correction_keeps_the_saved_values(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)]
    )
    p_saved = loadYears(dataDir, "1301")
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(
        fakeOpener,
        buildCorrection("S100COR1", "2026-07-25 15:00"),
        buildCorrection("S100COR2"),
    )
    # 古い訂正は失敗し、新しい訂正は取れる。
    replyFourTimes(fakeOpener)
    replyZip(fakeOpener, buildCorrectionZip({"NetSales": 2300}))
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_failed = service.run_fetch(finDeps, ["1301"], False)

    p_reason = "EDINET の取得に失敗: HTTP 500（書類 ID S100COR1）"
    assert p_failed.failures == [
        result.Failure("1301", p_reason, "EDINET", CURRENT_END),
        result.Failure("1301", p_reason, "EDINET", PRIOR_END),
    ]
    assert documentUrls(fakeOpener) == ["S100COR1"] * 4 + ["S100COR2"]
    assert loadYears(dataDir, "1301") == p_saved
    assert countChanges(dataDir) == 0
    assert loadFetchedIds(dataDir) == ["S1002026"]
    fakeClock.advance(60)
    fakeOpener.requests.clear()

    p_run = runAgain(
        finDeps,
        fakeOpener,
        x_zips=[buildCorrectionZip({"Assets": 1100, "NetSales": 2200})],
    )

    assert p_run.failures == []
    # 取れていた訂正は、生ファイルから読む。
    assert documentUrls(fakeOpener) == ["S100COR1"]
    assert savedValues(dataDir, "total_assets", "net_sales")[2026] == [
        11 * 10**8,
        23 * 10**8,
    ]
    assert loadFetchedIds(dataDir) == ["S1002026", "S100COR1", "S100COR2"]


def test_002_SPEC_17_older_correction_found_later_keeps_the_newer_lines(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026), buildCorrection("S100COR2")],
        [buildYearZip(2026), buildCorrectionZip({"NetSales": 2300})],
    )

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1", "2026-07-25 15:00")],
        [buildCorrectionZip({"Assets": 1100, "NetSales": 2200})],
    )

    assert p_run.failures == []
    assert savedValues(dataDir, "total_assets", "net_sales")[2026] == [
        11 * 10**8,
        23 * 10**8,
    ]
    assert loadChanges(dataDir) == [
        ("total_assets", "2026-03-31", "S100COR1", "1000000000", "1100000000")
    ]


def test_002_SPEC_17_year_saved_from_prior_value_uses_the_prior_column(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)]
    )

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildCorrectionZip({"NetSales": 2500}, {"NetSales": 1700})],
    )

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S100COR1"]
    assert savedValues(dataDir, "net_sales") == {
        2026: [25 * 10**8],
        2025: [17 * 10**8],
    }
    assert originsOf(dataDir)[1] == (2025, documents.PRIOR_VALUE, "S1002026")


def test_002_SPEC_19_correction_of_the_next_report_keeps_a_year_with_its_own_report(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026), buildYearReport(2025)],
        [buildYearZip(2026), buildYearZip(2025)],
    )
    p_saved = loadYears(dataDir, "1301")

    # 訂正は前期の列だけ。2026年の年度には重ねる値がない。
    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildCorrectionZip(x_prior={"NetSales": 1700})],
    )

    assert p_run.failures == []
    assert loadYears(dataDir, "1301") == p_saved
    assert countChanges(dataDir) == 0
    # 値は変わらなくても、訂正は取得済みになる。
    assert loadFetchedIds(dataDir) == ["S1002025", "S1002026", "S100COR1"]


def test_002_SPEC_17_correction_stays_unfetched_until_every_year_is_saved(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)]
    )
    p_conn = db.connect(dataDir / "assethub.db")
    p_conn.execute(
        "CREATE TRIGGER block_change BEFORE INSERT ON change_log"
        " WHEN NEW.target = '2025-03-31'"
        " BEGIN SELECT RAISE(ABORT, 'blocked'); END"
    )

    p_failed = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildCorrectionZip({"NetSales": 2500}, {"NetSales": 1700})],
    )

    assert p_failed.failures == [
        result.Failure("1301", "保存に失敗: IntegrityError", "保存", PRIOR_END)
    ]
    assert savedValues(dataDir, "net_sales") == {
        2026: [25 * 10**8],
        2025: [18 * 10**8],
    }
    assert loadFetchedIds(dataDir) == ["S1002026"]
    p_conn.execute("DROP TRIGGER block_change")
    p_conn.close()
    fakeClock.advance(60)
    fakeOpener.requests.clear()

    p_run = runAgain(finDeps, fakeOpener)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == []
    assert savedValues(dataDir, "net_sales") == {
        2026: [25 * 10**8],
        2025: [17 * 10**8],
    }
    # 保存できていた年度は、重ね直しても履歴が増えない。
    assert [row[1] for row in loadChanges(dataDir)] == ["2026-03-31", "2025-03-31"]
    assert loadFetchedIds(dataDir) == ["S1002026", "S100COR1"]


def test_002_SPEC_17_correction_reaches_a_saved_year_older_than_ten_years(
    finDeps, fakeClock, fakeOpener, dataDir
):
    # 9件の書類と、最も古い書類の前期の値で、2016年までの10年度。
    p_years = range(2025, 2016, -1)
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(year) for year in p_years],
        [buildYearZip(year) for year in p_years],
    )
    # 2026年の書類が加わると、2016年は11番目になる。
    p_correction = buildReport("S100COR1", "1301", 2017, x_parentId="S1002017")
    p_facts = buildCorrectionFacts({"NetSales": 2500}, {"NetSales": 1700})

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildYearReport(2026), p_correction],
        [buildYearZip(2026), buildXbrlZip(p_facts, x_yearsBack=9)],
    )

    assert p_run.failures == []
    p_sales = savedValues(dataDir, "net_sales")
    assert (p_sales[2017], p_sales[2016]) == ([25 * 10**8], [17 * 10**8])


FLAGS = ("has_preferred_shares", "has_subordinated_bonds")


def buildScheduleZip(x_bondName, x_hasShares, x_netSales=2000):
    """社債明細表のある書類。x_hasShares なら株式の明細もある。"""
    p_table = buildScheduleTable([("会社名", "銘柄"), ("架空商事", x_bondName)])
    p_facts = buildCorrectionFacts({"NetSales": x_netSales})
    p_facts.append(buildBondSchedule(p_table))
    if x_hasShares:
        p_facts.append(buildShareClass("OrdinaryShareMember", "普通株式"))
    return buildXbrlZip(p_facts)


def test_002_SPEC_17_correction_of_the_bond_schedule_changes_the_flag(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026)],
        [buildScheduleZip("第1回無担保社債", True)],
    )
    assert savedValues(dataDir, *FLAGS)[2026] == ["なし", "なし"]

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildScheduleZip("第2回劣後特約付社債", False)],
    )

    assert p_run.failures == []
    assert savedValues(dataDir, *FLAGS)[2026] == ["なし", "あり"]
    assert loadChanges(dataDir) == [
        ("has_subordinated_bonds", "2026-03-31", "S100COR1", "なし", "あり")
    ]


def test_002_SPEC_17_correction_after_raw_file_deletion_keeps_the_schedule_flags(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026)],
        [buildScheduleZip("第1回劣後特約付社債", True)],
    )
    fakeClock.advance(91 * 24 * 60 * 60)
    p_dayLists = [[] for _ in range(93)]
    p_dayLists[1] = [buildCorrection("S100COR1")]
    replyRerun(fakeOpener, p_dayLists, [buildCorrectionZip({"NetSales": 2500})])

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S100COR1"]
    assert savedValues(dataDir, "net_sales", *FLAGS)[2026] == [
        25 * 10**8,
        "なし",
        "あり",
    ]
    assert [row[0] for row in loadChanges(dataDir)] == ["net_sales"]


def test_002_SPEC_17_withdrawn_source_keeps_values_and_shows_a_notice_every_run(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)]
    )
    p_saved = loadYears(dataDir, "1301")
    p_notices = [
        f"元の書類が取り下げられた（決算期 {end}、書類 ID S1002026）"
        for end in ("2025-03-31", "2026-03-31")
    ]
    p_newDocuments = [
        buildWithdrawalNotice("S100WDRW", "S1002026"),
        buildCorrection("S100COR1"),
    ]

    p_runs = [runAgain(finDeps, fakeOpener, p_newDocuments)]
    fakeClock.advance(60)
    p_runs.append(runAgain(finDeps, fakeOpener))

    for run in p_runs:
        assert run.failures == []
        assert run.successCount == 1
        [p_company] = run.companies
        assert sorted(map(result.noticeText, p_company.notices)) == p_notices
    assert documentUrls(fakeOpener) == []
    assert loadYears(dataDir, "1301") == p_saved
    assert countChanges(dataDir) == 0


@pytest.mark.parametrize(
    ("x_overrides", "x_notice"),
    [
        (
            {"parentDocID": None, "periodStart": None, "periodEnd": None},
            "訂正の元の書類が分からない（書類 ID S100COR1）",
        ),
        (
            {"xbrlFlag": "0"},
            "訂正報告書に読めるデータがない（決算期 2026-03-31、書類 ID S100COR1）",
        ),
    ],
)
def test_002_SPEC_17_correction_that_cannot_be_applied_only_shows_a_notice(
    finDeps, fakeClock, fakeOpener, dataDir, x_overrides, x_notice
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)]
    )
    p_saved = loadYears(dataDir, "1301")

    p_newDocuments = [buildCorrection("S100COR1", **x_overrides)]
    p_runs = [runAgain(finDeps, fakeOpener, p_newDocuments)]
    fakeClock.advance(60)
    p_runs.append(runAgain(finDeps, fakeOpener))

    for run in p_runs:
        assert run.failures == []
        [p_company] = run.companies
        assert list(map(result.noticeText, p_company.notices)) == [x_notice]
    assert documentUrls(fakeOpener) == []
    assert loadYears(dataDir, "1301") == p_saved
    assert countChanges(dataDir) == 0


# ここから数値の値がない訂正（002-F-06）。
def buildSharesIssued(x_count):
    """発行済株式数（会社単位の記載）。"""
    return buildFact(
        "jpcrp_cor:NumberOfIssuedSharesAsOfFiscalYearEnd"
        "IssuedSharesTotalNumberOfSharesEtc",
        x_count,
        "FilingDateInstant",
        x_decimals="0",
        x_unit="shares",
    )


def buildBondNameSchedule(x_bondName):
    """銘柄が1つの社債明細表。"""
    p_table = buildScheduleTable([("会社名", "銘柄"), ("架空商事", x_bondName)])
    return buildBondSchedule(p_table)


def buildDetailedZip():
    """数値の財務のほかに、社債と株式の明細、発行済株式数がある元の書類。"""
    p_facts = buildCorrectionFacts(
        {"NetSales": 2000, "Assets": 1000}, {"NetSales": 1800, "Assets": 900}
    )
    p_facts += [
        buildBondNameSchedule("第1回無担保社債"),
        buildShareClass("OrdinaryShareMember", "普通株式"),
        buildShareClass("ClassAPreferredSharesMember", "A種優先株式"),
        buildSharesIssued(1000),
    ]
    return buildXbrlZip(p_facts)


DETAIL_ITEMS = (
    "net_sales",
    "total_assets",
    "shares_issued",
    "has_preferred_shares",
    "has_subordinated_bonds",
)
ORIGINAL_DETAILS = [2 * 10**9, 10**9, 1000, "あり", "なし"]
# 数値の財務を持たない訂正。(書かれた値, 重ねた後の値, 変わる項目)。
VALUELESS_CORRECTIONS = [
    pytest.param(
        buildBondNameSchedule("第2回劣後特約付社債"),
        [2 * 10**9, 10**9, 1000, "あり", "あり"],
        "has_subordinated_bonds",
        id="bond-schedule",
    ),
    pytest.param(
        buildFact("jppfs_cor:NetSales", None, "CurrentYearDuration"),
        [None, 10**9, 1000, "あり", "なし"],
        "net_sales",
        id="dash",
    ),
    pytest.param(
        buildSharesIssued(1200),
        [2 * 10**9, 10**9, 1200, "あり", "なし"],
        "shares_issued",
        id="company-value",
    ),
]


@pytest.mark.parametrize(("x_fact", "x_expected", "x_item"), VALUELESS_CORRECTIONS)
def test_002_AC_09_03_correction_without_financial_numbers_changes_a_saved_year(
    finDeps, fakeClock, fakeOpener, dataDir, x_fact, x_expected, x_item
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildDetailedZip()]
    )
    assert savedValues(dataDir, *DETAIL_ITEMS)[2026] == ORIGINAL_DETAILS
    p_priorYear = loadYears(dataDir, "1301")[1]

    p_run = runAgain(
        finDeps, fakeOpener, [buildCorrection("S100COR1")], [buildXbrlZip([x_fact])]
    )

    assert p_run.failures == []
    assert savedValues(dataDir, *DETAIL_ITEMS)[2026] == x_expected
    assert loadYears(dataDir, "1301")[1] == p_priorYear
    [p_change] = loadChanges(dataDir)
    assert p_change[:3] == (x_item, "2026-03-31", "S100COR1")
    assert loadFetchedIds(dataDir) == ["S1002026", "S100COR1"]


@pytest.mark.parametrize(("x_fact", "x_expected", "x_item"), VALUELESS_CORRECTIONS)
def test_002_AC_09_03_correction_without_financial_numbers_changes_a_new_year(
    finDeps, fakeOpener, dataDir, x_fact, x_expected, x_item
):
    replyReports(
        fakeOpener,
        [buildYearReport(2026), buildCorrection("S100COR1")],
        [buildDetailedZip(), buildXbrlZip([x_fact])],
    )

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert valuesOf(loadYears(dataDir, "1301")[0], *DETAIL_ITEMS) == x_expected
    assert countChanges(dataDir) == 0


# ここから書類の取り直し（002-T-37、002-SPEC-30）。
def runRefetch(x_deps, x_opener, x_newDocuments=(), x_zips=()):
    """書類の取り直しの実行。前日の一覧に x_newDocuments が出る。"""
    replyRerun(x_opener, [x_newDocuments, []], x_zips)
    return service.run_fetch(x_deps, ["1301"], True)


def test_002_AC_18_01_refetch_downloads_every_document_and_leaves_history(
    finDeps, fakeClock, fakeOpener, dataDir, capsys
):
    p_reports = [buildYearReport(2026), buildCorrection("S100COR1")]
    p_zips = [buildYearZip(2026), buildCorrectionZip({"NetSales": 2500})]
    runFirst(finDeps, fakeClock, fakeOpener, p_reports, p_zips)
    p_before = fakeClock.now()
    # 生ファイルが残っていても、全部をダウンロードする。
    replyRerun(
        fakeOpener,
        [[], []],
        [buildYearZip(2026, x_base=1500), buildCorrectionZip({"NetSales": 2600})],
    )

    p_code = cli.main(["fetch", "--refetch", "1301"], finDeps)

    assert p_code == 0
    assert documentUrls(fakeOpener) == ["S1002026", "S100COR1"]
    assert savedValues(dataDir, "total_assets", "net_sales") == {
        2026: [15 * 10**8, 26 * 10**8],
        2025: [14 * 10**8, 28 * 10**8],
    }
    assert loadChanges(dataDir) == [
        ("net_sales", "2026-03-31", "S100COR1", "2500000000", "2600000000"),
        ("total_assets", "2026-03-31", "S1002026", "1000000000", "1500000000"),
        ("net_sales", "2025-03-31", "S1002026", "1800000000", "2800000000"),
        ("total_assets", "2025-03-31", "S1002026", "900000000", "1400000000"),
    ]
    p_conn = db.connect(dataDir / "assethub.db")
    p_times = [row[0] for row in p_conn.execute("SELECT changed_at FROM change_log")]
    p_conn.close()
    for time in p_times:
        assert p_before <= datetime.fromisoformat(time) <= fakeClock.now()
    assert capsys.readouterr().out.splitlines()[0] == "成功1件、失敗0件"
    [p_path] = (dataDir / "results").glob("*_refetch*.md")
    assert "| 取り直し | 1301 |" in readSections(p_path)["実行"][2]
    assert ("情報", "data refetch", "始め") in readLog(dataDir, fakeClock)
    # 株価は通常の実行と同じに取り直す。
    assert len(loadPrices(dataDir, "1301")) == 1


def test_002_AC_18_01_refetch_with_the_same_values_leaves_no_history(
    finDeps, fakeClock, fakeOpener, dataDir
):
    p_reports = [buildYearReport(2026), buildCorrection("S100COR1")]
    p_zips = [buildYearZip(2026), buildCorrectionZip({"NetSales": 2500})]
    runFirst(finDeps, fakeClock, fakeOpener, p_reports, p_zips)
    p_saved = loadYears(dataDir, "1301")

    p_run = runRefetch(finDeps, fakeOpener, x_zips=p_zips)

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S1002026", "S100COR1"]
    assert loadYears(dataDir, "1301") == p_saved
    assert countChanges(dataDir) == 0


@pytest.mark.parametrize(("x_fact", "x_expected", "x_item"), VALUELESS_CORRECTIONS)
def test_002_AC_18_01_refetch_applies_a_fetched_correction_without_numbers(
    finDeps, fakeClock, fakeOpener, dataDir, x_fact, x_expected, x_item
):
    # 1回目は訂正に何も読めず、取得済みになる（読み取り方を変える前）。
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026), buildCorrection("S100COR1")],
        [buildDetailedZip(), buildXbrlZip([])],
    )
    assert savedValues(dataDir, *DETAIL_ITEMS)[2026] == ORIGINAL_DETAILS

    p_run = runRefetch(
        finDeps, fakeOpener, x_zips=[buildDetailedZip(), buildXbrlZip([x_fact])]
    )

    assert p_run.failures == []
    assert savedValues(dataDir, *DETAIL_ITEMS)[2026] == x_expected
    [p_change] = loadChanges(dataDir)
    assert p_change[:3] == (x_item, "2026-03-31", "S100COR1")


def test_002_AC_18_02_refetch_error_keeps_that_year_and_updates_the_others(
    finDeps, fakeClock, fakeOpener, dataDir
):
    p_reports = [buildYearReport(2026), buildYearReport(2025)]
    p_zips = [buildYearZip(2026), buildYearZip(2025)]
    runFirst(finDeps, fakeClock, fakeOpener, p_reports, p_zips)
    p_saved = loadYears(dataDir, "1301")
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener)
    replyFourTimes(fakeOpener)
    replyCompany(fakeOpener, "1301", buildYearZip(2025, x_base=1500))

    p_code = cli.main(["fetch", "--refetch", "1301"], finDeps)

    assert p_code == 1
    assert loadYears(dataDir, "1301")[0] == p_saved[0]
    assert savedValues(dataDir, "total_assets") == {
        2026: [10**9],
        2025: [15 * 10**8],
        2024: [14 * 10**8],
    }
    p_reason = "EDINET の取得に失敗: HTTP 500（書類 ID S1002026）"
    [p_path] = (dataDir / "results").glob("*_refetch*.md")
    assert readSections(p_path)["失敗"][2:] == [
        f"| 1301 | EDINET | 2026-03-31 | {p_reason} |"
    ]


def test_002_AC_18_02_refetch_error_of_a_correction_keeps_the_saved_values(
    finDeps, fakeClock, fakeOpener, dataDir
):
    p_reports = [buildYearReport(2026), buildCorrection("S100COR1")]
    p_zips = [buildYearZip(2026), buildCorrectionZip({"NetSales": 2500})]
    runFirst(finDeps, fakeClock, fakeOpener, p_reports, p_zips)
    p_saved = loadYears(dataDir, "1301")
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener)
    replyZip(fakeOpener, buildYearZip(2026, x_base=1500))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(finDeps, ["1301"], True)

    p_reason = "EDINET の取得に失敗: HTTP 500（書類 ID S100COR1）"
    assert p_run.failures == [
        result.Failure("1301", p_reason, "EDINET", CURRENT_END),
        result.Failure("1301", p_reason, "EDINET", PRIOR_END),
    ]
    assert loadYears(dataDir, "1301") == p_saved
    assert countChanges(dataDir) == 0


def test_002_SPEC_30_refetch_replaces_a_withdrawn_report_with_the_resubmitted_one(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)]
    )
    p_new = buildYearReport(2026, docID="S100NEW1", submitDateTime="2026-12-21 15:00")

    p_run = runRefetch(
        finDeps,
        fakeOpener,
        [buildWithdrawalNotice("S100WDRW", "S1002026"), p_new],
        [
            buildCorrectionZip(
                {"Assets": 1000, "NetSales": 2500}, {"Assets": 900, "NetSales": 1800}
            )
        ],
    )

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S100NEW1"]
    p_current = loadYears(dataDir, "1301")[0]
    assert p_current.doc_id == "S100NEW1"
    assert valuesOf(p_current, "total_assets", "net_sales") == [10**9, 25 * 10**8]
    # 同じ値の総資産は、書類が替わっても履歴に残さない。
    assert loadChanges(dataDir) == [
        ("net_sales", "2026-03-31", "S100NEW1", "2000000000", "2500000000")
    ]
    [p_company] = p_run.companies
    # 取り下げの注意が消える。
    assert list(p_company.notices) == []


def test_002_SPEC_30_refetch_does_not_change_a_year_older_than_ten_years(
    finDeps, fakeClock, fakeOpener, dataDir
):
    p_reports = [buildYearReport(2026), buildYearReport(2024)]
    p_zips = [buildYearZip(2026), buildYearZip(2024)]
    runFirst(finDeps, fakeClock, fakeOpener, p_reports, p_zips)
    # 2024年の書類の提出日を、10年の範囲より前にする。
    p_conn = db.connect(dataDir / "assethub.db")
    p_conn.execute(
        "UPDATE edinet_document SET submitted_at = '2016-06-25T15:00:00+09:00'"
        " WHERE doc_id = 'S1002024'"
    )
    p_conn.commit()
    p_conn.close()
    p_saved = loadYears(dataDir, "1301")[2:]

    p_run = runRefetch(finDeps, fakeOpener, x_zips=[buildYearZip(2026, x_base=1500)])

    assert p_run.failures == []
    assert documentUrls(fakeOpener) == ["S1002026"]
    assert loadYears(dataDir, "1301")[2:] == p_saved
    assert savedValues(dataDir, "total_assets")[2026] == [15 * 10**8]


# S1002022 がなくなると、当期の2022年と、前期の2021年の出どころがなくなる。
@pytest.mark.parametrize(
    ("x_reportYears", "x_withdrawn"),
    [
        (range(2026, 2016, -1), "S1002020"),
        ([2026, 2025, 2024, 2023, 2022, 2020, 2019, 2018, 2017], "S1002022"),
    ],
)
def test_002_AC_04_03_refetch_counts_saved_years_of_a_withdrawn_report(
    finDeps, fakeClock, fakeOpener, dataDir, x_reportYears, x_withdrawn
):
    # 保存する10年度のほかに、最も古い書類の前期の値の2016年がある。
    p_reports = [buildYearReport(year) for year in x_reportYears]
    p_zips = [buildYearZip(year) for year in x_reportYears]
    runFirst(finDeps, fakeClock, fakeOpener, p_reports, p_zips)
    p_saved = originsOf(dataDir)
    p_remaining = [year for year in x_reportYears if f"S100{year}" != x_withdrawn]

    p_run = runRefetch(
        finDeps,
        fakeOpener,
        [buildWithdrawalNotice("S100WDRW", x_withdrawn)],
        [buildYearZip(year) for year in p_remaining],
    )

    assert p_run.failures == []
    assert originsOf(dataDir) == p_saved
    assert savedPeriods(dataDir) == marchEnds(*range(2026, 2016, -1))


def test_002_SPEC_30_refetch_reads_a_corrected_saved_year_after_the_newest_ten(
    finDeps, fakeClock, fakeOpener, dataDir
):
    # 2025年から2016年の10年度を保存する（2016年は S1002017 の前期の値）。
    p_years = range(2025, 2016, -1)
    p_reports = [buildYearReport(year) for year in p_years]
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        p_reports,
        [buildYearZip(year) for year in p_years],
    )
    # 取り直しで2026年が増え、2016年は11番目になる。
    p_correction = buildCorrection("S100COR1", parentDocID="S1002017")

    p_run = runRefetch(
        finDeps,
        fakeOpener,
        [buildYearReport(2026), p_correction],
        [
            *(buildYearZip(year) for year in range(2026, 2016, -1)),
            buildCorrectionZip({"Assets": 1100}, {"Assets": 950}),
        ],
    )

    assert p_run.failures == []
    assert savedValues(dataDir, "total_assets")[2016] == [95 * 10**7]


# ここから1社の処理の想定外の例外は、その企業だけの失敗にする（002-F-09、002-R-04）。
def failForCode(x_monkeypatch, x_module, x_name, x_code, x_error):
    """x_module.x_name を、引数に x_code があるときだけ x_error にする。"""
    p_original = getattr(x_module, x_name)

    def fail(*x_args):
        if x_code in x_args:
            raise x_error
        return p_original(*x_args)

    x_monkeypatch.setattr(x_module, x_name, fail)


def replyThreeCompanies(x_opener, x_hasSecondZip, x_hasSecondPrice):
    """1301、6758、8035。2社目は、例外より後の呼び出しの応答を積まない。"""
    p_codes = ("1301", "6758", "8035")
    replyList(x_opener, *(buildCompany(f"{code}0") for code in p_codes))
    replyDocumentLists(
        x_opener, *(buildReport(f"S100{code}", code) for code in p_codes)
    )
    replyCompany(x_opener, "1301", buildJapanZip())
    if x_hasSecondZip:
        replyZip(x_opener, buildJapanZip())
    if x_hasSecondPrice:
        replyPrices(x_opener, "6758", "2026-12-21")
    replyCompany(x_opener, "8035", buildJapanZip())


UNEXPECTED_COMPANY_REASON = f"予想外のエラー: RuntimeError（{UNEXPECTED_PLACE}）"
BROKEN = RuntimeError(f"壊れた {EDINET_KEY} {FAKE_KEY}")
LOCKED = sqlite3.OperationalError(f"壊れた {EDINET_KEY} {FAKE_KEY}")
SAVE_REASON = "保存に失敗: OperationalError"


# x_saved は、2社目の (保存される年度の数, 保存される株価の日数)。
@pytest.mark.parametrize(
    ("x_module", "x_name", "x_error", "x_side", "x_reason", "x_saved"),
    [
        (documents, "hasReportOrSavedYear", BROKEN, "EDINET", None, (0, 1)),
        (documents, "plan_years", BROKEN, "EDINET", None, (0, 1)),
        (store, "load_years", LOCKED, "保存", SAVE_REASON, None),
        (documents, "plan_years", LOCKED, "保存", SAVE_REASON, (0, 1)),
        (jquants, "fetch_prices", BROKEN, "J-Quants", None, (2, 0)),
        (documents, "find_notices", BROKEN, "保存", None, (2, 1)),
        (documents, "find_notices", LOCKED, "保存", SAVE_REASON, (2, 1)),
    ],
)
def test_002_AC_03_02_unexpected_error_of_the_second_company_keeps_the_others(
    finDeps,
    fakeClock,
    fakeOpener,
    dataDir,
    capsys,
    monkeypatch,
    x_module,
    x_name,
    x_error,
    x_side,
    x_reason,
    x_saved,
):
    # load_years は財務と結果の両方で呼ぶので、2社目の株価だけが進む。
    p_years, p_prices = (0, 1) if x_saved is None else x_saved
    replyThreeCompanies(fakeOpener, p_years > 0, p_prices > 0)
    with monkeypatch.context() as p_patch:
        failForCode(p_patch, x_module, x_name, "6758", x_error)
        p_code = cli.main(["fetch", "1301", "6758", "8035"], finDeps)

    assert p_code == 1
    p_screen = capsys.readouterr()
    assert p_screen.out.splitlines()[0] == "成功2件、失敗1件"
    for code in ("1301", "8035"):
        assert len(loadYears(dataDir, code)) == 2
        assert len(loadPrices(dataDir, code)) == 1
    assert len(loadYears(dataDir, "6758")) == p_years
    assert len(loadPrices(dataDir, "6758")) == p_prices
    p_sections = readResult(dataDir)
    p_rows = [row.split(" | ")[:2] for row in p_sections["企業ごと"][2:]]
    assert p_rows == [["| 1301", "成功"], ["| 6758", "失敗"], ["| 8035", "成功"]]
    p_expected = UNEXPECTED_COMPANY_REASON if x_reason is None else x_reason
    p_pattern = rf"\| 6758 \| {x_side} \| - \| ({p_expected}) \|"
    p_failures = p_sections["失敗"][2:]
    p_matches = [re.fullmatch(p_pattern, row) for row in p_failures]
    assert p_matches and all(p_matches), p_failures
    p_log = readLog(dataDir, fakeClock)
    assert ("エラー", "6758", p_matches[0][1]) in p_log
    # 取り込めなかった側の「成功」は出さない（002-SPEC-04、002-R-06）。
    p_succeeded = [
        line[2].split()[0] for line in p_log if line[1] == "6758" and "成功" in line[2]
    ]
    assert p_succeeded == ["財務"] * (p_years > 0) + ["株価"] * (p_prices > 0)
    p_outputs = p_screen.out + p_screen.err + str(p_log) + str(p_sections)
    assert EDINET_KEY not in p_outputs
    assert FAKE_KEY not in p_outputs


def test_002_AC_03_02_unreadable_company_is_not_shown_as_not_saved(
    finDeps, fakeOpener, dataDir, monkeypatch
):
    replyThreeCompanies(fakeOpener, True, True)
    failForCode(monkeypatch, documents, "find_notices", "6758", RuntimeError())

    service.run_fetch(finDeps, ["1301", "6758", "8035"], False)

    # 保存はされているので、「保存なし」ではなく「-」（分からない）にする。
    assert readResult(dataDir)["企業ごと"][3] == "| 6758 | 失敗 | - | - | - |"


def test_002_SPEC_04_interrupt_is_not_turned_into_a_company_failure(
    finDeps, fakeOpener, dataDir, monkeypatch
):
    replyThreeCompanies(fakeOpener, False, False)
    failForCode(monkeypatch, documents, "plan_years", "6758", KeyboardInterrupt())

    with pytest.raises(KeyboardInterrupt):
        service.run_fetch(finDeps, ["1301", "6758", "8035"], False)


# ここから財務の失敗があるときは、ログに「成功」を出さない（002-F-11、002-R-06）。
def financialLines(x_dataDir, x_clock):
    """1301 の、財務の件数の行。"""
    return [
        line
        for line in readLog(x_dataDir, x_clock)
        if line[1] == "1301" and line[2].startswith("財務")
    ]


@pytest.mark.parametrize("x_failure", ["download", "read", "save"])
def test_002_AC_03_02_no_success_line_when_every_year_fails(
    finDeps, fakeClock, fakeOpener, dataDir, monkeypatch, x_failure
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildYearReport(2026))
    if x_failure == "download":
        replyFourTimes(fakeOpener)
    elif x_failure == "read":
        replyZip(fakeOpener, buildZip())
    else:
        replyZip(fakeOpener, buildYearZip(2026))
        p_error = sqlite3.IntegrityError()

        def failToSave(*x_args):
            raise p_error

        monkeypatch.setattr(store, "save_year", failToSave)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures
    assert savedPeriods(dataDir) == []
    assert financialLines(dataDir, fakeClock) == []


def test_002_AC_03_02_partial_failure_logs_the_counts_without_success(
    finDeps, fakeClock, fakeOpener, dataDir
):
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildYearReport(2026), buildYearReport(2024))
    replyZip(fakeOpener, buildYearZip(2026))
    replyFourTimes(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-12-21")

    service.run_fetch(finDeps, ["1301"], False)

    assert savedPeriods(dataDir) == marchEnds(2026, 2025)
    assert financialLines(dataDir, fakeClock) == [
        ("情報", "1301", "財務 一部失敗 書類1件 2年度")
    ]


# ここから借入金等明細表の訂正と前期の値の通し（003-SPEC-16、003-SPEC-17）。
MILLION = 1_000_000
CURRENT_PORTION = "current_portion_of_long_term_borrowings"


def buildDebtLines(x_short=("200", "170"), x_current=("100", "80")):
    """短期借入金と1年内の行。組は (当期末残高, 当期首残高)。単位は百万円。"""
    return [
        buildDebtRow("短期借入金", *x_short),
        buildDebtRow("1年以内に返済予定の長期借入金", *x_current),
    ]


def buildDebtZip(x_lines, x_netSales=2000):
    """日本基準の書類。貸借対照表には短期借入金の行だけがあり、1年内の行はない。

    短期借入金の行は、当期300、前期250（百万円）。
    """
    p_facts = []
    for context, short in (("CurrentYear", 300), ("Prior1Year", 250)):
        p_instant = f"{context}Instant"
        p_facts.append(buildFact("jppfs_cor:Assets", 1000 * MILLION, p_instant))
        p_facts.append(
            buildFact("jppfs_cor:NetSales", x_netSales * MILLION, f"{context}Duration")
        )
        p_facts.append(
            buildFact("jppfs_cor:ShortTermLoansPayable", short * MILLION, p_instant)
        )
    p_facts.append(buildDebtSchedule(buildDebtTable(x_lines)))
    return buildXbrlZip(p_facts)


def buildDebtOnlyZip(x_lines):
    """借入金等明細表だけを書いた訂正。"""
    return buildXbrlZip([buildDebtSchedule(buildDebtTable(x_lines))])


def savedDebt(x_dataDir, x_item):
    """決算期の年ごとの (値, 理由, 書類 ID)。"""
    return {
        year.rows.period_end.year: (
            year.items[x_item].value,
            year.items[x_item].reason,
            year.items[x_item].doc_id,
        )
        for year in loadYears(x_dataDir, "1301")
    }


def test_003_AC_09_01_correction_schedule_replaces_the_saved_amounts(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026)],
        [buildDebtZip(buildDebtLines())],
    )
    assert savedDebt(dataDir, CURRENT_PORTION)[2026] == (
        100 * MILLION,
        None,
        "S1002026",
    )

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildDebtOnlyZip(buildDebtLines(("180", "160"), ("120", "90")))],
    )

    assert p_run.failures == []
    # 前期の値で保存した2025年は、訂正の当期首残高を使う（003-SPEC-17）。
    assert savedDebt(dataDir, CURRENT_PORTION) == {
        2026: (120 * MILLION, None, "S100COR1"),
        2025: (90 * MILLION, None, "S100COR1"),
    }
    assert savedDebt(dataDir, "short_term_borrowings") == {
        2026: (180 * MILLION, None, "S100COR1"),
        2025: (160 * MILLION, None, "S100COR1"),
    }


def test_003_AC_09_02_correction_without_a_schedule_keeps_the_saved_amounts(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026)],
        [buildDebtZip(buildDebtLines())],
    )

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildCorrectionZip({"NetSales": 2500}, {"NetSales": 1700})],
    )

    assert p_run.failures == []
    assert savedValues(dataDir, "net_sales") == {
        2026: [2500 * MILLION],
        2025: [1700 * MILLION],
    }
    assert savedDebt(dataDir, CURRENT_PORTION) == {
        2026: (100 * MILLION, None, "S1002026"),
        2025: (80 * MILLION, None, "S1002026"),
    }


def test_003_AC_09_03_year_saved_from_prior_value_takes_the_opening_balance(
    finDeps, fakeOpener, dataDir
):
    replyReports(
        fakeOpener,
        [buildYearReport(2026)],
        [buildDebtZip([buildDebtRow("リース債務", "70", "50")])],
    )

    p_run = service.run_fetch(finDeps, ["1301"], False)

    assert p_run.failures == []
    assert savedValues(dataDir, "lease_obligations") == {
        2026: [70 * MILLION],
        2025: [50 * MILLION],
    }
    assert originsOf(dataDir)[1] == (2025, documents.PRIOR_VALUE, "S1002026")


def test_003_SPEC_16_unreadable_correction_schedule_leaves_the_amounts_unknown(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026)],
        [buildDebtZip(buildDebtLines())],
    )

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildDebtOnlyZip(buildDebtLines(("abc", "abc")))],
    )

    assert p_run.failures == []
    p_unknown = (None, "明細表を読み取れない", None)
    for item in ("short_term_borrowings", CURRENT_PORTION):
        assert savedDebt(dataDir, item) == {2026: p_unknown, 2025: p_unknown}


def test_003_SPEC_16_older_correction_found_later_keeps_the_newer_schedule(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026), buildCorrection("S100COR2")],
        [
            buildDebtZip(buildDebtLines()),
            buildDebtOnlyZip(buildDebtLines(("180", "160"), ("120", "90"))),
        ],
    )

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1", "2026-07-25 15:00")],
        [buildDebtOnlyZip(buildDebtLines(("190", "165"), ("110", "85")))],
    )

    assert p_run.failures == []
    assert savedDebt(dataDir, CURRENT_PORTION) == {
        2026: (120 * MILLION, None, "S100COR2"),
        2025: (90 * MILLION, None, "S100COR2"),
    }


def test_003_AC_07_01_amounts_and_sources_are_read_after_raw_files_are_deleted(
    finDeps, fakeClock, fakeOpener, dataDir
):
    p_facts = []
    for context in ("CurrentYear", "Prior1Year"):
        p_facts.append(
            buildFact("jppfs_cor:Assets", 1000 * MILLION, f"{context}Instant")
        )
        p_facts.append(
            buildFact("jppfs_cor:NetSales", 2000 * MILLION, f"{context}Duration")
        )
    p_lines = [
        buildDebtRow("短期借入金"),
        buildDebtRow("1年以内に返済予定のリース債務", "80", "60"),
        buildDebtRow("リース債務（1年以内に返済予定のものを除く。）", "300", "200"),
        buildDebtRow("合計", "380", "260"),
    ]
    p_facts.append(buildDebtSchedule(buildDebtTable(p_lines)))
    replyReports(fakeOpener, [buildYearReport(2026)], [buildXbrlZip(p_facts)])
    p_startedAt = fakeClock.now()
    service.run_fetch(finDeps, ["1301"], False)
    p_finishedAt = fakeClock.now()

    shutil.rmtree(dataDir / "raw")
    p_year = loadYears(dataDir, "1301")[0]

    p_rows = {(row.section, row.concept): row for row in p_year.rows.rows}

    def readBasis(x_item):
        """根拠の (種類, 行の名前, 金額) と、根拠の行。"""
        p_basis = p_year.items[x_item].basis
        p_used = [p_rows[(basis.section, basis.concept)] for basis in p_basis]
        p_texts = [
            (basis.kind, row.row_name, row.written or row.value)
            for basis, row in zip(p_basis, p_used)
        ]
        return p_texts, p_used

    p_leaseTexts, p_leaseRows = readBasis("lease_obligations")
    assert p_year.items["lease_obligations"].value == 380 * MILLION
    assert p_leaseTexts == [
        ("明細表の金額", "1年以内に返済予定のリース債務", 80 * MILLION),
        (
            "明細表の金額",
            "リース債務（1年以内に返済予定のものを除く。）",
            300 * MILLION,
        ),
    ]
    p_shortTexts, p_shortRows = readBasis("short_term_borrowings")
    assert p_year.items["short_term_borrowings"].value == 0
    assert ("明細表から0", "短期借入金", "－") in p_shortTexts
    for row in p_leaseRows + p_shortRows:
        assert (row.unit, row.doc_id, row.source) == (MILLION, "S1002026", "EDINET")
        assert p_startedAt <= row.fetched_at <= p_finishedAt


def deleteSavedSchedules(x_dataDir):
    """保存データを、明細表の行がない形（この機能より前の形）にする。"""
    p_conn = db.connect(x_dataDir / "assethub.db")
    with db.transaction(p_conn):
        for table in ("fin_basis", "fin_row"):
            p_conn.execute(
                f"DELETE FROM {table} WHERE section = ?", (extract.DEBT_SECTION,)
            )
    p_conn.close()


@pytest.mark.parametrize("x_amount", ["120", "abc"], ids=["readable", "unreadable"])
def test_003_SPEC_16_correction_does_not_add_a_schedule_to_a_year_saved_without_one(
    finDeps, fakeClock, fakeOpener, dataDir, x_amount
):
    runFirst(
        finDeps,
        fakeClock,
        fakeOpener,
        [buildYearReport(2026)],
        [buildDebtZip(buildDebtLines())],
    )
    deleteSavedSchedules(dataDir)

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [
            buildDebtZip(
                buildDebtLines(("180", "160"), (x_amount, x_amount)), x_netSales=2500
            )
        ],
    )

    assert p_run.failures == []
    assert savedValues(dataDir, "net_sales") == {
        2026: [2500 * MILLION],
        2025: [2500 * MILLION],
    }
    assert [
        row
        for year in loadYears(dataDir, "1301")
        for row in year.rows.rows
        if row.section == extract.DEBT_SECTION
    ] == []
    # 借入の5項目は 002 の決まりのまま（OQ-03）。
    assert savedValues(dataDir, "short_term_borrowings") == {
        2026: [300 * MILLION],
        2025: [250 * MILLION],
    }
    p_notWritten = (None, "書類に記載がない", None)
    assert savedDebt(dataDir, CURRENT_PORTION) == {
        2026: p_notWritten,
        2025: p_notWritten,
    }


# ここから取り直しで変わった項目の一覧（003-SPEC-18）。
CHANGES_TITLE = "取り直しで変わった項目"
CHANGES_HEADER = [
    "| 証券コード | 決算期 | 項目 | 変更前 | 変更後 | 書類 ID | 対象 |",
    "| --- | --- | --- | --- | --- | --- | --- |",
]


def buildLeaseZip(x_lease, x_total, x_netSales=2000):
    """当期の1年内のリース債務が x_lease（百万円の書き方）の書類。前期は「－」。

    短期借入金は当期300、前期250。x_total は当期の合計で、前期の合計は250。
    """
    p_lines = [
        buildDebtRow("短期借入金", "300", "250"),
        buildDebtRow("1年以内に返済予定のリース債務", x_lease),
        buildDebtRow("合計", x_total, "250"),
    ]
    return buildDebtZip(p_lines, x_netSales)


def runWithoutLease(x_deps, x_clock, x_opener):
    """1回目の実行。2026年と2025年のリース債務は、明細表から0で保存される。"""
    p_zip = buildLeaseZip("－", "300")
    runFirst(x_deps, x_clock, x_opener, [buildYearReport(2026)], [p_zip])


def refetchByCommand(x_deps, x_opener, x_zip):
    """命令で 1301 を取り直す。"""
    replyRerun(x_opener, [[], []], [x_zip])
    return cli.main(["fetch", "--refetch", "1301"], x_deps)


def readRefetchResult(x_dataDir):
    """取り直しの結果ファイルの中身。"""
    [p_path] = (x_dataDir / "results").glob("*_refetch*.md")
    return readSections(p_path)


def test_003_AC_13_04_refetch_leaves_the_history_of_the_lease_obligations(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runWithoutLease(finDeps, fakeClock, fakeOpener)
    assert savedValues(dataDir, "lease_obligations")[2026] == [0]
    p_before = fakeClock.now()

    p_code = refetchByCommand(finDeps, fakeOpener, buildLeaseZip("38,342", "38,642"))

    assert p_code == 0
    p_conn = db.connect(dataDir / "assethub.db")
    [p_change] = p_conn.execute(
        "SELECT changed_at, origin, old_value, new_value FROM change_log"
        " WHERE item = 'lease_obligations' AND target = '2026-03-31'"
    ).fetchall()
    p_conn.close()
    assert p_before <= datetime.fromisoformat(p_change[0]) <= fakeClock.now()
    assert p_change[1:] == ("S1002026", "0", "38342000000")


def test_003_AC_16_01_refetch_lists_the_changed_lease_as_a_target(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runWithoutLease(finDeps, fakeClock, fakeOpener)

    refetchByCommand(finDeps, fakeOpener, buildLeaseZip("38", "338"))

    assert readRefetchResult(dataDir)[CHANGES_TITLE] == [
        *CHANGES_HEADER,
        "| 1301 | 2026-03-31 | リース債務 | 0 | 38000000 | S1002026 | 対象 |",
    ]


def test_003_AC_16_02_refetch_lists_a_changed_sales_as_not_a_target(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runWithoutLease(finDeps, fakeClock, fakeOpener)

    refetchByCommand(finDeps, fakeOpener, buildLeaseZip("－", "300", 2500))

    assert readRefetchResult(dataDir)[CHANGES_TITLE] == [
        *CHANGES_HEADER,
        "| 1301 | 2026-03-31 | 売上高 | 2000000000 | 2500000000 | S1002026 | 対象外 |",
        "| 1301 | 2025-03-31 | 売上高 | 2000000000 | 2500000000 | S1002026 | 対象外 |",
    ]


def test_003_SPEC_18_refetch_without_any_change_says_none(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runWithoutLease(finDeps, fakeClock, fakeOpener)

    refetchByCommand(finDeps, fakeOpener, buildLeaseZip("－", "300"))

    assert readRefetchResult(dataDir)[CHANGES_TITLE] == ["なし"]


def test_003_SPEC_18_normal_fetch_has_no_chapter_of_changes(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runFirst(
        finDeps, fakeClock, fakeOpener, [buildYearReport(2026)], [buildYearZip(2026)]
    )

    p_run = runAgain(
        finDeps,
        fakeOpener,
        [buildCorrection("S100COR1")],
        [buildCorrectionZip({"NetSales": 2500})],
    )

    assert countChanges(dataDir) > 0
    assert CHANGES_TITLE not in readSections(p_run.resultPath)


def test_003_SPEC_18_year_that_failed_to_download_is_not_listed(
    finDeps, fakeClock, fakeOpener, dataDir
):
    p_reports = [buildYearReport(2026), buildYearReport(2025)]
    p_zips = [buildYearZip(2026), buildYearZip(2025)]
    runFirst(finDeps, fakeClock, fakeOpener, p_reports, p_zips)
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener)
    replyFourTimes(fakeOpener)
    replyCompany(fakeOpener, "1301", buildYearZip(2025, x_base=1500))

    cli.main(["fetch", "--refetch", "1301"], finDeps)

    p_sections = readRefetchResult(dataDir)
    assert [row.split(" | ")[1:3] for row in p_sections[CHANGES_TITLE][2:]] == [
        ["2025-03-31", "資産合計"],
        ["2025-03-31", "売上高"],
        ["2024-03-31", "資産合計"],
        ["2024-03-31", "売上高"],
    ]
    assert p_sections["失敗"][2].startswith("| 1301 | EDINET | 2026-03-31 |")


def test_003_SPEC_18_year_that_failed_to_save_is_not_listed(
    finDeps, fakeClock, fakeOpener, dataDir
):
    runWithoutLease(finDeps, fakeClock, fakeOpener)
    p_conn = db.connect(dataDir / "assethub.db")
    p_conn.execute(
        "CREATE TRIGGER block_change BEFORE INSERT ON change_log"
        " WHEN NEW.target = '2025-03-31'"
        " BEGIN SELECT RAISE(ABORT, 'blocked'); END"
    )
    p_conn.close()

    refetchByCommand(finDeps, fakeOpener, buildLeaseZip("－", "300", 2500))

    p_sections = readRefetchResult(dataDir)
    assert [row.split(" | ")[1] for row in p_sections[CHANGES_TITLE][2:]] == [
        "2026-03-31"
    ]
    assert p_sections["失敗"][2].startswith("| 1301 | 保存 | 2025-03-31 |")


def test_003_SPEC_18_readme_explains_which_changes_are_targets():
    # 003-AC-16-03 で人が一覧を見るときの説明。
    p_readme = (ROOT / "README.md").read_text(encoding="utf-8")
    p_row = next(line for line in p_readme.splitlines() if line.startswith("| 対象 |"))
    # 借入の5項目は、いつも「対象」。
    for name in (
        "短期借入金",
        "1年内返済予定の長期借入金",
        "長期借入金",
        "コマーシャル・ペーパー",
        "リース債務",
    ):
        assert name in p_row
    # ほかは、疑う行がある「データ不足」が「対象」。理由の文には依らない。
    assert "疑う行" in p_row
    assert "足す行の一部がない項目も含む" in p_row
    assert "0と確かめられず" not in p_row
    # 002 の確認で確かめられない項目は「対象外」。
    assert "区分の合計が合わない" in p_row


def buildRegistration(x_docId, x_code="1301", **x_overrides):
    """新規公開時の有価証券届出書。一覧には、証券コードも決算期もない。"""
    p_fields = {
        "edinetCode": f"E{x_code}0",
        "secCode": None,
        "docTypeCode": "030",
        "formCode": "024000",
        "periodStart": None,
        "periodEnd": None,
        "submitDateTime": "2026-04-02 15:00",
    }
    return buildDocument(x_docId, **{**p_fields, **x_overrides})


def buildRegistrationZip(x_assets):
    """直近の事業年度を「前期」と書く届出書。最も古い年度は貸借対照表だけ。"""
    p_facts = [
        buildFact("jppfs_cor:Assets", x_assets[index] * 1_000_000, f"{name}Instant")
        for index, name in enumerate(("Prior1Year", "Prior2Year", "Prior3Year"))
    ]
    p_facts += [
        buildFact("jppfs_cor:NetSales", 3_000_000_000, "Prior2YearDuration"),
        buildFact(
            "jppfs_cor:NetSales",
            9_000_000_000,
            "Prior3YearDuration_NonConsolidatedMember",
        ),
    ]
    return buildXbrlZip(p_facts, x_form="第二号の四様式")


def replyRegistration(x_opener, *x_records):
    """上場日（2026-06-01）までの60日の平日の一覧。初日にだけ x_records。"""
    p_day = date(2026, 4, 2)
    p_isFirst = True
    while p_day <= date(2026, 6, 1):
        if p_day.weekday() < 5:
            x_opener.reply(200, buildDocumentList(list(x_records) if p_isFirst else []))
            p_isFirst = False
        p_day += timedelta(days=1)


def replyNewCompany(x_opener):
    """2026-06-01 に上場し、最初の有価証券報告書を6月25日に出した会社。"""
    replyList(x_opener, buildCompany("13010"))
    replyDocumentLists(x_opener, buildReport("S100JPAA", "1301"))
    replyZip(x_opener, buildJapanZip())
    replyPrices(x_opener, "1301", "2026-06-01", "2026-12-21")


def test_002_SPEC_34_registration_adds_the_years_before_the_listing(
    finDeps, fakeOpener, dataDir, capsys
):
    replyNewCompany(fakeOpener)
    replyRegistration(
        fakeOpener,
        buildRegistration("S100REGI"),
        buildRegistration(
            "S100CORR",
            docTypeCode="040",
            formCode="024001",
            parentDocID="S100REGI",
            submitDateTime="2026-04-02 16:00",
        ),
        # 増資の届出書は、様式が違うので使わない。
        buildRegistration("S100OTHR", formCode="020000"),
    )
    replyZip(fakeOpener, buildRegistrationZip((1, 800, 700)))
    replyZip(fakeOpener, buildRegistrationZip((1, 850, 700)))

    p_code = cli.main(["fetch", "1301"], finDeps)

    assert p_code == 0, capsys.readouterr().out
    p_years = {
        year.rows.period_end.isoformat(): year for year in loadYears(dataDir, "1301")
    }
    assert {end: year.value_kind for end, year in p_years.items()} == {
        "2026-03-31": documents.CURRENT_VALUE,
        "2025-03-31": documents.PRIOR_VALUE,
        "2024-03-31": documents.REGISTRATION_VALUE,
        "2023-03-31": documents.REGISTRATION_VALUE,
    }
    # 有価証券報告書で分かる年度は、届出書の値に置き換えない。
    assert valuesOf(p_years["2025-03-31"], "total_assets") == [900_000_000]
    # 訂正の値を使う。
    assert valuesOf(p_years["2024-03-31"], "total_assets", "net_sales") == [
        850_000_000,
        3_000_000_000,
    ]
    # 単体だけの売上高は、連結の値にしない。
    assert valuesOf(p_years["2023-03-31"], "total_assets", "net_sales") == [
        700_000_000,
        None,
    ]
    assert documentUrls(fakeOpener) == ["S100JPAA", "S100REGI", "S100CORR"]
    assert not fakeOpener.replies


def test_002_SPEC_34_scanned_days_are_not_read_again(finDeps, fakeOpener, dataDir):
    replyNewCompany(fakeOpener)
    replyRegistration(fakeOpener)
    assert cli.main(["fetch", "1301"], finDeps) == 0
    p_count = len(fakeOpener.requests)

    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener)
    replyPrices(fakeOpener, "1301", "2026-06-01", "2026-12-21")
    assert cli.main(["fetch", "1301"], finDeps) == 0

    assert len(fakeOpener.requests) == p_count + 4
    assert len(loadYears(dataDir, "1301")) == 2


def test_002_SPEC_34_failed_search_keeps_the_saved_years(finDeps, fakeOpener, dataDir):
    replyNewCompany(fakeOpener)
    replyFourTimes(fakeOpener)

    p_code = cli.main(["fetch", "1301"], finDeps)

    assert p_code == 1
    assert "上場時の届出書を探せない" in str(readResult(dataDir))
    assert len(loadYears(dataDir, "1301")) == 2
