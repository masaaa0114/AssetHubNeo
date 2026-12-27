"""005: 書類からの文章の取り出し（005-SPEC-05、plan §1.3）。"""

import pytest

from assethub.judge import extraction
from tests import judge_builders


def extractSections(x_sections):
    p_filing, p_zip = judge_builders.buildTextFiling(x_sections)
    return extraction.extractParts(p_filing, p_zip)


def extractBusiness(x_html):
    return extractSections({"事業の内容": x_html})["事業の内容"].content


def assertUnavailable(x_result):
    assert x_result.status == "取り出せない"
    assert "書類から取り出せない" in x_result.reason
    assert x_result.content is None


ALPHA = judge_builders.buildCompanyMember("Alpha")
BETA = judge_builders.buildCompanyMember("Beta")
LABELS = {ALPHA: "甲事業", BETA: "乙事業"}
PROFIT = "jppfs_cor:OperatingIncome"
ROW = "セグメント利益又は損失（△）"
SINGLE = "jpcrp_cor:DescriptionOfFactThatCompanysBusinessComprisesSingleSegment"
SINGLE_IFRS = (
    "jpigp_cor:DescriptionOfFactThatCompanysBusinessComprisesSingleSegmentIFRS"
)


def sales(x_member, x_value, **x_options):
    return judge_builders.buildSegmentFact(
        judge_builders.SALES, x_value, x_member, **x_options
    )


def profit(x_member, x_value, x_rowName=ROW, **x_options):
    return judge_builders.buildSegmentFact(
        PROFIT, x_value, x_member, x_rowName, **x_options
    )


def extractSegments(x_facts, x_labels=LABELS):
    p_filing, p_zip = judge_builders.buildSegmentFiling(x_facts, x_labels)
    return extraction.extractParts(p_filing, p_zip)["事業ごとの業績"]


def segment(x_name, x_sales, x_profit, x_profitName=ROW):
    return {
        "name": x_name,
        "sales": x_sales,
        "profit": x_profit,
        "profit_name": x_profitName,
    }


def test_005_AC_05_01_takes_current_sales_and_profit_of_each_business():
    p_result = extractSegments(
        [
            sales(ALPHA, 1, x_year="Prior1Year"),
            profit(ALPHA, 2, x_year="Prior1Year"),
            sales(ALPHA, 60_000_000_000),
            sales(BETA, 40_000_000_000),
            profit(ALPHA, 6_000_000_000),
            profit(BETA, -500_000_000),
        ]
    )

    assert p_result.status == "値あり"
    assert p_result.content == {
        "single": False,
        "segments": [
            segment("甲事業", "60000000000", "6000000000"),
            segment("乙事業", "40000000000", "-500000000"),
        ],
    }


@pytest.mark.parametrize(
    "x_betaProfit, x_profitName",
    [([], None), ([profit(BETA, None)], ROW)],
    ids=["no_fact", "nil"],
)
def test_005_AC_05_02_missing_profit_is_null_not_zero(x_betaProfit, x_profitName):
    p_result = extractSegments(
        [sales(ALPHA, 600), sales(BETA, 0), profit(ALPHA, 0), *x_betaProfit]
    )

    assert p_result.content["segments"] == [
        segment("甲事業", "600", "0"),
        segment("乙事業", "0", None, x_profitName),
    ]


@pytest.mark.parametrize("x_concept", [SINGLE, SINGLE_IFRS])
def test_005_AC_05_03_single_segment_company_is_not_a_failure(x_concept):
    p_fact = judge_builders.buildSegmentFact(x_concept, "単一セグメントです。")

    p_result = extractSegments([p_fact])

    assert p_result.status == "値あり"
    assert p_result.content == {"single": True, "segments": []}


