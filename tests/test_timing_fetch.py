"""006: 四本値、決算と予想、信用残高の取得と保存（006-SPEC-01〜04）。"""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from assethub import db
from assethub.clock import JST
from assethub.data import cli, disclosure_store, service, store
from assethub.evaluate import service as evaluate_service
from assethub.integrations import jquants
from assethub.integrations.jquants import PriceRow
from tests import (
    builders,
    evaluate_builders,
    judge_builders,
    test_cli_fetch,
    test_judge_run,
)

CODE = "8035"
DAY1 = date(2026, 12, 17)
DAY2 = date(2026, 12, 18)
BAR_VALUES = {
    "open": "990",
    "high": "1010",
    "low": "980",
    "adj_open": "495",
    "adj_high": "505",
    "adj_low": "490",
}
LATER = datetime(2026, 12, 26, 10, 0, 0, tzinfo=JST)


priceDeps = test_cli_fetch.priceDeps


@pytest.fixture
def fetchDeps(priceDeps, fakeClock, dataDir):
    """1301、8035、9433 を取れる命令の部品（偽の通信。EDINET の書類は0件）。"""
    p_report = test_cli_fetch.buildDocumentRow("SEED9433", "9433", date(2026, 3, 31))
    test_cli_fetch.seedReports(dataDir, fakeClock, p_report)
    return priceDeps


def openDb(x_dataDir):
    return closing(db.connect(x_dataDir / "assethub.db"))


def buildFullPrice(x_date, x_close="1000", **x_values):
    """四本値のある1日分。x_values は {項目名: 文字 か None}。"""
    p_values = {**BAR_VALUES, **x_values}
    return replace(
        evaluate_builders.buildPrice(x_date, x_close),
        **{
            name: None if value is None else Decimal(value)
            for name, value in p_values.items()
        },
    )


def dropBarColumns(x_dataDir):
    """四本値の列がない、前の形の保存データに戻す。"""
    with closing(sqlite3.connect(x_dataDir / "assethub.db")) as p_conn:
        for item in BAR_VALUES:
            for column in (item, f"{item}_status", f"{item}_reason"):
                p_conn.execute(f"ALTER TABLE price DROP COLUMN {column}")
        p_conn.commit()


def listColumns(x_dataDir):
    with closing(sqlite3.connect(x_dataDir / "assethub.db")) as p_conn:
        return [row[1] for row in p_conn.execute("PRAGMA table_info(price)")]


def readTables(x_dataDir, x_columns):
    """price の x_columns と、ほかの全部の表の中身。"""
    with closing(sqlite3.connect(x_dataDir / "assethub.db")) as p_conn:
        p_names = [
            row[0]
            for row in p_conn.execute(
                "SELECT name FROM sqlite_master WHERE type = 'table' ORDER BY name"
            )
        ]
        return {
            name: p_conn.execute(
                f"SELECT {', '.join(x_columns) if name == 'price' else '*'} FROM {name}"
            ).fetchall()
            for name in p_names
        }


def readHistory(x_conn):
    return x_conn.execute(
        "SELECT item, target, old_value, new_value FROM change_log ORDER BY id"
    ).fetchall()


def test_006_AC_01_02_empty_high_is_missing_and_not_zero(dataDir):
    with openDb(dataDir) as p_conn:
        evaluate_builders.savePrices(p_conn, CODE, [buildFullPrice(DAY1, high=None)])

        p_saved = p_conn.execute(
            "SELECT high, high_status, high_reason, low, low_status, low_reason"
            " FROM price"
        ).fetchall()
        [p_bar] = store.load_bars(p_conn, CODE)

    assert p_saved == [(None, "データ不足", "値が空", "980", "値あり", None)]
    assert p_bar == store.Bar(
        DAY1, Decimal(990), None, Decimal(980), Decimal(1000), Decimal(1)
    )
    assert type(p_bar.low) is Decimal


