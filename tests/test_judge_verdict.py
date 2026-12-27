"""005: 会社の区分。

B-310 の結果、打診買い価格、株価は、計算した結果を差し替えて前提を作る。
"""

from dataclasses import replace
from decimal import Decimal

import pytest

from assethub.evaluate import figures, judging, markdown
from assethub.judge import qualitative, verdict
from tests.judge_builders import buildAssessment, buildEvaluation, buildJudgeRules

# 打診買い価格を出せるだけの項目がそろう年度。
PRICE_YEARS = (2021, 2022, 2023, 2024, 2025)


def buildPriceYears(x_without=()):
    """{年度: 項目}。x_without の項目は、直近の年にない。"""
    p_years = {
        year: {
            "net_income": 100,
            "equity": 1000,
            "cash_and_deposits": 3000,
            "securities": 0,
            "short_term_borrowings": 0,
            "commercial_papers": 0,
            "current_portion_of_long_term_borrowings": 0,
            "long_term_borrowings": 0,
            "bonds": 0,
            "lease_obligations": 0,
            "shares_issued": 100,
            "treasury_share_count": 0,
            "dividends_paid": 10,
        }
        for year in PRICE_YEARS
    }
    for name in x_without:
        del p_years[PRICE_YEARS[-1]][name]
    return p_years


def buildCase(
    x_dir, x_total=judging.MET, x_tentative="1000", x_close="900", x_years=None
):
    """B-310 の結果、打診買い価格、株価を指定した Evaluation。

    x_total と x_tentative が None なら、計算した結果のままにする。
    """
    p_years = buildPriceYears() if x_years is None else x_years
    p_evaluation, _ = buildEvaluation(x_dir / "data", p_years)
    p_price = replace(p_evaluation.saved.latestPrice, close=Decimal(x_close))
    p_evaluation = replace(
        p_evaluation, saved=replace(p_evaluation.saved, latestPrice=p_price)
    )
    if x_total is not None:
        p_total = replace(p_evaluation.total, status=x_total)
        p_evaluation = replace(p_evaluation, total=p_total)
    if x_tentative is not None:
        p_tentative = figures.Figure(Decimal(x_tentative), figures.HAS_VALUE)
        p_valuation = replace(p_evaluation.valuation, tentative=p_tentative)
        p_evaluation = replace(p_evaluation, valuation=p_valuation)
    return p_evaluation


def buildSavedAssessment(x_rating, x_isConfirmed=True):
    """5段階評価が x_rating の定性評価。確定していなければ下書きだけ。"""
    p_content = {**buildAssessment(), "rating": x_rating}
    return qualitative.Assessment(
        code="1001",
        name="架空商事",
        status="confirmed" if x_isConfirmed else "draft",
        updatedAt="",
        confirmedAt="",
        confirmedPeriodEnd="",
        draft=p_content,
        confirmed=p_content if x_isConfirmed else None,
    )


def decide(x_dir, x_evaluation, x_assessment, x_changes=None, x_hasComparison=True):
    p_judgeRules = buildJudgeRules(x_dir / "judge-context", x_changes, x_hasComparison)
    return verdict.decideVerdict(x_evaluation, x_assessment, p_judgeRules)


def formatPrice(x_figure):
    return markdown.formatFigure(x_figure, figures.VALUE_PER_SHARE)


@pytest.mark.parametrize("x_rating", ["S", "A"])
def test_005_AC_20_01_a_price_below_the_tentative_price_is_a_target(tmp_path, x_rating):
    p_verdict = decide(tmp_path, buildCase(tmp_path), buildSavedAssessment(x_rating))

    assert p_verdict.kind == "投資対象"
    assert p_verdict.rating == x_rating
    assert p_verdict.treatedAs is None
    assert p_verdict.targetPrice is None
    assert p_verdict.provisional is None
    assert f"5段階評価：{x_rating}" in p_verdict.reason


def test_005_AC_20_02_a_price_equal_to_the_tentative_price_is_a_target(tmp_path):
    p_evaluation = buildCase(tmp_path, x_close="1000")

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("A"))

    assert p_verdict.kind == "投資対象"


def test_005_AC_20_02_one_yen_above_the_tentative_price_waits(tmp_path):
    p_evaluation = buildCase(tmp_path, x_close="1001")

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("A"))

    assert p_verdict.kind == "価格待ち"
    assert formatPrice(p_verdict.targetPrice) == "1,000円"