@pytest.mark.parametrize(
    "x_facts",
    [
        [],
        [judge_builders.buildSegmentFact(SINGLE, "単一。", x_year="Prior1Year")],
    ],
    ids=["nothing", "prior_year_only"],
)
def test_005_AC_05_03_no_business_and_no_single_fact_is_not_enough_data(x_facts):
    p_result = extractSegments(x_facts)

    assertUnavailable(p_result)
    assert "データ不足" in p_result.reason


@pytest.mark.parametrize(
    "x_concept",
    [
        "jpcrp_cor:RevenuesFromExternalCustomers",
        "jpigp_cor:SalesToExternalCustomersIFRS",
        "jpigp_cor:RevenueFromExternalCustomersIFRS",
    ],
)
def test_005_AC_05_04_external_sales_with_other_and_without_adjustments(x_concept):
    p_other = judge_builders.OTHER_MEMBER
    p_excluded = [
        f"jpcrp_cor:{p_name}Member"
        for p_name in (
            "ReportableSegments",
            "TotalOfReportableSegmentsAndOthers",
            "ReconcilingItems",
            "UnallocatedAmountsAndElimination",
            "CorporateShared",
        )
    ]
    p_facts = [
        judge_builders.buildSegmentFact("jpcrp_cor:NetSalesAll", 999, ALPHA),
        judge_builders.buildSegmentFact(x_concept, 600, ALPHA),
        judge_builders.buildSegmentFact(x_concept, 400, p_other),
        *(judge_builders.buildSegmentFact(x_concept, 1000, m) for m in p_excluded),
        profit(ALPHA, 60),
        profit(p_other, 4),
        *(profit(m, 5) for m in p_excluded),
    ]

    p_result = extractSegments(p_facts)

    assert p_result.content["segments"] == [
        segment("甲事業", "600", "60"),
        segment("その他", "400", "4"),
    ]


@pytest.mark.parametrize(
    "x_rowName", ["セグメント利益", "セグメント損失（△）", "セグメント損益（注）"]
)
def test_005_AC_05_01_profit_name_is_the_row_name(x_rowName):
    p_facts = [
        sales(ALPHA, 100),
        judge_builders.buildSegmentFact(
            "jppfs_cor:OrdinaryIncome", 7, ALPHA, "経常利益"
        ),
        judge_builders.buildSegmentFact(
            "jppfs_cor:IncomeBeforeIncomeTaxes", 9, ALPHA, x_rowName
        ),
    ]

    p_result = extractSegments(p_facts)

    assert p_result.content["segments"] == [segment("甲事業", "100", "9", x_rowName)]


def test_005_AC_05_04_values_with_another_axis_are_not_used():
    p_extra = ("jpcrp_cor:SequentialNumbersAxis", "jpcrp_cor:Row1Member")

    p_result = extractSegments(
        [sales(ALPHA, 1, x_extraMember=p_extra), sales(ALPHA, 600)]
    )

    assert p_result.content["segments"] == [segment("甲事業", "600", None, None)]


@pytest.mark.parametrize(
    "x_facts",
    [
        [profit(ALPHA, 5), profit(judge_builders.OTHER_MEMBER, 1)],
        [sales(ALPHA, None), profit(ALPHA, 5)],
    ],
    ids=["no_external_sales", "nil_sales"],
)
def test_005_AC_05_03_business_without_external_sales_is_not_single(x_facts):
    # 005-SPEC-06: 銀行の形。事業はあるが外部の顧客への売上高がない。
    p_result = extractSegments(x_facts)

    assertUnavailable(p_result)
    assert "データ不足" in p_result.reason


def test_005_AC_05_01_business_without_japanese_name_is_not_guessed():
    p_result = extractSegments([sales(ALPHA, 600), sales(BETA, 400)], {ALPHA: "甲"})

    assertUnavailable(p_result)
    assert "事業の名前" in p_result.reason


def test_005_AC_04_02_parts_list_has_texts_and_numbers():
    assert extraction.PARTS == (
        *judge_builders.TEXT_ELEMENTS,
        "事業ごとの業績",
        "役員報酬の数字",
        "役員の持株数",
        "大株主の数字",
    )


