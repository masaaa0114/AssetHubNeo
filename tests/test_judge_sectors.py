"""005: 業種の名前と会社の一覧（005-SPEC-01）。"""

from contextlib import closing

from assethub import db

# isort: split
# ruff は、まだない assethub.judge を外部の部品とみなす。作る前後で並びが同じになる
# ように区切る。
from assethub.judge import sectors

# isort: split
from tests import evaluate_builders, judge_builders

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