@pytest.mark.parametrize(
    ("x_close", "x_kind"), [("1000.5", "投資対象"), ("1001", "価格待ち")]
)
def test_005_SPEC_19_the_price_is_compared_before_rounding_down(
    tmp_path, x_close, x_kind
):
    p_evaluation = buildCase(tmp_path, x_tentative="1000.5", x_close=x_close)

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("S"))

    assert p_verdict.kind == x_kind
    if x_kind == "価格待ち":
        assert formatPrice(p_verdict.targetPrice) == "1,000円"


def test_005_AC_20_03_without_a_price_the_missing_item_and_year_are_shown(tmp_path):
    p_evaluation = buildCase(
        tmp_path,
        x_tentative=None,
        x_years=buildPriceYears(x_without=("cash_and_deposits",)),
    )

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("S"))

    assert p_verdict.kind == "判定できない"
    assert p_verdict.targetPrice is None
    assert "打診買い価格：データ不足" in p_verdict.reason
    assert "現金及び預金 2025年度" in p_verdict.reason


def test_005_SPEC_19_an_unreadable_price_rule_is_named(tmp_path):
    p_evaluation = buildCase(tmp_path, x_tentative=None)
    p_unreadable = "ルールを読み取れない（context/rules-params.yaml、B-501）"
    p_figure = figures.Figure(None, figures.UNREADABLE_RULE, p_unreadable)
    p_valuation = replace(p_evaluation.valuation, tentative=p_figure)
    p_evaluation = replace(p_evaluation, valuation=p_valuation)

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("A"))

    assert p_verdict.kind == "判定できない"
    assert p_verdict.reason == f"打診買い価格：{p_unreadable}"


@pytest.mark.parametrize("x_rating", ["B", "C", "D"])
def test_005_AC_20_04_a_rating_of_B_or_lower_is_rejected_even_if_cheap(
    tmp_path, x_rating
):
    p_verdict = decide(tmp_path, buildCase(tmp_path), buildSavedAssessment(x_rating))

    assert p_verdict.kind == "見送り"
    assert p_verdict.treatedAs is None
    assert f"5段階評価：{x_rating}" in p_verdict.reason


@pytest.mark.parametrize("x_rating", ["S", "A"])
def test_005_AC_30_01_without_B_310_a_high_rating_is_treated_as_B(tmp_path, x_rating):
    p_assessment = buildSavedAssessment(x_rating)

    p_verdict = decide(
        tmp_path, buildCase(tmp_path, x_total=judging.NOT_MET), p_assessment
    )

    assert p_verdict.kind == "見送り"
    assert (p_verdict.rating, p_verdict.treatedAs) == (x_rating, "B")
    assert "B として扱う" in p_verdict.reason
    assert "B-310：満たさない" in p_verdict.reason
    assert p_assessment.confirmed["rating"] == x_rating


def test_005_AC_30_02_with_B_310_the_rating_stays(tmp_path):
    p_verdict = decide(tmp_path, buildCase(tmp_path), buildSavedAssessment("A"))

    assert p_verdict.kind == "投資対象"
    assert (p_verdict.rating, p_verdict.treatedAs) == ("A", None)


@pytest.mark.parametrize(
    "x_total", [judging.NOT_MET, judging.UNDETERMINABLE, figures.EXCLUDED]
)
def test_005_AC_30_03_a_B_is_rejected_whatever_B_310_says(tmp_path, x_total):
    p_evaluation = buildCase(tmp_path, x_total=x_total)

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("B"))

    assert p_verdict.kind == "見送り"
    assert p_verdict.treatedAs is None


def test_005_AC_30_04_an_undeterminable_B_310_shows_what_is_missing(tmp_path):
    # 1年度分しかないので、28項目の多くが判定できない。
    p_evaluation = buildCase(
        tmp_path, x_total=None, x_years={2025: {"net_income": 100}}
    )

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("S"))

    assert p_evaluation.total.status == judging.UNDETERMINABLE
    assert p_verdict.kind == "判定できない"
    assert p_verdict.treatedAs is None
    assert "B-310：判定できない" in p_verdict.reason
    assert "BS-12 利益剰余金の推移：データ不足" in p_verdict.reason
    assert "利益剰余金 2025年度" in p_verdict.reason
    # 判定しない項目は、足りないものに入れない。
    assert "BS-4" not in p_verdict.reason


