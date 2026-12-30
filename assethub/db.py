"""保存データ（SQLite の1ファイル）の接続、表の作成、取引。"""

import sqlite3
from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path

SCHEMA_VERSION = 1

# 数値は浮動小数点数を通さないように、文字列（TEXT）で持つ。印と符号だけ INTEGER。
SCHEMA = (
    """
    CREATE TABLE company (
        code TEXT NOT NULL PRIMARY KEY,
        name TEXT,
        sector33 TEXT,
        source TEXT,
        fetched_at TEXT
    )
    """,
    """
    CREATE TABLE edinet_document (
        doc_id TEXT NOT NULL PRIMARY KEY,
        edinet_code TEXT,
        sec_code TEXT,
        doc_type TEXT,
        parent_doc_id TEXT,
        period_start TEXT,
        period_end TEXT,
        submitted_at TEXT,
        has_xbrl INTEGER,
        withdrawn INTEGER,
        available INTEGER,
        fetched_at TEXT
    )
    """,
    "CREATE INDEX edinet_document_edinet_code ON edinet_document (edinet_code)",
    "CREATE INDEX edinet_document_sec_code ON edinet_document (sec_code)",
    """
    CREATE TABLE edinet_scan (
        file_date TEXT NOT NULL PRIMARY KEY,
        scanned_at TEXT
    )
    """,
    """
    CREATE TABLE fin_year (
        code TEXT NOT NULL,
        period_end TEXT NOT NULL,
        period_start TEXT,
        standard TEXT,
        consolidated INTEGER,
        value_kind TEXT,
        doc_id TEXT,
        submitted_at TEXT,
        source TEXT,
        fetched_at TEXT,
        PRIMARY KEY (code, period_end)
    )
    """,
    """
    CREATE TABLE fin_value (
        code TEXT NOT NULL,
        period_end TEXT NOT NULL,
        item TEXT NOT NULL,
        value TEXT,
        status TEXT,
        reason TEXT,
        unit TEXT,
        row_name TEXT,
        doc_id TEXT,
        source TEXT,
        fetched_at TEXT,
        PRIMARY KEY (code, period_end, item)
    )
    """,
    """
    CREATE TABLE fin_row (
        code TEXT NOT NULL,
        period_end TEXT NOT NULL,
        section TEXT NOT NULL,
        concept TEXT NOT NULL,
        is_total INTEGER,
        row_name TEXT,
        value TEXT,
        written TEXT,
        sign INTEGER,
        unit TEXT,
        merged_items TEXT,
        doc_id TEXT,
        source TEXT,
        fetched_at TEXT,
        PRIMARY KEY (code, period_end, section, concept)
    )
    """,
    """
    CREATE TABLE fin_basis (
        code TEXT NOT NULL,
        period_end TEXT NOT NULL,
        item TEXT NOT NULL,
        part TEXT NOT NULL,
        section TEXT NOT NULL,
        concept TEXT NOT NULL,
        kind TEXT,
        PRIMARY KEY (code, period_end, item, part, section, concept)
    )
    """,
    """
    CREATE TABLE price (
        code TEXT NOT NULL,
        trade_date TEXT NOT NULL,
        close TEXT,
        adj_close TEXT,
        adj_factor TEXT,
        close_status TEXT,
        close_reason TEXT,
        adj_close_status TEXT,
        adj_close_reason TEXT,
        adj_factor_status TEXT,
        adj_factor_reason TEXT,
        source TEXT,
        fetched_at TEXT,
        PRIMARY KEY (code, trade_date)
    )
    """,
    """
    CREATE TABLE change_log (
        id INTEGER PRIMARY KEY,
        changed_at TEXT,
        code TEXT,
        item TEXT,
        target TEXT,
        origin TEXT,
        old_value TEXT,
        new_value TEXT
    )
    """,
)


# 006 で price に足した項目。項目ごとに、値、状態、理由の3つの列を持つ。
PRICE_BAR_ITEMS = ("open", "high", "low", "adj_open", "adj_high", "adj_low")


def connect(x_path: Path) -> sqlite3.Connection:
    """保存データを開く。表と、price に足りない列がなければ作る。"""
    x_path.parent.mkdir(parents=True, exist_ok=True)
    # 取引の開始と終了は transaction だけが行う（sqlite3 に任せない）。
    p_conn = sqlite3.connect(x_path, isolation_level=None)
    if p_conn.execute("PRAGMA user_version").fetchone()[0] == 0:
        createTables(p_conn)
    try:
        addPriceColumns(p_conn)
    except BaseException:
        p_conn.close()
        raise
    return p_conn


def listPriceBarColumns() -> list[str]:
    return [
        f"{item}{suffix}"
        for item in PRICE_BAR_ITEMS
        for suffix in ("", "_status", "_reason")
    ]


def hasPriceBarColumns(x_conn: sqlite3.Connection) -> bool:
    """四本値の列があるか。006 より前の保存データにはない。"""
    p_columns = {row[1] for row in x_conn.execute("PRAGMA table_info(price)")}
    return p_columns.issuperset(listPriceBarColumns())


def addPriceColumns(x_conn: sqlite3.Connection) -> None:
    """price に四本値の列を足す。今ある行の新しい列は空のまま。

    表の版は上げない（上げると、次の data fetch まで evaluate と judge が開けない）。
    """
    if hasPriceBarColumns(x_conn):
        return
    with transaction(x_conn):
        for column in listPriceBarColumns():
            x_conn.execute(f"ALTER TABLE price ADD COLUMN {column} TEXT")


def connectReadOnly(x_path: Path) -> sqlite3.Connection:
    """保存データを読み取り専用で開く。何も作らない。

    ファイルがない、SQLite でない、表の版が違うときは sqlite3.Error。
    """
    p_uri = f"{x_path.resolve().as_uri()}?mode=ro"
    p_conn = sqlite3.connect(p_uri, uri=True, isolation_level=None)
    try:
        # SQLite でないファイルは、最初に読むこの行で失敗する。
        p_version = p_conn.execute("PRAGMA user_version").fetchone()[0]
        if p_version != SCHEMA_VERSION:
            raise sqlite3.DatabaseError(f"保存データの表の版が違う: {p_version}")
    except BaseException:
        p_conn.close()
        raise
    return p_conn


def createTables(x_conn: sqlite3.Connection) -> None:
    with transaction(x_conn):
        for statement in SCHEMA:
            x_conn.execute(statement)
        x_conn.execute(f"PRAGMA user_version = {SCHEMA_VERSION}")


@contextmanager
def transaction(x_conn: sqlite3.Connection) -> Iterator[None]:
    """`with` の中の保存を、全部保存するか何も保存しないかにする。"""
    x_conn.execute("BEGIN")
    try:
        yield
        x_conn.execute("COMMIT")
    except BaseException:
        # 中断（Ctrl+C）でも戻す。SQLite が先に戻した場合は何もしない。
        if x_conn.in_transaction:
            x_conn.execute("ROLLBACK")
        raise
