"""007: 「ルール・ログ」（ルールの変更と、操作ログ）。"""

import re
from datetime import date
from html import unescape
from urllib.parse import urlencode

import pytest
import yaml

from assethub.evaluate import rules as evaluate_rules
from assethub.screen import oplog, pages, rule_form, server
from assethub.timing import rules as timing_rules
from tests import timing_builders

CODE = "5801"
HOST = "127.0.0.1:8765"
ORIGIN = f"http://{HOST}"
TODAY = date(2027, 1, 2)
RULE_FILE = "rules-params.yaml"


@pytest.fixture
def deps(fakeClock, tmp_path):
    timing_builders.saveTimedCompany(tmp_path / "data", CODE)
    return timing_builders.buildDeps(tmp_path, fakeClock)


def readRuleText(x_deps):
    return (x_deps.contextDir / RULE_FILE).read_text(encoding="utf-8")


def save(x_deps, x_inputs, x_digest=None):
    p_digest = x_digest or rule_form.readFile(x_deps.contextDir).digest
    return rule_form.save(x_deps.contextDir, x_inputs, p_digest, TODAY)


def post(x_deps, x_inputs, x_origin=ORIGIN, x_host=HOST, x_path="/rules"):
    p_digest = rule_form.readFile(x_deps.contextDir).digest
    p_body = urlencode({"digest": p_digest, **x_inputs}).encode()
    p_status, _type, p_page = server.answerSave(
        x_deps, x_host, x_origin, x_path, p_body
    )
    return p_status, unescape(p_page.decode())


def ask(x_deps, x_target):
    p_status, _type, p_page = server.answer(x_deps, HOST, x_target)
    return p_status, unescape(p_page.decode())


def listHistory(x_deps, x_days=1):
    p_today = x_deps.clock.now().date()
    return oplog.readHistory(x_deps.dataDir, p_today, x_days).operations


# ルール


def test_007_SPEC_13_every_value_of_the_file_has_a_field():
    def listPaths(x_value, x_path=()):
        if not isinstance(x_value, dict):
            return [x_path]
        return [
            path
            for key, value in x_value.items()
            for path in listPaths(value, (*x_path, key))
        ]

    p_text = (timing_builders.CONTEXT_DIR / RULE_FILE).read_text(encoding="utf-8")
    p_expected = {
        ".".join(path)
        for path in listPaths(yaml.safe_load(p_text))
        # 版と更新日は自動で変わる。観点は分類なので、画面からは変えない。
        if path[0] not in ("version", "updated") and path[-1] != "view"
        if path[0] != "rules" or len(path) == 3
    }

    p_file = rule_form.readFile(timing_builders.CONTEXT_DIR)
    assert {field.name for field in rule_form.FIELDS} == p_expected
    assert p_file.missing == {}


def test_007_SPEC_13_the_form_shows_the_values_and_the_rule(deps):
    p_status, p_html = ask(deps, "/rules")

    assert p_status == 200
    for field in rule_form.FIELDS:
        assert f'name="{field.name}"' in p_html
    assert "過熱NG：株価が25日線の" in p_html


def test_007_SPEC_13_only_the_changed_value_is_rewritten(deps):
    p_before = readRuleText(deps).splitlines()

    p_result = save(deps, {"S-901.over": "１２", "S-903.parts": "3"})

    p_after = readRuleText(deps).splitlines()
    p_pairs = list(zip(p_before, p_after, strict=True))
    # 更新日は、もともと今日なら文字が変わらない。
    p_changed = [
        new for old, new in p_pairs if old != new or new.startswith("updated: ")
    ]
    assert p_result.changes == ("S-901 25日線からこの割合を超えたら過熱NG：10% → 12%",)
    assert len(p_changed) == 3
    assert p_changed[0].startswith("version: ")
    assert p_changed[1] == "updated: 2027-01-02"
    assert p_changed[2].startswith("S-901: {over: 0.12}")
    assert "# 25日線から" in p_changed[2]
    p_rules = timing_rules.readTimingRules(deps.contextDir)
    assert str(p_rules.number("S-901", "over")) == "0.12"


def test_007_SPEC_13_same_value_does_not_rewrite(deps):
    p_before = readRuleText(deps)

    p_result = save(deps, {"S-901.over": "10.0", "rules.BS-1.min": "1"})

    assert p_result.isSaved
    assert p_result.changes == ()
    assert readRuleText(deps) == p_before


def test_007_SPEC_13_lists_and_empty_values(deps):
    p_result = save(
        deps,
        {
            "bond_yield.value": "",
            "bond_yield.date": "",
            "excluded_sectors.names": "銀行業 情報・通信業",
            "S-908.rsi_over": "未定",
        },
    )
    assert len(p_result.changes) == 4
    p_rules = evaluate_rules.readRules(deps.contextDir)
    assert p_rules.isBondYieldMissing
    assert p_rules.get("B-306").names == ("銀行業", "情報・通信業")

    assert save(deps, {"bond_yield.value": "2.5"}).isSaved
    p_rules = evaluate_rules.readRules(deps.contextDir)
    assert str(p_rules.get("bond_yield").values["value"]) == "0.025"


