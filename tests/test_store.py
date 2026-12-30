"""保存の土台と保存の単位（002-SPEC-26）、企業の一覧、株価、財務の保存と読み出し。"""

import sqlite3
from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal

import pytest

from assethub import db
from assethub.clock import JST
from assethub.data import derive, documents, extract, item_result, store
from assethub.integrations import edinet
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
            " open high low adj_open adj_high adj_low open_status open_reason"
            " high_status high_reason low_status low_reason adj_open_status"
            " adj_open_reason adj_high_status adj_high_reason adj_low_status"
            " adj_low_reason"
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


# 架空の書類。S100AAAA は有価証券報告書、S100BBBB はその訂正、S100CCCC は別の年度。
REPORT = edinet.DocumentRow(
    "S100AAAA",
    "E00001",
    "80350",
    "120",
    None,
    date(2025, 4, 1),
    date(2026, 3, 31),
    datetime(2026, 6, 20, 9, 0, tzinfo=JST),
    True,
)
CORRECTION = replace(
    REPORT,
    doc_id="S100BBBB",
    doc_type="130",
    parent_doc_id="S100AAAA",
    submitted_at=datetime(2026, 8, 1, 15, 30, tzinfo=JST),
)
OLDER_REPORT = replace(
    REPORT,
    doc_id="S100CCCC",
    period_start=date(2024, 4, 1),
    period_end=date(2025, 3, 31),
    submitted_at=datetime(2025, 6, 20, 9, 0, tzinfo=JST),
)


def addDocuments(x_conn):
    documents.saveDay(
        x_conn,
        date(2026, 8, 1),
        [REPORT, CORRECTION, OLDER_REPORT],
        datetime(2026, 8, 3, 10, 0, tzinfo=JST),
    )


def readFetchedAt(x_conn):
    return dict(
        x_conn.execute("SELECT doc_id, fetched_at FROM edinet_document").fetchall()
    )


def buildPlan(x_base=REPORT):
    return documents.YearPlan(
        x_base.period_end, documents.CURRENT_VALUE, x_base, [], False
    )


def buildLine(x_document, x_fetchedAt, x_section, x_concept, x_value, **x_overrides):
    """書類を知る呼び出し側が、取得元などを入れた後の行。"""
    p_fields = {
        "section": x_section,
        "concept": x_concept,
        "is_total": False,
        "row_name": x_concept,
        "value": x_value,
        "written": None,
        "sign": 1,
        "unit": 1_000_000,
        "doc_id": x_document.doc_id,
        "source": "EDINET",
        "fetched_at": x_fetchedAt,
        "submitted_at": x_document.submitted_at,
    }
    p_fields.update(x_overrides)
    return extract.Row(**p_fields)


def buildYear(x_fetchedAt, x_report=REPORT, x_correction=CORRECTION):
    """訂正を重ねた後の1年度の行と項目。取得日時は書類ごとに違う。"""
    p_earlier = x_fetchedAt - timedelta(days=1)
    p_rows = [
        buildLine(x_report, p_earlier, "c:Total", "c:Total", 1000, is_total=True),
        buildLine(x_report, p_earlier, "c:Total", "c:Part", 1000),
        buildLine(x_correction, x_fetchedAt, "-", "c:Sales", 500),
        buildLine(x_report, p_earlier, "-", "c:Eps", Decimal("123.45"), unit=1),
        buildLine(x_report, p_earlier, "-", "c:Dash", None, written=extract.DASH),
        buildLine(
            x_report,
            p_earlier,
            "-",
            "c:Merged",
            30,
            sign=-1,
            merged_items=("bonds", "long_term_borrowings"),
        ),
        buildLine(x_report, p_earlier, extract.SHARE_SECTION, "1", None, unit=1),
    ]
    p_items = {
        "net_sales": derive.ItemResult(
            500,
            derive.HAS_VALUE,
            unit=1_000_000,
            row_name="売上高",
            doc_id=x_correction.doc_id,
        ),
        "eps": derive.ItemResult(
            Decimal("123.45"),
            derive.HAS_VALUE,
            unit=Decimal("0.01"),
            row_name="1株当たり当期純利益",
            doc_id=x_report.doc_id,
        ),
        "short_term_borrowings": derive.ItemResult(
            0,
            derive.HAS_VALUE,
            unit=1_000_000,
            basis=[
                derive.Basis(derive.ZERO_BY_TOTAL, "c:Total", "c:Total"),
                derive.Basis(derive.ZERO_BY_TOTAL, "c:Total", "c:Part"),
            ],
            doc_id=x_report.doc_id,
        ),
        "trade_receivables": derive.ItemResult(
            1000,
            derive.HAS_VALUE,
            unit=1_000_000,
            basis=[
                derive.Basis(derive.ADDED_LINE, "c:Total", "c:Part"),
                derive.Basis(derive.ZERO_BY_TOTAL, "c:Total", "c:Total"),
                derive.Basis(derive.ZERO_BY_TOTAL, "c:Total", "c:Part"),
            ],
            doc_id=x_report.doc_id,
        ),
        "operating_income": derive.ItemResult(
            None,
            derive.NEEDS_REVIEW,
            "数値として読めない：1,000",
            unit=1_000_000,
            row_name="営業利益",
            doc_id=x_report.doc_id,
        ),
        "gross_profit": derive.notWritten(),
        "has_preferred_shares": derive.ItemResult(
            "なし", derive.HAS_VALUE, doc_id=x_report.doc_id
        ),
    }
    p_year = extract.YearRows(
        x_report.period_start, x_report.period_end, "日本基準", True, p_rows
    )
    return p_year, p_items


