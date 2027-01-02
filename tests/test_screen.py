"""007: セクター比較と企業の詳細の画面。"""

import re
import socket
import threading
from contextlib import closing
from dataclasses import replace
from datetime import date
from decimal import Decimal
from html import unescape
from http.client import HTTPConnection
from urllib.parse import quote, urlencode

import pytest

from assethub import __main__ as entry
from assethub import db
from assethub.data import store
from assethub.evaluate import comparison, overview_report
from assethub.integrations import jquants
from assethub.judge import company_report as judge_report
from assethub.judge import service as judge_service
from assethub.judge.service import Deps
from assethub.screen import cli, glossary, markup, pages, server
from assethub.timing import cli as timing_cli
from assethub.timing import saved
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
    p_document = p_file.read_text(encoding="utf-8")
    for note in pages.HIDDEN_NOTES:
        # 毎回同じ注意は、ファイルだけに出す（007-SPEC-17）。
        assert note in p_document
        assert note.removeprefix("- ") not in p_html
        p_document = p_document.replace(note, "")
    assertShown(p_document, p_html)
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


def test_007_SPEC_08_the_pages_write_only_the_log(deps):
    p_before = listFiles(deps.dataDir) | listFiles(deps.contextDir)

    ask(deps, "/", ("sector", SECTOR), ("code", CODE))
    ask(deps, "/company", ("code", CODE), ("price", "1234"), ("term", "短期"))
    ask(deps, "/rules")
    ask(deps, "/logs")

    p_after = listFiles(deps.dataDir) | listFiles(deps.contextDir)
    p_added = p_after.keys() - p_before.keys()
    assert [path.parent.name for path in p_added] == ["logs"]
    assert {path: p_after[path] for path in p_before} == p_before
    # 買値は残さない。
    assert "1234" not in p_added.pop().read_text(encoding="utf-8")


# セクター比較


def saveTargets(x_deps, *x_codes):
    p_path = x_deps.dataDir / "timing" / "targets.yaml"
    p_path.parent.mkdir(exist_ok=True)
    p_path.write_text(
        "".join(
            f"'{code}': {{fair: 1100, tentative: 1000, main: 900, date: 2026-12-01}}\n"
            for code in x_codes
        ),
        encoding="utf-8",
    )


def test_007_SPEC_02_sector_lists_the_companies_with_what_is_missing(deps):
    with closing(db.connect(deps.dataDir / "assethub.db")) as p_conn:
        evaluate_builders.saveCompany(p_conn, "5706", "架空製錬", SECTOR)

    _status, p_html = ask(deps, "/pick", ("sector", SECTOR))

    assert f'value="{CODE}">' in p_html
    assert 'value="5706" data-lacking>' in p_html
    assert "財務と株価がない" in p_html
    assert re.findall(r'data-codes="(.*?)"', p_html) == ["5706"]
    # 選ぶだけでは計算せず、操作ログにも残さない。
    assert not (deps.dataDir / "logs").exists()


def test_007_SPEC_02_the_first_page_lists_the_registered_companies(deps):
    saveTargets(deps, OTHER_CODE, CODE)

    _status, p_html = ask(deps, "/")

    assert "会社の一覧" in p_html
    # 登録した順で、印が付いている。
    assert re.findall(r'value="(\w+)" checked', p_html) == [OTHER_CODE, CODE]
    # 登録した会社に戻すボタンと、業種を選ぶ欄は出さない。
    p_other = ask(deps, "/", ("code", CODE))[1]
    for html in (p_html, p_other):
        assert "に戻す" not in html
        assert "東証33業種" not in html
        assert (
            "<select" not in html.split('class="card chooser"')[1].split("</form>")[0]
        )


def test_007_SPEC_02_nothing_registered_opens_the_chooser(deps):
    _status, p_html = ask(deps, "/")

    assert '<details class="card chooser" open>' in p_html
    assert 'class="add-code"' in p_html
    assert "会社の一覧</h2>" not in p_html


def test_007_SPEC_03_every_sector_has_its_own_part_below_the_list(deps):
    timing_builders.saveTimedCompany(deps.dataDir, "6501", "電気機器")

    _status, p_html = ask(
        deps, "/", ("code", "6501"), ("code", CODE), ("code", OTHER_CODE)
    )

    p_list, p_sectors = p_html.split("業種ごとの比較</h2>")
    assert "会社の一覧" in p_list
    p_blocks = p_sectors.split('<section class="sector-block">')[1:]
    assert ["電気機器" in p_blocks[0], SECTOR in p_blocks[1]] == [True, True]
    # 1社だけでも値を出し、順位と中央値は出さない。
    assert 'class="matrix"' in p_blocks[0]
    assert "中央値" not in p_blocks[0]
    assert 'class="rank' not in p_blocks[0]
    assert "中央値" in p_blocks[1]
    for block in p_blocks:
        for label in ("ROA", "PER", "PBR", *(each[0] for each in pages.MARGIN_ROWS)):
            assert f'<th scope="row">{label}' in block
    assert re.findall(r'data-sector="(.*?)"', p_sectors) == ["電気機器", SECTOR]


