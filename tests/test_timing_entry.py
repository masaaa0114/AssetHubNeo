"""006: 自分で決めた価格と25日線で決める「今が買い時か」。"""

from dataclasses import replace
from datetime import date, timedelta
from decimal import Decimal
from types import SimpleNamespace

import pytest

from assethub.evaluate import figures, shares
from assethub.timing import cli, entry, targets
from tests import timing_builders

CODE = "5801"
DAY = date(2026, 12, 1)
GOOD = (
    "fair: 1100\n  tentative: 1000\n  main: 900\n  date: 2026-12-01\n"
    "  mode: manual\n  fundamental: 受注を見る\n  technical: 押し目を待つ\n"
)


def writeTargets(x_dataDir, x_text):
    p_path = x_dataDir / "timing" / "targets.yaml"
    p_path.parent.mkdir(parents=True, exist_ok=True)
    p_path.write_text(x_text, encoding="utf-8")
    return targets.readTargets(x_dataDir)


@pytest.fixture
def timingRules(tmp_path):
    return timing_builders.readRules(
        tmp_path / "context", {"loss_rate: 未定": "loss_rate: 0.08"}
    )


def judge(x_rules, x_closes, x_prices=(1100, 1000, 900), **x_options):
    p_target = targets.Target(*(Decimal(each) for each in x_prices), day=DAY)
    p_data = timing_builders.buildData(x_closes, **x_options)
    return entry.judgeEntry(p_data, x_rules, p_target)


@pytest.mark.parametrize(
    "p_prices, p_result",
    [
        ((1300, 1200, 1000), entry.MAIN),
        ((1300, 1000, 999), entry.TENTATIVE),
        ((1000, 999, 998), entry.FAIR),
        ((999, 998, 997), entry.ABOVE),
    ],
)
def test_006_SPEC_20_a_price_on_the_border_is_inside(p_prices, p_result, timingRules):
    assert judge(timingRules, [1000] * 60, p_prices).result == p_result


def test_006_SPEC_20_overheated_comes_before_the_cheap_price(timingRules):
    # 24日が1000円なら、終値 x の25日線は (24000+x)÷25。x＝1.1倍は 1104.6…円。
    p_inside = judge(timingRules, [1000] * 59 + [1104], (3000, 2500, 2000))
    p_over = judge(timingRules, [1000] * 59 + [1105], (3000, 2500, 2000))

    assert p_inside.result == entry.MAIN
    assert p_over.result == entry.OVERHEATED
    assert "購入禁止" in p_over.advice


def test_006_SPEC_21_the_line_the_limit_and_the_stops(timingRules):
    p_entry = judge(timingRules, [1000] * 59 + [1025], (1300, 1234, 996))

    assert p_entry.middle.value == 1001
    assert p_entry.upper.value == 1101
    assert round(p_entry.gap.value, 4) == Decimal("0.0240")
    assert [(label, stop.value) for label, stop in p_entry.stops] == [
        ("現在値", 943),
        ("打診", 1135),
        ("本命", 916),
    ]


def test_006_SPEC_22_the_advice_has_the_numbers(timingRules):
    p_main = judge(timingRules, [800] * 60)
    p_tentative = judge(timingRules, [950] * 60)
    p_fair = judge(timingRules, [1050] * 60)

    assert "逆指値 736円" in p_main.advice
    assert "30日間は売らない" in p_main.advice
    assert "3分の1だけ" in p_tentative.advice
    assert "1,000円以下" in p_fair.advice


def test_006_SPEC_22_a_high_rsi_is_a_warning_and_not_a_result(timingRules):
    p_closes = timing_builders.listClimb(60, 1000, 1)

    p_entry = judge(timingRules, p_closes, (3000, 2500, 2000))

    assert p_entry.result == entry.MAIN
    assert "RSI が100.0" in p_entry.warnings[0]
    assert judge(timingRules, timing_builders.listWaves(60)).warnings == ()


