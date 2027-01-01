"""業種の名前と、業種の会社の一覧（005-SPEC-01）。"""

import sqlite3
from dataclasses import dataclass

from assethub.data import store
from assethub.evaluate import markdown

# 東証33業種の名前（spec §3「業種の名前」）。
SECTORS = (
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
# 半角の「･」「､」を全角にそろえる。ほかの文字は変えない。
PUNCTUATION = str.maketrans("･､", "・、")


@dataclass(frozen=True)
class SectorCompany:
    code: str
    name: str
    hasFinancials: bool
    # 終値のある取引日を保存しているか。
    hasPrices: bool


def normalizeName(x_name: str) -> str:
    return x_name.translate(PUNCTUATION)


def findSector(x_name: str) -> str | None:
    """33業種の正式な名前。どれにも一致しなければ None。"""
    p_name = normalizeName(x_name)
    return p_name if p_name in SECTORS else None


def listSectorCompanies(
    x_conn: sqlite3.Connection, x_sector: str
) -> tuple[SectorCompany, ...]:
    """保存した一覧のうち、x_sector の会社。証券コードの順。"""
    p_sector = normalizeName(x_sector)
    return tuple(
        checkSaved(x_conn, code, company.name)
        for code, company in sorted(store.load_companies(x_conn).items())
        if normalizeName(company.sector33) == p_sector
    )


def checkSaved(x_conn: sqlite3.Connection, x_code: str, x_name: str) -> SectorCompany:
    return SectorCompany(
        x_code,
        x_name,
        hasRow(x_conn, "SELECT 1 FROM fin_year WHERE code = ?", x_code),
        hasRow(
            x_conn,
            "SELECT 1 FROM price WHERE code = ? AND close IS NOT NULL",
            x_code,
        ),
    )


def hasRow(x_conn: sqlite3.Connection, x_query: str, x_code: str) -> bool:
    return x_conn.execute(f"{x_query} LIMIT 1", (x_code,)).fetchone() is not None


def buildListDocument(x_sector: str, x_companies: tuple[SectorCompany, ...]) -> str:
    """業種の会社の一覧の文書。"""
    p_body = ["該当する会社なし"]
    if x_companies:
        p_body = markdown.buildTable(
            ["証券コード", "社名", "財務", "株価"],
            [
                [
                    company.code,
                    company.name,
                    toSavedText(company.hasFinancials),
                    toSavedText(company.hasPrices),
                ]
                for company in x_companies
            ],
        )
    return markdown.joinBlocks([[f"# {x_sector}の会社の一覧"], p_body])


def toSavedText(x_isSaved: bool) -> str:
    return "保存あり" if x_isSaved else "なし"
