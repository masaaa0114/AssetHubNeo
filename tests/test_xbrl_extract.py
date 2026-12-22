"""XBRL の ZIP の読み取り（002-SPEC-07・09・15）。"""

from datetime import date
from decimal import Decimal

import pytest

from assethub.data import xbrl
from tests import builders

CONSOLIDATED_AXIS = "jppfs_cor:ConsolidatedOrNonConsolidatedAxis"
SINGLE = ((CONSOLIDATED_AXIS, "jppfs_cor:NonConsolidatedMember"),)
CURRENT_END = xbrl.Context(None, date(2026, 3, 31), ())
PRIOR_END = xbrl.Context(None, date(2025, 3, 31), ())
CURRENT_SINGLE_END = xbrl.Context(None, date(2026, 3, 31), SINGLE)
CURRENT_YEAR = xbrl.Context(date(2025, 4, 1), date(2026, 3, 31), ())
BALANCE_ROLE = "http://disclosure.edinet-fsa.go.jp/role/jppfs/"


def readFacts(*x_facts, **x_options):
    return xbrl.read_filing(builders.buildXbrlZip(list(x_facts), **x_options))


def factOf(x_filing, x_concept, x_context=CURRENT_END):
    p_found = [
        fact
        for fact in x_filing.facts
        if fact.concept == x_concept and fact.context == x_context
    ]
    assert len(p_found) == 1
    return p_found[0]


def test_002_AC_08_02_keeps_unreadable_amount_as_text():
    p_filing = readFacts(
        builders.buildFact("jppfs_cor:CashAndDeposits", "該当なし"),
        builders.buildFact("jppfs_cor:Assets", "5000000"),
    )

    assert factOf(p_filing, "jppfs_cor:CashAndDeposits").value == "該当なし"
    assert factOf(p_filing, "jppfs_cor:Assets").value == 5000000


@pytest.mark.parametrize("x_text", ["1,234", "1_000", "１２３", "NaN", "1e3", "－"])
def test_002_AC_08_02_does_not_turn_other_notations_into_numbers(x_text):
    p_filing = readFacts(builders.buildFact("jppfs_cor:Assets", x_text))

    assert factOf(p_filing, "jppfs_cor:Assets").value == x_text


@pytest.mark.parametrize(
    ("x_text", "x_expected"),
    [
        ("1234000000", 1234000000),
        ("-500", -500),
        ("0", 0),
        ("123.45", Decimal("123.45")),
        ("-0.5", Decimal("-0.5")),
        ("9007199254740993", 9007199254740993),
    ],
)
def test_reads_numbers_as_int_or_decimal(x_text, x_expected):
    p_filing = readFacts(builders.buildFact("jppfs_cor:Assets", x_text))

    p_value = factOf(p_filing, "jppfs_cor:Assets").value
    assert p_value == x_expected
    assert type(p_value) is type(x_expected)


@pytest.mark.parametrize("x_value", [None, ""])
def test_keeps_empty_value_as_empty_text(x_value):
    p_filing = readFacts(builders.buildFact("jppfs_cor:Assets", x_value))

    assert factOf(p_filing, "jppfs_cor:Assets").value == ""


@pytest.mark.parametrize(
    ("x_decimals", "x_unit"),
    [
        ("-6", 1000000),
        ("-3", 1000),
        ("0", 1),
        ("2", Decimal("0.01")),
        ("INF", 1),
        (None, 1),
    ],
)
def test_takes_display_unit_from_decimals(x_decimals, x_unit):
    p_filing = readFacts(
        builders.buildFact("jppfs_cor:Assets", "1000000", x_decimals=x_decimals)
    )

    p_unit = factOf(p_filing, "jppfs_cor:Assets").unit
    assert p_unit == x_unit
    assert type(p_unit) is type(x_unit)


def test_reads_period_and_members_of_each_value():
    p_filing = readFacts(
        builders.buildFact("jppfs_cor:Assets", "3", "CurrentYearInstant"),
        builders.buildFact("jppfs_cor:Assets", "2", "Prior1YearInstant"),
        builders.buildFact(
            "jppfs_cor:Assets", "1", "CurrentYearInstant_NonConsolidatedMember"
        ),
        builders.buildFact("jppfs_cor:NetSales", "4", "CurrentYearDuration"),
    )

    assert factOf(p_filing, "jppfs_cor:Assets").value == 3
    assert factOf(p_filing, "jppfs_cor:Assets", PRIOR_END).value == 2
    assert factOf(p_filing, "jppfs_cor:Assets", CURRENT_SINGLE_END).value == 1
    assert factOf(p_filing, "jppfs_cor:NetSales", CURRENT_YEAR).value == 4


def test_reads_company_specific_concept():
    p_concept = f"{builders.COMPANY_PREFIX}:SpecialReserve"

    p_filing = readFacts(builders.buildFact(p_concept, "7"))

    assert factOf(p_filing, p_concept).value == 7