def saveFirstYear(x_conn, x_now):
    """前の年度（2025年3月期）の保存。"""
    p_year, p_items = buildYear(x_now, OLDER_REPORT, OLDER_REPORT)
    store.save_year(
        x_conn,
        "8035",
        buildPlan(OLDER_REPORT),
        p_year,
        p_items,
        x_now,
        [OLDER_REPORT.doc_id],
    )


FINANCIAL_TABLES = ("fin_year", "fin_value", "fin_row", "fin_basis", "change_log")


def dumpFinancials(x_conn):
    """財務の表と書類の中身のすべて。"""
    return {
        table: x_conn.execute(f"SELECT * FROM {table} ORDER BY rowid").fetchall()
        for table in (*FINANCIAL_TABLES, "edinet_document")
    }


def test_002_AC_05_01_every_saved_number_has_source_time_and_document(
    dataDir, fakeClock
):
    p_now = fakeClock.now()
    p_year, p_items = buildYear(p_now)
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        store.save_year(p_conn, "8035", buildPlan(), p_year, p_items, p_now)

        p_yearRows = p_conn.execute(
            "SELECT doc_id, submitted_at, source, fetched_at FROM fin_year"
        ).fetchall()
        p_values = p_conn.execute(
            "SELECT item, source, fetched_at, doc_id FROM fin_value"
            " WHERE value IS NOT NULL"
        ).fetchall()
        p_lines = p_conn.execute(
            "SELECT source, fetched_at, doc_id FROM fin_row"
        ).fetchall()

    p_nowText = "2026-12-22T10:00:00+09:00"
    p_earlierText = "2026-12-21T10:00:00+09:00"
    assert p_yearRows == [
        ("S100AAAA", "2026-06-20T09:00:00+09:00", "EDINET", p_nowText)
    ]
    p_report = ("EDINET", p_earlierText, "S100AAAA")
    assert {item: tuple(rest) for item, *rest in p_values} == {
        "net_sales": ("EDINET", p_nowText, "S100BBBB"),
        "eps": p_report,
        "short_term_borrowings": p_report,
        "trade_receivables": p_report,
        "has_preferred_shares": p_report,
    }
    assert len(p_lines) == len(p_year.rows)
    assert all(all(line) for line in p_lines)


def test_002_AC_08_01_eps_and_price_are_read_back_without_float(dataDir, fakeClock):
    p_year, p_items = buildYear(fakeClock.now())
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        store.save_year(p_conn, "8035", buildPlan(), p_year, p_items, fakeClock.now())
        store.save_prices(p_conn, "8035", [buildPrice(DAY1)], fakeClock.now())

    with openDb(dataDir) as p_conn:
        [p_saved] = store.load_years(p_conn, "8035")
        [p_price] = store.load_prices(p_conn, "8035")

    p_eps = p_saved.items["eps"]
    assert (p_eps.value, type(p_eps.value)) == (Decimal("123.45"), Decimal)
    assert (p_eps.unit, type(p_eps.unit)) == (Decimal("0.01"), Decimal)
    assert (p_price.close, type(p_price.close)) == (Decimal("1234.5"), Decimal)
    p_sales = p_saved.items["net_sales"]
    assert (type(p_sales.value), type(p_sales.unit)) == (int, int)
    assert type(p_saved.items["short_term_borrowings"].value) is int
    p_numbers = [row.value for row in p_saved.rows.rows if row.value is not None]
    assert [type(value) for value in p_numbers] == [int, int, int, Decimal, int]


