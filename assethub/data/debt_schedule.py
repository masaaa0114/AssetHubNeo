"""借入金等明細表の行の名前を、項目に当てる。003-SPEC-02。"""

from dataclasses import dataclass

from assethub.data.items import normalizeName


@dataclass(frozen=True)
class ScheduleLine:
    """明細表の1行が当たる先。"""

    # 002 の項目名か、合計の行の "total"。
    item: str
    # リース債務だけ。"current"（1年内）、"noncurrent"（1年超）、"all"（全額）。
    term: str | None = None


def classify(x_rowName: str) -> ScheduleLine | None:
    """行の名前が当たる項目。どれにも当たらなければ None。

    調べる順に意味がある（コマーシャル・ペーパー、リース、借入金、合計）。
    """
    p_name = normalizeName(x_rowName)
    if "コマーシャル・ペーパー" in p_name:
        return ScheduleLine("commercial_papers")
    if "リース債務" in p_name or "リース負債" in p_name:
        return ScheduleLine("lease_obligations", leaseTerm(p_name))
    if p_name.startswith(
        ("1年以内に返済予定の長期借入金", "1年内返済予定の長期借入金")
    ):
        return ScheduleLine("current_portion_of_long_term_borrowings")
    if p_name.startswith("長期借入金"):
        return ScheduleLine("long_term_borrowings")
    if p_name == "短期借入金":
        return ScheduleLine("short_term_borrowings")
    if p_name in ("合計", "計"):
        return ScheduleLine("total")
    return None


def leaseTerm(x_name: str) -> str:
    """整えた名前から、リース債務の区分を決める。"""
    # 「1年以内に返済予定のものを除く」は、1年超の分。
    if "除" in x_name:
        return "noncurrent"
    if x_name.startswith(("1年以内", "1年内")):
        return "current"
    return "all"
