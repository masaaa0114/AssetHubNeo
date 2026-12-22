"""命令から結果ファイルまでの通し。"""

from datetime import date, timedelta
from decimal import Decimal

import pytest
from builders import buildCompany, buildPage

from assethub import config, db
from assethub.data import result, store
from assethub.integrations import jquants

# isort: off
from assethub.data import service

# isort: on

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
    assert p_sections["失敗"][2:] == [f"| 企業の一覧 | J-Quants | {p_reason} |"]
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

    service.run_list(deps)

    assert loadCompanies(dataDir) == p_saved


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
            "| 証券コード | 成否 | 株価の最新の取引日 |",
            "| --- | --- | --- |",
            "| 1301 | 成功 | 2026-12-21 |",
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
        "| 1301 | 失敗 | 2026-12-18 |",
        "| 9999 | 失敗 | 保存なし |",
    ]
    assert p_sections["失敗"] == [
        "| 対象 | 失敗した側 | 理由 |",
        "| --- | --- | --- |",
        "| 企業の一覧 | J-Quants | J-Quants の取得に失敗 |",
        "| 9999 | - | 一覧にない |",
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
    assert p_sections["失敗"][2:] == [r"| 1301 | J-Quants | 失敗 *** *** a\|b |"]
    assert "fake" not in p_path.read_text(encoding="utf-8")