def test_002_SPEC_09_float_in_financial_value_is_rejected(dataDir, fakeClock):
    p_year, p_items = buildYear(fakeClock.now())
    p_items["eps"] = replace(p_items["eps"], value=123.45)
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        p_before = dumpFinancials(p_conn)

        with pytest.raises(TypeError):
            store.save_year(
                p_conn, "8035", buildPlan(), p_year, p_items, fakeClock.now()
            )

        assert dumpFinancials(p_conn) == p_before


def test_002_AC_17_01_saved_years_are_read_back_newest_first(dataDir, fakeClock):
    p_now = fakeClock.now()
    p_year, p_items = buildYear(p_now)
    with openDb(dataDir) as p_conn:
        assert store.load_years(p_conn, "8035") == []
        addDocuments(p_conn)
        saveFirstYear(p_conn, p_now)
        store.save_year(p_conn, "8035", buildPlan(), p_year, p_items, p_now)

    with openDb(dataDir) as p_conn:
        p_newer, p_older = store.load_years(p_conn, "8035")
        assert store.load_years(p_conn, "9433") == []

    assert p_newer == store.FinYear(
        rows=p_year,
        items=p_items,
        value_kind=documents.CURRENT_VALUE,
        doc_id="S100AAAA",
        submitted_at=REPORT.submitted_at,
        source="EDINET",
        fetched_at=p_now,
    )
    assert p_older.rows == buildYear(p_now, OLDER_REPORT, OLDER_REPORT)[0]
    assert p_older.doc_id == "S100CCCC"


def test_002_SPEC_08_fetched_time_is_set_only_on_the_given_documents(
    dataDir, fakeClock
):
    p_year, p_items = buildYear(fakeClock.now())
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveFirstYear(p_conn, fakeClock.now())
        fakeClock.advance(86400)

        store.save_year(
            p_conn,
            "8035",
            buildPlan(),
            p_year,
            p_items,
            fakeClock.now(),
            x_fetchedDocIds=["S100BBBB"],
        )

        assert readFetchedAt(p_conn) == {
            "S100AAAA": None,
            "S100BBBB": "2026-12-23T10:00:00+09:00",
            "S100CCCC": "2026-12-22T10:00:00+09:00",
        }


@pytest.mark.parametrize("x_docId", [None, ""])
def test_002_AC_05_02_value_without_document_id_is_not_saved(
    dataDir, fakeClock, x_docId
):
    p_year, p_items = buildYear(fakeClock.now())
    p_items["net_sales"] = replace(p_items["net_sales"], doc_id=x_docId)
    p_items["has_preferred_shares"] = replace(
        p_items["has_preferred_shares"], doc_id=x_docId
    )
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        p_before = dumpFinancials(p_conn)

        with pytest.raises(store.MissingDocumentId) as p_info:
            store.save_year(
                p_conn,
                "8035",
                buildPlan(),
                p_year,
                p_items,
                fakeClock.now(),
                ["S100AAAA"],
            )

        assert dumpFinancials(p_conn) == p_before

    assert p_info.value.code == "8035"
    assert p_info.value.names == ("net_sales", "has_preferred_shares")
    p_reason = str(p_info.value)
    assert all(
        word in p_reason
        for word in ("8035", "net_sales", "has_preferred_shares", "書類 ID がない")
    )


def test_002_AC_05_02_line_without_document_id_is_not_saved(dataDir, fakeClock):
    p_year, p_items = buildYear(fakeClock.now())
    p_year.rows[2] = replace(p_year.rows[2], doc_id=None)
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        p_before = dumpFinancials(p_conn)

        with pytest.raises(store.MissingDocumentId) as p_info:
            store.save_year(
                p_conn, "8035", buildPlan(), p_year, p_items, fakeClock.now()
            )

        assert dumpFinancials(p_conn) == p_before

    assert p_info.value.names == ("行:c:Sales",)


