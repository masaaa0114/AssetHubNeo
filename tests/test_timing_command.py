"""006: `timing fetch` と `timing run` の通し。"""

from contextlib import closing
from dataclasses import replace
from datetime import date, datetime, timedelta
from decimal import Decimal
from urllib.error import URLError

import pytest

from assethub import __main__ as entry
from assethub import db
from assethub.evaluate import evaluation, figures
from assethub.integrations import jquants
from assethub.timing import cli, fetching, judging, saved, service
from tests import builders, evaluate_builders, judge_builders, timing_builders

CODE = "5801"
OTHER_CODE = "5802"
FAKE_KEY = "fake key/+|1"


def buildSummaryRecord(x_discNo="20261107000001", **x_overrides):
    """決算の要約の応答の1件。値は文字で、ないものは空の文字。"""
    p_record = {
        "Code": f"{CODE}0",
        "DiscNo": x_discNo,
        "DiscDate": "2026-11-07",
        "DiscTime": "15:00:00",
        "DocType": "2QFinancialStatements_Consolidated_JP",
        "CurPerType": "2Q",
        "CurPerEn": "2026-09-30",
        "CurFYEn": "2027-03-31",
        "NxtFYEn": "",
        "Sales": "250000000",
        "OP": "-40000000",
        "FSales": "",
        "EPS": "12.5",
    }
    return p_record | x_overrides


def buildMarginRecord(x_day="2026-12-18", x_long="80", x_short="100"):
    return {
        "Code": f"{CODE}0",
        "Date": x_day,
        "LongStdVol": x_long,
        "ShrtStdVol": x_short,
        "LongNegVol": "40",
        "ShrtNegVol": "10",
        "LongVol": "120",
        "ShrtVol": "110",
    }


def buildPrices():
    p_bar = builders.buildBar(f"{CODE}0", "2026-12-21", 1000, 1000)
    return builders.buildPage([p_bar | {"AdjH": 1010, "AdjL": 990.5}])


def replyOutOfPlan(x_opener):
    x_opener.reply(403, b'{"message": "This API is not available on your plan."}')


@pytest.fixture
def fetchDeps(fakeClock, fakeOpener, dataDir):
    with closing(db.connect(dataDir / "assethub.db")) as p_conn:
        for code in (CODE, OTHER_CODE):
            evaluate_builders.saveCompany(p_conn, code)
    p_deps = judge_builders.buildFetchDeps(fakeClock, fakeOpener, dataDir)
    return replace(p_deps, settings=replace(p_deps.settings, jquants_api_key=FAKE_KEY))


@pytest.fixture
def runDeps(fakeClock, tmp_path):
    timing_builders.saveTimedCompany(tmp_path / "data", CODE)
    return timing_builders.buildDeps(tmp_path, fakeClock)


def loadData(x_deps, x_code=CODE):
    with closing(db.connect(x_deps.settings.data_dir / "assethub.db")) as p_conn:
        return saved.loadData(p_conn, x_code)


def readRun(x_deps, x_name):
    p_folder = x_deps.dataDir / "timing" / "runs"
    p_latest = max(path for path in p_folder.iterdir() if path.is_dir())
    return (p_latest / x_name).read_text(encoding="utf-8")


def listFiles(x_dir):
    return sorted(str(path) for path in x_dir.rglob("*"))


# 書き方


@pytest.mark.parametrize(
    "p_words",
    [
        [],
        ["fetch"],
        ["run"],
        ["show", CODE],
        ["fetch", "--buy", f"{CODE}=100:短期", CODE],
        ["run", "--buy"],
        ["run", "--line"],
        ["run", "--line", f"{CODE}=0", CODE],
        ["run", "--line", f"{CODE}=100:短期", CODE],
        ["run", "--line", f"{OTHER_CODE}=100", CODE],
        ["run", "--line", f"{CODE}=1", "--line", f"{CODE}=2", CODE],
        ["run", "--buy", f"{CODE}=0:短期", CODE],
        ["run", "--buy", f"{CODE}=-5:短期", CODE],
        ["run", "--buy", f"{CODE}=100:中期", CODE],
        ["run", "--buy", f"{OTHER_CODE}=100:短期", CODE],
        ["run", "--buy", f"{CODE}=1:短期", "--buy", f"{CODE}=2:短期", CODE],
        ["run", "--all", CODE],
    ],
)
def test_006_SPEC_01_wrong_usage_makes_nothing(p_words, runDeps, capsys):
    p_before = listFiles(runDeps.dataDir)

    assert entry.main(["timing", *p_words], runDeps) == 2

    assert "使い方: python -m assethub timing fetch" in capsys.readouterr().err
    assert listFiles(runDeps.dataDir) == p_before


