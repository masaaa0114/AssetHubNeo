"""006: `timing` の命令、判定の流れ、結果の文書（006-SPEC-05〜07、11、18、22〜25）。"""

import ast
import re
import socket
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

import pytest

from assethub import __main__ as entry
from assethub import config
from assethub.data import disclosure_store
from assethub.integrations import jquants
from assethub.timing import cli, company_report, service, summary_report
from assethub.timing.guides import Position
from tests import builders as fetch_builders
from tests import evaluate_builders, test_timing_fetch
from tests import timing_builders as builders

CODE = "8035"


def runCommand(x_deps, *x_args):
    return entry.main(["timing", *x_args], x_deps)


def listCreated(x_dataDir):
    """命令が作るもの（結果とログ）。"""
    return [
        path for name in ("timing", "logs") for path in (x_dataDir / name).glob("**/*")
    ]


# 命令の書き方


@pytest.mark.parametrize(
    ("x_args", "x_reason"),
    [
        pytest.param([], "証券コード", id="006_AC_05_02"),
        pytest.param(["--buy", "8035=1000"], "証券コード", id="only_option"),
        pytest.param([CODE, "--sell", "8035=1"], "--sell", id="unknown"),
        pytest.param([CODE, "--buy"], "--buy", id="no_value"),
        pytest.param([CODE, "--buy", "1000"], "コード=値", id="no_code"),
        pytest.param([CODE, "8035=1000"], "コード=値", id="no_option"),
        pytest.param([CODE, "--buy", "5803=1000"], "5803", id="other_company"),
        pytest.param(
            [CODE, "--buy", "8035=1", "--buy", "8035=2"], "2回", id="repeated"
        ),
        pytest.param([CODE, "--buy", "8035=0"], "--buy", id="006_AC_22_02_zero"),
        pytest.param([CODE, "--buy", "8035=-1"], "--buy", id="006_AC_22_02_minus"),
        pytest.param([CODE, "--buy", "8035=abc"], "--buy", id="006_AC_22_02_text"),
        pytest.param([CODE, "--buy", "8035=1e3"], "--buy", id="exponent"),
        pytest.param([CODE, "--buy", "8035=NaN"], "--buy", id="nan"),
        pytest.param([CODE, "--buy", "8035="], "--buy", id="empty"),
        pytest.param([CODE, "--line", "8035=0"], "--line", id="006_AC_22_03"),
        pytest.param([CODE, "--term", "8035=中期"], "短期", id="term"),
    ],
)
def test_006_AC_05_02_and_22_02_wrong_usage_creates_nothing(
    tmp_path, capsys, x_args, x_reason
):
    p_deps = builders.buildRunDeps(tmp_path)

    assert runCommand(p_deps, *x_args) == 2

    p_error = capsys.readouterr().err
    assert x_reason in p_error
    assert cli.USAGE in p_error
    assert listCreated(tmp_path) == []


def test_006_AC_22_01_options_are_read_for_each_company():
    p_command = cli.parseArguments(
        [
            *("8035", "--buy", "8035=1000.5", "5803", "--term", "8035=短期"),
            *("--line", "8035=950", "--buy", "5803=20", "--term", "5803=長期"),
        ]
    )

    assert p_command.codes == ["8035", "5803"]
    assert p_command.positions == {
        "8035": Position(Decimal("1000.5"), "短期", Decimal(950)),
        "5803": Position(Decimal(20), "長期", None),
    }


def test_006_SPEC_05_timing_is_in_the_usage_of_the_program(capsys):
    assert entry.main([]) == 2

    assert "python -m assethub timing" in capsys.readouterr().err


# 判定の流れ


def runTiming(x_deps, *x_codes, x_positions=None):
    return service.runTiming(x_deps, list(x_codes), x_positions or {})


