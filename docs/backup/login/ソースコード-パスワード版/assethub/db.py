"""SQLite の接続と表の作成（001-SPEC-03）。"""

import sqlite3
from pathlib import Path

from assethub.config import StartupError

SCHEMA = """
CREATE TABLE IF NOT EXISTS exchange_rate (
  pair        TEXT PRIMARY KEY CHECK (pair = 'USD/JPY'),
  rate        TEXT NOT NULL,
  fetched_at  TEXT NOT NULL,
  source      TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS rate_fetch_result (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  status        TEXT NOT NULL CHECK (status IN ('success', 'failure')),
  attempted_at  TEXT NOT NULL,
  reason        TEXT,
  CHECK ((status = 'failure') = (reason IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS login_failure (
  id              INTEGER PRIMARY KEY CHECK (id = 1),
  failed_count    INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
  last_failed_at  TEXT
);
CREATE TABLE IF NOT EXISTS session (
  token_hash    TEXT PRIMARY KEY,
  created_at    TEXT NOT NULL,
  last_seen_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS asset (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  kind        TEXT    NOT NULL CHECK (kind IN ('securities', 'cash')),
  name        TEXT    NOT NULL CHECK (length(name) BETWEEN 1 AND 50),
  value_yen   INTEGER NOT NULL CHECK (
    typeof(value_yen) = 'integer' AND value_yen BETWEEN 0 AND 999999999999
  ),
  cost_yen    INTEGER CHECK (
    cost_yen IS NULL
    OR (typeof(cost_yen) = 'integer' AND cost_yen BETWEEN 0 AND 999999999999)
  ),
  currency    TEXT    NOT NULL DEFAULT 'JPY' CHECK (currency = 'JPY'),
  updated_on  TEXT    NOT NULL CHECK (
    updated_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
  ),
  created_at  TEXT    NOT NULL
);
CREATE TABLE IF NOT EXISTS holding (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  broker      TEXT    NOT NULL CHECK (length(broker) BETWEEN 1 AND 30),
  account     TEXT    NOT NULL CHECK (
    account IN (
      '特定', '一般', 'NISA成長', 'NISAつみたて', '旧つみたてNISA', '旧一般NISA'
    )
  ),
  kind        TEXT    NOT NULL CHECK (kind IN ('jp_stock', 'us_stock', 'fund')),
  code        TEXT    NOT NULL CHECK (length(code) BETWEEN 1 AND 12),
  name        TEXT    NOT NULL CHECK (length(name) BETWEEN 1 AND 50),
  quantity    INTEGER NOT NULL CHECK (
    typeof(quantity) = 'integer' AND quantity BETWEEN 0 AND 9999999999
  ),
  price       TEXT    NOT NULL CHECK (
    typeof(price) = 'text' AND price GLOB '[0-9]*.[0-9][0-9][0-9][0-9]'
    AND price NOT GLOB '*[^0-9.]*' AND length(price) <= 13
  ),
  price_on    TEXT    NOT NULL CHECK (
    price_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
  ),
  avg_cost    TEXT    NOT NULL CHECK (
    typeof(avg_cost) = 'text' AND avg_cost GLOB '[0-9]*.[0-9][0-9][0-9][0-9]'
    AND avg_cost NOT GLOB '*[^0-9.]*' AND length(avg_cost) <= 13
  ),
  created_at  TEXT    NOT NULL,
  UNIQUE (broker, account, code)
);
CREATE TABLE IF NOT EXISTS trade (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  holding_id  INTEGER NOT NULL REFERENCES holding(id) ON DELETE CASCADE,
  trade_type  TEXT    NOT NULL CHECK (trade_type IN ('buy', 'sell')),
  traded_on   TEXT    NOT NULL CHECK (
    traded_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
  ),
  quantity    INTEGER NOT NULL CHECK (
    typeof(quantity) = 'integer' AND quantity BETWEEN 1 AND 9999999999
  ),
  price       TEXT    NOT NULL CHECK (
    typeof(price) = 'text' AND price GLOB '[0-9]*.[0-9][0-9][0-9][0-9]'
    AND price NOT GLOB '*[^0-9.]*' AND length(price) <= 13
  ),
  created_at  TEXT    NOT NULL
);
CREATE INDEX IF NOT EXISTS trade_holding ON trade (holding_id);
CREATE TABLE IF NOT EXISTS cash_balance (
  id      INTEGER PRIMARY KEY AUTOINCREMENT,
  broker  TEXT    NOT NULL UNIQUE CHECK (length(broker) BETWEEN 1 AND 30),
  amount  INTEGER NOT NULL CHECK (
    typeof(amount) = 'integer' AND amount BETWEEN 0 AND 999999999999
  )
);
CREATE TABLE IF NOT EXISTS manual_fx_rate (
  id       INTEGER PRIMARY KEY CHECK (id = 1),
  rate     TEXT    NOT NULL CHECK (
    typeof(rate) = 'text' AND rate GLOB '[0-9]*.[0-9][0-9][0-9][0-9]'
    AND rate NOT GLOB '*[^0-9.]*' AND length(rate) <= 9
  ),
  rate_on  TEXT    NOT NULL CHECK (
    rate_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'
  )
);
CREATE TABLE IF NOT EXISTS watch_stock (
  code        TEXT PRIMARY KEY CHECK (length(code) BETWEEN 1 AND 7),
  market      TEXT NOT NULL CHECK (market IN ('JP', 'US')),
  name        TEXT NOT NULL DEFAULT '',
  created_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS stock_price (
  code        TEXT PRIMARY KEY,
  price       TEXT NOT NULL,
  currency    TEXT NOT NULL CHECK (currency IN ('JPY', 'USD')),
  price_on    TEXT NOT NULL
    CHECK (price_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  fetched_at  TEXT NOT NULL,
  source      TEXT NOT NULL CHECK (length(source) > 0)
);
CREATE TABLE IF NOT EXISTS stock_metric (
  code         TEXT NOT NULL,
  field        TEXT NOT NULL CHECK (field IN (
    'eps', 'bps', 'per', 'pbr', 'roe', 'operating_margin', 'dividend', 'cash_flow',
    'forecast_eps', 'net_income', 'equity', 'sales', 'operating_profit'
  )),
  value        TEXT NOT NULL,
  disclosed_on TEXT NOT NULL DEFAULT '',
  period_end   TEXT NOT NULL DEFAULT '',
  fetched_at   TEXT NOT NULL,
  source       TEXT NOT NULL CHECK (length(source) > 0),
  PRIMARY KEY (code, field)
);
CREATE TABLE IF NOT EXISTS margin_balance (
  code          TEXT NOT NULL,
  kind          TEXT NOT NULL CHECK (kind IN ('regular', 'general')),
  as_of         TEXT NOT NULL
    CHECK (as_of GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  sell_balance  INTEGER NOT NULL CHECK (
    typeof(sell_balance) = 'integer' AND sell_balance >= 0
  ),
  buy_balance   INTEGER NOT NULL CHECK (
    typeof(buy_balance) = 'integer' AND buy_balance >= 0
  ),
  fetched_at    TEXT NOT NULL,
  source        TEXT NOT NULL CHECK (length(source) > 0),
  PRIMARY KEY (code, kind, as_of)
);
CREATE INDEX IF NOT EXISTS margin_balance_code_as_of ON margin_balance (code, as_of);
CREATE TABLE IF NOT EXISTS stock_split (
  code          TEXT NOT NULL,
  effective_on  TEXT NOT NULL
    CHECK (effective_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  fetched_at    TEXT NOT NULL,
  source        TEXT NOT NULL CHECK (length(source) > 0),
  PRIMARY KEY (code, effective_on)
);
CREATE TABLE IF NOT EXISTS margin_import_run (
  id           INTEGER PRIMARY KEY CHECK (id = 1),
  started_at   TEXT NOT NULL,
  finished_at  TEXT,
  state        TEXT NOT NULL CHECK (
    state IN ('running', 'done', 'incomplete', 'aborted', 'interrupted')
  ),
  stop_reason  TEXT CHECK (
    stop_reason IS NULL OR stop_reason IN (
      'auth_denied', 'rate_limit', 'app_stopped', 'processing_error'
    )
  )
);
CREATE TABLE IF NOT EXISTS margin_import_item (
  code          TEXT PRIMARY KEY,
  position      INTEGER NOT NULL,
  result        TEXT NOT NULL CHECK (
    result IN ('success', 'missing', 'failure', 'not_run')
  ),
  reason        TEXT CHECK (
    reason IS NULL
    OR reason IN ('auth_denied', 'rate_limit', 'network', 'invalid')
  ),
  stored_count  INTEGER NOT NULL DEFAULT 0,
  oldest_on     TEXT NOT NULL DEFAULT '',
  newest_on     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS earnings_date (
  code          TEXT PRIMARY KEY,
  scheduled_on  TEXT NOT NULL
    CHECK (scheduled_on GLOB '[0-9][0-9][0-9][0-9]-[0-9][0-9]-[0-9][0-9]'),
  fetched_at    TEXT NOT NULL,
  source        TEXT NOT NULL CHECK (length(source) > 0)
);
CREATE TABLE IF NOT EXISTS fetch_result (
  code             TEXT NOT NULL,
  kind             TEXT NOT NULL
    CHECK (kind IN ('price', 'earnings', 'metric', 'margin')),
  field            TEXT NOT NULL DEFAULT '',
  source           TEXT NOT NULL,
  attempted_at     TEXT NOT NULL,
  status           TEXT NOT NULL CHECK (status IN ('success', 'failure', 'missing')),
  reason           TEXT CHECK (
    reason IS NULL OR reason IN ('key_missing', 'auth', 'network', 'rate_limit')
  ),
  last_success_at  TEXT,
  PRIMARY KEY (code, kind, field)
);
CREATE TABLE IF NOT EXISTS refresh_run (
  id             INTEGER PRIMARY KEY AUTOINCREMENT,
  trigger        TEXT NOT NULL CHECK (trigger IN ('scheduled', 'manual', 'startup')),
  started_at     TEXT NOT NULL,
  finished_at    TEXT,
  success_count  INTEGER NOT NULL DEFAULT 0,
  failure_count  INTEGER NOT NULL DEFAULT 0
);
CREATE INDEX IF NOT EXISTS refresh_run_finished ON refresh_run (finished_at);
CREATE TABLE IF NOT EXISTS source_request (
  source        TEXT NOT NULL,
  attempted_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS source_request_source
  ON source_request (source, attempted_at);
CREATE TABLE IF NOT EXISTS edinet_index (
  doc_id        TEXT PRIMARY KEY,
  code          TEXT NOT NULL,
  doc_type      TEXT NOT NULL,
  submitted_at  TEXT NOT NULL
);
CREATE INDEX IF NOT EXISTS edinet_index_code ON edinet_index (code);
CREATE TABLE IF NOT EXISTS edinet_scan (
  day         TEXT PRIMARY KEY,
  scanned_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS edinet_run (
  id           INTEGER PRIMARY KEY CHECK (id = 1),
  started_at   TEXT NOT NULL,
  finished_at  TEXT,
  state        TEXT NOT NULL,
  progress     TEXT NOT NULL DEFAULT ''
);
CREATE TABLE IF NOT EXISTS fin_document (
  doc_id        TEXT PRIMARY KEY,
  code          TEXT NOT NULL,
  doc_type      TEXT NOT NULL,
  submitted_at  TEXT NOT NULL,
  status        TEXT NOT NULL CHECK (status IN ('done', 'failed')),
  fetched_at    TEXT NOT NULL,
  period_end    TEXT NOT NULL DEFAULT '',
  standard      TEXT NOT NULL DEFAULT '',
  consolidated  INTEGER NOT NULL DEFAULT 0,
  financial     INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS fin_value (
  code          TEXT NOT NULL,
  period_end    TEXT NOT NULL,
  item          TEXT NOT NULL,
  value         TEXT NOT NULL,
  doc_id        TEXT NOT NULL,
  rank          TEXT NOT NULL CHECK (rank IN ('current', 'prior')),
  submitted_at  TEXT NOT NULL,
  fetched_at    TEXT NOT NULL,
  PRIMARY KEY (code, period_end, item)
);
CREATE TABLE IF NOT EXISTS fin_history (
  id          INTEGER PRIMARY KEY AUTOINCREMENT,
  code        TEXT NOT NULL,
  period_end  TEXT NOT NULL,
  item        TEXT NOT NULL,
  old_value   TEXT NOT NULL,
  old_doc_id  TEXT NOT NULL,
  new_value   TEXT NOT NULL,
  new_doc_id  TEXT NOT NULL,
  changed_at  TEXT NOT NULL
);
CREATE TABLE IF NOT EXISTS fin_check (
  code        TEXT NOT NULL,
  period_end  TEXT NOT NULL,
  item        TEXT NOT NULL,
  kind        TEXT NOT NULL CHECK (kind IN ('balance', 'missing', 'prior_mismatch')),
  detail      TEXT NOT NULL,
  PRIMARY KEY (code, period_end, item, kind)
);
"""