def test_006_SPEC_01_interruption_is_told_and_ends_with_1(runDeps, monkeypatch, capsys):
    def interrupt(*x_args):
        raise KeyboardInterrupt

    monkeypatch.setattr(service, "runTiming", interrupt)

    assert cli.main(["run", CODE], runDeps) == 1
    assert "中断しました" in capsys.readouterr().err


# 取得


def test_006_SPEC_02_fetch_saves_the_three_kinds(fetchDeps, fakeOpener, capsys):
    fakeOpener.reply(200, buildPrices())
    fakeOpener.reply(200, builders.buildPage([buildSummaryRecord()], "次の頁"))
    p_last = buildSummaryRecord("20261201000001", DocType="EarnForecastRevision")
    fakeOpener.reply(200, builders.buildPage([p_last]))
    fakeOpener.reply(200, builders.buildPage([buildMarginRecord()]))

    assert cli.main(["fetch", CODE, CODE], fetchDeps) == 0

    p_data = loadData(fetchDeps)
    assert p_data.bars == (
        saved.Bar(date(2026, 12, 21), Decimal(1000), Decimal(1010), Decimal("990.5")),
    )
    assert [each.doc_type for each in p_data.statements] == [
        "2QFinancialStatements_Consolidated_JP",
        "EarnForecastRevision",
    ]
    p_first = p_data.statements[0]
    assert p_first.fy_end == date(2027, 3, 31)
    assert p_first.next_fy_end is None
    # 空の値は保存しない（0にしない）。
    assert p_first.numbers == {
        "Sales": Decimal(250000000),
        "OP": Decimal(-40000000),
        "EPS": Decimal("12.5"),
    }
    assert p_data.margins == (
        jquants.MarginRow(
            date(2026, 12, 18), *map(Decimal, (80, 100, 40, 10, 120, 110))
        ),
    )
    p_paths = [request.full_url.split("/v2")[1] for request in fakeOpener.requests]
    assert [path.split("?")[0] for path in p_paths] == [
        "/equities/bars/daily",
        "/fins/summary",
        "/fins/summary",
        "/markets/margin-interest",
    ]
    assert "結果ファイル" in capsys.readouterr().out


def test_006_SPEC_04_out_of_the_plan_is_not_a_failure(fetchDeps, fakeOpener, capsys):
    fakeOpener.reply(200, buildPrices())
    fakeOpener.reply(200, builders.buildPage([buildSummaryRecord()]))
    replyOutOfPlan(fakeOpener)
    # 2社目では、信用残高を呼ばない。
    fakeOpener.reply(200, builders.buildPage([]))
    fakeOpener.reply(200, builders.buildPage([]))

    p_code = cli.main(["fetch", CODE, OTHER_CODE], fetchDeps)

    p_out = capsys.readouterr().out
    assert f"{CODE} 信用残高：データ不足（契約外）" in p_out
    assert f"{OTHER_CODE} 信用残高：データ不足（契約外）" in p_out
    assert len(fakeOpener.requests) == 5
    p_state = loadData(fetchDeps).states[saved.MARGINS]
    assert p_state.reason == jquants.OUT_OF_PLAN_REASON
    assert p_code == 0


def test_006_SPEC_04_a_failed_kind_does_not_stop_the_others(
    fetchDeps, fakeOpener, capsys
):
    fakeOpener.reply(200, buildPrices())
    for _count in range(4):
        fakeOpener.fail(URLError("つながらない"))
    fakeOpener.reply(200, builders.buildPage([buildMarginRecord()]))

    assert cli.main(["fetch", CODE], fetchDeps) == 1

    p_data = loadData(fetchDeps)
    assert p_data.statements == ()
    assert p_data.states[saved.STATEMENTS].reason
    assert len(p_data.margins) == 1
    assert f"失敗: {CODE} 決算の要約：J-Quants の取得に失敗" in capsys.readouterr().out