def test_reads_standard_consolidation_and_period_dates():
    p_filing = readFacts(x_standard="IFRS", x_consolidated=False)

    assert p_filing.standard == "IFRS"
    assert p_filing.consolidated is False
    assert p_filing.current == xbrl.Period(date(2025, 4, 1), date(2026, 3, 31))
    assert p_filing.prior == xbrl.Period(date(2024, 4, 1), date(2025, 3, 31))


def test_reads_calculation_sections_with_signs_for_each_role():
    p_filing = readFacts(
        x_sections={
            "rol_ConsolidatedBalanceSheet": {
                "jppfs_cor:CurrentAssets": {
                    "jppfs_cor:CashAndDeposits": "1",
                    "jppfs_cor:AllowanceForDoubtfulAccountsCA": "-1.0",
                }
            },
            "rol_BalanceSheet": {
                "jppfs_cor:CurrentAssets": {
                    f"{builders.COMPANY_PREFIX}:SpecialReserve": "1"
                }
            },
        }
    )

    assert p_filing.sections == {
        BALANCE_ROLE + "rol_ConsolidatedBalanceSheet": {
            "jppfs_cor:CurrentAssets": {
                "jppfs_cor:CashAndDeposits": 1,
                "jppfs_cor:AllowanceForDoubtfulAccountsCA": -1,
            }
        },
        BALANCE_ROLE + "rol_BalanceSheet": {
            "jppfs_cor:CurrentAssets": {f"{builders.COMPANY_PREFIX}:SpecialReserve": 1}
        },
    }


def test_takes_row_name_from_the_body_before_the_label_linkbase():
    p_filing = readFacts(
        builders.buildFact("jppfs_cor:CashAndDeposits", "1", x_name="現金及び預金"),
        builders.buildFact(
            "jppfs_cor:CashAndDeposits",
            "2",
            "CurrentYearInstant_NonConsolidatedMember",
            x_name="現金預金",
        ),
        x_labels={"jppfs_cor:CashAndDeposits": "名称リンクの名前"},
    )

    p_concept = "jppfs_cor:CashAndDeposits"
    assert p_filing.row_names[p_concept, CURRENT_END] == "現金及び預金"
    assert p_filing.row_names[p_concept, CURRENT_SINGLE_END] == "現金預金"


def test_takes_japanese_label_when_the_body_has_no_row():
    p_concept = f"{builders.COMPANY_PREFIX}:SpecialReserve"

    p_filing = readFacts(
        builders.buildFact(p_concept, "7"),
        builders.buildFact("jppfs_cor:Assets", "8"),
        x_labels={p_concept: "特別積立金"},
    )

    assert p_filing.row_names == {(p_concept, CURRENT_END): "特別積立金"}


def test_keeps_the_first_row_name_in_the_body():
    p_concept = "jppfs_cor:CashAndDeposits"
    p_value = builders.buildInlineValue(p_concept)
    p_bodies = [
        f"<table><tr><th></th><td>現金及び預金</td><td>※1 {p_value}</td></tr></table>",
        f"<table><tr><td>現金及び預金勘定</td><td>{p_value}</td></tr></table>",
    ]

    p_filing = readFacts(builders.buildFact(p_concept, "1"), x_bodies=p_bodies)

    assert p_filing.row_names[p_concept, CURRENT_END] == "現金及び預金"


def test_takes_row_name_from_the_inner_table_of_a_layout_table():
    p_concept = "jppfs_cor:Assets"
    p_value = builders.buildInlineValue(p_concept)
    p_inner = f"<table><tr><td>資産合計</td><td>{p_value}</td></tr></table>"
    p_body = f"<table><tr><td>外側の見出し</td><td>{p_inner}</td></tr></table>"

    p_filing = readFacts(builders.buildFact(p_concept, "1"), x_bodies=[p_body])

    assert p_filing.row_names[p_concept, CURRENT_END] == "資産合計"


def test_ignores_the_audit_report():
    p_audit = builders.buildXbrlZip([])

    p_filing = readFacts(
        builders.buildFact("jppfs_cor:Assets", "1"),
        x_extraFiles={"XBRL/AuditDoc/jpaud-aar-cn-001.xbrl": p_audit},
    )

    assert factOf(p_filing, "jppfs_cor:Assets").value == 1


@pytest.mark.parametrize(
    "x_content",
    [
        b"not a zip",
        builders.buildZip(),
        builders.buildXbrlZip(
            [],
            x_extraFiles={f"{builders.PUBLIC_DOC}{builders.XBRL_NAME}.xbrl": "<broken"},
        ),
        builders.buildXbrlZip(
            [], x_extraFiles={f"{builders.PUBLIC_DOC}second.xbrl": "<second/>"}
        ),
    ],
    ids=["not-zip", "no-dei", "broken-xml", "two-instances"],
)
def test_rejects_a_filing_it_cannot_read(x_content):
    with pytest.raises(xbrl.UnreadableFiling):
        xbrl.read_filing(x_content)