def buildOriginalYear(x_fetchedAt):
    """訂正が出る前の年度。全部が有価証券報告書の値で、売上高は 400。"""
    p_year, p_items = buildYear(x_fetchedAt, x_correction=REPORT)
    p_year.rows[2] = replace(p_year.rows[2], value=400)
    p_items["net_sales"] = replace(p_items["net_sales"], value=400)
    return p_year, p_items


def saveYear(x_conn, x_year, x_items, x_now, x_fetchedDocIds=()):
    store.save_year(
        x_conn, "8035", buildPlan(), x_year, x_items, x_now, x_fetchedDocIds
    )


def loadOneYear(x_conn):
    [p_saved] = store.load_years(x_conn, "8035")
    return p_saved


def buildChange(x_item, x_old, x_new, x_docId="S100BBBB"):
    """1日後の保存で残る履歴の1件。"""
    return (
        "2026-12-23T10:00:00+09:00",
        "8035",
        x_item,
        "2026-03-31",
        x_docId,
        x_old,
        x_new,
    )


def test_002_AC_09_02_saving_the_same_year_again_changes_nothing(dataDir, fakeClock):
    p_year, p_items = buildYear(fakeClock.now())
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, p_year, p_items, fakeClock.now())
        assert readHistory(p_conn) == []
        p_before = dumpFinancials(p_conn)
        fakeClock.advance(86400)

        # 読み直したので取得日時は新しい。数は同じで、書き方だけ違う。
        p_year, p_items = buildYear(fakeClock.now())
        p_year.rows[3] = replace(p_year.rows[3], value=Decimal("123.450"))
        p_items["eps"] = replace(p_items["eps"], value=Decimal("123.450"))
        saveYear(p_conn, p_year, p_items, fakeClock.now())

        assert dumpFinancials(p_conn) == p_before


def test_002_AC_09_03_corrected_sales_replace_saved_ones_with_history(
    dataDir, fakeClock
):
    p_firstTime = fakeClock.now()
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveFirstYear(p_conn, p_firstTime)
        saveYear(p_conn, *buildOriginalYear(p_firstTime), p_firstTime)
        assert readHistory(p_conn) == []
        p_older = store.load_years(p_conn, "8035")[1]
        fakeClock.advance(86400)

        p_year, p_items = buildYear(fakeClock.now())
        saveYear(p_conn, p_year, p_items, fakeClock.now(), ["S100BBBB"])

        p_saved, p_olderAfter = store.load_years(p_conn, "8035")
        assert p_saved.items == p_items
        assert readHistory(p_conn) == [
            buildChange("net_sales", "400", "500"),
            buildChange("行:c:Sales", "400", "500"),
        ]
        assert p_olderAfter == p_older
        assert readFetchedAt(p_conn)["S100BBBB"] == "2026-12-23T10:00:00+09:00"
        p_sources = {
            row[0]: row[1:]
            for row in p_conn.execute(
                "SELECT item, doc_id, fetched_at FROM fin_value"
                " WHERE period_end = '2026-03-31' AND item IN ('net_sales', 'eps')"
            )
        }

    # 違うところだけを置き換える。変わらない値と行の取得日時は前のまま。
    assert p_sources == {
        "net_sales": ("S100BBBB", "2026-12-23T10:00:00+09:00"),
        "eps": ("S100AAAA", "2026-12-21T10:00:00+09:00"),
    }
    p_earlier = p_firstTime - timedelta(days=1)
    assert p_saved.rows.rows == [
        replace(row, fetched_at=p_earlier) if row.doc_id == "S100AAAA" else row
        for row in p_year.rows
    ]
    # 年度の共通の情報は変わらないので、前のまま。
    assert p_saved.fetched_at == p_firstTime


HAS_500 = derive.ItemResult(500, derive.HAS_VALUE, doc_id="S100AAAA")
MISSING_ITEM = derive.notWritten()
REVIEW_500 = derive.ItemResult(
    500, derive.NEEDS_REVIEW, "合計が合わない", doc_id="S100AAAA"
)
UNREADABLE_ITEM = derive.ItemResult(
    None, derive.NEEDS_REVIEW, "数値として読めない：x", doc_id="S100BBBB"
)