def test_006_SPEC_20_no_line_or_no_price_is_undeterminable(timingRules):
    p_short = judge(timingRules, [800] * 24)
    p_data = timing_builders.buildData([1000] * 60)

    assert p_short.result == entry.UNDETERMINABLE
    assert "株価が24日分しかない" in p_short.advice
    assert judge(timingRules, []).result == entry.UNDETERMINABLE
    p_none = entry.judgeEntry(p_data, timingRules, None)
    assert (p_none.result, p_none.advice) == (
        entry.UNDETERMINABLE,
        f"価格を自動で計算できない（{entry.NO_FINANCIALS}）",
    )
    # 登録がなくても、過熱だけは分かる。
    p_hot = timing_builders.buildData([1000] * 59 + [1200])
    assert entry.judgeEntry(p_hot, timingRules, None).result == entry.OVERHEATED


def buildEvaluation(x_fair, x_tentative, x_main, x_status=figures.HAS_VALUE):
    """3つの価格だけを持つ、財務からの計算。"""

    def toFigure(x_value):
        return figures.Figure(
            Decimal(x_value) if x_status == figures.HAS_VALUE else None, x_status
        )

    return SimpleNamespace(
        valuation=SimpleNamespace(
            fair=toFigure(x_fair),
            tentative=toFigure(x_tentative),
            main=toFigure(x_main),
        )
    )


def test_006_SPEC_26_the_prices_come_from_the_financials(timingRules):
    p_data = timing_builders.buildData([1000] * 60)
    p_own = targets.Target(
        Decimal(900), Decimal(800), Decimal(700), DAY, technical="待つ"
    )
    p_evaluation = buildEvaluation("1300.5", "1000.4", "650")

    for target in (None, p_own):
        p_entry = entry.judgeEntry(p_data, timingRules, target, p_evaluation)
        assert (p_entry.result, p_entry.source) == (entry.TENTATIVE, entry.AUTOMATIC)
        # 円未満は切り捨てる。
        assert (p_entry.target.fair, p_entry.target.tentative) == (1300, 1000)
    # メモは、登録したものを残す。
    assert p_entry.target.technical == "待つ"

    p_manual = replace(p_own, isManual=True)
    p_entry = entry.judgeEntry(p_data, timingRules, p_manual, p_evaluation)
    assert (p_entry.result, p_entry.source) == (entry.ABOVE, entry.OWN)


def test_006_SPEC_26_without_a_value_the_own_prices_are_used(timingRules):
    p_data = timing_builders.buildData([1000] * 60)
    p_own = targets.Target(Decimal(1100), Decimal(900), Decimal(700), DAY)
    p_lacking = buildEvaluation(1, 1, 1, figures.MISSING)

    p_entry = entry.judgeEntry(p_data, timingRules, p_own, p_lacking)
    assert (p_entry.result, p_entry.source) == (entry.FAIR, entry.FALLBACK)
    p_entry = entry.judgeEntry(p_data, timingRules, None, p_lacking)
    assert p_entry.result == entry.UNDETERMINABLE
    assert figures.MISSING in p_entry.advice
    # 選び方も読めない登録は、勝手に自動にしない。
    p_good = buildEvaluation(1300, 1000, 650)
    p_entry = entry.judgeEntry(p_data, timingRules, "読めない", p_good)
    assert (p_entry.result, p_entry.advice) == (entry.UNDETERMINABLE, "読めない")
    # 順が逆になる計算は使わない。
    p_entry = entry.judgeEntry(p_data, timingRules, None, buildEvaluation(9, 10, 8))
    assert p_entry.target is None


def test_006_SPEC_26_an_unknown_mode_is_told(tmp_path):
    p_text = f"'{CODE}':\n  {GOOD}".replace("mode: manual", "mode: x")

    assert "mode は auto か manual" in writeTargets(tmp_path, p_text).get(CODE)


