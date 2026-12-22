"""保存の土台と保存の単位（002-SPEC-26）、企業の一覧と株価の保存と読み出し。"""

import sqlite3
from contextlib import closing
from datetime import date
from decimal import Decimal

import pytest

from assethub import db
from assethub.data import store
from assethub.integrations.jquants import CompanyRow, PriceRow

# plan §3 の表。表の名前: (主キーの列, 主キーでない列)
PLAN_TABLES = {
    "company": ("code", "name sector33 source fetched_at"),
    "edinet_document": (
        "doc_id",
        (
            "edinet_code sec_code doc_type parent_doc_id period_start period_end"
            " submitted_at has_xbrl withdrawn available fetched_at"
        ),
    ),
    "edinet_scan": ("file_date", "scanned_at"),
    "fin_year": (
        "code period_end",
        (
            "period_start standard consolidated value_kind doc_id submitted_at"
            " source fetched_at"
        ),
    ),
    "fin_value": (
        "code period_end item",
        "value status reason unit row_name doc_id source fetched_at",
    ),
    "fin_row": (
        "code period_end section concept",
        (
            "is_total row_name value written sign unit merged_items doc_id source"
            " fetched_at"
        ),
    ),
    "fin_basis": ("code period_end item part section concept", "kind"),
    "price": (
        "code trade_date",
        (
            "close adj_close adj_factor close_status close_reason adj_close_status"
            " adj_close_reason adj_factor_status adj_factor_reason source fetched_at"
        ),
    ),
    "change_log": ("id", "changed_at code item target origin old_value new_value"),
}


def openDb(x_dataDir):
    return closing(db.connect(x_dataDir / "assethub.db"))


def insertYear(x_conn, x_periodEnd, x_sales):
    x_conn.execute(
        "INSERT INTO fin_year (code, period_end) VALUES ('8035', ?)", (x_periodEnd,)
    )
    x_conn.execute(
        "INSERT INTO fin_value (code, period_end, item, value)"
        " VALUES ('8035', ?, 'net_sales', ?)",
        (x_periodEnd, x_sales),
    )


def readYears(x_conn):
    return x_conn.execute(
        "SELECT y.period_end, v.value FROM fin_year y"
        " LEFT JOIN fin_value v USING (code, period_end) ORDER BY y.period_end"
    ).fetchall()


def savePreviousYear(x_conn):
    with db.transaction(x_conn):
        insertYear(x_conn, "2025-03-31", "100")


def overwriteAndAddYear(x_conn):
    """保存の途中の状態。前の値を書き換え、次の年度を足す。"""
    x_conn.execute("UPDATE fin_value SET value = '999'")
    insertYear(x_conn, "2026-03-31", "200")


def test_002_SPEC_26_connect_creates_all_tables_of_the_plan(dataDir):
    with openDb(dataDir) as p_conn:
        p_names = {
            row[0]
            for row in p_conn.execute(
                "SELECT name FROM sqlite_master"
                " WHERE type = 'table' AND name NOT LIKE 'sqlite_%'"
            )
        }
        assert p_names == set(PLAN_TABLES)
        for table, (keys, others) in PLAN_TABLES.items():
            p_info = p_conn.execute(f"PRAGMA table_info({table})").fetchall()
            p_keys = [row[1] for row in sorted(p_info, key=lambda x_row: x_row[5])]
            assert p_keys[-len(keys.split()) :] == keys.split(), table
            assert {row[1] for row in p_info} == {*keys.split(), *others.split()}
        assert p_conn.execute("PRAGMA user_version").fetchone()[0] == 1


def test_002_SPEC_26_connect_creates_search_indexes_of_documents(dataDir):
    with openDb(dataDir) as p_conn:
        p_columns = {
            tuple(
                column[2]
                for column in p_conn.execute(f"PRAGMA index_info({row[1]})").fetchall()
            )
            for row in p_conn.execute("PRAGMA index_list(edinet_document)").fetchall()
        }

    assert {("edinet_code",), ("sec_code",)} <= p_columns


def test_002_SPEC_26_change_log_is_numbered_in_order(dataDir):
    with openDb(dataDir) as p_conn:
        with db.transaction(p_conn):
            p_conn.execute("INSERT INTO change_log (code) VALUES ('8035')")
            p_conn.execute("INSERT INTO change_log (code) VALUES ('9433')")
        p_rows = p_conn.execute("SELECT id, code FROM change_log ORDER BY id")

        assert p_rows.fetchall() == [(1, "8035"), (2, "9433")]


def test_002_SPEC_26_saved_data_stays_after_reconnect(dataDir):
    assert not dataDir.exists()
    with openDb(dataDir) as p_conn:
        savePreviousYear(p_conn)

    with openDb(dataDir) as p_conn:
        assert readYears(p_conn) == [("2025-03-31", "100")]


