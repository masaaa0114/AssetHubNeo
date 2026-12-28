"""005: 業種の名前と会社の一覧、`judge list`（005-SPEC-01、02）。"""

import builtins
import io
import socket
from contextlib import closing
from pathlib import Path

import pytest

from assethub import __main__ as entry
from assethub import db
from assethub.judge import cli, sectors, service
from tests import evaluate_builders, judge_builders

LIST_USAGE = "python -m assethub judge list <業種名>"
NOT_SAVED = "企業の一覧が保存されていない"
FETCH_LIST_COMMAND = "python -m assethub data list"

# spec §3「業種の名前」の33個。
SECTOR_NAMES = (
    "水産・農林業",
    "鉱業",
    "建設業",
    "食料品",
    "繊維製品",
    "パルプ・紙",
    "化学",
    "医薬品",
    "石油・石炭製品",
    "ゴム製品",
    "ガラス・土石製品",
    "鉄鋼",
    "非鉄金属",
    "金属製品",
    "機械",
    "電気機器",
    "輸送用機器",
    "精密機器",
    "その他製品",
    "電気・ガス業",
    "陸運業",
    "海運業",
    "空運業",
    "倉庫・運輸関連業",
    "情報・通信業",
    "卸売業",
    "小売業",
    "銀行業",
    "証券、商品先物取引業",
    "保険業",
    "その他金融業",
    "不動産業",
    "サービス業",
)


def listFromSaved(x_dataDir, x_sector):
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        return sectors.listSectorCompanies(p_conn, x_sector)


def test_005_AC_01_01_lists_only_companies_of_the_sector(tmp_path):
    with evaluate_builders.openSavedDb(tmp_path) as p_conn:
        judge_builders.saveSectorCompany(p_conn, "5803", "架空電線", "非鉄金属")
        judge_builders.saveSectorCompany(p_conn, "6501", "架空電機", "電気機器")
        judge_builders.saveSectorCompany(
            p_conn, "5802", "架空電工", "非鉄金属", x_hasFinancials=False
        )
        judge_builders.saveSectorCompany(p_conn, "5801", "架空金属", "非鉄金属")

    p_companies = listFromSaved(tmp_path, "非鉄金属")
    p_document = sectors.buildListDocument("非鉄金属", p_companies)

    assert [
        (p_company.code, p_company.name, p_company.hasFinancials, p_company.hasPrices)
        for p_company in p_companies
    ] == [
        ("5801", "架空金属", True, True),
        ("5802", "架空電工", False, True),
        ("5803", "架空電線", True, True),
    ]
    assert "| 証券コード | 社名 | 財務 | 株価 |" in p_document
    assert "| 5801 | 架空金属 | 保存あり | 保存あり |" in p_document
    assert "| 5802 | 架空電工 | なし | 保存あり |" in p_document
    assert "| 5803 | 架空電線 | 保存あり | 保存あり |" in p_document
    assert "6501" not in p_document
    assert "架空電機" not in p_document


def test_005_AC_01_01_price_without_close_is_not_saved(tmp_path):
    with evaluate_builders.openSavedDb(tmp_path) as p_conn:
        judge_builders.saveSectorCompany(
            p_conn, "5801", "架空金属", "非鉄金属", x_hasPrices=False
        )
        judge_builders.saveSectorCompany(
            p_conn, "5802", "架空電工", "非鉄金属", x_hasPrices=False
        )
        p_price = evaluate_builders.buildPrice(judge_builders.TRADE_DATE, x_close=None)
        evaluate_builders.savePrices(p_conn, "5802", [p_price])

    p_companies = listFromSaved(tmp_path, "非鉄金属")
    p_document = sectors.buildListDocument("非鉄金属", p_companies)

    assert [p_company.hasPrices for p_company in p_companies] == [False, False]
    assert "| 5801 | 架空金属 | 保存あり | なし |" in p_document
    assert "| 5802 | 架空電工 | 保存あり | なし |" in p_document


def test_005_AC_01_03_no_company_in_the_sector(tmp_path):
    with evaluate_builders.openSavedDb(tmp_path) as p_conn:
        judge_builders.saveSectorCompany(p_conn, "6501", "架空電機", "電気機器")

    p_companies = listFromSaved(tmp_path, "非鉄金属")
    p_document = sectors.buildListDocument("非鉄金属", p_companies)

    assert p_companies == ()
    assert "該当する会社なし" in p_document
    assert "| 証券コード |" not in p_document


def test_005_SPEC_01_has_the_33_sector_names():
    assert sectors.SECTORS == SECTOR_NAMES


