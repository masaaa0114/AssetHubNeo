"""年次の財務の45項目と、科目の対応表（item_map.toml）の読み込み。

002-SPEC-07、002-SPEC-12。項目の並びは spec §4 の順。
"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path


@dataclass(frozen=True)
class ItemDef:
    label: str
    # yen（金額）、count（株数）、decimal（小数）、flag（あり・なし）。
    kind: str


ITEMS = {
    # 貸借対照表
    "cash_and_deposits": ItemDef("現金及び預金", "yen"),
    "securities": ItemDef("有価証券", "yen"),
    "short_term_borrowings": ItemDef("短期借入金", "yen"),
    "commercial_papers": ItemDef("コマーシャル・ペーパー", "yen"),
    "current_portion_of_long_term_borrowings": ItemDef(
        "1年内返済予定の長期借入金", "yen"
    ),
    "long_term_borrowings": ItemDef("長期借入金", "yen"),
    "bonds": ItemDef("社債（1年内償還予定を含む）", "yen"),
    "lease_obligations": ItemDef("リース債務", "yen"),
    "trade_receivables": ItemDef("売上債権", "yen"),
    "finished_goods": ItemDef("商品及び製品", "yen"),
    "work_in_process": ItemDef("仕掛品", "yen"),
    "raw_materials": ItemDef("原材料", "yen"),
    "total_assets": ItemDef("資産合計", "yen"),
    "current_assets": ItemDef("流動資産合計", "yen"),
    "current_liabilities": ItemDef("流動負債合計", "yen"),
    "property_plant_equipment": ItemDef("有形固定資産", "yen"),
    "goodwill": ItemDef("のれん", "yen"),
    "intangible_assets": ItemDef("無形固定資産", "yen"),
    "total_liabilities": ItemDef("負債合計", "yen"),
    "net_assets": ItemDef("純資産合計", "yen"),
    "equity": ItemDef("自己資本", "yen"),
    "retained_earnings": ItemDef("利益剰余金", "yen"),
    "treasury_shares": ItemDef("自己株式", "yen"),
    # 損益計算書
    "net_sales": ItemDef("売上高", "yen"),
    "cost_of_sales": ItemDef("売上原価", "yen"),
    "gross_profit": ItemDef("売上総利益", "yen"),
    "sga_expenses": ItemDef("販売費及び一般管理費", "yen"),
    "rd_expenses": ItemDef("研究開発費", "yen"),
    "operating_income": ItemDef("営業利益", "yen"),
    "interest_expense": ItemDef("支払利息", "yen"),
    "extraordinary_income": ItemDef("特別利益", "yen"),
    "extraordinary_loss": ItemDef("特別損失", "yen"),
    "income_before_tax": ItemDef("税引前利益", "yen"),
    "net_income": ItemDef("当期純利益", "yen"),
    "eps": ItemDef("1株あたり利益", "decimal"),
    # キャッシュフローと株式
    "operating_cf": ItemDef("営業CF", "yen"),
    "investing_cf": ItemDef("投資CF", "yen"),
    "depreciation": ItemDef("減価償却費", "yen"),
    "capex": ItemDef("有形固定資産の取得による支出", "yen"),
    "dividends_paid": ItemDef("配当金の支払額", "yen"),
    "share_buybacks": ItemDef("自己株式の取得による支出", "yen"),
    "shares_issued": ItemDef("発行済株式数", "count"),
    "treasury_share_count": ItemDef("自己株式数", "count"),
    "has_preferred_shares": ItemDef("優先株・種類株の有無", "flag"),
    "has_subordinated_bonds": ItemDef("劣後債の有無", "flag"),
}


class UnknownItem(ValueError):
    """対応表に、45項目にない名前がある。"""


@dataclass(frozen=True)
class ItemEntry:
    """対応表の1項目。要素名の表は {会計基準: 要素名の並び}。"""

    # 1行で表すときの要素名（優先順）。
    concepts: dict[str, list[str]] = field(default_factory=dict)
    # 単体の書類だけで、concepts の後に使う要素名。
    single: dict[str, list[str]] = field(default_factory=dict)
    # 複数の行の合計のとき、足す行ごとの要素名（優先順）。
    parts: dict[str, list[list[str]]] = field(default_factory=dict)
    # 会社単位の記載。連結の書類でも単体の区分の値を使う。
    company: bool = False


@dataclass(frozen=True)
class ItemMap:
    entries: dict[str, ItemEntry]

    def concepts(
        self, x_item: str, x_standard: str | None, x_consolidated: bool
    ) -> tuple[str, ...]:
        """項目を1行で表す要素名（優先順）。"""
        p_entry = self.entries.get(x_item, ItemEntry())
        p_concepts = tuple(p_entry.concepts.get(x_standard, ()))
        if x_consolidated:
            return p_concepts
        return p_concepts + tuple(p_entry.single.get(x_standard, ()))

    def parts(self, x_item: str, x_standard: str | None) -> tuple[tuple[str, ...], ...]:
        """項目の足す行。行ごとの要素名（優先順）。"""
        p_entry = self.entries.get(x_item, ItemEntry())
        return tuple(tuple(slot) for slot in p_entry.parts.get(x_standard, ()))

    def allConcepts(self) -> set[str]:
        """対応表に出てくる要素名のすべて。"""
        p_concepts = set()
        for entry in self.entries.values():
            p_concepts |= entryConcepts(entry)
        return p_concepts

    def companyConcepts(self) -> set[str]:
        """会社単位の記載の要素名。"""
        p_concepts = set()
        for entry in self.entries.values():
            if entry.company:
                p_concepts |= entryConcepts(entry)
        return p_concepts


def entryConcepts(x_entry: ItemEntry) -> set[str]:
    p_lists = [*x_entry.concepts.values(), *x_entry.single.values()]
    for slots in x_entry.parts.values():
        p_lists.extend(slots)
    return {concept for concepts in p_lists for concept in concepts}


def load_item_map(x_path: Path) -> ItemMap:
    """対応表を読む。45項目にない名前があれば UnknownItem。"""
    with x_path.open("rb") as p_file:
        p_tables = tomllib.load(p_file)["items"]
    p_unknown = sorted(set(p_tables) - set(ITEMS))
    if p_unknown:
        raise UnknownItem(f"知らない項目名: {', '.join(p_unknown)}")
    return ItemMap({name: ItemEntry(**table) for name, table in p_tables.items()})