def test_006_AC_01_03_missing_columns_are_added_and_other_values_stay(dataDir):
    with openDb(dataDir) as p_conn:
        evaluate_builders.saveCompany(p_conn, CODE)
        evaluate_builders.saveYear(p_conn, CODE, date(2026, 3, 31), {"net_sales": 1})
        evaluate_builders.savePrices(
            p_conn, CODE, [evaluate_builders.buildPrice(day) for day in (DAY1, DAY2)]
        )
    dropBarColumns(dataDir)
    p_oldColumns = listColumns(dataDir)
    p_before = readTables(dataDir, p_oldColumns)
    assert "high" not in p_oldColumns

    with openDb(dataDir) as p_conn:
        assert readTables(dataDir, p_oldColumns) == p_before
        assert p_conn.execute("PRAGMA user_version").fetchone()[0] == 1
        # 応答にあるのは DAY2 だけ。DAY1 は変わらない。
        store.save_prices(p_conn, CODE, [buildFullPrice(DAY2)], LATER)
        p_bars = store.load_bars(p_conn, CODE)
        # 初めて入った値は、値の書き換えではないので履歴に残さない。
        assert readHistory(p_conn) == []

    p_after = readTables(dataDir, p_oldColumns)
    assert p_after["price"][0] == p_before["price"][0]
    assert p_after["fin_value"] == p_before["fin_value"]
    assert [bar.high for bar in p_bars] == [None, Decimal(1010)]
    assert [bar.close for bar in p_bars] == [Decimal(1000), Decimal(1000)]


def test_006_SPEC_01_later_change_of_a_bar_is_kept_in_history(dataDir):
    with openDb(dataDir) as p_conn:
        for high in ("1010", "1010.0", "1020", None):
            p_price = buildFullPrice(DAY1, high=high)
            store.save_prices(p_conn, CODE, [p_price], LATER)

        assert readHistory(p_conn) == [
            ("high", "2026-12-17", "1010.0", "1020"),
            ("high", "2026-12-17", "1020", "データ不足"),
        ]


def test_006_SPEC_01_stopped_column_addition_leaves_the_data_as_it_was(
    dataDir, monkeypatch
):
    with openDb(dataDir) as p_conn:
        evaluate_builders.savePrices(p_conn, CODE, [evaluate_builders.buildPrice(DAY1)])
    dropBarColumns(dataDir)
    p_oldColumns = listColumns(dataDir)
    # 最後の列の追加だけを失敗させる。
    monkeypatch.setattr(db, "PRICE_BAR_ITEMS", (*db.PRICE_BAR_ITEMS, "close x) ("))

    with pytest.raises(sqlite3.Error):
        db.connect(dataDir / "assethub.db")

    assert listColumns(dataDir) == p_oldColumns


def test_006_SPEC_01_data_without_bar_columns_has_no_bars(dataDir):
    with openDb(dataDir) as p_conn:
        evaluate_builders.savePrices(p_conn, CODE, [evaluate_builders.buildPrice(DAY1)])
    dropBarColumns(dataDir)

    with closing(db.connectReadOnly(dataDir / "assethub.db")) as p_conn:
        assert store.load_bars(p_conn, CODE) is None
        assert len(store.load_prices(p_conn, CODE)) == 1


def test_006_SPEC_01_evaluate_and_judge_are_the_same_without_the_columns(dataDir):
    test_judge_run.savePricedData(dataDir)

    def readResults():
        p_judgeRun = test_judge_run.runJudge(dataDir, "5801")
        p_deps = evaluate_service.Deps(
            dataDir, dataDir / "context", judge_builders.buildJudgeDeps(dataDir).clock
        )
        p_evaluateRun = evaluate_service.runEvaluate(p_deps, ["5801"])
        return p_judgeRun.companies, p_evaluateRun.evaluations

    p_before = readResults()
    dropBarColumns(dataDir)

    assert readResults() == p_before
    assert "high" not in listColumns(dataDir)


def test_006_SPEC_01_price_row_can_be_built_without_bars():
    assert PriceRow(DAY1, None, None, None).high is None