def connect(db_path: Path) -> sqlite3.Connection:
    conn = sqlite3.connect(db_path)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    return conn


_RETIRED_SOURCES = ("株予報 Pro", "信用倍率の雄牛")

_METRIC_COPY = (
    "INSERT INTO stock_metric"
    " (code, field, value, disclosed_on, period_end, fetched_at, source)"
    " SELECT code, field, value, as_of, '', fetched_at, source FROM _old_stock_metric;"
    " DROP TABLE _old_stock_metric;"
)
_MARGIN_COPY = (
    "INSERT INTO margin_balance"
    " (code, kind, as_of, sell_balance, buy_balance, fetched_at, source)"
    " SELECT code, kind, as_of, sell_balance, buy_balance, fetched_at, source"
    " FROM _old_margin_balance;"
    " DROP TABLE _old_margin_balance;"
)


def _columns(conn: sqlite3.Connection, table: str) -> set[str]:
    return {r[1] for r in conn.execute(f"PRAGMA table_info({table})")}


def _migration_script(conn: sqlite3.Connection) -> str:
    """版 4 の表の作り替えと、廃止した取得元の行の削除を、1 つの取引にまとめる。"""
    rename, copy = "", ""
    if "as_of" in _columns(conn, "stock_metric"):
        rename += "ALTER TABLE stock_metric RENAME TO _old_stock_metric;"
        copy += _METRIC_COPY
    if "ratio" in _columns(conn, "margin_balance"):
        rename += "ALTER TABLE margin_balance RENAME TO _old_margin_balance;"
        copy += _MARGIN_COPY
    names = ", ".join(f"'{n}'" for n in _RETIRED_SOURCES)
    delete = "".join(
        f"DELETE FROM {t} WHERE source IN ({names});"
        for t in ("stock_metric", "margin_balance", "fetch_result")
    )
    return f"BEGIN;{rename}{SCHEMA}{copy}{delete}PRAGMA user_version = 5;COMMIT;"


def init_db(db_path: Path) -> None:
    """表を作り、006 の表を新しい形に作り替え、廃止した取得元の行を消す。

    作り替えと削除は 1 つの取引で行い、失敗すると全部を元に戻して StartupError にする。
    """
    try:
        db_path.parent.mkdir(parents=True, exist_ok=True)
        conn = connect(db_path)
        try:
            script = _migration_script(conn)
            try:
                conn.executescript(script)
            except sqlite3.Error as e:
                conn.rollback()
                raise StartupError(
                    f"データベースファイルを開けません: {db_path}"
                    "（更新と古いデータの削除に失敗したため、元の状態に戻しました）"
                ) from e
        finally:
            conn.close()
    except (OSError, sqlite3.Error) as e:
        raise StartupError(f"データベースファイルを開けません: {db_path}") from e