def test_007_SPEC_02_an_unlisted_company_stays_chosen(deps):
    _status, p_html = ask(deps, "/", ("code", CODE), ("code", "9999"))

    assert "一覧にない" in toText(p_html)
    for code in (CODE, "9999"):
        assert f'value="{code}" checked' in p_html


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
        ("/pick", [("sector", "ない業種")]),
        ("/", [("code", "../etc")]),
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


def test_007_SPEC_03_margin_ratios_are_shown_after_the_fetch(deps):
    p_row = jquants.MarginRow(date(2026, 12, 18), Decimal(80), Decimal(100))
    p_full = replace(
        p_row,
        neg_long=Decimal(30),
        neg_short=Decimal(20),
        total_long=Decimal(110),
        total_short=Decimal(120),
    )
    p_price = jquants.PriceRow(
        date(2026, 12, 18), Decimal(1000), None, None, volume=Decimal(500)
    )
    p_texts = []
    for row in (p_row, p_full):
        with closing(db.connect(deps.dataDir / "assethub.db")) as p_conn:
            saved.saveMargins(p_conn, CODE, [row], timing_builders.NOW)
            store.saveVolumes(p_conn, CODE, [p_price] if row is p_full else [])
        p_texts.append(ask(deps, "/", ("code", CODE))[1])

    assert "1社の信用残高と売買高を取得" in p_texts[0]
    assert "売買高を取得" not in p_texts[1]
    for value in ("0.80倍", "1.50倍", "0.92倍"):
        assert value in p_texts[1]


def test_007_SPEC_03_an_excluded_sector_shows_values_without_ranks(deps):
    for code in ("8306", "8316"):
        timing_builders.saveTimedCompany(deps.dataDir, code, "銀行業")

    _status, p_html = ask(deps, "/", ("code", "8306"), ("code", "8316"))

    p_block = p_html.split('<section class="sector-block">')[1]
    assert "対象外の業種" in p_block
    assert '<th scope="row">ROA' in p_block
    assert 'class="rank' not in p_block


def test_007_SPEC_20_companies_of_different_sectors_are_ranked_together(deps):
    for code, sector in (("6501", "電気機器"), ("8306", "銀行業")):
        timing_builders.saveTimedCompany(deps.dataDir, code, sector)
    p_pairs = [("code", code) for code in (CODE, "6501", "8306")]

    _status, p_html = ask(deps, "/", *p_pairs)

    p_block = p_html.split('<section class="crossing">')[1].split("</section>")[0]
    assert p_block.count('<th scope="col" data-code=') == 3
    for text in (SECTOR, "電気機器", "銀行業", "中央値", 'class="rank'):
        assert text in p_block
    # 対象外の業種の会社は、値だけで順位を付けない。
    p_row = re.search(r'<tr><th scope="row">ROE.*?</tr>', p_block)[0]
    p_cells = p_row.split("<td")[2:]
    assert [('class="rank' in each) for each in p_cells] == [True, True, False]
    # 1つの業種だけなら、業種ごとの表と同じなので出さない。
    assert "crossing" not in ask(deps, "/", ("code", CODE), ("code", OTHER_CODE))[1]


def test_007_SPEC_21_the_list_tells_why_it_is_undeterminable(deps):
    # 対象外の業種は、価格も計算できない。
    timing_builders.saveTimedCompany(deps.dataDir, "8306", "銀行業")

    _status, p_html = ask(deps, "/", ("code", "8306"), ("code", OTHER_CODE))

    p_rows = p_html.split('<table class="cards">')[1].split("</table>")[0]
    p_first, p_second = (toText(row) for row in p_rows.split("<tr data-code")[1:])
    assert "理由：堀や経営者を見る定性評価を、まだ確定していない" in p_second
    assert "財務の合格ライン（仮）：" in p_second
    assert p_first.count("価格を自動で計算できない") == 1
    assert "自分で価格を決める" in p_first
    assert "価格を自動で計算できない" not in p_second
    assert "バフェットのルールで自動計算" in p_second
    assert "計算した適正" not in p_second


def test_007_SPEC_25_the_tables_follow_the_order_of_the_url(deps):
    """画面の並べ替えは、証券コードの印を使って列と行を動かす。"""
    _status, p_html = ask(deps, "/", ("code", OTHER_CODE), ("code", CODE))

    p_order = [OTHER_CODE, CODE]
    assert re.findall(r'<tr data-code="(\w+)"', p_html) == p_order
    assert re.findall(r'<th scope="col" data-code="(\w+)"', p_html) == p_order


def test_007_SPEC_02_the_chosen_companies_are_below_the_ways_to_add(deps):
    _status, p_html = ask(deps, "/", ("code", CODE))

    p_places = [
        p_html.index(each)
        for each in ("add-code", "candidates", "chosen-list", 'main">選')
    ]
    assert p_places == sorted(p_places)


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


