"""005: 会社の区分。

B-310 の結果、打診買い価格、株価は、計算した結果を差し替えて前提を作る。
"""

from dataclasses import replace
from datetime import date
from decimal import Decimal
from types import SimpleNamespace

import pytest

from assethub.evaluate import comparison, figures, judging, markdown, rules
from assethub.judge import criteria, qualitative, signals, verdict
from tests import evaluate_builders
from tests.judge_builders import (
    TRADE_DATE,
    buildAssessment,
    buildEvaluation,
    buildJudgeRules,
)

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


def explain(x_evaluation, x_assessment, x_verdict, x_criteria=(), x_signals=()):
    return verdict.explainVerdict(
        x_evaluation, x_assessment, x_verdict, x_criteria, x_signals
    )


def buildFinding(x_ruleId, x_status, x_isDraft=False):
    return criteria.Finding(
        x_ruleId, f"{x_ruleId}の名前", x_status, f"{x_ruleId}の根拠", x_isDraft
    )


def withZone(x_evaluation, x_zone):
    p_valuation = replace(x_evaluation.valuation, zone=x_zone)
    return replace(x_evaluation, valuation=p_valuation)


def withFailedSafety(x_evaluation, x_ruleIds):
    p_total = replace(x_evaluation.total, failedSafety=x_ruleIds)
    return replace(x_evaluation, total=p_total)


def test_005_AC_19_03_unmet_criteria_and_signals_are_reasons_and_keep_the_kind(
    tmp_path,
):
    p_years = buildPriceYears()
    for p_items in p_years.values():
        p_items["operating_income"] = 100
    p_years[2023]["net_income"] = -1
    p_evaluation = buildCase(tmp_path, x_years=p_years)
    p_assessment = buildSavedAssessment("A")
    p_rules = rules.readRules(tmp_path / "data")
    p_judgeRules = buildJudgeRules(tmp_path / "judge-context")
    p_criteria = criteria.judgeCriteria(
        p_evaluation, p_assessment, p_rules, p_judgeRules
    )
    p_signals = signals.judgeSignals(p_evaluation, p_assessment, p_rules, p_judgeRules)
    p_verdict = verdict.decideVerdict(p_evaluation, p_assessment, p_judgeRules)

    p_explanation = explain(
        p_evaluation, p_assessment, p_verdict, p_criteria, p_signals
    )

    assert p_verdict.kind == "投資対象"
    p_text = "\n".join(p_explanation.reasons)
    assert (
        "買収基準 #2 安定した収益力：該当しない（5年で計算、赤字の年度：2023年度"
        in p_text
    )
    assert "決算の合図 B-707 増資と借り換え：該当（架空の根拠）" in p_text
    # 該当する基準と、該当しない合図は出さない。
    assert "#4" not in p_text
    assert "B-703" not in p_text
    assert p_explanation.caught == ()


def test_005_SPEC_23_the_reasons_are_in_the_order_of_the_spec(tmp_path):
    p_evaluation = withFailedSafety(
        buildCase(tmp_path, x_total=judging.NOT_MET, x_close="1100"), ("BS-1",)
    )
    p_evaluation = withZone(p_evaluation, "ウォッチ")
    p_assessment = buildSavedAssessment("B")
    p_assessment.confirmed["filters"]["moat"]["grade"] = "△"
    p_assessment.confirmed["filters"]["management"]["grade"] = "？"
    p_verdict = decide(tmp_path, p_evaluation, p_assessment)
    p_criteria = (
        buildFinding("#2", "該当しない"),
        buildFinding("#3", "データ不足"),
        buildFinding("#4", "該当"),
    )
    p_signals = (
        buildFinding("B-704", "該当"),
        buildFinding("B-705", "該当しない"),
        buildFinding("B-706", "該当"),
    )

    p_explanation = explain(
        p_evaluation, p_assessment, p_verdict, p_criteria, p_signals
    )

    p_label = next(
        each.label for each in p_evaluation.judgements if each.rule_id == "BS-1"
    )
    assert p_explanation.reasons == (
        "5段階評価：B",
        f"B-310：満たさない、安全の×：BS-1 {p_label}",
        "株価：1,100円、打診買い価格：1,000円",
        "フィルター②：△",
        "フィルター③：？",
        "買収基準 #2 #2の名前：該当しない（#2の根拠）",
        "決算の合図 B-704 B-704の名前：該当（B-704の根拠）",
        "決算の合図 B-706 B-706の名前：該当（B-706の根拠）",
    )
    # 価格の区分がウォッチなので、価格も引っかかった項目。
    assert p_explanation.caught == p_explanation.reasons