@pytest.mark.parametrize(
    ("x_old", "x_new", "x_oldText", "x_newText"),
    [
        (HAS_500, MISSING_ITEM, "500", "データ不足"),
        (MISSING_ITEM, replace(HAS_500, doc_id="S100BBBB"), "データ不足", "500"),
        # 値は同じで状態だけが変わる。元になった書類は、いちばん新しい訂正。
        (HAS_500, REVIEW_500, "500", "要確認:500"),
        (REVIEW_500, HAS_500, "要確認:500", "500"),
        (MISSING_ITEM, UNREADABLE_ITEM, "データ不足", "要確認"),
    ],
)
def test_002_SPEC_18_state_names_are_kept_in_history(
    dataDir, fakeClock, x_old, x_new, x_oldText, x_newText
):
    p_year, p_items = buildYear(fakeClock.now())
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, p_year, {**p_items, "net_sales": x_old}, fakeClock.now())
        fakeClock.advance(86400)

        saveYear(p_conn, p_year, {**p_items, "net_sales": x_new}, fakeClock.now())

        assert loadOneYear(p_conn).items["net_sales"] == x_new
        assert readHistory(p_conn) == [buildChange("net_sales", x_oldText, x_newText)]


def test_002_SPEC_18_flag_change_is_kept_in_history(dataDir, fakeClock):
    p_year, p_items = buildYear(fakeClock.now())
    p_changed = derive.ItemResult("あり", derive.HAS_VALUE, doc_id="S100BBBB")
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, p_year, p_items, fakeClock.now())
        fakeClock.advance(86400)

        p_new = {**p_items, "has_preferred_shares": p_changed}
        saveYear(p_conn, p_year, p_new, fakeClock.now())

        assert readHistory(p_conn) == [
            buildChange("has_preferred_shares", "なし", "あり")
        ]


def test_002_SPEC_18_reason_and_basis_are_replaced_without_history(dataDir, fakeClock):
    p_year, p_items = buildYear(fakeClock.now())
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, p_year, p_items, fakeClock.now())
        fakeClock.advance(86400)

        p_new = {
            **p_items,
            "gross_profit": derive.ItemResult(None, derive.MISSING, "別の理由"),
            "trade_receivables": replace(
                p_items["trade_receivables"],
                basis=[derive.Basis(derive.ADDED_LINE, "c:Total", "c:Part")],
            ),
        }
        saveYear(p_conn, p_year, p_new, fakeClock.now())

        assert loadOneYear(p_conn).items == p_new
        assert readHistory(p_conn) == []


def test_002_SPEC_18_changed_lines_are_kept_in_history(dataDir, fakeClock):
    p_year, p_items = buildYear(fakeClock.now())
    p_year.rows[4] = replace(p_year.rows[4], row_name=None)
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, p_year, p_items, fakeClock.now())
        fakeClock.advance(86400)

        p_later = fakeClock.now()
        p_rows = [
            *p_year.rows[:3],
            # c:Eps は読まれなくなった。「－」の行に値が入り、行が1つ増える。
            buildLine(CORRECTION, p_later, "-", "c:Dash", 7, row_name=None),
            *p_year.rows[5:],
            buildLine(CORRECTION, p_later, "-", "c:New", None, written=extract.DASH),
        ]
        p_new = replace(p_year, rows=p_rows)
        saveYear(p_conn, p_new, p_items, p_later)

        assert loadOneYear(p_conn).rows == p_new
        assert sorted(readHistory(p_conn)) == sorted(
            [
                buildChange("行:c:Eps", "123.45", "記載なし"),
                buildChange("行:c:Dash", "－", "7"),
                buildChange("行:c:New", "記載なし", "－"),
            ]
        )


def test_002_SPEC_18_line_history_is_one_per_name_and_skips_schedules(
    dataDir, fakeClock
):
    p_year, p_items = buildYear(fakeClock.now())
    # c:Sales は区分の中にも置かれている。
    p_year.rows.append(replace(p_year.rows[2], section="c:Total"))
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, p_year, p_items, fakeClock.now())
        fakeClock.advance(86400)

        p_rows = [
            replace(row, value=600) if row.concept == "c:Sales" else row
            for row in p_year.rows
            if row.section != extract.SHARE_SECTION
        ]
        # 置き場所の区分が変わっただけの行は、数字の変化ではない。
        p_rows[3] = replace(p_rows[3], section="c:Total")
        p_rows.append(
            buildLine(
                CORRECTION, fakeClock.now(), extract.BOND_SECTION, "1", None, unit=1
            )
        )
        p_new = replace(p_year, rows=p_rows)
        saveYear(p_conn, p_new, p_items, fakeClock.now())

        assert loadOneYear(p_conn).rows == p_new
        assert readHistory(p_conn) == [buildChange("行:c:Sales", "500", "600")]