def test_007_SPEC_04_missing_financials_show_the_fetch_button(deps):
    with closing(db.connect(deps.dataDir / "assethub.db")) as p_conn:
        evaluate_builders.saveCompany(p_conn, "5706", "架空製錬", SECTOR)
        timing_builders.savePrices(p_conn, "5706", timing_builders.listClimb(400))

    p_status, p_html = ask(deps, "/company", ("code", "5706"))

    assert p_status == 200
    assert 'class="fetch" data-codes="5706"' in p_html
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
        " mode: manual, technical: <b>押し目</b>}\n",
        encoding="utf-8",
    )

    _status, p_html = ask(p_deps, "/", ("code", CODE))

    p_text = toText(p_html)
    assert "打診圏" in p_text
    assert "本命：900円" in p_text
    assert "打診：920円" in p_text
    assert "テクニカル：<b>押し目</b>" in p_text
    assert "<b>押し目</b>" not in p_html


# 説明


def test_007_SPEC_06_every_compared_item_and_field_has_a_note(deps):
    p_notes = glossary.readNotes(deps.contextDir)

    for rule in comparison.SCREEN_RULES:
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


def test_007_SPEC_24_signs_have_their_own_colors():
    p_markup = markup.Markup({})

    assert 'class="num plus">+7.3％<' in p_markup.value("+7.3％")
    assert 'class="num minus">-1.8％<' in p_markup.value("-1.8％")
    for text in ("2,553.5円", "0.0％", "+0.0ポイント", "-0.0％"):
        assert 'class="num">' in p_markup.value(text)
    assert "num" not in p_markup.value("-")
    # 符号のない割安度は、プラスの値。
    assert 'class="num plus">43.0％<' in p_markup.labeled("割安度：43.0％")
    assert p_markup.value("-7.2％（3年の値）").endswith("<small>（3年の値）</small>")
    # 文の中の数値は、黒のまま。
    assert "num" not in p_markup.value("押し目を待ち、-8%で逆指値")


def test_007_SPEC_24_sentences_start_on_their_own_lines():
    p_html = markup.Markup({}).value("追わない。押し目を待つ（売らない。待つ）。終わり")

    assert re.findall(r'<span class="sentence">(.*?)</span>', p_html) == [
        "追わない。",
        "押し目を待つ（売らない。待つ）。",
        "終わり",
    ]
    assert "sentence" not in markup.Markup({}).value("1つだけの文。")


def test_007_R_01_texts_are_escaped(deps):
    p_bad = "<script>alert(1)</script>"
    with closing(db.connect(deps.dataDir / "assethub.db")) as p_conn:
        evaluate_builders.saveCompany(p_conn, "5706", p_bad, SECTOR)

    p_pages = [
        ask(deps, "/", ("sector", SECTOR), ("code", "5706"))[1],
        ask(deps, "/company", ("code", "5706"))[1],
        ask(deps, "/pick", ("sector", p_bad))[1],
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


def test_007_SPEC_09_server_answers_reads_and_the_rule_form_only(deps):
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
        403,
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


@pytest.mark.parametrize("x_isLacking", [True, False])
def test_007_SPEC_18_the_company_page_always_has_the_fetch_button(
    deps, monkeypatch, x_isLacking
):
    monkeypatch.setattr(pages, "isMarginLacking", lambda _company: x_isLacking)

    _status, p_html = ask(deps, "/company", ("code", CODE))

    p_gaps = re.search(r'<div class="[^"]*gaps">.*?</div>', p_html)[0]
    assert f'class="fetch" data-codes="{CODE}"' in p_gaps
    assert ("足りないデータがある" in p_gaps) == x_isLacking
    assert ("最新のデータを取得" in p_gaps) != x_isLacking


def test_007_SPEC_27_every_headed_item_can_be_folded(deps):
    timing_builders.saveTimedCompany(deps.dataDir, "6501", "電気機器")
    p_codes = [("code", each) for each in ("6501", CODE, OTHER_CODE)]

    for path, pairs in (("/", p_codes), ("/company", [("code", CODE)])):
        _status, p_html = ask(deps, path, *pairs)

        p_keys = re.findall(
            r'<details class="fold" data-fold="(.*?)" open><summary><h[23]>', p_html
        )
        # 札、大きな見出し、業種の見出しは、どれもたためる項目の見出し。
        p_cards = re.findall(r'<(?:section|div) class="card[^>]*>(.{20})', p_html)
        assert set(p_cards) <= {'<details class="fold'}
        assert p_keys
        assert p_html.count("<h2>") == p_html.count("<summary><h2>")
        assert len(p_keys) == p_html.count('class="fold"')
        # 同じ名前だと、片方を閉じたときに両方が閉じてしまう。
        assert len(p_keys) == len(set(p_keys))
        if path == "/":
            assert {
                "会社の一覧",
                "業種をまたいだ比較",
                "業種ごとの比較",
                f"業種：{SECTOR}",
            } <= set(p_keys)


def test_007_SPEC_28_the_name_and_the_logo_are_on_every_page(deps):
    _status, p_html = ask(deps, "/")

    assert "｜FinScope</title>" in p_html
    assert p_html.count('"/logo.svg"') == 2
    p_status, p_type, p_body = server.answer(deps, HOST, "/logo.svg")
    assert (p_status, p_type) == (200, "image/svg+xml")
    assert b"<svg" in p_body