def test_002_AC_17_02_exception_keeps_previous_data_and_no_partial_year(dataDir):
    with openDb(dataDir) as p_conn:
        savePreviousYear(p_conn)

        with pytest.raises(RuntimeError, match="途中の例外"), db.transaction(p_conn):
            overwriteAndAddYear(p_conn)
            raise RuntimeError("途中の例外")

        assert readYears(p_conn) == [("2025-03-31", "100")]

    with openDb(dataDir) as p_conn:
        assert readYears(p_conn) == [("2025-03-31", "100")]


def test_002_AC_17_02_interrupt_rolls_back_and_next_unit_can_be_saved(dataDir):
    with openDb(dataDir) as p_conn:
        savePreviousYear(p_conn)

        with pytest.raises(KeyboardInterrupt), db.transaction(p_conn):
            overwriteAndAddYear(p_conn)
            raise KeyboardInterrupt

        with db.transaction(p_conn):
            insertYear(p_conn, "2024-03-31", "90")

    with openDb(dataDir) as p_conn:
        assert readYears(p_conn) == [("2024-03-31", "90"), ("2025-03-31", "100")]


def test_002_AC_17_02_failed_commit_rolls_back(dataDir):
    with openDb(dataDir) as p_conn, openDb(dataDir) as p_reader:
        savePreviousYear(p_conn)
        p_conn.execute("PRAGMA busy_timeout = 0")
        # 読み手が読んでいる間は、書き手は確定できない。
        p_reader.execute("BEGIN")
        readYears(p_reader)

        with (
            pytest.raises(sqlite3.OperationalError, match="locked"),
            db.transaction(p_conn),
        ):
            overwriteAndAddYear(p_conn)
        p_reader.execute("ROLLBACK")

        assert not p_conn.in_transaction
        assert readYears(p_conn) == [("2025-03-31", "100")]


def test_002_SPEC_26_original_error_remains_when_sqlite_already_rolled_back(dataDir):
    with openDb(dataDir) as p_conn:
        savePreviousYear(p_conn)

        with pytest.raises(sqlite3.IntegrityError), db.transaction(p_conn):
            overwriteAndAddYear(p_conn)
            p_conn.execute(
                "INSERT OR ROLLBACK INTO fin_year (code, period_end)"
                " VALUES ('8035', '2025-03-31')"
            )

        assert readYears(p_conn) == [("2025-03-31", "100")]


THREE_COMPANIES = [
    CompanyRow("1301", "架空水産", "水産・農林業"),
    CompanyRow("5713", "架空鉱山", "非鉄金属"),
    CompanyRow("8035", "架空商事", "卸売業"),
]


def buildSaved(x_row, x_fetchedAt):
    """保存した1行を読み出したときの形。"""
    return store.Company(
        x_row.code, x_row.name, x_row.sector33, "J-Quants", x_fetchedAt
    )


