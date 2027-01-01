"""007: セクター比較と企業の詳細の画面。"""

import re
import socket
import threading
from contextlib import closing
from html import unescape
from http.client import HTTPConnection
from urllib.parse import quote, urlencode

import pytest

from assethub import __main__ as entry
from assethub import db
from assethub.evaluate import comparison, overview_report
from assethub.judge import company_report as judge_report
from assethub.judge import service as judge_service
from assethub.judge.service import Deps
from assethub.screen import cli, glossary, markup, pages, server
from assethub.timing import cli as timing_cli
from tests import evaluate_builders, judge_builders, timing_builders

CODE = "5801"
OTHER_CODE = "5802"
SECTOR = "非鉄金属"
HOST = "127.0.0.1:8765"


@pytest.fixture
def deps(fakeClock, tmp_path):
    for code in (CODE, OTHER_CODE):
        timing_builders.saveTimedCompany(tmp_path / "data", code)
    return timing_builders.buildDeps(tmp_path, fakeClock)


def ask(x_deps, x_path, *x_pairs, x_host=HOST):
    """(状態, 本文)。"""
    p_query = f"?{urlencode(x_pairs)}" if x_pairs else ""
    p_status, _type, p_body = server.answer(x_deps, x_host, x_path + p_query)
    return p_status, p_body.decode()


def toText(x_html):
    """タグを外した文字。空白は比べない。"""
    return squeeze(unescape(re.sub(r"<[^>]*>", "", x_html)))


def squeeze(x_text):
    return re.sub(r"[\sⓘ]+", "", x_text)


def listValues(x_text):
    """文書の、表の欄と箇条書きの中身。"""
    p_values = []
    for line in x_text.splitlines():
        if markup.classify(line) == "table" and not markup.isRule(line):
            p_values += markup.splitRow(line)
        elif markup.classify(line) == "list":
            p_values.append(line.strip().removeprefix("- "))
    return p_values


def assertShown(x_document, x_html):
    """長い理由は説明の中に分かれるので、状態と理由の両方があればよい。"""
    p_text = toText(x_html)
    for value in listValues(x_document):
        p_label, p_rest = (*value.split("：", 1), "")[:2]
        p_gap = markup.GAP_PATTERN.fullmatch(value) or (
            markup.GAP_PATTERN.fullmatch(p_rest)
        )
        p_needed = [p_label, p_rest] if p_rest else [value]
        if p_gap is not None:
            p_needed = [part for part in (p_gap[1], p_gap[2]) if part]
            if p_rest and p_gap.string == p_rest:
                p_needed.append(p_label)
        for part in p_needed:
            assert squeeze(part) in p_text, value


def listFiles(x_dir):
    return {path: path.read_bytes() for path in x_dir.rglob("*") if path.is_file()}


# 値の一致


def test_007_SPEC_05_company_page_has_every_value_of_the_two_reports(deps):
    timing_cli.main(["run", CODE, OTHER_CODE], deps)
    p_file = next(deps.dataDir.glob(f"timing/runs/*/company-{CODE}.md"))
    p_run = judge_service.runJudge(deps, [CODE, OTHER_CODE])
    p_judged = judge_report.buildCompanyReport(p_run, p_run.companies[0])

    p_status, p_html = ask(
        deps, "/company", ("code", CODE), ("with", CODE), ("with", OTHER_CODE)
    )

    assert p_status == 200
    assertShown(p_file.read_text(encoding="utf-8"), p_html)
    assertShown(p_judged, p_html)


def test_007_SPEC_03_sector_page_has_every_value_of_the_comparison(deps):
    p_run = judge_service.runJudge(deps, [CODE, OTHER_CODE])
    p_compared = overview_report.buildComparison(p_run.evaluateRun)

    p_status, p_html = ask(
        deps, "/", ("sector", SECTOR), ("code", CODE), ("code", OTHER_CODE)
    )

    assert p_status == 200
    p_text = toText(p_html)
    for line in p_compared.splitlines():
        if line.startswith("### ") and "会社" not in line:
            assert line[4:] in p_text
        elif line.startswith((f"| {CODE}", "- 中央値：")):
            for value in markup.splitRow(line) or [line.removeprefix("- 中央値：")]:
                p_gap = markup.GAP_PATTERN.fullmatch(value)
                p_part = value if p_gap is None else p_gap[1]
                assert p_part == "-" or squeeze(p_part) in p_text, line