@pytest.mark.parametrize(
    ("x_zone", "x_isCaught"), [("見送り", True), ("買い", False), ("強い買い", False)]
)
def test_005_SPEC_23_the_price_is_caught_only_in_a_high_zone(
    tmp_path, x_zone, x_isCaught
):
    p_evaluation = withZone(buildCase(tmp_path), x_zone)
    p_assessment = buildSavedAssessment("C")
    p_verdict = decide(tmp_path, p_evaluation, p_assessment)

    p_explanation = explain(p_evaluation, p_assessment, p_verdict)

    p_price = "株価：900円、打診買い価格：1,000円"
    assert p_price in p_explanation.reasons
    assert (p_price in p_explanation.caught) is x_isCaught
    assert p_explanation.caught[0] == "5段階評価：C"


def test_005_AC_20_04_a_met_B_310_is_a_reason_but_not_caught(tmp_path):
    p_evaluation = withZone(buildCase(tmp_path), "買い")
    p_assessment = buildSavedAssessment("B")
    p_verdict = decide(tmp_path, p_evaluation, p_assessment)

    p_explanation = explain(p_evaluation, p_assessment, p_verdict)

    assert p_verdict.kind == "見送り"
    assert "B-310：満たす" in p_explanation.reasons
    assert p_explanation.caught == ("5段階評価：B",)


@pytest.mark.parametrize(
    ("x_total", "x_failedSafety"),
    [
        (judging.NOT_MET, ()),
        (judging.UNDETERMINABLE, ()),
        (judging.MET, ("BS-1",)),
    ],
)
def test_005_AC_20_04_a_B_310_with_a_problem_is_caught(
    tmp_path, x_total, x_failedSafety
):
    p_evaluation = withFailedSafety(
        buildCase(tmp_path, x_total=x_total), x_failedSafety
    )
    p_assessment = buildSavedAssessment("B")
    p_verdict = decide(tmp_path, p_evaluation, p_assessment)

    p_explanation = explain(p_evaluation, p_assessment, p_verdict)

    assert p_verdict.kind == "見送り"
    assert p_explanation.reasons[1].startswith(f"B-310：{x_total}")
    assert p_explanation.reasons[1] in p_explanation.caught


def test_005_SPEC_23_a_waiting_company_shows_the_target_price(tmp_path):
    p_evaluation = buildCase(tmp_path, x_close="1001")
    p_assessment = buildSavedAssessment("A")
    p_verdict = decide(tmp_path, p_evaluation, p_assessment)

    p_explanation = explain(p_evaluation, p_assessment, p_verdict)

    assert p_explanation.reasons == (
        "5段階評価：A",
        "B-310：満たす",
        "株価：1,001円、対象になる価格（打診買い価格）：1,000円",
    )
    assert p_explanation.caught == ()


def test_005_SPEC_23_without_a_confirmation_the_draft_signal_is_marked(tmp_path):
    p_evaluation = buildCase(tmp_path, x_tentative=None, x_years={2025: {}})
    p_assessment = buildSavedAssessment("A", x_isConfirmed=False)
    p_assessment.draft["filters"]["moat"]["grade"] = "×"
    p_verdict = decide(tmp_path, p_evaluation, p_assessment)
    p_signals = (buildFinding("B-703", "該当", x_isDraft=True),)

    p_explanation = explain(p_evaluation, p_assessment, p_verdict, x_signals=p_signals)

    assert p_explanation.reasons[0] == "確定待ち"
    assert p_explanation.reasons[2].startswith(
        "株価：900円、打診買い価格：データ不足（"
    )
    assert p_explanation.reasons[3:] == (
        "決算の合図 B-703 B-703の名前：該当（B-703の根拠）（未確定の下書き）",
    )
    assert p_explanation.caught == ()


def buildSector(x_dir, x_companies, x_ruleChanges=None, x_hasComparison=True):
    """x_companies は {証券コード: 各年度の項目}。同じ業種の会社の比較。"""
    p_dir = x_dir / "sector"
    p_dir.mkdir()
    if x_hasComparison:
        evaluate_builders.writeComparisonDocument(p_dir)
    p_rules = evaluate_builders.buildRules(p_dir, x_ruleChanges)
    with evaluate_builders.openSavedDb(p_dir) as p_conn:
        for code, items in x_companies.items():
            evaluate_builders.saveCompany(p_conn, code)
            for year in PRICE_YEARS:
                p_periodEnd = date(year + 1, 3, 31)
                evaluate_builders.saveYear(p_conn, code, p_periodEnd, items)
            p_price = evaluate_builders.buildPrice(TRADE_DATE)
            evaluate_builders.savePrices(p_conn, code, [p_price])
    p_run = evaluate_builders.buildRun(p_dir, p_rules, list(x_companies))
    return p_run, comparison.compareSector(p_run.evaluations, {}, p_rules)