@pytest.mark.parametrize(
    ("p_name", "p_value"),
    [
        ("S-903.parts", "abc"),
        ("S-903.parts", "2.5"),
        ("S-903.parts", "0"),
        ("S-903.parts", ""),
        ("S-907.goal", "100"),
        ("S-907.goal", "-5"),
        ("S-901.over", "5}, x: {y: 1"),
        ("S-901.over", "5 # x"),
        ("common.pass_years", "9"),
        ("timing.short_days", "30"),
        ("B-501.standard.discount_rate", "1"),
        ("bond_yield.date", "2026-13-01"),
        ("excluded_sectors.names", "ない業種"),
        ("C-203.grades", "Z"),
        ("C-201.grades", "S], x: ["),
        ("C-201.unmet_total_as", "S, A"),
    ],
)
def test_007_SPEC_14_wrong_value_saves_nothing(deps, p_name, p_value):
    p_before = readRuleText(deps)

    # 正しい変更が混ざっていても、1つの誤りで全部を止める。
    p_status, p_html = post(deps, {p_name: p_value, "S-906.hold_days": "45"})

    assert p_status == 400
    assert readRuleText(deps) == p_before
    assert 'aria-invalid="true"' in p_html
    # 入れた値は消えない。
    assert 'name="S-906.hold_days" inputmode="decimal" value="45"' in p_html
    assert listHistory(deps)[0].count(oplog.ERROR) >= 1


def test_007_SPEC_14_a_change_made_elsewhere_is_not_overwritten(deps):
    p_old = rule_form.readFile(deps.contextDir).digest
    assert save(deps, {"S-903.parts": "4"}).isSaved
    p_before = readRuleText(deps)

    p_result = save(deps, {"S-903.parts": "5"}, p_old)

    assert not p_result.isSaved
    assert "ほかでルールが変わった" in p_result.problem
    assert readRuleText(deps) == p_before


def test_007_SPEC_14_line_endings_and_bom_are_kept(deps):
    p_path = deps.contextDir / RULE_FILE
    p_bytes = b"\xef\xbb\xbf" + readRuleText(deps).replace("\n", "\r\n").encode()
    p_path.write_bytes(p_bytes)

    assert save(deps, {"S-903.parts": "4"}).isSaved

    p_after = p_path.read_bytes()
    assert p_after.startswith(b"\xef\xbb\xbfversion")
    assert p_after.count(b"\r\n") == p_after.count(b"\n") == p_bytes.count(b"\n")


def test_007_SPEC_14_a_broken_file_is_told_and_kept(deps):
    (deps.contextDir / RULE_FILE).write_text("a: [", encoding="utf-8")

    p_status, p_html = ask(deps, "/rules")

    assert p_status == 200
    assert "YAML として読めない" in p_html
    assert not rule_form.save(deps.contextDir, {}, "", TODAY).isSaved


def test_007_SPEC_14_a_failed_write_keeps_the_file(deps, monkeypatch):
    def fail(*x_args):
        raise PermissionError

    p_before = readRuleText(deps)
    monkeypatch.setattr(rule_form.os, "replace", fail)

    p_result = save(deps, {"S-903.parts": "4"})

    assert "PermissionError" in p_result.problem
    assert readRuleText(deps) == p_before
    assert list(deps.contextDir.glob("*.tmp")) == []


@pytest.mark.parametrize(
    ("p_origin", "p_host", "p_path", "p_status"),
    [
        ("http://evil.example", HOST, "/rules", 403),
        ("null", HOST, "/rules", 403),
        ("", HOST, "/rules", 403),
        ("http://127.0.0.1:9999", HOST, "/rules", 403),
        ("http://evil.example", "evil.example", "/rules", 403),
        (ORIGIN, HOST, "/", 405),
    ],
)
def test_007_R_03_other_sites_cannot_save(deps, p_origin, p_host, p_path, p_status):
    p_before = readRuleText(deps)

    assert post(deps, {"S-903.parts": "4"}, p_origin, p_host, p_path)[0] == p_status
    assert readRuleText(deps) == p_before


# 操作ログ


def test_007_SPEC_15_screen_operations_are_recorded(deps):
    ask(deps, f"/?code={CODE}&code=9999")
    ask(deps, f"/company?code={CODE}&price=1234")
    post(deps, {"S-903.parts": "4"})

    p_saved, p_company, p_compared = listHistory(deps)
    assert p_saved.name == "画面 ルールの変更"
    assert "3分の1 → 4分の1" in p_saved.lines[0].message
    assert p_company.detail == f"指定 {CODE}（買値かラインの入力あり）"
    assert p_compared.detail == f"指定 {CODE}、9999"
    assert p_compared.ending == "1社を表示、失敗1社"
    assert "9999" in next(
        each.place for each in p_compared.lines if "一覧にない" in each.message
    )