def test_006_AC_05_01_companies_are_judged_without_the_network(tmp_path, monkeypatch):
    p_codes = ["8035", "5803", "9433"]
    p_deps = builders.buildRunDeps(tmp_path)
    for code in p_codes:
        builders.saveRunCompany(tmp_path, code)
    p_calls = []

    def fail(*x_args, **x_kwargs):
        p_calls.append(x_args)
        raise OSError("通信も .env も使わない")

    monkeypatch.setattr(socket, "getaddrinfo", fail)
    monkeypatch.setattr(socket.socket, "connect", fail)
    monkeypatch.setattr(config, "load_settings", fail)
    p_before = (tmp_path / "assethub.db").read_bytes()

    # 同じコードは最初の1回だけ。
    p_run = runTiming(p_deps, "8035", "5803", "8035", "9433")

    assert [each.company.code for each in p_run.companies] == p_codes
    assert p_run.failures == ()
    assert p_calls == []
    assert (tmp_path / "assethub.db").read_bytes() == p_before
    [p_first, *_] = p_run.companies
    assert p_first.series.judgeDate == builders.LAST_DAY
    assert p_first.verdict.kind in ("買い時", "待つ", "見送り")
    assert p_first.isStale is False


def saveListed(x_dataDir, x_code, x_bars=(), x_hasRange=True):
    """一覧にあり、指定の株価だけを持つ会社。"""
    with evaluate_builders.openSavedDb(x_dataDir) as p_conn:
        evaluate_builders.saveCompany(p_conn, x_code)
        if x_bars:
            builders.saveBars(p_conn, x_code, x_bars, x_hasRange)