def buildRoeCompanies(*x_netIncomes):
    """自己資本が100で、ROE が当期純利益の％になる会社。コードは1001から。"""
    return {
        str(1001 + i): {"net_income": value, "equity": 100}
        for i, value in enumerate(x_netIncomes)
    }


def listLabels(x_items):
    return [each.label for each in x_items]


def findItem(x_items, x_label):
    return next(each for each in x_items if each.label == x_label)


def formatItem(x_item):
    """自社の値、順位、中央値、差の文字。"""
    return (
        markdown.formatFigure(x_item.value, x_item.unit),
        x_item.rank,
        markdown.formatFigure(x_item.median, x_item.unit),
        markdown.formatDifference(x_item.difference, x_item.unit),
    )


def test_005_AC_22_01_two_companies_each_get_reasons_and_numbers(tmp_path):
    p_run, p_comparison = buildSector(tmp_path, buildRoeCompanies(10, 20))
    p_assessment = buildSavedAssessment("B")

    p_found = {}
    for p_evaluation in p_run.evaluations:
        p_code = p_evaluation.saved.company.code
        p_verdict = decide(tmp_path, p_evaluation, p_assessment)
        assert explain(p_evaluation, p_assessment, p_verdict).reasons
        p_found[p_code] = verdict.describeStanding(p_code, (p_comparison,))

    assert formatItem(findItem(p_found["1002"].strengths, "ROE")) == (
        "20.0％",
        1,
        "15.0％",
        "+5.0ポイント",
    )
    assert formatItem(findItem(p_found["1001"].concerns, "ROE")) == (
        "10.0％",
        2,
        "15.0％",
        "-5.0ポイント",
    )
    assert p_found["1001"].notes == p_found["1002"].notes == ()


def test_005_AC_22_03_the_median_company_is_in_neither_list(tmp_path):
    _, p_comparison = buildSector(tmp_path, buildRoeCompanies(10, 20, 30))

    p_low, p_middle, p_high = (
        verdict.describeStanding(code, (p_comparison,))
        for code in ("1001", "1002", "1003")
    )

    assert "ROE" in listLabels(p_high.strengths)
    assert "ROE" not in listLabels(p_high.concerns)
    assert "ROE" in listLabels(p_low.concerns)
    assert "ROE" not in listLabels(p_low.strengths)
    assert "ROE" not in listLabels(p_middle.strengths + p_middle.concerns)


def test_005_SPEC_27_fewer_loss_years_is_a_strength(tmp_path):
    p_companies = buildRoeCompanies(10, -10)

    _, p_comparison = buildSector(tmp_path, p_companies)

    p_profitable = verdict.describeStanding("1001", (p_comparison,))
    p_losing = verdict.describeStanding("1002", (p_comparison,))
    assert "利益の安定" in listLabels(p_profitable.strengths)
    assert "利益の安定" in listLabels(p_losing.concerns)


def test_005_SPEC_27_a_column_without_a_value_is_left_out(tmp_path):
    p_companies = buildRoeCompanies(10, 20)
    p_companies["1003"] = {"net_income": 30}

    _, p_comparison = buildSector(tmp_path, p_companies)

    p_standing = verdict.describeStanding("1003", (p_comparison,))
    assert "ROE" not in listLabels(p_standing.strengths + p_standing.concerns)


@pytest.mark.parametrize("x_code", ["1001", "9999"])
def test_005_AC_22_02_without_peers_there_is_nothing_to_compare(tmp_path, x_code):
    # 同じ業種の指定がない会社と、対象外の業種の会社は、どの比較にも入らない。
    p_comparisons = ()
    if x_code == "9999":
        p_comparisons = (buildSector(tmp_path, buildRoeCompanies(10, 20))[1],)
    p_evaluation = buildCase(tmp_path)
    p_assessment = buildSavedAssessment("A")
    p_verdict = decide(tmp_path, p_evaluation, p_assessment)

    p_standing = verdict.describeStanding(x_code, p_comparisons)

    assert (p_standing.strengths, p_standing.concerns) == ((), ())
    assert p_standing.notes == ("比べる相手がない",)
    assert explain(p_evaluation, p_assessment, p_verdict).reasons


def test_005_SPEC_27_a_stopped_ranking_shows_the_reason(tmp_path):
    _, p_comparison = buildSector(
        tmp_path, buildRoeCompanies(10, 20), x_hasComparison=False
    )

    p_standing = verdict.describeStanding("1001", (p_comparison,))

    assert (p_standing.strengths, p_standing.concerns) == ((), ())
    assert len(p_standing.notes) == 1
    assert "context/rules-comparison.md" in p_standing.notes[0]