# ここから、偽の通信で `data fetch` を通す。EDINET の書類は0件で答える。
def replyBars(x_opener, x_code, *x_bars):
    """一覧（1社）と株価の応答を登録する。"""
    test_cli_fetch.replyList(x_opener, builders.buildCompany(f"{x_code}0"))
    x_opener.reply(200, builders.buildPage(list(x_bars)))


def readPrices(x_dataDir, x_columns):
    with openDb(x_dataDir) as p_conn:
        return p_conn.execute(
            f"SELECT {x_columns} FROM price ORDER BY code, trade_date"
        ).fetchall()


def test_006_AC_01_01_fetch_saves_eight_values_with_source_and_time(
    fetchDeps, fakeOpener, dataDir
):
    replyBars(fakeOpener, "8035", builders.buildBar("80350", "2026-12-21"))

    service.run_fetch(fetchDeps, ["8035"], False)

    [p_row] = readPrices(
        dataDir,
        "open, high, low, close, adj_open, adj_high, adj_low, adj_close,"
        " high_status, source, fetched_at",
    )
    assert p_row[:8] == ("990", "1010", "980", "1000", "495", "505", "490", "500")
    assert p_row[8:10] == ("値あり", "J-Quants")
    assert p_row[10].startswith("2026-12-22T10:00:")


def test_006_AC_01_02_fetch_keeps_an_empty_high_as_missing(
    fetchDeps, fakeOpener, dataDir
):
    replyBars(fakeOpener, "8035", builders.buildBar("80350", "2026-12-21", H=None))

    service.run_fetch(fetchDeps, ["8035"], False)

    assert readPrices(dataDir, "high, high_status, low") == [
        (None, "データ不足", "980")
    ]


def test_006_AC_01_03_fetch_adds_the_high_to_a_saved_day(
    fetchDeps, fakeClock, fakeOpener, dataDir
):
    test_cli_fetch.savePrices(dataDir, fakeClock, "8035", date(2026, 12, 21))
    dropBarColumns(dataDir)
    replyBars(fakeOpener, "8035", builders.buildBar("80350", "2026-12-21"))

    service.run_fetch(fetchDeps, ["8035"], False)

    assert readPrices(dataDir, "trade_date, high, low") == [
        ("2026-12-21", "1010", "980")
    ]


# ここから、決算と予想、信用残高、取得の状態の保存（disclosure_store）。
NEW_TABLES = {"statement", "margin_balance", "jquants_fetch_state"}


def buildStatementRow(x_number, x_date=date(2026, 8, 7), **x_fields):
    """第1四半期の決算の公表。来期の予想はない。"""
    p_record = builders.buildStatement("80350", x_number, x_date.isoformat())
    p_row = jquants.parseStatement(p_record, CODE)
    return replace(p_row, **x_fields)


def listTables(x_conn):
    return {
        row[0]
        for row in x_conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")
    }


def test_006_AC_02_01_statements_are_read_back_in_order(dataDir):
    p_older = buildStatementRow("9", date(2026, 5, 11), sales=Decimal("0.10"))
    p_morning = buildStatementRow("7", disc_time="09:00:00")
    p_newer = buildStatementRow("8", next_fy_end=None, forecast_sales=None)
    with openDb(dataDir) as p_conn:
        disclosure_store.saveStatements(
            p_conn, CODE, [p_newer, p_older, p_morning], LATER
        )
        disclosure_store.saveStatements(p_conn, "9433", [buildStatementRow("1")], LATER)

        p_loaded = disclosure_store.loadStatements(p_conn, CODE)
        p_states = disclosure_store.loadFetchStates(p_conn, CODE)
        [p_source] = p_conn.execute(
            "SELECT DISTINCT source, fetched_at FROM statement"
        ).fetchall()

    assert p_loaded == [p_older, p_morning, p_newer]
    assert type(p_loaded[0].sales) is Decimal
    assert p_states == {"statement": disclosure_store.FetchState("取得済み", LATER)}
    assert p_source == ("J-Quants", "2026-12-26T10:00:00+09:00")