def test_006_SPEC_02_missing_key_and_unknown_code_are_told(
    fetchDeps, fakeOpener, capsys
):
    p_noKey = replace(
        fetchDeps, settings=replace(fetchDeps.settings, jquants_api_key=None)
    )

    assert cli.main(["fetch", CODE], p_noKey) == 1
    assert "足りない設定" in capsys.readouterr().out
    assert cli.main(["fetch", "0000"], fetchDeps) == 1
    assert fetching.NOT_LISTED in capsys.readouterr().out
    assert fakeOpener.requests == []


def test_006_R_01_the_key_never_appears(fetchDeps, fakeOpener, capsys):
    fakeOpener.reply(500, FAKE_KEY.encode())
    for _count in range(11):
        fakeOpener.reply(500, FAKE_KEY.encode())

    cli.main(["fetch", CODE], fetchDeps)

    p_captured = capsys.readouterr()
    p_texts = [p_captured.out, p_captured.err]
    p_texts += [
        path.read_bytes().decode("utf-8", "replace")
        for path in fetchDeps.settings.data_dir.rglob("*")
        if path.is_file()
    ]
    assert not any(FAKE_KEY in text for text in p_texts)
    assert all(
        request.get_header("X-api-key") == FAKE_KEY for request in fakeOpener.requests
    )


def test_006_SPEC_03_newly_read_items_are_not_a_change(dataDir):
    p_old = timing_builders.listStatements()[0]
    p_new = replace(p_old, numbers=p_old.numbers | {"FNP2Q": Decimal(1)})
    with closing(db.connect(dataDir / "assethub.db")) as p_conn:
        for row in (p_old, p_new):
            saved.saveStatements(p_conn, CODE, [row], timing_builders.NOW)

        assert saved.loadStatements(p_conn, CODE) == (p_new,)
        assert p_conn.execute("SELECT * FROM change_log").fetchall() == []


def test_006_SPEC_14_a_split_is_noted_beside_the_per_share_forecasts(runDeps):
    with closing(db.connect(runDeps.dataDir / "assethub.db")) as p_conn:
        p_conn.execute(
            "UPDATE price SET adj_factor = '0.1'"
            " WHERE code = ? AND trade_date = '2026-06-29'",
            (CODE,),
        )
        p_conn.commit()

    assert cli.main(["run", CODE], runDeps) == 0

    p_report = readRun(runDeps, f"company-{CODE}.md")
    assert "2026-06-29に10倍" in p_report
    assert "そのまま比べられない" in p_report
    assert "- 株価：995円（2026-12-24 の終値）" in p_report


def test_006_SPEC_03_changed_numbers_are_kept_in_the_history(dataDir):
    p_old = timing_builders.listStatements()[0]
    p_new = replace(p_old, numbers=p_old.numbers | {"Sales": Decimal(1)})
    p_margin = jquants.MarginRow(date(2026, 12, 18), Decimal(1), Decimal(2))
    with closing(db.connect(dataDir / "assethub.db")) as p_conn:
        for row in (p_old, p_old, p_new):
            saved.saveStatements(p_conn, CODE, [row], timing_builders.NOW)
        for row in (p_margin, replace(p_margin, std_long=Decimal(3))):
            saved.saveMargins(p_conn, CODE, [row], timing_builders.NOW)

        assert saved.loadStatements(p_conn, CODE) == (p_new,)
        assert saved.loadMargins(p_conn, CODE)[0].std_long == 3
        p_changes = p_conn.execute("SELECT * FROM change_log").fetchall()
    assert len(p_changes) == 2


