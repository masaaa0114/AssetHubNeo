"""命令から結果ファイルまでの通し。"""

from datetime import date
from decimal import Decimal

from assethub.data import result, store

FAKE_KEY = "fake key/+|1"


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