def test_002_SPEC_18_same_value_from_another_document_moves_the_source(
    dataDir, fakeClock
):
    p_year, p_items = buildYear(fakeClock.now())
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, p_year, p_items, fakeClock.now())
        # 反映した訂正が取り下げられ、有価証券報告書を読み直すと同じ値だった。
        documents.saveDay(
            p_conn,
            date(2026, 8, 2),
            [replace(CORRECTION, withdrawn=True)],
            datetime(2026, 8, 4, 10, 0, tzinfo=JST),
        )
        assert documents.find_notices(p_conn, "8035") != []
        fakeClock.advance(86400)

        p_year, p_items = buildYear(fakeClock.now(), x_correction=REPORT)
        saveYear(p_conn, p_year, p_items, fakeClock.now())

        assert documents.find_notices(p_conn, "8035") == []
        assert loadOneYear(p_conn).items == p_items
        assert readHistory(p_conn) == []


def test_002_SPEC_18_reissued_report_replaces_the_year_information(dataDir, fakeClock):
    p_reissued = replace(
        REPORT,
        doc_id="S100DDDD",
        submitted_at=datetime(2026, 9, 1, 9, 0, tzinfo=JST),
    )
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        documents.saveDay(
            p_conn,
            date(2026, 9, 1),
            [p_reissued],
            datetime(2026, 9, 3, 10, 0, tzinfo=JST),
        )
        saveYear(p_conn, *buildOriginalYear(fakeClock.now()), fakeClock.now())
        fakeClock.advance(86400)

        p_year, p_items = buildYear(fakeClock.now(), p_reissued, p_reissued)
        store.save_year(
            p_conn,
            "8035",
            buildPlan(p_reissued),
            p_year,
            p_items,
            fakeClock.now(),
        )

        p_saved = loadOneYear(p_conn)
        assert (p_saved.doc_id, p_saved.submitted_at, p_saved.fetched_at) == (
            "S100DDDD",
            p_reissued.submitted_at,
            fakeClock.now(),
        )
        assert p_saved.items == p_items
        assert readHistory(p_conn) == [
            buildChange("net_sales", "400", "500", "S100DDDD"),
            buildChange("行:c:Sales", "400", "500", "S100DDDD"),
        ]


@pytest.mark.parametrize(
    "x_failure",
    [
        "INSERT ON change_log",
        "INSERT ON fin_value",
        "INSERT ON fin_row",
        "UPDATE ON edinet_document",
    ],
)
def test_002_SPEC_26_failed_replacement_keeps_saved_values_and_history(
    dataDir, fakeClock, x_failure
):
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, *buildOriginalYear(fakeClock.now()), fakeClock.now())
        p_before = dumpFinancials(p_conn)
        p_conn.execute(
            f"CREATE TEMP TRIGGER failSave BEFORE {x_failure}"
            " BEGIN SELECT RAISE(ABORT, 'save failed'); END"
        )
        fakeClock.advance(86400)

        with pytest.raises(sqlite3.IntegrityError, match="save failed"):
            saveYear(
                p_conn,
                *buildYear(fakeClock.now()),
                fakeClock.now(),
                ["S100BBBB"],
            )

    with openDb(dataDir) as p_conn:
        assert dumpFinancials(p_conn) == p_before