def test_005_SPEC_01_finds_the_official_name():
    assert sectors.findSector("非鉄金属") == "非鉄金属"
    assert sectors.findSector("電気･ガス業") == "電気・ガス業"
    assert sectors.findSector("証券､商品先物取引業") == "証券、商品先物取引業"
    assert sectors.findSector("非鉄") is None
    assert sectors.findSector("非鉄金属 ") is None
    assert sectors.findSector("") is None


def test_005_SPEC_01_matches_half_width_punctuation_of_saved_list(tmp_path):
    with evaluate_builders.openSavedDb(tmp_path) as p_conn:
        judge_builders.saveSectorCompany(p_conn, "9501", "架空電力", "電気･ガス業")
        judge_builders.saveSectorCompany(
            p_conn, "8601", "架空証券", "証券､商品先物取引業"
        )
        judge_builders.saveSectorCompany(
            p_conn, "8604", "架空証券二", "証券、商品先物取引業"
        )

    p_power = listFromSaved(tmp_path, "電気・ガス業")
    p_securities = listFromSaved(tmp_path, "証券、商品先物取引業")

    assert [p_company.code for p_company in p_power] == ["9501"]
    assert [p_company.code for p_company in p_securities] == ["8601", "8604"]


def runList(x_root, x_clock, *x_args):
    p_deps = service.Deps(x_root / "data", x_root / "context", x_clock)
    return entry.main(["judge", "list", *x_args], p_deps)


def saveCompanies(x_root, *x_companies):
    """x_companies は (証券コード, 社名, 業種)。"""
    with evaluate_builders.openSavedDb(x_root / "data") as p_conn:
        for p_code, p_name, p_sector in x_companies:
            judge_builders.saveSectorCompany(p_conn, p_code, p_name, p_sector)


def listLists(x_root):
    return sorted((x_root / "data" / "judge" / "lists").glob("*"))


def listTree(x_root):
    return sorted(str(x_path.relative_to(x_root)) for x_path in x_root.rglob("*"))


def test_005_AC_01_01_command_writes_the_list_and_shows_path_and_count(
    tmp_path, fakeClock, capsys
):
    saveCompanies(tmp_path, ("6501", "架空電機", "電気機器"))
    with evaluate_builders.openSavedDb(tmp_path / "data") as p_conn:
        judge_builders.saveSectorCompany(p_conn, "5803", "架空電線", "非鉄金属")
        judge_builders.saveSectorCompany(
            p_conn, "5802", "架空電工", "非鉄金属", x_hasFinancials=False
        )
        judge_builders.saveSectorCompany(p_conn, "5801", "架空金属", "非鉄金属")

    p_code = runList(tmp_path, fakeClock, "非鉄金属")

    p_output = capsys.readouterr()
    [p_file] = listLists(tmp_path)
    p_document = p_file.read_text(encoding="utf-8")
    assert p_code == 0
    assert str(p_file) in p_output.out
    assert "3社" in p_output.out
    assert p_output.err == ""
    assert "| 5801 | 架空金属 | 保存あり | 保存あり |" in p_document
    assert "| 5802 | 架空電工 | なし | 保存あり |" in p_document
    assert "| 5803 | 架空電線 | 保存あり | 保存あり |" in p_document
    assert "架空電機" not in p_document


@pytest.mark.parametrize("x_state", ["no_file", "broken", "empty"])
def test_005_AC_01_02_company_list_is_not_saved(tmp_path, fakeClock, capsys, x_state):
    p_dataDir = tmp_path / "data"
    if x_state == "broken":
        p_dataDir.mkdir()
        (p_dataDir / "assethub.db").write_text("SQLite ではない", encoding="utf-8")
    if x_state == "empty":
        with evaluate_builders.openSavedDb(p_dataDir):
            pass
    p_before = listTree(tmp_path)

    p_code = runList(tmp_path, fakeClock, "非鉄金属")

    p_output = capsys.readouterr()
    assert p_code == 1
    assert NOT_SAVED in p_output.err
    assert FETCH_LIST_COMMAND in p_output.err
    assert p_output.out == ""
    assert listTree(tmp_path) == p_before


def test_005_AC_01_03_command_says_no_company(tmp_path, fakeClock, capsys):
    saveCompanies(tmp_path, ("6501", "架空電機", "電気機器"))

    p_code = runList(tmp_path, fakeClock, "非鉄金属")

    [p_file] = listLists(tmp_path)
    p_out = capsys.readouterr().out
    assert p_code == 0
    assert "該当する会社なし" in p_out
    assert str(p_file) in p_out
    assert "該当する会社なし" in p_file.read_text(encoding="utf-8")