def test_006_SPEC_03_first_general_margins_are_not_a_change(dataDir):
    p_old = jquants.MarginRow(date(2026, 12, 18), Decimal(1), Decimal(2))
    p_full = replace(
        p_old,
        neg_long=Decimal(3),
        neg_short=Decimal(4),
        total_long=Decimal(4),
        total_short=Decimal(6),
    )
    with closing(db.connect(dataDir / "assethub.db")) as p_conn:
        saved.saveMargins(p_conn, CODE, [p_old], timing_builders.NOW)
        # 前の版が保存したデータには、後から足した表がない。
        p_conn.execute("DROP TABLE timing_margin_other")
        assert saved.loadMargins(p_conn, CODE) == (p_old,)

        saved.saveMargins(p_conn, CODE, [p_full], timing_builders.NOW)
        assert saved.loadMargins(p_conn, CODE) == (p_full,)
        assert not p_conn.execute("SELECT * FROM change_log").fetchall()

        p_changed = replace(p_full, neg_long=Decimal(5))
        saved.saveMargins(p_conn, CODE, [p_changed], timing_builders.NOW)
        p_items = p_conn.execute("SELECT item FROM change_log").fetchall()
    assert p_items == [("一般信用の残高（買い、売り）",)]


# 判定


def test_006_SPEC_16_run_writes_the_summary_and_a_report(runDeps, capsys):
    assert cli.main(["run", CODE], runDeps) == 0

    p_out = capsys.readouterr().out
    assert "会社の質と価格" in p_out
    assert "今が買い時か" in p_out
    p_summary = readRun(runDeps, "summary.md")
    p_report = readRun(runDeps, f"company-{CODE}.md")
    assert f"| {CODE} |" in p_summary
    assert "S-401: {day_drop: 0.05, drop: 0.10" in p_summary
    assert "年の後半の注意（S-004）" in p_summary
    for heading in (
        "## 1. 買う価格と逆指値",
        "## 2. 需給",
        "## 3. 業績の進捗率",
        "## 4. テクニカル",
        "## 5. 利確・撤退の目安",
        "## 6. 四半期の業績",
        "## 7. 会社の予想と修正の履歴",
        "## 8. 心得",
        "## 付記 数字の出どころ",
    ):
        assert heading in p_report
    assert "データ不足（契約外）" in p_report
    assert "年の後半の注意（S-004）" in p_report
    assert "営業利益 上方 25.0％（前 48百万円）" in p_report
    p_changes = p_report.split("前の年の同じ四半期との差")[1]
    assert "| 2027-03-31 | 2Q | 2026-11-07 | +20百万円 |" in p_changes
    # 2026-12-30 に「足さない」と決めたもの。
    for word in ("返済期限", "次の決算", "S-702", "S-703", "節目"):
        assert word not in p_report, word


def test_006_SPEC_17_a_former_run_is_not_overwritten(runDeps):
    cli.main(["run", CODE], runDeps)
    cli.main(["run", CODE], runDeps)

    p_folder = runDeps.dataDir / "timing" / "runs"
    assert len([path for path in p_folder.iterdir() if path.is_dir()]) == 2


def test_006_SPEC_12_the_purchase_is_not_saved(runDeps):
    p_before = (runDeps.dataDir / "assethub.db").read_bytes()

    p_words = ["--buy", f"{CODE}=1234.5:短期", "--line", f"{CODE}=950"]
    cli.main(["run", *p_words, CODE], runDeps)

    p_report = readRun(runDeps, f"company-{CODE}.md")
    assert "1,234.5円（短期）" in p_report
    assert "根拠にしたライン：950円（終値は下回っていない）" in p_report
    assert (runDeps.dataDir / "assethub.db").read_bytes() == p_before
    cli.main(["run", CODE], runDeps)
    assert "買値の指定がない" in readRun(runDeps, f"company-{CODE}.md")


def test_006_SPEC_18_timing_does_not_change_the_quality(runDeps, tmp_path):
    """下がり続ける株価でも、同じ終値なら、財務と価格の判定は同じ。"""
    p_calm = service.runTiming(runDeps, [CODE], {}).companies[0]
    p_last = timing_builders.listWaves(400)[-1]
    p_closes = [p_last + 2 * (400 - index) for index in range(400)][:-1] + [p_last]
    p_other = replace(runDeps, dataDir=tmp_path / "other")
    timing_builders.saveTimedCompany(p_other.dataDir, CODE, x_closes=p_closes)

    p_falling = service.runTiming(p_other, [CODE], {}).companies[0]

    assert p_calm.timing.entries != p_falling.timing.entries
    assert p_calm.judged.verdict == p_falling.judged.verdict
    # 倍率の過去との差だけは、年度末の株価を使うので変わる。
    p_calmValue, p_fallingValue = (
        replace(each.evaluation.valuation, multiples=None)
        for each in (p_calm, p_falling)
    )
    assert p_calmValue == p_fallingValue
    assert isinstance(p_calm.evaluation, evaluation.Evaluation)