def test_006_SPEC_20_an_unreadable_limit_stops_the_result(tmp_path):
    p_rules = timing_builders.readRules(
        tmp_path / "broken", {"{over: 0.10}": "{over: 壊れた値}"}
    )

    p_entry = judge(p_rules, [800] * 60)

    assert p_entry.result == entry.UNDETERMINABLE
    assert "S-901" in p_entry.advice


@pytest.mark.parametrize("p_days, p_isUsed", [(0, True), (1, False)])
def test_006_SPEC_24_prices_before_a_split_are_not_used(p_days, p_isUsed, timingRules):
    p_split = shares.Split(DAY + timedelta(days=p_days), Decimal(10))

    p_entry = judge(timingRules, [800] * 60, splits=(p_split,))

    assert (p_entry.target is not None) == p_isUsed
    assert (p_entry.result == entry.MAIN) == p_isUsed
    assert p_isUsed or "分割" in p_entry.advice


def test_006_SPEC_19_reads_the_prices_and_the_memos(tmp_path):
    p_target = writeTargets(tmp_path, f"'{CODE}':\n  {GOOD}").get(CODE)

    assert (p_target.fair, p_target.tentative, p_target.main) == (1100, 1000, 900)
    assert (p_target.day, p_target.technical) == (DAY, "押し目を待つ")


@pytest.mark.parametrize(
    "p_old, p_new, p_reason",
    [
        ("main: 900", "main: 1050", "順になっていない"),
        ("main: 900", "main: 0", "順になっていない"),
        ("main: 900", "main: abc", "値の形が合わない"),
        ("  main: 900\n", "", "必要な項目がない"),
        ("2026-12-01", "昨日", "2026-12-30 の形"),
        ("technical", "tecnical", "知らない項目"),
    ],
)
def test_006_SPEC_19_a_mistake_stops_only_its_company(p_old, p_new, p_reason, tmp_path):
    p_text = f"'{CODE}':\n  {GOOD.replace(p_old, p_new)}'5802':\n  {GOOD}"

    p_targets = writeTargets(tmp_path, p_text)

    assert p_reason in p_targets.get(CODE)
    assert isinstance(p_targets.get("5802"), targets.Target)
    assert p_targets.listProblems() == [p_targets.get(CODE)]


def test_006_SPEC_19_a_broken_file_is_told_and_no_file_is_not(tmp_path):
    assert targets.readTargets(tmp_path).listProblems() == []
    assert writeTargets(tmp_path, "# 説明だけ\n").listProblems() == []
    p_broken = writeTargets(tmp_path, "a: [")
    assert targets.TARGETS_FILE in p_broken.get(CODE)
    assert len(p_broken.listProblems()) == 1


def test_006_SPEC_19_the_command_uses_and_keeps_the_file(tmp_path, fakeClock, capsys):
    timing_builders.saveTimedCompany(tmp_path / "data", CODE)
    p_deps = timing_builders.buildDeps(
        tmp_path, fakeClock, {"loss_rate: 未定": "loss_rate: 0.08"}
    )
    writeTargets(p_deps.dataDir, f"'{CODE}':\n  {GOOD}")
    p_path = p_deps.dataDir / "timing" / "targets.yaml"
    p_before = p_path.read_bytes()

    assert cli.main(["run", CODE], p_deps) == 0

    assert "今が買い時か 打診圏" in capsys.readouterr().out
    p_report = next(p_deps.dataDir.glob("timing/runs/*/company-*.md")).read_text(
        encoding="utf-8"
    )
    assert "- 今が買い時か：打診圏" in p_report
    assert "- 参考のサイン（S-302〜S-407）：" in p_report
    assert "- ファンダ：受注を見る" in p_report
    assert "| 打診 | 1,000円 | 920円 |" in p_report
    assert p_path.read_bytes() == p_before

    writeTargets(p_deps.dataDir, f"'{CODE}':\n  fair: 1\n")
    assert cli.main(["run", CODE], p_deps) == 1
    assert targets.TARGETS_FILE in capsys.readouterr().err