def test_005_AC_03_02_unknown_sector_shows_reason_and_adds_no_file(
    tmp_path, fakeClock, capsys
):
    saveCompanies(tmp_path, ("5801", "架空金属", "非鉄金属"))
    p_before = listTree(tmp_path)

    p_code = runList(tmp_path, fakeClock, "非鉄")

    p_output = capsys.readouterr()
    assert p_code == 2
    assert "33業種にない名前: 非鉄" in p_output.err
    assert LIST_USAGE in p_output.err
    assert p_output.out == ""
    assert listTree(tmp_path) == p_before


@pytest.mark.parametrize(
    "x_argv",
    [
        ["judge"],
        ["judge", "unknown"],
        ["judge", "list"],
        ["judge", "list", "非鉄金属", "電気機器"],
        ["judge", "list", "--all"],
        ["judge", "list", "非鉄金属", "-v"],
    ],
)
def test_005_SPEC_02_wrong_command_shows_usage_and_prepares_nothing(
    monkeypatch, capsys, x_argv
):
    def failToBuild():
        raise AssertionError("書き方の誤りでは、何も用意しない")

    monkeypatch.setattr(cli, "buildDeps", failToBuild)

    p_code = entry.main(x_argv)

    p_output = capsys.readouterr()
    assert p_code == 2
    assert f"使い方: {LIST_USAGE}" in p_output.err
    # 理由の行と使い方の行。
    assert len(p_output.err.splitlines()) >= 2
    assert p_output.out == ""


def test_005_SPEC_02_the_usage_of_the_program_lists_judge(capsys):
    p_code = entry.main([])

    assert p_code == 2
    assert LIST_USAGE in capsys.readouterr().err


def test_005_SPEC_01_command_accepts_half_width_punctuation(tmp_path, fakeClock):
    saveCompanies(tmp_path, ("9501", "架空電力", "電気・ガス業"))

    p_code = runList(tmp_path, fakeClock, "電気･ガス業")

    [p_file] = listLists(tmp_path)
    p_document = p_file.read_text(encoding="utf-8")
    assert p_code == 0
    assert "# 電気・ガス業の会社の一覧" in p_document
    assert "| 9501 | 架空電力 |" in p_document


def test_005_SPEC_01_every_run_writes_a_new_file(tmp_path, fakeClock):
    saveCompanies(tmp_path, ("5801", "架空金属", "非鉄金属"))
    runList(tmp_path, fakeClock, "非鉄金属")
    [p_first] = listLists(tmp_path)
    p_first.write_text("前の結果", encoding="utf-8")

    p_code = runList(tmp_path, fakeClock, "非鉄金属")

    assert p_code == 0
    assert len(listLists(tmp_path)) == 2
    assert p_first.read_text(encoding="utf-8") == "前の結果"


def test_005_SPEC_01_command_uses_no_network_and_no_env(tmp_path, monkeypatch):
    saveCompanies(tmp_path, ("5801", "架空金属", "非鉄金属"))
    (tmp_path / ".env").write_text("ASSETHUB_EDINET_API_KEY=fake\n", encoding="utf-8")
    monkeypatch.setattr(cli, "ROOT", tmp_path)
    p_opened = []
    p_open = io.open

    def recordOpen(x_file, *x_args, **x_kwargs):
        p_opened.append(x_file)
        return p_open(x_file, *x_args, **x_kwargs)

    def failToConnect(*x_args, **x_kwargs):
        raise AssertionError("通信しない")

    monkeypatch.setattr(io, "open", recordOpen)
    monkeypatch.setattr(builtins, "open", recordOpen)
    monkeypatch.setattr(socket, "socket", failToConnect)

    p_code = entry.main(["judge", "list", "非鉄金属"])

    assert p_code == 0
    assert len(listLists(tmp_path)) == 1
    assert [x_path for x_path in p_opened if Path(str(x_path)).name == ".env"] == []


def test_005_SPEC_01_unwritable_list_ends_with_code_1(tmp_path, fakeClock, capsys):
    saveCompanies(tmp_path, ("5801", "架空金属", "非鉄金属"))
    (tmp_path / "data" / "judge").write_text("フォルダではない", encoding="utf-8")

    p_code = runList(tmp_path, fakeClock, "非鉄金属")

    p_output = capsys.readouterr()
    assert p_code == 1
    assert "結果を書けない" in p_output.err
    assert p_output.out == ""
