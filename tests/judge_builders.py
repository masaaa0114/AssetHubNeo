"""005: 架空の保存データを一時フォルダに作る道具。"""

from datetime import date

from assethub.data import xbrl
from tests import builders, evaluate_builders

PERIOD_END = date(2026, 3, 31)
TRADE_DATE = date(2026, 12, 24)

# 文章の部分の名前と、書類の要素名（plan §1.3）。
TEXT_ELEMENTS = {
    "事業の内容": "DescriptionOfBusiness",
    "事業等のリスク": "BusinessRisks",
    "経営方針": "BusinessPolicyBusinessEnvironmentIssuesToAddressEtc",
    "経営者による分析": (
        "ManagementAnalysisOfFinancialPositionOperatingResultsAndCashFlows"
    ),
    "役員の状況": "InformationAboutOfficers",
    "役員の報酬": "RemunerationForDirectorsAndOtherOfficers",
    "大株主の状況": "MajorShareholders",
}


def buildTextSections():
    """全部の文章の部分がある、{部分の名前: HTML}。"""
    return {x_part: f"<p>{x_part}の架空の文章。</p>" for x_part in TEXT_ELEMENTS}


def buildTextFiling(x_sections):
    """{部分の名前: HTML} の書類。(読み取った書類, ZIP) を返す。"""
    p_facts = [
        builders.buildFact(
            f"jpcrp_cor:{TEXT_ELEMENTS[x_part]}TextBlock",
            x_html,
            "FilingDateInstant",
            x_unit=None,
        )
        for x_part, x_html in x_sections.items()
    ]
    p_zip = builders.buildXbrlZip(p_facts)
    return xbrl.read_filing(p_zip), p_zip


def saveSectorCompany(
    x_conn, x_code, x_name, x_sector, x_hasFinancials=True, x_hasPrices=True
):
    """一覧の1社と、指定に応じて1年度分の財務と1日分の株価を保存する。"""
    evaluate_builders.saveCompany(x_conn, x_code, x_name, x_sector)
    if x_hasFinancials:
        evaluate_builders.saveYear(x_conn, x_code, PERIOD_END)
    if x_hasPrices:
        p_price = evaluate_builders.buildPrice(TRADE_DATE)
        evaluate_builders.savePrices(x_conn, x_code, [p_price])