def test_006_SPEC_02_same_disclosure_is_one_and_a_correction_is_another(dataDir):
    with openDb(dataDir) as p_conn:
        p_first = buildStatementRow("1")
        disclosure_store.saveStatements(p_conn, CODE, [p_first], LATER)
        p_again = replace(p_first, sales=Decimal(1001))
        p_correction = buildStatementRow("2", date(2026, 8, 20))
        disclosure_store.saveStatements(p_conn, CODE, [p_again, p_correction], LATER)

        p_loaded = disclosure_store.loadStatements(p_conn, CODE)

    assert p_loaded == [p_again, p_correction]


def test_006_AC_02_02_yearly_financials_are_not_changed(dataDir):
    p_columns = ("code", "trade_date", "close")
    with openDb(dataDir) as p_conn:
        evaluate_builders.saveYear(p_conn, CODE, date(2026, 3, 31), {"net_sales": 1})
        p_before = readTables(dataDir, p_columns)
        p_row = buildStatementRow("1", period_type="FY", sales=Decimal(999))
        disclosure_store.saveStatements(p_conn, CODE, [p_row], LATER)
    p_after = readTables(dataDir, p_columns)

    assert {name: p_after[name] for name in p_before} == p_before
    assert set(p_after) - set(p_before) == NEW_TABLES


def test_006_AC_03_01_margins_are_read_back_in_order(dataDir):
    p_rows = [
        jquants.MarginRow(day, day, Decimal(300), short)
        for day, short in ((DAY2, None), (DAY1, Decimal(0)))
    ]
    with openDb(dataDir) as p_conn:
        disclosure_store.saveMargins(p_conn, CODE, p_rows, LATER)
        p_changed = replace(p_rows[0], short_std=Decimal(5))
        disclosure_store.saveMargins(p_conn, CODE, [p_changed], LATER)

        assert disclosure_store.loadMargins(p_conn, CODE) == [p_rows[1], p_changed]
        assert disclosure_store.loadMargins(p_conn, "9433") == []


def test_006_SPEC_03_out_of_plan_state_keeps_the_saved_balances(dataDir):
    p_row = jquants.MarginRow(DAY1, DAY1, Decimal(300), Decimal(200))
    with openDb(dataDir) as p_conn:
        disclosure_store.saveMargins(p_conn, CODE, [p_row], LATER)
        disclosure_store.saveOutOfPlan(p_conn, CODE, disclosure_store.MARGIN, LATER)

        assert disclosure_store.loadMargins(p_conn, CODE) == [p_row]
        p_states = disclosure_store.loadFetchStates(p_conn, CODE)
        assert p_states["margin"].state == "契約外"


def test_006_SPEC_02_data_without_the_tables_is_read_as_empty(dataDir):
    with openDb(dataDir) as p_conn:
        assert disclosure_store.loadStatements(p_conn, CODE) == []
        assert disclosure_store.loadMargins(p_conn, CODE) == []
        assert disclosure_store.loadFetchStates(p_conn, CODE) == {}
        # 読むだけでは表を作らない。
        assert not listTables(p_conn) & NEW_TABLES


def test_006_SPEC_02_stopped_save_changes_nothing(dataDir):
    p_first = buildStatementRow("1")
    with openDb(dataDir) as p_conn:
        disclosure_store.saveStatements(p_conn, CODE, [p_first], LATER)
        p_rows = [buildStatementRow("2"), buildStatementRow("3", sales="文字")]
        with pytest.raises(TypeError):
            disclosure_store.saveStatements(p_conn, CODE, p_rows, LATER)

        assert disclosure_store.loadStatements(p_conn, CODE) == [p_first]


# ここから、`data fetch` が決算と予想、信用残高を取る流れ。
OUT_OF_PLAN = (403, b'{"message": "This API is not available on your plan."}')
STATEMENTS = "/fins/summary"
MARGINS = "/markets/margin-interest"
BAR_DAY = "2026-12-21"


def answer(x_deps, x_path, *x_replies):
    x_deps.opener.answers[x_path] += x_replies


def answerRows(x_deps, x_path, *x_rows):
    answer(x_deps, x_path, (200, builders.buildPage(list(x_rows))))