def test_007_SPEC_15_opening_without_an_operation_is_not_recorded(deps):
    for target in ("/", "/rules", "/logs", "/nothing", "/style.css"):
        ask(deps, target)

    assert listHistory(deps) == ()


def test_007_SPEC_15_an_unexpected_error_is_recorded_with_its_place(deps, monkeypatch):
    def fail(*x_args):
        raise ValueError("秘密の中身")

    monkeypatch.setattr(pages.service, "runTiming", fail)

    p_status, p_html = ask(deps, f"/?code={CODE}")

    assert p_status == 500
    assert 'href="/logs"' in p_html
    (p_operation,) = listHistory(deps)
    assert p_operation.count(oplog.ERROR) == 1
    p_message = p_operation.lines[0].message
    assert re.search(r"ValueError（assethub/screen/pages\.py:\d+）", p_message)
    assert "秘密" not in p_message


def writeLog(x_deps, x_lines):
    p_day = x_deps.clock.now().date()
    p_path = x_deps.dataDir / "logs" / f"{p_day}.log"
    p_path.parent.mkdir(parents=True, exist_ok=True)
    p_path.write_text(
        "".join(
            f"{p_day}T10:00:{index:02}+09:00\t{line}\n"
            for index, line in enumerate(x_lines)
        ),
        encoding="utf-8",
    )


def test_007_SPEC_16_lines_are_grouped_by_operation(deps):
    writeLog(
        deps,
        [
            "情報\tdata fetch\t始め",
            "情報\t画面 セクター比較\t始め: 指定 5801",
            "エラー\t画面 5801\t財務がない",
            "情報\t画面 セクター比較\t終わり: 0社を表示、失敗1社",
            "エラー\t5802\t株価 失敗",
            "情報\tdata fetch\t終わり: 成功0件、失敗1件",
            "情報\t評価の開始\t指定: 5801",
            "注意\t評価の終了\t中断しました",
            "情報\ttiming run\t始め: 指定 5801",
            "エラー\ttiming run\t予想外のエラー: ValueError",
            "情報\tjudge run\t始め: 指定 5801",
        ],
    )

    p_found = [
        (each.name, [line.message for line in each.lines], each.ending)
        for each in reversed(listHistory(deps))
    ]
    assert p_found == [
        ("data fetch", ["株価 失敗"], "成功0件、失敗1件"),
        ("画面 セクター比較", ["財務がない"], "0社を表示、失敗1社"),
        ("evaluate", ["中断しました"], "中断しました"),
        (
            "timing run",
            ["予想外のエラー: ValueError"],
            "予想外のエラー: ValueError",
        ),
        ("judge run", [], None),
    ]


def test_007_SPEC_16_the_log_can_be_narrowed_and_is_escaped(deps):
    writeLog(
        deps,
        [
            "情報\ttiming run\t始め: 指定 5801",
            "情報\ttiming run\t終わり: 成功1件、失敗0件",
            "情報\t画面 企業の詳細\t始め: 指定 5802",
            "エラー\t画面 5802\t<script>x</script>",
            "情報\t画面 企業の詳細\t終わり: 0社を表示、失敗1社",
            "壊れた行",
        ],
    )

    p_all = ask(deps, "/logs")[1]
    assert "timing run" in p_all
    assert "壊れた行" in p_all
    assert "timing run" not in ask(deps, "/logs?only=error")[1]
    assert "timing run" not in ask(deps, "/logs?source=screen")[1]
    assert "企業の詳細" not in ask(deps, "/logs?source=command")[1]
    p_raw = server.answer(deps, HOST, "/logs")[2].decode()
    assert "&lt;script&gt;" in p_raw
    assert "<script>x" not in p_raw
    assert ask(deps, "/logs?days=5")[0] == 400


# 画面の形


def test_007_SPEC_12_the_gauge_places_prices_in_order(deps):
    (deps.dataDir / "timing").mkdir(exist_ok=True)
    (deps.dataDir / "timing" / "targets.yaml").write_text(
        f"'{CODE}': {{fair: 1100, tentative: 1000, main: 900, date: 2026-12-01,"
        " mode: manual}\n",
        encoding="utf-8",
    )

    p_html = ask(deps, f"/company?code={CODE}&with={CODE}")[1]

    assert 'class="gauge"' in p_html
    p_label = re.search(r'aria-label="(本命 900円[^"]*)"', p_html)[1]
    assert p_label.index("本命") < p_label.index("打診") < p_label.index("適正")
    # 中の書き方の制限（CSP）で止まる、style の属性は使わない。
    assert " style=" not in p_html


def test_007_SPEC_12_choosing_and_the_result_are_one_page(deps):
    p_html = ask(deps, f"/?code={CODE}")[1]

    assert "<nav" not in p_html
    assert "比べる会社を選び直す" in p_html
    assert "会社の一覧" in p_html
    assert f"/company?code={CODE}" in p_html