def test_007_SPEC_08_the_pages_write_nothing(deps):
    p_before = listFiles(deps.dataDir)

    ask(deps, "/", ("sector", SECTOR), ("code", CODE))
    ask(deps, "/company", ("code", CODE), ("price", "1234"), ("term", "短期"))

    assert listFiles(deps.dataDir) == p_before


# セクター比較


def test_007_SPEC_02_sector_lists_the_companies_with_what_is_missing(deps):
    with closing(db.connect(deps.dataDir / "assethub.db")) as p_conn:
        evaluate_builders.saveCompany(p_conn, "5706", "架空製錬", SECTOR)

    _status, p_html = ask(deps, "/", ("sector", SECTOR))

    assert f'value="{CODE}" checked' in p_html
    assert 'value="5706">' in p_html
    assert "財務と株価がない" in p_html
    # 選ぶまでは計算しない。
    assert "項目ごとの比較" not in p_html


def test_007_SPEC_02_code_can_be_entered_from_another_sector(deps):
    timing_builders.saveTimedCompany(deps.dataDir, "6501", "電気機器")

    _status, p_html = ask(
        deps, "/", ("sector", SECTOR), ("code", CODE), ("extra", "6501、9999")
    )

    p_text = toText(p_html)
    assert "架空の6501社" in p_text
    assert "一覧にない" in p_text
    assert 'value="6501 9999"' in p_html


def test_007_SPEC_03_no_target_is_told(deps):
    p_content = {**judge_builders.buildAssessment(), "rating": "C"}
    for code in (CODE, OTHER_CODE):
        judge_builders.saveYaml(
            judge_builders.getQualitativePath(deps.dataDir, code),
            judge_builders.buildQualitative(code, draft=p_content, confirmed=p_content),
        )

    _status, p_html = ask(deps, "/", ("code", CODE), ("code", OTHER_CODE))

    assert "このセクターに投資対象なし" in p_html


def test_007_SPEC_02_no_saved_list_shows_the_command(fakeClock, tmp_path):
    p_deps = timing_builders.buildDeps(tmp_path, fakeClock)

    p_status, p_html = ask(p_deps, "/")
    assert p_status == 200
    assert "python -m assethub data list" in p_html
    assert not p_deps.dataDir.exists()


@pytest.mark.parametrize(
    "p_path, p_pairs",
    [
        ("/", [("sector", "ない業種")]),
        ("/", [("extra", "../etc")]),
        ("/company", []),
        ("/company", [("code", CODE), ("code", OTHER_CODE)]),
        ("/company", [("code", CODE), ("price", "0"), ("term", "短期")]),
        ("/company", [("code", CODE), ("price", "abc"), ("term", "短期")]),
        ("/company", [("code", CODE), ("price", "100"), ("term", "中期")]),
    ],
)
def test_007_SPEC_08_wrong_input_is_told(deps, p_path, p_pairs):
    p_status, p_html = ask(deps, p_path, *p_pairs)

    assert p_status == 400
    assert "表示できません" in p_html


# 企業の詳細


def test_007_SPEC_04_the_two_judgements_are_apart(deps):
    _status, p_html = ask(deps, "/company", ("code", CODE))

    p_verdicts = re.findall(r'<p class="verdict">(.*?)</p>', p_html)
    assert len(p_verdicts) == 2
    assert "会社の質と価格" in p_html
    assert "今が買い時か" in p_html


def test_007_SPEC_05_the_purchase_makes_the_exit_line(fakeClock, tmp_path):
    timing_builders.saveTimedCompany(tmp_path / "data", CODE)
    p_deps = timing_builders.buildDeps(
        tmp_path, fakeClock, {"loss_rate: 未定": "loss_rate: 0.08"}
    )

    _status, p_html = ask(
        p_deps,
        "/company",
        ("code", CODE),
        ("price", "1,000"),
        ("line", "998"),
        ("term", "短期"),
    )

    assert "買値からの撤退ライン：920.00円（終値は下回っていない）" in toText(p_html)
    assert "根拠にしたライン：998円（終値は下回っている）" in toText(p_html)