def listCalls(x_deps):
    """決算と予想、信用残高の呼び出し先（証券コードまで）。"""
    return [
        request.full_url.removeprefix(jquants.BASE_URL)
        for request in x_deps.opener.requests
    ]


def replyCompanies(x_opener, *x_codes):
    """一覧と、それぞれの会社の1日分の株価。"""
    p_companies = [builders.buildCompany(f"{code}0") for code in x_codes]
    test_cli_fetch.replyList(x_opener, *p_companies)
    for code in x_codes:
        test_cli_fetch.replyPrices(x_opener, code, BAR_DAY)


def test_006_AC_02_01_fetch_saves_statements(fetchDeps, fakeOpener, dataDir):
    replyCompanies(fakeOpener, "8035")
    answerRows(fetchDeps, STATEMENTS, builders.buildStatement("80350", "1"))

    p_run = service.run_fetch(fetchDeps, ["8035"], False)

    assert p_run.failures == []
    with openDb(dataDir) as p_conn:
        [p_row] = disclosure_store.loadStatements(p_conn, "8035")
    assert (p_row.disc_date, p_row.forecast_sales) == (date(2026, 8, 7), Decimal(4000))
    p_names = [path.name for path in (dataDir / "raw" / "jquants").iterdir()]
    assert sum("_statements_8035_1.json" in name for name in p_names) == 1
    assert sum("_margins_8035_1.json" in name for name in p_names) == 1


def test_006_AC_02_02_fetch_keeps_yearly_financials_of_edinet(
    fetchDeps, fakeOpener, dataDir
):
    with openDb(dataDir) as p_conn:
        evaluate_builders.saveYear(p_conn, "8035", date(2026, 3, 31), {"net_sales": 7})
    replyCompanies(fakeOpener, "8035")
    p_record = builders.buildStatement(
        "80350", "1", CurPerType="FY", CurPerEn="2026-03-31", CurFYEn="2026-03-31"
    )
    answerRows(fetchDeps, STATEMENTS, p_record)

    service.run_fetch(fetchDeps, ["8035"], False)

    with openDb(dataDir) as p_conn:
        [p_year] = store.load_years(p_conn, "8035")
    assert (p_year.items["net_sales"].value, p_year.source) == (7, "EDINET")


def test_006_AC_03_01_fetch_saves_margins(fetchDeps, fakeOpener, dataDir):
    replyCompanies(fakeOpener, "8035")
    answerRows(fetchDeps, MARGINS, builders.buildMargin("80350", "2026-12-18"))

    service.run_fetch(fetchDeps, ["8035"], False)

    with openDb(dataDir) as p_conn:
        [p_row] = disclosure_store.loadMargins(p_conn, "8035")
    assert (p_row.long_std, p_row.short_std) == (Decimal(3000), Decimal(2000))


def test_006_AC_03_02_out_of_plan_margin_does_not_fail_the_company(
    fetchDeps, fakeOpener, dataDir, capsys
):
    replyCompanies(fakeOpener, "8035", "9433")
    answer(fetchDeps, MARGINS, *[OUT_OF_PLAN] * 4)

    assert cli.main(["fetch", "8035", "9433"], fetchDeps) == 0

    assert "成功2件、失敗0件" in capsys.readouterr().out
    assert len(readPrices(dataDir, "code")) == 2
    with openDb(dataDir) as p_conn:
        for code in ("8035", "9433"):
            p_states = disclosure_store.loadFetchStates(p_conn, code)
            assert p_states["margin"].state == "契約外"
            assert p_states["statement"].state == "取得済み"
    # 1社目で契約外と分かった口は、2社目では呼ばない。
    assert listCalls(fetchDeps) == [
        f"{STATEMENTS}?code=8035",
        *[f"{MARGINS}?code=8035"] * 4,
        f"{STATEMENTS}?code=9433",
    ]


def test_006_AC_04_01_three_companies_all_succeed(fetchDeps, fakeOpener, capsys):
    replyCompanies(fakeOpener, "1301", "8035", "9433")

    assert cli.main(["fetch", "1301", "8035", "9433"], fetchDeps) == 0

    assert "成功3件、失敗0件" in capsys.readouterr().out