@pytest.mark.parametrize(
    "x_failure",
    [
        "INSERT ON fin_value",
        "INSERT ON fin_row",
        "INSERT ON fin_basis",
        "UPDATE ON edinet_document",
    ],
)
def test_002_AC_17_02_failed_year_leaves_previous_data_and_unfetched_documents(
    dataDir, fakeClock, x_failure
):
    p_year, p_items = buildYear(fakeClock.now())
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveFirstYear(p_conn, fakeClock.now())
        p_before = dumpFinancials(p_conn)
        p_conn.execute(
            f"CREATE TEMP TRIGGER failSave BEFORE {x_failure}"
            " BEGIN SELECT RAISE(ABORT, 'save failed'); END"
        )

        with pytest.raises(sqlite3.IntegrityError, match="save failed"):
            store.save_year(
                p_conn,
                "8035",
                buildPlan(),
                p_year,
                p_items,
                fakeClock.now(),
                ["S100AAAA", "S100BBBB"],
            )

    with openDb(dataDir) as p_conn:
        assert dumpFinancials(p_conn) == p_before
        [p_saved] = store.load_years(p_conn, "8035")
        assert p_saved.rows.period_end == date(2025, 3, 31)
        assert readFetchedAt(p_conn)["S100AAAA"] is None


# ここから借入金等明細表の行と根拠の保存（003-SPEC-10）。


def buildDebtYear(x_fetchedAt, x_amounts):
    """明細表の金額を短期借入金にした年度。x_amounts は明細表の行の金額。"""
    p_year, p_items = buildYear(x_fetchedAt)
    p_lines = [
        buildLine(
            REPORT,
            x_fetchedAt,
            extract.DEBT_SECTION,
            f"1-{number}",
            amount,
            row_name="短期借入金",
        )
        for number, amount in enumerate(x_amounts, start=1)
    ]
    p_items["short_term_borrowings"] = derive.ItemResult(
        sum(x_amounts),
        derive.HAS_VALUE,
        unit=1_000_000,
        basis=[
            derive.Basis(item_result.FROM_SCHEDULE, line.section, line.concept)
            for line in p_lines
        ],
        doc_id=REPORT.doc_id,
    )
    return replace(p_year, rows=[*p_year.rows, *p_lines]), p_items


def test_003_SPEC_10_schedule_lines_are_not_kept_in_line_history(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, *buildDebtYear(fakeClock.now(), [100]), fakeClock.now())
        fakeClock.advance(86400)

        # 明細表の行の金額が変わり、行が1つ増える。
        p_year, p_items = buildDebtYear(fakeClock.now(), [120, 30])
        saveYear(p_conn, p_year, p_items, fakeClock.now())

        assert [
            row.value
            for row in loadOneYear(p_conn).rows.rows
            if row.section == extract.DEBT_SECTION
        ] == [120, 30]
        # 項目の変化は残り、明細表の行の変化は残らない。
        assert readHistory(p_conn) == [
            buildChange("short_term_borrowings", "100", "150", "S100AAAA")
        ]


@pytest.mark.parametrize(
    "x_failure", ["INSERT ON fin_value", "INSERT ON fin_basis", "INSERT ON fin_row"]
)
def test_003_AC_07_02_failed_save_keeps_the_previous_value_and_basis(
    dataDir, fakeClock, x_failure
):
    p_year, p_items = buildDebtYear(fakeClock.now(), [100])
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, p_year, p_items, fakeClock.now())
        p_before = dumpFinancials(p_conn)
        p_conn.execute(
            f"CREATE TEMP TRIGGER failSave BEFORE {x_failure}"
            " BEGIN SELECT RAISE(ABORT, 'save failed'); END"
        )
        fakeClock.advance(86400)

        with pytest.raises(sqlite3.IntegrityError, match="save failed"):
            saveYear(
                p_conn, *buildDebtYear(fakeClock.now(), [120, 30]), fakeClock.now()
            )

    with openDb(dataDir) as p_conn:
        assert dumpFinancials(p_conn) == p_before
        p_saved = loadOneYear(p_conn)

    p_name = "short_term_borrowings"
    assert p_saved.items[p_name] == p_items[p_name]
    assert p_saved.rows == p_year


# ここから、保存が返す「変わった項目」（003-SPEC-18）。


def buildItemChange(x_item, x_old, x_new, x_isTarget):
    """buildYear の年度の変化1件。元になった書類は訂正。"""
    return store.ItemChange(
        code="8035",
        period_end=date(2026, 3, 31),
        item=x_item,
        old_value=x_old,
        new_value=x_new,
        doc_id="S100BBBB",
        isTarget=x_isTarget,
    )


def saveTwice(x_conn, x_clock, x_item, x_old, x_new):
    """項目1つだけを x_old から x_new に変えて保存し、2回目の戻り値を返す。"""
    p_year, p_items = buildYear(x_clock.now())
    saveYear(x_conn, p_year, {**p_items, x_item: x_old}, x_clock.now())
    x_clock.advance(86400)
    return store.save_year(
        x_conn,
        "8035",
        buildPlan(),
        p_year,
        {**p_items, x_item: x_new},
        x_clock.now(),
    )