def test_002_AC_01_01_companies_are_saved_with_source_and_time(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        assert store.load_companies(p_conn) == {}
        store.save_companies(p_conn, THREE_COMPANIES, fakeClock.now())

    with openDb(dataDir) as p_conn:
        assert store.load_companies(p_conn) == {
            row.code: buildSaved(row, fakeClock.now()) for row in THREE_COMPANIES
        }


def test_002_AC_01_03_new_sector_and_name_replace_saved_ones(dataDir, fakeClock):
    p_changed = CompanyRow("8035", "架空ホールディングス", "情報・通信業")
    with openDb(dataDir) as p_conn:
        store.save_companies(p_conn, THREE_COMPANIES, fakeClock.now())
        fakeClock.advance(86400)

        store.save_companies(p_conn, [*THREE_COMPANIES[:2], p_changed], fakeClock.now())

        p_saved = store.load_companies(p_conn)
        assert len(p_saved) == 3
        assert p_saved["8035"] == buildSaved(p_changed, fakeClock.now())


def test_002_SPEC_01_company_missing_from_new_response_is_kept(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        p_firstTime = fakeClock.now()
        store.save_companies(p_conn, THREE_COMPANIES, p_firstTime)
        fakeClock.advance(86400)

        store.save_companies(p_conn, THREE_COMPANIES[:1], fakeClock.now())

        assert store.load_companies(p_conn) == {
            "1301": buildSaved(THREE_COMPANIES[0], fakeClock.now()),
            "5713": buildSaved(THREE_COMPANIES[1], p_firstTime),
            "8035": buildSaved(THREE_COMPANIES[2], p_firstTime),
        }


def test_002_SPEC_26_failed_save_of_companies_keeps_previous_list(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        p_firstTime = fakeClock.now()
        store.save_companies(p_conn, THREE_COMPANIES, p_firstTime)
        fakeClock.advance(86400)
        # 1行目と2行目は保存でき、3行目で失敗する（コードがない行は表が受け付けない）。
        p_rows = [
            CompanyRow("1301", "新しい名前", "鉱業"),
            CompanyRow("9433", "架空通信", "情報・通信業"),
            CompanyRow(None, "コードなし", "卸売業"),
        ]

        with pytest.raises(sqlite3.IntegrityError):
            store.save_companies(p_conn, p_rows, fakeClock.now())

        assert store.load_companies(p_conn) == {
            row.code: buildSaved(row, p_firstTime) for row in THREE_COMPANIES
        }


DAY1 = date(2026, 12, 17)
DAY2 = date(2026, 12, 18)
DAY3 = date(2026, 12, 21)


def buildPrice(x_date, x_close="1234.5", x_adjClose="1234.5", x_adjFactor="1"):
    """値は文字列で指定する。None は空の値。"""
    p_values = [
        None if value is None else Decimal(value)
        for value in (x_close, x_adjClose, x_adjFactor)
    ]
    return PriceRow(x_date, *p_values)


def pickValues(x_price):
    """読み出した1日分のうち、取引日と3つの値。"""
    return PriceRow(
        x_price.trade_date, x_price.close, x_price.adj_close, x_price.adj_factor
    )


def readHistory(x_conn):
    return x_conn.execute(
        "SELECT changed_at, code, item, target, origin, old_value, new_value"
        " FROM change_log ORDER BY id"
    ).fetchall()


def test_002_AC_08_01_price_is_read_back_as_the_same_decimal(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        assert store.load_prices(p_conn, "8035") == []
        store.save_prices(p_conn, "8035", [buildPrice(DAY1)], fakeClock.now())

    with openDb(dataDir) as p_conn:
        [p_price] = store.load_prices(p_conn, "8035")

    assert p_price.close == Decimal("1234.5")
    assert type(p_price.close) is Decimal
    assert type(p_price.adj_close) is Decimal
    assert type(p_price.adj_factor) is Decimal


def test_002_SPEC_09_numbers_are_stored_as_text(dataDir, fakeClock):
    p_row = PriceRow(DAY1, Decimal("0.1"), 1000, Decimal(0))
    with openDb(dataDir) as p_conn:
        store.save_prices(p_conn, "8035", [p_row], fakeClock.now())

        p_stored = p_conn.execute("SELECT close, adj_close, adj_factor FROM price")
        assert p_stored.fetchall() == [("0.1", "1000", "0")]
        [p_price] = store.load_prices(p_conn, "8035")
        assert pickValues(p_price) == p_row
        assert type(p_price.adj_close) is Decimal


@pytest.mark.parametrize("x_value", [1234.5, "1234.5", True])
def test_002_SPEC_09_value_other_than_decimal_or_int_is_rejected(
    dataDir, fakeClock, x_value
):
    p_rows = [buildPrice(DAY1), PriceRow(DAY2, x_value, None, None)]
    with openDb(dataDir) as p_conn:
        with pytest.raises(TypeError):
            store.save_prices(p_conn, "8035", p_rows, fakeClock.now())

        assert store.load_prices(p_conn, "8035") == []


def test_002_SPEC_22_prices_are_saved_by_date_with_source_and_time(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        store.save_prices(
            p_conn, "8035", [buildPrice(DAY2), buildPrice(DAY1)], fakeClock.now()
        )
        store.save_prices(p_conn, "1301", [buildPrice(DAY3, "500")], fakeClock.now())

        p_prices = store.load_prices(p_conn, "8035")

    assert [price.trade_date for price in p_prices] == [DAY1, DAY2]
    for price in p_prices:
        assert price.source == "J-Quants"
        assert price.fetched_at == fakeClock.now()
        assert (price.close_status, price.close_reason) == ("値あり", None)


def test_002_SPEC_23_empty_value_is_saved_as_missing_with_reason(dataDir, fakeClock):
    p_rows = [buildPrice(DAY1), buildPrice(DAY2, None, "1200", None)]
    with openDb(dataDir) as p_conn:
        store.save_prices(p_conn, "8035", p_rows, fakeClock.now())

        p_price = store.load_prices(p_conn, "8035")[1]

    assert pickValues(p_price) == p_rows[1]
    assert (p_price.close_status, p_price.close_reason) == ("データ不足", "値が空")
    assert (p_price.adj_close_status, p_price.adj_close_reason) == ("値あり", None)
    assert (p_price.adj_factor_status, p_price.adj_factor_reason) == (
        "データ不足",
        "値が空",
    )


def test_002_AC_09_01_changed_value_is_replaced_and_kept_in_history(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        store.save_prices(p_conn, "8035", [buildPrice(DAY1)], fakeClock.now())
        assert readHistory(p_conn) == []
        fakeClock.advance(86400)

        p_new = buildPrice(DAY1, x_adjClose="617.25")
        store.save_prices(p_conn, "8035", [p_new], fakeClock.now())

        [p_price] = store.load_prices(p_conn, "8035")
        assert pickValues(p_price) == p_new
        assert readHistory(p_conn) == [
            (
                "2026-12-23T10:00:00+09:00",
                "8035",
                "adj_close",
                "2026-12-17",
                "J-Quants",
                "1234.5",
                "617.25",
            )
        ]


def test_002_SPEC_18_change_from_and_to_missing_is_kept_in_history(dataDir, fakeClock):
    p_first = buildPrice(DAY1, x_close=None)
    p_second = buildPrice(DAY1, x_adjFactor=None)
    with openDb(dataDir) as p_conn:
        store.save_prices(p_conn, "8035", [p_first], fakeClock.now())
        store.save_prices(p_conn, "8035", [p_second], fakeClock.now())

        p_changes = [(row[2], row[5], row[6]) for row in readHistory(p_conn)]
        assert p_changes == [
            ("close", "データ不足", "1234.5"),
            ("adj_factor", "1", "データ不足"),
        ]


@pytest.mark.parametrize(
    ("x_first", "x_again"),
    [("1234.5", "1234.5"), ("1234.5", "1234.50"), (None, None)],
)
def test_002_AC_09_02_same_value_adds_no_history(dataDir, fakeClock, x_first, x_again):
    with openDb(dataDir) as p_conn:
        p_row = buildPrice(DAY1, x_close=x_first)
        store.save_prices(p_conn, "8035", [p_row], fakeClock.now())
        fakeClock.advance(86400)

        p_row = buildPrice(DAY1, x_close=x_again)
        store.save_prices(p_conn, "8035", [p_row], fakeClock.now())

        assert readHistory(p_conn) == []
        [p_price] = store.load_prices(p_conn, "8035")
        assert p_price.fetched_at == fakeClock.now()


def test_002_AC_10_03_values_across_a_split_are_saved_as_given(dataDir, fakeClock):
    # DAY2 が 1:2 の分割の日。
    p_rows = [
        buildPrice(DAY1, "2000", "1000", "1"),
        buildPrice(DAY2, "1010", "1010", "0.5"),
    ]
    with openDb(dataDir) as p_conn:
        store.save_prices(p_conn, "8035", p_rows, fakeClock.now())

        p_saved = store.load_prices(p_conn, "8035")

    assert [pickValues(price) for price in p_saved] == p_rows


def test_002_AC_10_04_prices_older_than_the_new_period_are_kept(dataDir, fakeClock):
    p_firstRows = [buildPrice(DAY1), buildPrice(DAY2)]
    with openDb(dataDir) as p_conn:
        p_firstTime = fakeClock.now()
        store.save_prices(p_conn, "8035", p_firstRows, p_firstTime)
        p_old = store.load_prices(p_conn, "8035")[0]
        fakeClock.advance(86400)

        # 取れる期間の初日が DAY2 に進んだ。
        p_rows = [buildPrice(DAY2), buildPrice(DAY3, "1300")]
        store.save_prices(p_conn, "8035", p_rows, fakeClock.now())

        p_saved = store.load_prices(p_conn, "8035")
        assert p_saved[0] == p_old
        assert [pickValues(price) for price in p_saved[1:]] == p_rows
        assert [price.fetched_at for price in p_saved] == [
            p_firstTime,
            fakeClock.now(),
            fakeClock.now(),
        ]


def test_002_SPEC_26_failed_history_keeps_all_previous_prices(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        store.save_prices(p_conn, "8035", [buildPrice(DAY2)], fakeClock.now())
        p_before = store.load_prices(p_conn, "8035")
        # 履歴の表への追加を失敗させる。
        p_conn.execute(
            "CREATE TEMP TRIGGER failHistory BEFORE INSERT ON change_log"
            " BEGIN SELECT RAISE(ABORT, 'history failed'); END"
        )
        fakeClock.advance(86400)

        # DAY1 は新しい行、DAY2 は値が変わる行。
        p_rows = [buildPrice(DAY1), buildPrice(DAY2, "999")]
        with pytest.raises(sqlite3.IntegrityError, match="history failed"):
            store.save_prices(p_conn, "8035", p_rows, fakeClock.now())

        assert store.load_prices(p_conn, "8035") == p_before