def test_005_SPEC_27_a_stopped_column_shows_the_reason_beside_the_others(tmp_path):
    _, p_comparison = buildSector(
        tmp_path, buildRoeCompanies(10, 20), x_ruleChanges={"long_years": ""}
    )

    p_standing = verdict.describeStanding("1002", (p_comparison,))

    assert "ROE" in listLabels(p_standing.strengths)
    assert p_standing.notes == (
        "ルールを読み取れない（context/rules-params.yaml、common.long_years）",
    )


def buildJudged(
    x_dir, x_code, x_rating="A", x_close="900", x_fair="1000", x_sector="卸売業"
):
    """業種の結論が読む、分析した会社の項目。打診買い価格は1000。

    x_rating が A で x_close が1000以下なら「投資対象」、超えれば「価格待ち」。
    x_rating が B なら「見送り」、None なら「判定できない」。
    """
    p_dir = x_dir / x_code
    p_dir.mkdir()
    p_evaluation = buildCase(p_dir, x_close=x_close)
    p_fair = figures.Figure(Decimal(x_fair), figures.HAS_VALUE)
    p_valuation = replace(p_evaluation.valuation, fair=p_fair)
    p_evaluation = replace(p_evaluation, valuation=p_valuation)
    p_assessment = None if x_rating is None else buildSavedAssessment(x_rating)
    p_verdict = decide(p_dir, p_evaluation, p_assessment)
    return SimpleNamespace(
        code=x_code, sector=x_sector, evaluation=p_evaluation, verdict=p_verdict
    )


def buildFailed(x_code, x_sector="卸売業"):
    """区分を出せない失敗の会社。"""
    return SimpleNamespace(code=x_code, sector=x_sector, evaluation=None, verdict=None)


def test_005_AC_23_01_targets_are_ordered_by_the_discount(tmp_path):
    # 割安度は (100−80)÷100＝20% と、(1000−600)÷1000＝40%。
    p_companies = (
        buildJudged(tmp_path, "1001", "S", x_close="80", x_fair="100"),
        buildJudged(tmp_path, "1002", "A", x_close="600", x_fair="1000"),
    )

    (p_outcome,) = verdict.concludeSectors(p_companies)

    assert p_outcome == verdict.SectorOutcome("卸売業", ("1002", "1001"), False)
    assert [each.verdict.rating for each in p_companies] == ["S", "A"]


def test_005_SPEC_28_equal_discounts_keep_the_given_order(tmp_path):
    p_companies = (
        buildJudged(tmp_path, "1002", x_close="800"),
        buildJudged(tmp_path, "1001", x_close="800"),
    )

    (p_outcome,) = verdict.concludeSectors(p_companies)

    assert p_outcome.targets == ("1002", "1001")


@pytest.mark.parametrize("x_count", [1, 3])
def test_005_AC_23_02_all_rejected_means_no_targets(tmp_path, x_count):
    p_companies = tuple(
        buildJudged(tmp_path, str(1001 + i), "B") for i in range(x_count)
    )

    p_outcomes = verdict.concludeSectors(p_companies)

    assert p_outcomes == (verdict.SectorOutcome("卸売業", (), True),)


@pytest.mark.parametrize(
    ("x_testId", "x_rating", "x_close"),
    [
        # 005-AC-23-03: 1社が「価格待ち」。
        ("005-AC-23-03", "A", "1001"),
        # 005-AC-23-04: 1社が「判定できない」。
        ("005-AC-23-04", None, "900"),
    ],
)
def test_005_AC_23_03_and_005_AC_23_04_one_other_kind_hides_no_targets(
    tmp_path, x_testId, x_rating, x_close
):
    p_companies = (
        buildJudged(tmp_path, "1001", "B"),
        buildJudged(tmp_path, "1002", "B"),
        buildJudged(tmp_path, "1003", x_rating, x_close=x_close),
    )

    p_outcomes = verdict.concludeSectors(p_companies)

    assert p_outcomes == (verdict.SectorOutcome("卸売業", (), False),), x_testId


def test_005_SPEC_28_a_failed_company_hides_no_targets_in_its_sector_only(tmp_path):
    p_companies = (
        buildJudged(tmp_path, "1001", "B"),
        buildJudged(tmp_path, "1002", "B", x_sector="小売業"),
        buildFailed("1003"),
        # 一覧にない会社は、どの業種にも入らない。
        buildFailed("9999", x_sector=None),
    )

    p_outcomes = verdict.concludeSectors(p_companies)

    assert p_outcomes == (
        verdict.SectorOutcome("卸売業", (), False),
        verdict.SectorOutcome("小売業", (), True),
    )