def buildAmount(x_value):
    return derive.ItemResult(
        x_value, derive.HAS_VALUE, unit=1_000_000, doc_id="S100BBBB"
    )


def test_003_AC_16_01_changed_lease_obligations_are_returned_as_target(
    dataDir, fakeClock
):
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)

        p_changes = saveTwice(
            p_conn,
            fakeClock,
            "lease_obligations",
            buildAmount(0),
            buildAmount(38_000_000),
        )

    assert p_changes == [
        buildItemChange("lease_obligations", "0", "38000000", True),
    ]


def test_003_AC_13_04_lease_change_from_zero_is_kept_in_history(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)

        p_changes = saveTwice(
            p_conn,
            fakeClock,
            "lease_obligations",
            buildAmount(0),
            buildAmount(38_342_000_000),
        )

        assert readHistory(p_conn) == [
            buildChange("lease_obligations", "0", "38342000000")
        ]
    assert p_changes == [
        buildItemChange("lease_obligations", "0", "38342000000", True),
    ]


def test_003_AC_16_02_changed_sales_are_returned_as_not_target(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)
        saveYear(p_conn, *buildOriginalYear(fakeClock.now()), fakeClock.now())
        fakeClock.advance(86400)
        p_year, p_items = buildYear(fakeClock.now())

        p_changes = store.save_year(
            p_conn, "8035", buildPlan(), p_year, p_items, fakeClock.now()
        )

    # 行の変化は履歴だけに残り、項目の一覧には入らない。
    assert p_changes == [buildItemChange("net_sales", "400", "500", False)]


@pytest.mark.parametrize(
    "x_item",
    [
        "short_term_borrowings",
        "commercial_papers",
        "current_portion_of_long_term_borrowings",
        "long_term_borrowings",
        "lease_obligations",
    ],
)
def test_003_SPEC_18_five_debt_items_are_target_even_when_missing(
    dataDir, fakeClock, x_item
):
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)

        p_changes = saveTwice(
            p_conn, fakeClock, x_item, buildAmount(0), derive.notWritten()
        )

    assert [change for change in p_changes if change.item == x_item] == [
        buildItemChange(x_item, "0", "データ不足", True)
    ]


@pytest.mark.parametrize(
    ("x_kinds", "x_isTarget"),
    [
        ([item_result.DOUBTFUL_LINE], True),
        ([item_result.DOUBTFUL_LINE, item_result.OTHER_AMOUNT], True),
        ([], False),
    ],
)
def test_003_SPEC_18_missing_by_doubtful_line_is_target(
    dataDir, fakeClock, x_kinds, x_isTarget
):
    p_new = derive.ItemResult(
        None,
        derive.MISSING,
        item_result.UNCONFIRMED_TOTAL,
        basis=[derive.Basis(kind, "c:Total", "c:Part") for kind in x_kinds],
    )
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)

        p_changes = saveTwice(p_conn, fakeClock, "gross_profit", buildAmount(0), p_new)

    assert p_changes == [buildItemChange("gross_profit", "0", "データ不足", x_isTarget)]


def test_003_SPEC_18_returned_values_are_written_as_in_history(dataDir, fakeClock):
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)

        p_changes = saveTwice(p_conn, fakeClock, "net_sales", HAS_500, REVIEW_500)

    assert p_changes == [buildItemChange("net_sales", "500", "要確認:500", False)]


def test_003_SPEC_18_first_year_and_reason_only_change_return_nothing(
    dataDir, fakeClock
):
    p_year, p_items = buildYear(fakeClock.now())
    p_reason = derive.ItemResult(None, derive.MISSING, "別の理由")
    with openDb(dataDir) as p_conn:
        addDocuments(p_conn)

        p_first = store.save_year(
            p_conn, "8035", buildPlan(), p_year, p_items, fakeClock.now()
        )
        fakeClock.advance(86400)
        p_again = store.save_year(
            p_conn,
            "8035",
            buildPlan(),
            p_year,
            {**p_items, "gross_profit": p_reason},
            fakeClock.now(),
        )

    assert p_first == []
    assert p_again == []