def test_006_AC_06_02_company_without_prices_names_the_command(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    saveListed(tmp_path, "1301")
    saveListed(tmp_path, "1302", builders.buildBars([None, None]))
    saveListed(tmp_path, "1303", builders.buildWaveBars(), False)
    builders.saveRunCompany(tmp_path)

    p_run = runTiming(p_deps, "1301", "9999", "1302", "1303", CODE)

    p_reasons = {each.code: each.reasons for each in p_run.failures}
    assert p_reasons == {
        code: (reason, f"python -m assethub data fetch {code} で取り込む")
        for code, reason in {
            "1301": "保存した株価がない",
            "9999": "一覧にない",
            "1302": "保存した株価がない",
            "1303": "高値と安値がまだ取り込まれていない",
        }.items()
    }
    assert [each.company.code for each in p_run.companies] == [CODE]


def test_006_SPEC_06_saved_data_without_the_new_columns_names_the_command(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    test_timing_fetch.dropBarColumns(tmp_path)

    [p_failure] = runTiming(p_deps, CODE).failures

    assert p_failure.reasons[0] == "高値と安値がまだ取り込まれていない"


def test_006_SPEC_06_unopened_saved_data_fails_every_company(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)

    p_run = runTiming(p_deps, "8035", "5803")

    assert p_run.companies == ()
    assert [each.reasons for each in p_run.failures] == [("保存データを開けない",)] * 2


def test_006_SPEC_06_company_without_financials_is_still_judged(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    saveListed(tmp_path, "1301", builders.buildWaveBars())

    [p_company] = runTiming(p_deps, "1301").companies

    assert p_company.verdict.kind in ("買い時", "待つ", "見送り")
    assert p_company.priceGuide.zoneReason == "保存した財務がない"
    # 006-AC-13-02: 貸株注意喚起が取れなくても、会社は失敗にならない。
    assert p_company.conditions.supply[2].status == "データ不足"


def test_006_SPEC_06_unexpected_error_of_one_company_does_not_stop_the_others(
    tmp_path, monkeypatch
):
    p_deps = builders.buildRunDeps(tmp_path)
    for code in ("8035", "5803"):
        builders.saveRunCompany(tmp_path, code)
    p_original = service.conditions.judgeAll
    p_calls = []

    def failFirst(*x_args):
        p_calls.append(x_args)
        if len(p_calls) == 1:
            raise RuntimeError("壊れた")
        return p_original(*x_args)

    monkeypatch.setattr(service.conditions, "judgeAll", failFirst)

    p_run = runTiming(p_deps, "8035", "5803")

    assert [each.reasons for each in p_run.failures] == [
        ("予想外のエラー: RuntimeError",)
    ]
    assert [each.company.code for each in p_run.companies] == ["5803"]


@pytest.mark.parametrize(("x_day", "x_isStale"), [(17, False), (16, True)])
def test_006_AC_07_02_old_prices_are_marked(tmp_path, x_day, x_isStale):
    p_now = builders.RUN_TIME.replace(day=24)
    p_deps = builders.buildRunDeps(tmp_path, p_now)
    p_bars = builders.buildWaveBars(x_last=date(2026, 12, x_day))
    builders.saveRunCompany(tmp_path, x_bars=p_bars)

    [p_company] = runTiming(p_deps, CODE).companies

    assert p_company.isStale is x_isStale
    assert p_company.series.judgeDate == date(2026, 12, x_day)


# 会社の文書


def buildReports(x_dataDir, x_deps, *x_codes, x_positions=None):
    """(会社ごとの文書, 一覧の文書)。"""
    p_run = runTiming(x_deps, *(x_codes or (CODE,)), x_positions=x_positions)
    p_reports = {
        each.company.code: company_report.buildCompanyReport(p_run, each)
        for each in p_run.companies
    }
    return p_reports, summary_report.buildSummary(p_run)


def buildReport(x_dataDir, x_deps, x_position=None):
    p_positions = {CODE: x_position} if x_position else {}
    p_reports, _ = buildReports(x_dataDir, x_deps, x_positions=p_positions)
    return p_reports[CODE]


def getSection(x_report, x_title):
    """見出しの次の行から、次の見出しの前まで。"""
    p_lines = x_report.splitlines()
    p_start = p_lines.index(x_title) + 1
    p_level = x_title.split()[0]
    p_section = []
    for line in p_lines[p_start:]:
        if line.startswith("#") and len(line.split()[0]) <= len(p_level):
            break
        p_section.append(line)
    return "\n".join(p_section)


def test_006_SPEC_24_company_report_has_every_chapter(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)

    p_report = buildReport(tmp_path, p_deps)

    p_titles = [line for line in p_report.splitlines() if line.startswith("## ")]
    assert p_titles == [
        "## 1. 条件の一覧",
        "## 2. 買い方の目安",
        "## 3. 利確の目安",
        "## 4. 撤退の目安",
        "## 5. 四半期の業績",
        "## 6. 会社の予想の履歴",
        "## 付記",
    ]
    assert "None" not in p_report
    assert "Decimal" not in p_report


def test_006_AC_07_01_heading_shows_the_date_and_the_close(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)

    p_lines = buildReport(tmp_path, p_deps).splitlines()

    assert p_lines[0] == "# 架空の8035社（8035）の買い時の判定"
    p_close = builders.buildWaveBars()[-1].close
    assert p_lines[2] == f"- 判定日：2026-12-24（終値 {p_close:,}.0円）"
    assert "株価が古い" not in "\n".join(p_lines)


def test_006_AC_07_02_old_price_is_marked_with_the_command(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    p_bars = builders.buildWaveBars(x_last=date(2026, 12, 17))
    builders.saveRunCompany(tmp_path, x_bars=p_bars)

    p_reports, p_summary = buildReports(tmp_path, p_deps)

    p_text = "株価が古い（`python -m assethub data fetch 8035` で取り込む）"
    assert p_text in p_reports[CODE]
    assert "| 株価が古い |" in p_summary


def test_006_AC_07_03_day_without_a_close_is_not_the_judge_date(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    p_bars = [
        *builders.buildWaveBars(x_last=date(2026, 12, 23)),
        *builders.buildBars([None]),
    ]
    builders.saveRunCompany(tmp_path, x_bars=p_bars)

    assert "- 判定日：2026-12-23（" in buildReport(tmp_path, p_deps)


def test_006_AC_14_01_reason_shows_the_rule_and_its_values(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    # 急に上がった後、最後の日に6%下がった。5日線は25日線と75日線より上に残る。
    p_closes = [*range(701, 996), 1040, 1080, 1120, 1160, 1090]
    p_bars = builders.buildBars(p_closes, x_width=5)
    builders.saveRunCompany(tmp_path, x_bars=p_bars)

    p_report = buildReport(tmp_path, p_deps)

    assert "- 買い時の区分：**待つ**（急落から日がたっていない）" in p_report
    assert "- 理由：S-401（急落）" in p_report
    assert "この区分は会社の質と価格を見ていない" in p_report
    [p_row] = [
        line
        for line in getSection(p_report, "## 1. 条件の一覧").splitlines()
        if line.startswith("| S-401 ")
    ]
    assert p_row == (
        "| S-401 | 急落 | 当てはまる | 急落の日 2026-12-24、前の日からの下落 6.0％ "
        "| 架空の文 S-401 |"
    )


def test_006_SPEC_11_every_condition_is_listed(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)

    p_section = getSection(buildReport(tmp_path, p_deps), "## 1. 条件の一覧")

    p_ids = [line.split()[1] for line in p_section.splitlines() if "| S-" in line]
    assert p_ids == [
        *["S-302"] * 3,
        *("S-401", "S-402", "S-403", "S-404", "S-405", "S-406", "S-407"),
    ]
    assert "データ不足（取得元がない）" in p_section


def test_006_SPEC_12_price_guide_is_written(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)

    p_section = getSection(buildReport(tmp_path, p_deps), "## 2. 買い方の目安")

    for text in ("本命価格", "B-502", "打診買い価格", "B-504", "適正価格", "S-408"):
        assert text in p_section
    assert "打診買い価格で一部を買い、本命価格で本格的に買う" in p_section
    assert "- 今の終値の価格の区分：" in p_section


def test_006_AC_15_02_excluded_company_is_judged(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path, x_sector="銀行業")

    p_report = buildReport(tmp_path, p_deps)

    assert "対象外" in getSection(p_report, "## 2. 買い方の目安")
    assert "- 買い時の区分：**" in p_report


def test_006_SPEC_13_targets_are_written(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)

    p_section = getSection(buildReport(tmp_path, p_deps), "## 3. 利確の目安")

    for text in ("25日線", "雲の上限", "雲の下限", "+2σ", "+3σ", "+4σ", "S-501"):
        assert text in p_section
    assert "直近1年の高値" in p_section
    assert "すでに超えている" in p_section
    assert "分けて売る" in p_section


def test_006_AC_23_01_specified_prices_are_written_with_their_unit(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    p_position = Position(Decimal("1000.5"), "短期", Decimal(2000))

    p_section = getSection(
        buildReport(tmp_path, p_deps, p_position), "## 4. 撤退の目安"
    )

    assert "買値 1,000.5円、短期、根拠のライン 2,000円" in p_section
    assert "買値は、判定日の株の単位" in p_section
    # 1000.5×0.92＝920.46。
    assert "| 買値からの撤退ライン | 920.5円 | 下回っていない | S-505 |" in p_section
    assert "| 根拠にしたライン | 2,000.0円 | 下回っている | S-505 |" in p_section
    assert p_section.count("| S-503 |") == 3


def test_006_SPEC_14_signs_are_written_without_a_position(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path, x_bars=builders.buildWaveBars(60))

    p_section = getSection(buildReport(tmp_path, p_deps), "## 4. 撤退の目安")

    assert "買値の指定がない（--buy 8035=<価格>）" in p_section
    assert "データ不足（日数が足りない（要る日数65日、ある日数60日））" in p_section
    assert "| 出ていない |" in p_section


def saveStatements(x_dataDir, *x_records, x_code=CODE):
    p_rows = [jquants.parseStatement(record, x_code) for record in x_records]
    with evaluate_builders.openSavedDb(x_dataDir) as p_conn:
        disclosure_store.saveStatements(p_conn, x_code, p_rows, evaluate_builders.NOW)


def test_006_SPEC_20_and_21_results_and_forecasts_are_written(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    saveStatements(
        tmp_path,
        fetch_builders.buildStatement("80350", "1", Sales="1234500000"),
        fetch_builders.buildStatement(
            "80350",
            "2",
            "2026-10-30",
            DocType="EarnForecastRevision",
            CurPerType="FY",
            FOP="900000000",
            FSales="",
        ),
    )

    p_report = buildReport(tmp_path, p_deps)

    p_quarters = getSection(p_report, "## 5. 四半期の業績")
    assert "### 売上高" in p_quarters
    assert "| 2027年3月期 第1四半期 | 2026-08-07 | 1,235百万円 | 1,235百万円 |" in (
        p_quarters
    )
    p_forecasts = getSection(p_report, "## 6. 会社の予想の履歴")
    assert "### 2027年3月期" in p_forecasts
    assert "| 2026-10-30 | 業績予想の修正 |" in p_forecasts
    assert "0百万円 → 900百万円（+900百万円）" in p_forecasts
    assert "予想なしに変わった" in p_forecasts


def test_006_AC_26_02_company_without_statements_shows_none(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)

    p_report = buildReport(tmp_path, p_deps)

    p_quarters = getSection(p_report, "## 5. 四半期の業績")
    assert "保存した決算の公表がない" in p_quarters
    assert "予想なし" in getSection(p_report, "## 6. 会社の予想の履歴")


def test_006_SPEC_24_appendix_shows_the_values_and_the_sources(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path, x_bars=builders.buildWaveBars(76))

    p_section = getSection(buildReport(tmp_path, p_deps), "## 付記")

    p_first = builders.listDays(76)[0].isoformat()
    assert f"- 使った株価の期間：{p_first}〜2026-12-24（76営業日）" in p_section
    assert "J-Quants" in p_section
    assert "2026-12-25T10:00:00" in p_section
    for name in ("RSI（14日）", "MACD（12・26日）", "パラボリック", "75日線"):
        assert f"| {name} |" in p_section
    assert "要る日数77日、ある日数76日" in p_section
    assert "rules-params.yaml 1" in p_section


# 一覧


def test_006_SPEC_24_summary_lists_the_companies_in_the_given_order(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path, "5803")
    builders.saveRunCompany(tmp_path)

    _, p_summary = buildReports(tmp_path, p_deps, CODE, "9999", "5803")

    p_table = getSection(p_summary, "## 会社の一覧").splitlines()
    p_rows = [line for line in p_table if line.startswith("|")][2:]
    assert [row.split()[1] for row in p_rows] == ["8035", "5803"]
    assert "| 架空の8035社 | 2026-12-24 |" in p_rows[0]
    assert "成功2件、失敗1件" in p_summary
    p_failures = getSection(p_summary, "## 失敗した会社")
    assert "| 9999 | - | 一覧にない、python -m assethub data fetch 9999" in p_failures
    # 使った数値の全部と、ルールの版。
    assert "short_loss: 0.08" in p_summary
    assert "rules-params.yaml 1、rules-sho.md 3" in p_summary
    assert "この区分は会社の質と価格を見ていない" in p_summary


@pytest.mark.parametrize(("x_month", "x_isShown"), [(10, True), (3, False)])
def test_006_AC_24_01_and_03_note_is_at_the_top_of_the_summary(
    tmp_path, x_month, x_isShown
):
    p_now = builders.RUN_TIME.replace(month=x_month, day=1)
    p_deps = builders.buildRunDeps(tmp_path, p_now)
    builders.saveRunCompany(tmp_path)

    _, p_summary = buildReports(tmp_path, p_deps)

    p_head = p_summary.split("## ")[0]
    assert ("S-004：架空の文 S-004" in p_head) is x_isShown


def test_006_AC_27_02_rule_problems_are_listed_and_the_company_is_judged(tmp_path):
    p_deps = builders.buildRunDeps(
        tmp_path, x_changes={"band_walk": None}, x_removed=("S-403",)
    )
    builders.saveRunCompany(tmp_path)

    p_reports, p_summary = buildReports(tmp_path, p_deps)

    p_section = getSection(p_summary, "## ルールの読み取り")
    assert (
        "- ルールを読み取れない（context/rules-params.yaml、S-402、S-406、S-503）："
        "timing.band_walk: 必要な項目がない"
    ) in p_section
    assert "- ルールを読み取れない（context/rules-sho.md、S-403）" in p_section
    p_report = p_reports[CODE]
    assert "**判定できない**" in p_report
    p_conditions = getSection(p_report, "## 1. 条件の一覧")
    assert "| 25日線 |" in getSection(p_report, "### 判定日の指標の値")
    assert (
        "| S-402 | 下方向のバンドウォーク "
        "| ルールを読み取れない（context/rules-params.yaml、S-402） |"
    ) in p_conditions


# 結果のフォルダと画面


def listFolders(x_dataDir):
    p_dir = x_dataDir / "timing"
    return sorted(p_dir.iterdir()) if p_dir.exists() else []


def readFiles(x_folder):
    return {path.name: path.read_bytes() for path in x_folder.iterdir()}


def test_006_AC_05_03_eleven_companies_are_written(tmp_path, capsys):
    p_codes = [str(code) for code in range(8001, 8012)]
    p_deps = builders.buildRunDeps(tmp_path)
    for code in p_codes:
        builders.saveRunCompany(tmp_path, code, builders.buildWaveBars(110))

    assert runCommand(p_deps, *p_codes) == 0

    [p_folder] = listFolders(tmp_path)
    assert p_folder.name == "2026-12-25_100000"
    assert sorted(readFiles(p_folder)) == [
        *(f"company-{code}.md" for code in p_codes),
        "summary.md",
    ]
    assert capsys.readouterr().out.splitlines() == [
        "成功11件、失敗0件",
        f"結果のフォルダ: {p_folder}",
    ]


def test_006_AC_06_01_and_02_failure_is_shown_and_the_exit_code_is_one(
    tmp_path, capsys
):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)

    assert runCommand(p_deps, CODE) == 0
    assert "data fetch" not in capsys.readouterr().out

    assert runCommand(p_deps, "9999", CODE) == 1

    p_output = capsys.readouterr().out
    assert "成功1件、失敗1件" in p_output
    assert "失敗: 9999 一覧にない、python -m assethub data fetch 9999" in p_output
    assert set(readFiles(listFolders(tmp_path)[1])) == {
        "company-8035.md",
        "summary.md",
    }


def test_006_SPEC_24_unreadable_rule_makes_the_exit_code_one(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path, x_removed=("S-402",))
    builders.saveRunCompany(tmp_path)

    assert runCommand(p_deps, CODE) == 1
    assert len(listFolders(tmp_path)) == 1


def test_006_SPEC_06_unopened_saved_data_writes_no_results(tmp_path, capsys):
    p_deps = builders.buildRunDeps(tmp_path)

    assert runCommand(p_deps, CODE) == 1

    assert "失敗: 8035 保存データを開けない" in capsys.readouterr().out
    assert listFolders(tmp_path) == []


def test_006_SPEC_24_report_error_fails_only_that_company(tmp_path, monkeypatch):
    p_deps = builders.buildRunDeps(tmp_path)
    for code in (CODE, "5803"):
        builders.saveRunCompany(tmp_path, code, builders.buildWaveBars(110))
    p_original = company_report.buildCompanyReport

    def failFor8035(x_run, x_company):
        if x_company.company.code == CODE:
            raise RuntimeError("壊れた")
        return p_original(x_run, x_company)

    monkeypatch.setattr(company_report, "buildCompanyReport", failFor8035)

    assert runCommand(p_deps, CODE, "5803") == 1

    p_files = readFiles(listFolders(tmp_path)[0])
    assert set(p_files) == {"company-5803.md", "summary.md"}
    assert "予想外のエラー: RuntimeError" in p_files["summary.md"].decode()


def test_006_SPEC_24_unwritable_result_is_reported(tmp_path, capsys):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    (tmp_path / "timing").write_text("ファイル", encoding="utf-8")

    assert runCommand(p_deps, CODE) == 1

    assert "結果を書けない" in capsys.readouterr().err


def test_006_AC_29_01_second_run_leaves_the_first(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    runCommand(p_deps, CODE)
    [p_first] = listFolders(tmp_path)
    p_before = readFiles(p_first)

    runCommand(p_deps, CODE)

    p_folders = listFolders(tmp_path)
    assert [each.name for each in p_folders] == [
        "2026-12-25_100000",
        "2026-12-25_100000-2",
    ]
    assert readFiles(p_first) == p_before
    for folder in p_folders:
        for content in readFiles(folder).values():
            p_text = content.decode()
            assert "S-" in p_text
            assert "rules-sho.md 3" in p_text


def test_006_AC_14_02_files_of_judge_are_not_changed(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    p_judgeDir = tmp_path / "judge" / "runs" / "2026-12-24_100000"
    p_judgeDir.mkdir(parents=True)
    (p_judgeDir / "company-8035.md").write_text("投資対象", encoding="utf-8")
    p_before = readFiles(p_judgeDir)

    runCommand(p_deps, CODE)

    assert readFiles(p_judgeDir) == p_before
    [p_folder] = listFolders(tmp_path)
    p_texts = [content.decode() for content in readFiles(p_folder).values()]
    # judge の区分は読まず、合わせた点数も出さない。
    assert all("投資対象" not in text for text in p_texts)
    assert not any(re.search(r"点数|[0-9]点", text) for text in p_texts)


def test_006_AC_23_02_specified_price_is_not_kept(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    p_before = (tmp_path / "assethub.db").read_bytes()
    p_options = ("--buy", "8035=98765.4", "--term", "8035=短期", "--line", "8035=87654")
    runCommand(p_deps, CODE, *p_options)

    runCommand(p_deps, CODE)

    p_first, p_second = listFolders(tmp_path)
    assert "98,765.4円" in readFiles(p_first)["company-8035.md"].decode()
    p_others = [*readFiles(p_second).values(), *readFiles(tmp_path / "logs").values()]
    p_others.append(readFiles(p_first)["summary.md"])
    for content in p_others:
        p_text = content.decode()
        for price in ("98765", "98,765", "87654", "87,654"):
            assert price not in p_text
    assert (tmp_path / "assethub.db").read_bytes() == p_before


def test_006_AC_27_01_longer_line_is_used_without_changing_the_program(tmp_path):
    p_changes = {"moving_average": "{short: 5, middle: 25, long: 200}"}
    p_deps = builders.buildRunDeps(tmp_path, x_changes=p_changes)
    p_bars = builders.buildWaveBars()
    builders.saveRunCompany(tmp_path, x_bars=p_bars)

    runCommand(p_deps, CODE)

    p_report = readFiles(listFolders(tmp_path)[0])["company-8035.md"].decode()
    p_average = sum(bar.close for bar in p_bars[-200:]) / 200
    assert f"| 200日線 | {company_report.formatPrice(p_average)} |" in p_report
    assert "75日線" not in p_report


def test_006_SPEC_22_program_has_no_float_and_no_decimal_fraction():
    p_folder = Path(service.__file__).parent
    for path in p_folder.glob("*.py"):
        for node in ast.walk(ast.parse(path.read_text(encoding="utf-8"))):
            if isinstance(node, ast.Name):
                assert node.id != "float", path.name
            if isinstance(node, ast.Constant):
                assert not isinstance(node.value, float), path.name
                p_isNumber = isinstance(node.value, str) and re.fullmatch(
                    r"[0-9]*\.[0-9]+", node.value
                )
                assert not p_isNumber, path.name


# ログと中断


def readLogs(x_dataDir):
    return "\n".join(
        path.read_text(encoding="utf-8") for path in (x_dataDir / "logs").iterdir()
    )


def test_006_SPEC_25_run_is_logged_and_old_logs_are_deleted(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    p_logs = tmp_path / "logs"
    p_logs.mkdir()
    p_today = builders.RUN_TIME.date()
    p_names = [
        f"{(p_today - timedelta(days=days)).isoformat()}.log" for days in (90, 91)
    ]
    for name in p_names:
        (p_logs / name).write_text("前のログ\n", encoding="utf-8")

    runCommand(p_deps, "9999", CODE)

    assert (p_logs / p_names[0]).exists()
    assert not (p_logs / p_names[1]).exists()
    p_text = readLogs(tmp_path)
    assert "始め: 指定 9999、8035" in p_text
    assert "9999" in p_text
    assert "一覧にない" in p_text
    assert "終わり: 成功1件、失敗1件" in p_text


def test_006_SPEC_25_unwritable_log_does_not_stop_the_run(tmp_path, capsys):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    (tmp_path / "logs").write_text("ファイル", encoding="utf-8")

    assert runCommand(p_deps, CODE) == 0

    assert "ログを書けない" in capsys.readouterr().err
    assert len(listFolders(tmp_path)) == 1


@pytest.mark.parametrize("x_isWriting", [False, True])
def test_006_AC_29_02_interrupted_run_leaves_only_the_earlier_results(
    tmp_path, monkeypatch, capsys, x_isWriting
):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    runCommand(p_deps, CODE)
    [p_first] = listFolders(tmp_path)
    p_before = readFiles(p_first)
    capsys.readouterr()

    def interrupt(*x_args, **x_kwargs):
        raise KeyboardInterrupt

    if x_isWriting:
        # 一時フォルダに書き終えて、名前を変えるところ。
        monkeypatch.setattr(Path, "rename", interrupt)
    else:
        monkeypatch.setattr(service.conditions, "judgeAll", interrupt)

    assert runCommand(p_deps, CODE) == 1

    assert "中断しました" in capsys.readouterr().err
    assert listFolders(tmp_path) == [p_first]
    assert readFiles(p_first) == p_before
    assert "中断しました" in readLogs(tmp_path)


def test_006_SPEC_24_keys_do_not_appear_in_the_results(tmp_path, monkeypatch, capsys):
    p_key = "fake-key-for-timing"
    for name in ("ASSETHUB_EDINET_API_KEY", "ASSETHUB_JQUANTS_API_KEY"):
        monkeypatch.setenv(name, p_key)
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)

    runCommand(p_deps, CODE)

    p_output = "".join(capsys.readouterr())
    p_files = readFiles(listFolders(tmp_path)[0]).values()
    p_texts = [p_output, readLogs(tmp_path), *(each.decode() for each in p_files)]
    assert all(p_key not in text for text in p_texts)


def test_006_AC_26_03_half_year_forecast_has_its_own_table(tmp_path):
    p_deps = builders.buildRunDeps(tmp_path)
    builders.saveRunCompany(tmp_path)
    p_half = {"FSales2Q": "1900000000", "FOP2Q": "431000000"}
    p_noForecast = dict.fromkeys(("FSales", "FOP", "FOdP", "FNP"), "")
    saveStatements(
        tmp_path,
        fetch_builders.buildStatement("80350", "1", **(p_noForecast | p_half)),
    )

    p_section = getSection(
        buildReport(tmp_path, p_deps), "## 6. 会社の予想の履歴"
    ).splitlines()

    assert "### 2027年3月期 第2四半期累計（半期）" in p_section
    assert (
        "| 2026-08-07 | 第1四半期の決算 | 1,900百万円 | 431百万円 "
        "| 予想なし | 予想なし |"
    ) in p_section