def test_005_SPEC_19_an_excluded_sector_cannot_be_judged(tmp_path):
    p_evaluation, _ = buildEvaluation(
        tmp_path / "data", buildPriceYears(), x_sector="銀行業"
    )

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("A"))

    assert p_verdict.kind == "判定できない"
    assert p_verdict.reason == "B-310：対象外（対象外の業種）"


def test_005_SPEC_19_an_unreadable_B_310_is_named(tmp_path):
    p_evaluation, _ = buildEvaluation(
        tmp_path / "data", buildPriceYears(), x_ruleChanges={"B-310": "{}"}
    )

    p_verdict = decide(tmp_path, p_evaluation, buildSavedAssessment("A"))

    assert p_verdict.kind == "判定できない"
    assert p_verdict.reason == (
        "B-310：ルールを読み取れない（context/rules-params.yaml、B-310）"
    )


def test_005_SPEC_19_a_rating_in_neither_list_cannot_be_judged(tmp_path):
    p_changes = {"C-203": "{grades: [C, D]}"}

    p_verdict = decide(
        tmp_path, buildCase(tmp_path), buildSavedAssessment("B"), p_changes
    )

    assert p_verdict.kind == "判定できない"
    assert "C-201" in p_verdict.reason
    assert "C-203" in p_verdict.reason


@pytest.mark.parametrize("x_rating", ["S", "A"])
def test_005_AC_21_02_an_unconfirmed_draft_gives_no_kind_from_its_rating(
    tmp_path, x_rating
):
    p_assessment = buildSavedAssessment(x_rating, x_isConfirmed=False)

    p_verdict = decide(tmp_path, buildCase(tmp_path), p_assessment)

    assert p_verdict.kind == "判定できない"
    assert p_verdict.reason == "確定待ち"
    assert p_verdict.rating is None
    assert p_verdict.targetPrice is None


def test_005_SPEC_20_without_a_confirmation_the_provisional_result_is_shown(tmp_path):
    p_evaluation = buildCase(tmp_path, x_total=judging.NOT_MET)

    p_verdict = decide(tmp_path, p_evaluation, None)

    assert (p_verdict.kind, p_verdict.reason) == ("判定できない", "確定待ち")
    assert p_verdict.provisional.total == judging.NOT_MET
    assert p_verdict.provisional.zone == p_evaluation.valuation.zone
    assert p_verdict.provisional.zoneReason == ""


def test_005_SPEC_20_an_unavailable_provisional_result_shows_why(tmp_path):
    p_evaluation = buildCase(
        tmp_path,
        x_total=None,
        x_tentative=None,
        x_years={2025: {"net_income": 100}},
    )

    p_provisional = decide(tmp_path, p_evaluation, None).provisional

    assert p_provisional.total == judging.UNDETERMINABLE
    assert "利益剰余金 2025年度" in p_provisional.totalReason
    assert p_provisional.zone == figures.MISSING
    assert "データ不足" in p_provisional.zoneReason
    assert "2025年度" in p_provisional.zoneReason


@pytest.mark.parametrize("x_ruleId", ["C-201", "C-203"])
@pytest.mark.parametrize("x_isConfirmed", [True, False])
def test_005_SPEC_19_without_a_verdict_rule_there_is_no_kind(
    tmp_path, x_ruleId, x_isConfirmed
):
    p_assessment = buildSavedAssessment("A", x_isConfirmed)

    p_verdict = decide(tmp_path, buildCase(tmp_path), p_assessment, {x_ruleId: None})

    assert p_verdict.kind is None
    assert p_verdict.reason == (
        f"ルールを読み取れない（context/rules-params.yaml、{x_ruleId}）"
    )


def test_005_SPEC_19_without_the_comparison_document_there_is_no_kind(tmp_path):
    p_verdict = decide(
        tmp_path,
        buildCase(tmp_path),
        buildSavedAssessment("A"),
        x_hasComparison=False,
    )

    assert p_verdict.kind is None
    assert p_verdict.reason == (
        "ルールを読み取れない（context/rules-comparison.md、全部）"
    )