def test_005_AC_04_02_missing_major_shareholders_keeps_other_parts():
    p_sections = judge_builders.buildTextSections()
    del p_sections["大株主の状況"]

    p_parts = extractSections(p_sections)

    assertUnavailable(p_parts["大株主の状況"])
    for part in p_sections:
        assert p_parts[part].status == "値あり"
        assert p_parts[part].content == f"{part}の架空の文章。"


@pytest.mark.parametrize(
    "x_html",
    ["", "<div>\n<p>\n<span> </span>\n</p>\n<p>\u3000&#160;</p>\n</div>"],
)
def test_005_AC_04_02_blank_part_is_not_saved_as_empty_text(x_html):
    p_sections = judge_builders.buildTextSections()
    p_sections["大株主の状況"] = x_html

    assertUnavailable(extractSections(p_sections)["大株主の状況"])


@pytest.mark.parametrize("x_missing", ["役員の状況", "役員の報酬"])
def test_005_AC_04_02_officers_and_pay_are_taken_separately(x_missing):
    p_sections = judge_builders.buildTextSections()
    del p_sections[x_missing]

    p_parts = extractSections(p_sections)

    assertUnavailable(p_parts[x_missing])
    p_other = "役員の報酬" if x_missing == "役員の状況" else "役員の状況"
    assert p_parts[p_other].content == f"{p_other}の架空の文章。"


def test_005_AC_04_02_paragraphs_and_table_rows_become_lines():
    p_html = """<h3>３【事業の内容】</h3>
<div>
<p>
<span>\u3000当社は、</span>
<span>A＆amp;B社と &lt;架空&gt; の事業を行う。</span>
</p>
<p><span> </span></p>
<p>一行目<br/>二行目</p>
<table>
<colgroup><col/><col/><col/></colgroup>
<tbody>
<tr>
<td><p>区分</p></td>
<td><p>所有株式数</p><p>(千株)</p></td>
<td><p>増減</p></td>
</tr>
<tr>
<td><p>甲</p></td>
<td><p> </p></td>
<td><p>△1,234</p></td>
</tr>
<tr><td><p> </p></td><td/><td/></tr>
<tr><td colspan="3"><p>合計の注記</p></td></tr>
</tbody>
</table>
<p>表の後の文。</p>
</div>"""

    assert extractBusiness(p_html).split("\n") == [
        "３【事業の内容】",
        "\u3000当社は、A＆amp;B社と <架空> の事業を行う。",
        "一行目",
        "二行目",
        "区分|所有株式数 (千株)|増減",
        "甲||△1,234",
        "合計の注記|",
        "表の後の文。",
    ]


def test_005_AC_04_02_table_inside_a_cell_stays_in_its_row():
    p_html = """<table>
<tr>
<td><p>取締役</p></td>
<td>
<table>
<tr><td><p>2000年4月</p></td><td><p>当社入社</p></td></tr>
<tr><td><p>2020年6月</p></td><td><p>当社取締役</p></td></tr>
</table>
</td>
<td><p>10</p></td>
</tr>
</table>"""

    assert extractBusiness(p_html) == (
        "取締役|2000年4月 当社入社 2020年6月 当社取締役|10"
    )


def test_005_AC_04_02_table_used_as_a_frame_keeps_inner_rows():
    p_html = """<table>
<tr>
<td><p> </p></td>
<td>
<p>内訳は次のとおり。</p>
<table>
<tr><td><p>区分</p></td><td><p>人数</p></td></tr>
<tr><td><p>監査役</p></td><td><p>3</p></td></tr>
</table>
</td>
</tr>
</table>"""

    assert extractBusiness(p_html).split("\n") == [
        "内訳は次のとおり。",
        "区分|人数",
        "監査役|3",
    ]