def test_007_SPEC_04_missing_financials_show_the_command(deps):
    with closing(db.connect(deps.dataDir / "assethub.db")) as p_conn:
        evaluate_builders.saveCompany(p_conn, "5706", "架空製錬", SECTOR)
        timing_builders.savePrices(p_conn, "5706", timing_builders.listClimb(400))

    p_status, p_html = ask(deps, "/company", ("code", "5706"))

    assert p_status == 200
    assert "python -m assethub data fetch 5706" in p_html
    assert "python -m assethub timing fetch 5706" in p_html
    assert "需給の条件が足りない" in p_html


def test_007_SPEC_04_unknown_company_is_told(deps):
    p_status, p_html = ask(deps, "/company", ("code", "9999"))

    assert p_status == 200
    assert "一覧にない" in p_html


def test_007_SPEC_10_the_list_shows_the_registered_prices(fakeClock, tmp_path):
    timing_builders.saveTimedCompany(tmp_path / "data", CODE)
    p_deps = timing_builders.buildDeps(
        tmp_path, fakeClock, {"loss_rate: 未定": "loss_rate: 0.08"}
    )
    (p_deps.dataDir / "timing").mkdir()
    (p_deps.dataDir / "timing" / "targets.yaml").write_text(
        f"'{CODE}': {{fair: 1100, tentative: 1000, main: 900, date: 2026-12-01,"
        " technical: <b>押し目</b>}\n",
        encoding="utf-8",
    )

    _status, p_html = ask(p_deps, "/", ("code", CODE))

    p_text = toText(p_html)
    assert "打診圏" in p_text
    assert "本命：900円" in p_text
    assert "打診：920円" in p_text
    assert "テクニカル：<b>押し目</b>" in p_text
    assert "<b>押し目</b>" not in p_html
    assert "価格を登録した1社をまとめて見る" in p_text
    assert f'href="/?code={CODE}"' in p_html


# 説明


def test_007_SPEC_06_every_compared_item_and_field_has_a_note(deps):
    p_notes = glossary.readNotes(deps.contextDir)

    for rule in comparison.COLUMN_RULES:
        assert rule.label in p_notes, rule.label
    for name in pages.SUMMARY_FIELDS:
        assert name in p_notes or name in ("印", "失敗の理由"), name
    for ruleId in ("BS-1", "PL-8", "CF-6", "B-310", "B-502", "C-201", "S-402"):
        assert p_notes[ruleId].source.startswith("context/"), ruleId


def test_007_SPEC_06_every_button_has_its_note(deps):
    for path, name in (("/", "code"), ("/company", "code")):
        _status, p_html = ask(deps, path, (name, CODE))
        p_targets = set(re.findall(r'popovertarget="([^"]+)"', p_html))
        p_ids = re.findall(r'popover id="([^"]+)"', p_html)
        assert p_targets == set(p_ids)
        assert len(p_ids) == len(set(p_ids))


# 文書の変換


def test_007_SPEC_07_gaps_are_marked_and_keep_the_reason():
    p_markup = markup.Markup({})

    assert '<span class="gap">データ不足</span>' in p_markup.value(
        "データ不足（書類に記載がない）"
    )
    assert "書類に記載がない" in p_markup.value("データ不足（書類に記載がない）")
    p_long = "長い理由" * 10
    assert "popovertarget" in p_markup.value(f"データ不足（{p_long}）")
    assert p_long in p_markup.buildTips()
    assert "gap" not in p_markup.value("0円")


def test_007_R_01_texts_are_escaped(deps):
    p_bad = "<script>alert(1)</script>"
    with closing(db.connect(deps.dataDir / "assethub.db")) as p_conn:
        evaluate_builders.saveCompany(p_conn, "5706", p_bad, SECTOR)

    p_pages = [
        ask(deps, "/", ("sector", SECTOR), ("code", "5706"))[1],
        ask(deps, "/company", ("code", "5706"))[1],
        ask(deps, "/", ("sector", p_bad))[1],
        markup.Markup({}).document(f"# {p_bad}\n\n- {p_bad}\n\n| {p_bad} |\n\n{p_bad}"),
    ]

    for page in p_pages:
        assert p_bad not in page
        assert "&lt;script&gt;" in page


