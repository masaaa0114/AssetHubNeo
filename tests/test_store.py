"""保存の土台と保存の単位（002-SPEC-26）、企業の一覧の保存と読み出し。"""

import sqlite3
from contextlib import closing

import pytest

from assethub import db
from assethub.data import store
from assethub.integrations.jquants import CompanyRow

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