def test_006_SPEC_18_one_company_does_not_stop_the_others(runDeps, monkeypatch, capsys):
    timing_builders.saveTimedCompany(runDeps.dataDir, OTHER_CODE)
    p_load = saved.loadData

    def load(x_conn, x_code):
        if x_code == CODE:
            raise ValueError("想定外")
        return p_load(x_conn, x_code)

    monkeypatch.setattr(saved, "loadData", load)

    assert cli.main(["run", CODE, OTHER_CODE, "0000"], runDeps) == 1

    p_out = capsys.readouterr().out
    assert "成功1件、失敗2件" in p_out
    assert f"失敗: {CODE}" in p_out
    assert "失敗: 0000 一覧にない" in p_out


def test_006_SPEC_18_no_financials_still_judges_the_prices(runDeps):
    with closing(db.connect(runDeps.dataDir / "assethub.db")) as p_conn:
        evaluate_builders.saveCompany(p_conn, OTHER_CODE)
        timing_builders.savePrices(p_conn, OTHER_CODE, timing_builders.listClimb(400))

    p_company = service.runTiming(runDeps, [OTHER_CODE], {}).companies[0]

    assert p_company.timing.result == judging.WAIT
    assert p_company.evaluation is None
    cli.main(["run", OTHER_CODE], runDeps)
    p_report = readRun(runDeps, f"company-{OTHER_CODE}.md")
    assert "決算の要約が保存されていない" in p_report
    assert "まだ取得していない" in p_report


def test_006_SPEC_18_unopened_data_writes_no_result(runDeps, capsys):
    (runDeps.dataDir / "assethub.db").write_bytes(b"broken" * 1000)

    assert cli.main(["run", CODE], runDeps) == 1

    assert not (runDeps.dataDir / "timing" / "runs").exists()
    assert "失敗" in capsys.readouterr().out


@pytest.mark.parametrize("p_day, p_isMarked", [(31, False), (32, True)])
def test_006_SPEC_17_price_older_than_seven_days_is_marked(p_day, p_isMarked, runDeps):
    """株価の最後の日は12月24日。7日を超えたら印を付ける。"""
    p_now = datetime(2026, 12, 24, 9, tzinfo=timing_builders.NOW.tzinfo)
    runDeps.clock.current = p_now + timedelta(days=p_day - 24)

    cli.main(["run", CODE], runDeps)

    p_summary = readRun(runDeps, "summary.md")
    p_report = readRun(runDeps, f"company-{CODE}.md")
    assert ("| 株価が古い |" in p_summary) == p_isMarked
    assert (f"timing fetch {CODE} で取り直す" in p_report) == p_isMarked


def test_006_SPEC_02_old_data_without_the_new_tables_can_be_read(tmp_path):
    p_price = evaluate_builders.buildPrice(date(2026, 12, 24))
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        evaluate_builders.savePrices(p_conn, CODE, [p_price])

        p_data = saved.loadData(p_conn, CODE)

    assert p_data.bars == (saved.Bar(date(2026, 12, 24), Decimal(1000)),)
    assert p_data.states == {}


def test_006_SPEC_04_former_margins_are_used_with_a_note(runDeps):
    with closing(db.connect(runDeps.dataDir / "assethub.db")) as p_conn:
        p_row = jquants.MarginRow(
            date(2026, 12, 18), *map(Decimal, (80, 100, 40, 10, 120, 110))
        )
        saved.saveMargins(p_conn, CODE, [p_row], timing_builders.NOW)
        saved.saveFailure(
            p_conn, CODE, saved.MARGINS, "つながらない", timing_builders.NOW
        )

    cli.main(["run", CODE], runDeps)

    p_report = readRun(runDeps, f"company-{CODE}.md")
    assert "0.80倍（申込日 2026-12-18）" in p_report
    assert "最後の取得では信用残高が取れなかった（つながらない）" in p_report
    assert (
        figures.MISSING not in p_report.split("- 注意：最後の取得")[0].split("## 2.")[1]
    )