def test_007_SPEC_05_documents_become_nested_lists_and_tables():
    p_html = markup.Markup({}).document(
        "- 一\n  - 二\n    続き\n- 三\n\n1. 四\n\n| 見出し |\n| --- |\n| a \\| b |\n\n```yaml\n# x\n\n- y\n```"
    )

    assert p_html == (
        "<ul><li>一<ul><li>二<br>続き</li></ul></li><li>三</li></ul>"
        '<ul><li class="number">1. 四</li></ul>'
        '<div class="scroll" tabindex="0"><table><thead><tr><th scope="col">見出し'
        "</th></tr></thead><tbody><tr><td>a | b</td></tr></tbody></table></div>"
        '<pre tabindex="0"><code># x\n\n- y</code></pre>'
    )


# サーバー


def test_007_R_02_only_this_computer_can_ask(deps):
    assert server.HOST == "127.0.0.1"
    for host in ("127.0.0.1:8765", "localhost:80", "LOCALHOST"):
        assert ask(deps, "/", x_host=host)[0] == 200, host
    for host in ("evil.example", "127.0.0.1.evil.example", "", "localhost:x"):
        assert ask(deps, "/", x_host=host)[0] == 403, host


def test_007_SPEC_09_server_answers_reads_only(deps):
    with server.ScreenServer(deps, 0) as p_server:
        p_thread = threading.Thread(target=p_server.serve_forever)
        p_thread.start()
        try:
            p_results = {}
            for method, path in (
                ("GET", f"/?sector={quote(SECTOR)}"),
                ("HEAD", "/"),
                ("GET", "/style.css"),
                ("GET", "/screen.js"),
                ("GET", "/../assethub.db"),
                ("POST", "/"),
            ):
                p_conn = HTTPConnection("127.0.0.1", p_server.server_port, timeout=10)
                p_conn.request(method, path)
                p_response = p_conn.getresponse()
                p_results[method, path] = (p_response.status, p_response.read())
                if method == "GET":
                    p_policy = p_response.getheader("Content-Security-Policy")
                    assert "default-src 'none'" in p_policy
                p_conn.close()
        finally:
            p_server.shutdown()
            p_thread.join()

    assert [status for status, _body in p_results.values()] == [
        200,
        200,
        200,
        200,
        404,
        501,
    ]
    assert p_results["HEAD", "/"][1] == b""


def test_007_SPEC_08_an_unexpected_error_shows_only_its_kind(deps, monkeypatch):
    def fail(*x_args):
        raise ValueError("秘密の中身")

    monkeypatch.setattr(pages.service, "runTiming", fail)

    p_status, p_html = ask(deps, "/company", ("code", CODE))

    assert p_status == 500
    assert "ValueError" in p_html
    assert "秘密" not in p_html


# 命令


@pytest.mark.parametrize(
    "p_words",
    [["--port"], ["--port", "0"], ["--port", "70000"], ["--port", "x"], ["5801"]],
)
def test_007_SPEC_01_wrong_usage(p_words, deps, capsys):
    assert entry.main(["screen", *p_words], deps) == 2
    assert cli.USAGE in capsys.readouterr().err


def test_007_SPEC_01_port_in_use_is_told(deps, capsys):
    with socket.socket() as p_socket:
        p_socket.bind(("127.0.0.1", 0))
        p_socket.listen()
        p_port = p_socket.getsockname()[1]

        assert cli.main(["--port", str(p_port)], deps) == 1

    assert "--port で指定する" in capsys.readouterr().err


def test_007_SPEC_01_interruption_is_the_normal_end(deps, monkeypatch, capsys):
    def interrupt(_self):
        raise KeyboardInterrupt

    monkeypatch.setattr(server.ScreenServer, "serve_forever", interrupt)
    with socket.socket() as p_socket:
        p_socket.bind(("127.0.0.1", 0))
        p_port = p_socket.getsockname()[1]

    assert isinstance(deps, Deps)
    assert cli.main(["--port", str(p_port)], deps) == 0
    p_out = capsys.readouterr().out
    assert f"http://127.0.0.1:{p_port}/" in p_out
    assert "画面を終わりました" in p_out
