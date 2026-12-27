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


# 事業のメンバー。会社独自のものは接頭辞が会社のもの、標準のものは jpcrp_cor。
def buildCompanyMember(x_name):
    return f"{builders.COMPANY_PREFIX}:{x_name}ReportableSegmentMember"


OTHER_MEMBER = (
    "jpcrp_cor:OperatingSegmentsNotIncludedInReportableSegmentsAndOtherRevenue"
    "GeneratingBusinessActivitiesMember"
)
SEGMENT_AXIS = "jpcrp_cor:OperatingSegmentsAxis"
SALES = "jpcrp_cor:RevenuesFromExternalCustomers"


def buildSegmentFact(
    x_concept,
    x_value,
    x_member=None,
    x_rowName=None,
    x_year="CurrentYear",
    x_extraMember=None,
):
    """期間の値1件。x_value が None なら「－」。x_rowName は本文の表の行の名前。"""
    return {
        "concept": x_concept,
        "value": x_value,
        "member": x_member,
        "rowName": x_rowName,
        "year": x_year,
        "extraMember": x_extraMember,
    }


def buildSegmentFiling(x_facts, x_labels=None):
    """事業の区分を持つ書類。(読み取った書類, ZIP) を返す。

    x_labels は {メンバー: 日本語の名前}。
    """
    p_contexts = {}
    p_values = []
    p_rows = []
    for number, fact in enumerate(x_facts):
        p_contextId = f"c{number}"
        p_contexts[p_contextId] = fact
        p_concept = fact["concept"]
        p_unit = "" if "Description" in p_concept else ' unitRef="JPY" decimals="-6"'
        p_body = (
            ' xsi:nil="true"/>'
            if fact["value"] is None
            else f">{fact['value']}</{p_concept}>"
        )
        p_values.append(
            f'<{p_concept} contextRef="{p_contextId}"{p_unit}{p_body}',
        )
        if fact["rowName"] is not None:
            p_mark = builders.buildInlineValue(p_concept, p_contextId)
            p_rows.append(f"<tr><td>{fact['rowName']}</td><td>{p_mark}</td></tr>")
    p_name = f"{builders.PUBLIC_DOC}{builders.XBRL_NAME}.xbrl"
    p_zip = builders.buildXbrlZip(
        [],
        x_labels=x_labels,
        x_bodies=[f"<table>{''.join(p_rows)}</table>"],
        x_extraFiles={p_name: buildSegmentInstance(p_contexts, p_values)},
    )
    return xbrl.read_filing(p_zip), p_zip


def buildSegmentInstance(x_contexts, x_values):
    p_namespaces = " ".join(
        f'xmlns:{prefix}="{uri}"' for prefix, uri in builders.XBRL_NAMESPACES.items()
    )
    p_periods = {
        year: builders.XBRL_PERIODS[f"{year}Duration"]
        for year in ("CurrentYear", "Prior1Year")
    }
    p_parts = [
        buildContextXml(p_id, p_periods[fact["year"]], fact)
        for p_id, fact in x_contexts.items()
    ]
    p_parts.append(buildContextXml("CurrentYearDuration", p_periods["CurrentYear"]))
    p_parts.append(
        '<xbrli:unit id="JPY"><xbrli:measure>iso4217:JPY</xbrli:measure></xbrli:unit>'
    )
    p_parts.extend(
        f'<jpdei_cor:{p_name} contextRef="CurrentYearDuration">{p_value}'
        f"</jpdei_cor:{p_name}>"
        for p_name, p_value in (
            ("AccountingStandardsDEI", "Japan GAAP"),
            ("WhetherConsolidatedFinancialStatementsArePreparedDEI", "true"),
        )
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" '
        'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f"{p_namespaces}>{''.join(p_parts)}{''.join(x_values)}</xbrli:xbrl>"
    )


def buildContextXml(x_contextId, x_period, x_fact=None):
    p_members = []
    if x_fact is not None and x_fact["member"] is not None:
        p_members.append((SEGMENT_AXIS, x_fact["member"]))
        if x_fact["extraMember"] is not None:
            p_members.append(x_fact["extraMember"])
    p_scenario = "".join(
        f'<xbrldi:explicitMember dimension="{p_axis}">{p_member}'
        "</xbrldi:explicitMember>"
        for p_axis, p_member in p_members
    )
    if p_scenario:
        p_scenario = f"<xbrli:scenario>{p_scenario}</xbrli:scenario>"
    return (
        f'<xbrli:context id="{x_contextId}"><xbrli:entity>'
        '<xbrli:identifier scheme="http://disclosure.edinet-fsa.go.jp">'
        "E99999-000</xbrli:identifier></xbrli:entity><xbrli:period>"
        f"<xbrli:startDate>{x_period[0]}</xbrli:startDate>"
        f"<xbrli:endDate>{x_period[1]}</xbrli:endDate>"
        f"</xbrli:period>{p_scenario}</xbrli:context>"
    )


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