def test_006_AC_04_02_second_company_fails_and_the_others_are_saved(
    fetchDeps, fakeOpener, dataDir
):
    replyCompanies(fakeOpener, "1301", "8035", "9433")
    answerRows(fetchDeps, STATEMENTS, builders.buildStatement("13010", "1"))
    answer(fetchDeps, STATEMENTS, *[(500, b"{}")] * 4)
    answerRows(fetchDeps, STATEMENTS, builders.buildStatement("94330", "3"))
    for code in ("1301", "8035", "9433"):
        answerRows(fetchDeps, MARGINS, builders.buildMargin(f"{code}0", "2026-12-18"))

    p_run = service.run_fetch(fetchDeps, ["1301", "8035", "9433"], False)

    assert [(each.target, each.reason, each.side) for each in p_run.failures] == [
        ("8035", "J-Quants の取得に失敗（決算と予想）: HTTP 500", "J-Quants")
    ]
    with openDb(dataDir) as p_conn:
        p_counts = [
            (
                len(disclosure_store.loadStatements(p_conn, code)),
                len(disclosure_store.loadMargins(p_conn, code)),
            )
            for code in ("1301", "8035", "9433")
        ]
    # 決算と予想の失敗で、同じ会社の信用残高と株価を止めない。
    assert p_counts == [(1, 1), (0, 1), (1, 1)]
    assert len(readPrices(dataDir, "code")) == 3


def test_006_SPEC_04_price_error_does_not_stop_the_other_stages(
    fetchDeps, fakeOpener, dataDir
):
    test_cli_fetch.replyList(fakeOpener, builders.buildCompany("80350"))
    test_cli_fetch.replyFourTimes(fakeOpener)
    answerRows(fetchDeps, STATEMENTS, builders.buildStatement("80350", "1"))
    answer(fetchDeps, MARGINS, *[(500, b"{}")] * 4)

    p_run = service.run_fetch(fetchDeps, ["8035"], False)

    assert [each.reason for each in p_run.failures] == [
        "J-Quants の取得に失敗: HTTP 500",
        "J-Quants の取得に失敗（信用残高）: HTTP 500",
    ]
    with openDb(dataDir) as p_conn:
        assert len(disclosure_store.loadStatements(p_conn, "8035")) == 1


def test_006_SPEC_04_unexpected_error_of_one_stage_does_not_stop_the_next(
    fetchDeps, fakeOpener, dataDir, monkeypatch
):
    def fail(*x_args):
        raise RuntimeError("壊れた")

    monkeypatch.setattr(jquants, "fetch_statements", fail)
    replyCompanies(fakeOpener, "8035")

    p_run = service.run_fetch(fetchDeps, ["8035"], False)

    [p_failure] = p_run.failures
    assert "予想外のエラー: RuntimeError" in p_failure.reason
    assert listCalls(fetchDeps) == [f"{MARGINS}?code=8035"]


def test_006_SPEC_04_missing_key_is_reported_once_for_a_company(
    fakeClock, fakeOpener, dataDir
):
    p_companies = [jquants.CompanyRow("8035", "架空電機", "電気機器")]
    test_cli_fetch.saveCompanies(dataDir, fakeClock, p_companies)
    p_deps = test_cli_fetch.buildDeps(fakeClock, fakeOpener, dataDir, None)

    p_run = service.run_fetch(p_deps, ["8035"], False)

    p_reasons = [each.reason for each in p_run.failures if each.target == "8035"]
    assert p_reasons.count(service.MISSING_JQUANTS_KEY_REASON) == 1
    assert p_deps.opener.requests == []


# ここから、結果ファイル。
DISCLOSURE_SECTION = "業績と予想・信用残高"


def readDisclosureRows(x_dataDir):
    return test_cli_fetch.readResult(x_dataDir)[DISCLOSURE_SECTION][2:]


