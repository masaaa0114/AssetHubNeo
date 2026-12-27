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


def extractNumbers(x_facts):
    p_filing, p_zip = judge_builders.buildNumberFiling(x_facts)
    return extraction.extractParts(p_filing, p_zip)


def buildPay(x_category, x_amount, x_people, x_rowName, **x_options):
    return judge_builders.buildPayFacts(
        x_category, x_amount, x_people, x_rowName, **x_options
    )


def officer(x_shares, x_person=None):
    return judge_builders.buildHolding(
        judge_builders.OFFICER_HOLDING, x_shares, x_person
    )


def executive(x_shares, x_person=None):
    return judge_builders.buildHolding(
        judge_builders.EXECUTIVE_HOLDING, x_shares, x_person
    )


def holding(x_group, x_total, x_peopleTotal, x_peopleCount):
    return {
        "group": x_group,
        "total": x_total,
        "people_total": x_peopleTotal,
        "people_count": x_peopleCount,
    }


def test_005_AC_31_01_pay_by_category_keeps_the_row_names_without_adding():
    p_result = extractNumbers(
        [
            *buildPay("Directors", 1, 1, "取締役", x_year="Prior1Year"),
            *buildPay("Directors", 317_000_000, 6, "取締役（社外取締役を除く）"),
            *buildPay("OutsideDirectorsAndOtherOfficers", 95_000_000, 10, "社外役員"),
            *buildPay("OutsideDirectors", 61_000_000, 5, "うち社外取締役"),
        ]
    )["役員報酬の数字"]

    assert p_result.status == "値あり"
    assert p_result.content == {
        "rows": [
            {
                "category": "取締役（社外取締役を除く）",
                "amount": "317000000",
                "people": "6",
            },
            {"category": "社外役員", "amount": "95000000", "people": "10"},
            {"category": "うち社外取締役", "amount": "61000000", "people": "5"},
        ]
    }


def test_005_AC_31_01_holdings_are_the_document_total_beside_the_people():
    p_proposal = judge_builders.buildHolding(
        f"{judge_builders.OFFICER_HOLDING}Proposal", 999
    )
    p_proposalPerson = judge_builders.buildHolding(
        f"{judge_builders.OFFICER_HOLDING}Proposal", 999, "Carol"
    )

    p_result = extractNumbers(
        [
            p_proposal,
            officer(80_000, "Alice"),
            officer(100, "Bob"),
            officer(None, "Carol"),
            officer(801),
            p_proposalPerson,
            executive(500, "Alice"),
            executive(900),
        ]
    )["役員の持株数"]

    assert p_result.status == "値あり"
    assert p_result.content == {
        "rows": [
            holding("役員", "801", "80100", "3"),
            holding("執行役", "900", "500", "1"),
        ]
    }


def test_005_AC_31_01_major_shareholders_are_no1_to_no10_in_rank_order():
    p_facts = []
    for rank in (10, 2, 11, 1, 3, 4, 5, 6, 7, 8, 9):
        p_facts.extend(
            judge_builders.buildHolderFacts(rank, f"架空株主{rank}", f"0.{rank:04}")
        )
    p_facts.append(
        judge_builders.buildNumberFact(
            judge_builders.HOLDER_RATIO, "0.5000", "CurrentYearInstant"
        )
    )

    p_result = extractNumbers(p_facts)["大株主の数字"]

    assert p_result.status == "値あり"
    assert p_result.content == {
        "rows": [
            {"name": f"架空株主{rank}", "ratio": f"0.{rank:04}"}
            for rank in range(1, 11)
        ]
    }


def test_005_AC_31_01_major_shareholders_of_a_later_record_date_are_taken():
    p_facts = judge_builders.buildHolderFacts(
        1, "A&B <架空>", "0.1234", x_period="FilingDateInstant"
    )

    p_result = extractNumbers(p_facts)["大株主の数字"]

    assert p_result.content == {"rows": [{"name": "A&B <架空>", "ratio": "0.1234"}]}


@pytest.mark.parametrize("x_part", ["役員報酬の数字", "役員の持株数", "大株主の数字"])
def test_005_AC_31_02_document_without_the_numbers_is_unavailable(x_part):
    p_parts = extractSections(judge_builders.buildTextSections())

    assert set(p_parts) == set(extraction.PARTS)
    assertUnavailable(p_parts[x_part])
    assert p_parts["役員の報酬"].status == "値あり"


def test_005_AC_31_02_missing_values_are_null_not_zero():
    p_parts = extractNumbers(
        [
            *buildPay("Directors", None, 3, "取締役"),
            buildPay("ExecutiveOfficers", 5, 1, "執行役")[0],
            officer(None),
            *judge_builders.buildHolderFacts(1, "架空株主", None),
        ]
    )

    assert p_parts["役員報酬の数字"].content == {
        "rows": [
            {"category": "取締役", "amount": None, "people": "3"},
            {"category": "執行役", "amount": "5", "people": None},
        ]
    }
    assert p_parts["役員の持株数"].content == {
        "rows": [holding("役員", None, None, None)]
    }
    assert p_parts["大株主の数字"].content == {
        "rows": [{"name": "架空株主", "ratio": None}]
    }


@pytest.mark.parametrize(
    "x_people, x_count",
    [([officer(None, "Alice")], "1"), ([officer("1,000", "Alice")], "1")],
    ids=["all_dash", "unreadable"],
)
def test_005_SPEC_07_people_total_is_not_made_without_readable_values(
    x_people, x_count
):
    p_result = extractNumbers([officer(700), *x_people])["役員の持株数"]

    assert p_result.content == {"rows": [holding("役員", "700", None, x_count)]}


def test_005_SPEC_07_document_total_is_not_made_from_the_people():
    p_result = extractNumbers([officer(300, "Alice")])["役員の持株数"]

    assert p_result.content == {"rows": [holding("役員", None, "300", "1")]}


def test_005_SPEC_07_pay_category_without_a_row_name_is_not_guessed():
    p_result = extractNumbers(buildPay("Directors", 5, 1, None))["役員報酬の数字"]

    assertUnavailable(p_result)
    assert "区分の名前" in p_result.reason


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
