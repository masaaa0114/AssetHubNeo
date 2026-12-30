"""006: 四本値、決算と予想、信用残高の取得と保存（006-SPEC-01〜04）。"""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime
from decimal import Decimal

import pytest

from assethub import db
from assethub.clock import JST
from assethub.data import service, store
from assethub.evaluate import service as evaluate_service
from assethub.integrations.jquants import PriceRow
from tests import (
    builders,
    evaluate_builders,
    judge_builders,
    test_cli_fetch,
    test_judge_run,
)

# 株価を確かめる命令の部品（偽の通信。EDINET の書類は0件で答える）。
fetchDeps = test_cli_fetch.priceDeps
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