def test_006_AC_04_01_result_shows_counts_and_latest_balance(
    fetchDeps, fakeOpener, dataDir
):
    replyCompanies(fakeOpener, "8035", "9433")
    p_statements = [builders.buildStatement("80350", str(n)) for n in (1, 2)]
    answerRows(fetchDeps, STATEMENTS, *p_statements)
    p_margins = [
        builders.buildMargin("80350", day) for day in ("2026-12-18", "2026-12-11")
    ]
    answerRows(fetchDeps, MARGINS, *p_margins)

    service.run_fetch(fetchDeps, ["8035", "9433"], False)

    assert readDisclosureRows(dataDir) == [
        "| 8035 | 2件 | 2026-12-18 | データ不足（取得元がない） |",
        "| 9433 | 0件 | 保存なし | データ不足（取得元がない） |",
    ]


def test_006_AC_03_02_result_shows_out_of_plan(fetchDeps, fakeOpener, dataDir):
    with openDb(dataDir) as p_conn:
        p_row = jquants.MarginRow(DAY1, DAY1, Decimal(300), Decimal(200))
        disclosure_store.saveMargins(p_conn, "8035", [p_row], LATER)
    replyCompanies(fakeOpener, "8035", "9433")
    answer(fetchDeps, STATEMENTS, *[OUT_OF_PLAN] * 4)
    answer(fetchDeps, MARGINS, *[OUT_OF_PLAN] * 4)

    service.run_fetch(fetchDeps, ["8035", "9433"], False)

    p_reason = "データ不足（契約外）"
    p_source = "データ不足（取得元がない）"
    assert readDisclosureRows(dataDir) == [
        f"| 8035 | {p_reason} | 2026-12-17 {p_reason} | {p_source} |",
        f"| 9433 | {p_reason} | {p_reason} | {p_source} |",
    ]


def test_006_AC_04_02_failed_company_keeps_not_saved(fetchDeps, fakeOpener, dataDir):
    replyCompanies(fakeOpener, "8035")
    answer(fetchDeps, STATEMENTS, *[(500, b"{}")] * 4)

    service.run_fetch(fetchDeps, ["8035"], False)

    [p_row] = readDisclosureRows(dataDir)
    assert p_row.startswith("| 8035 | 保存なし | 保存なし |")


def test_006_SPEC_04_keys_do_not_appear_in_output(
    fetchDeps, fakeClock, fakeOpener, dataDir, capsys
):
    p_key = test_cli_fetch.FAKE_KEY
    replyCompanies(fakeOpener, "8035")
    answerRows(fetchDeps, STATEMENTS, builders.buildStatement("80350", "1"))
    p_body = b'{"message": "' + p_key.encode() + b'"}'
    answer(fetchDeps, MARGINS, *[(403, p_body)] * 4)

    cli.main(["fetch", "8035"], fetchDeps)

    p_output = "".join(capsys.readouterr())
    p_texts = [
        path.read_text(encoding="utf-8")
        for folder in ("results", "logs")
        for path in (dataDir / folder).iterdir()
    ]
    assert len(p_texts) == 2
    assert all(p_key not in text for text in (p_output, *p_texts))


HALF_COLUMNS = [
    f"{prefix}half_forecast_{name}"
    for prefix in ("", "next_")
    for name in ("sales", "operating_income", "ordinary_income", "net_income")
]


def test_006_SPEC_02_half_year_columns_are_added_to_the_saved_statements(dataDir):
    p_old = buildStatementRow("1", date(2026, 5, 11))
    p_values = {name: Decimal(index) for index, name in enumerate(HALF_COLUMNS)}
    p_new = buildStatementRow("2", **p_values)
    with openDb(dataDir) as p_conn:
        disclosure_store.saveStatements(p_conn, CODE, [p_old], LATER)
        # 半期の予想を読む前の版が作った表に戻す。
        for column in HALF_COLUMNS:
            p_conn.execute(f"ALTER TABLE statement DROP COLUMN {column}")

        assert disclosure_store.loadStatements(p_conn, CODE) == [p_old]
        disclosure_store.saveStatements(p_conn, CODE, [p_new], LATER)

        assert disclosure_store.loadStatements(p_conn, CODE) == [p_old, p_new]
