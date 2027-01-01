"""007: 企業の詳細の、価格の登録と、信用倍率の推移。"""

import json
import re
from contextlib import closing
from dataclasses import replace
from datetime import date
from decimal import Decimal
from html import unescape
from urllib.parse import urlencode

import pytest

from assethub import db
from assethub.data import store
from assethub.integrations import jquants
from assethub.screen import margin_chart, oplog, server, target_form
from assethub.timing import margins, saved, targets
from tests import timing_builders

CODE = "5801"
OTHER_CODE = "5802"
HOST = "127.0.0.1:8765"
ORIGIN = f"http://{HOST}"
PRICES = {"fair": "1,200", "tentative": "１１００", "main": "1000円"}
FILE = (
    "# 説明の行\n"
    "'5802':  # となりの会社\n"
    "  fair: 900\n"
    "  tentative: 800  # 打診の理由\n"
    "  main: 700\n"
    "  date: 2026-12-01\n"
    "  category: '守り'\n"
    "  fundamental: '受注''を見る'\n"
)


@pytest.fixture
def deps(fakeClock, tmp_path):
    for code in (CODE, OTHER_CODE):
        timing_builders.saveTimedCompany(tmp_path / "data", code)
    return timing_builders.buildDeps(tmp_path, fakeClock)


def getPath(x_deps):
    return x_deps.dataDir / "timing" / "targets.yaml"


def writeFile(x_deps, x_text):
    getPath(x_deps).parent.mkdir(exist_ok=True)
    getPath(x_deps).write_bytes(x_text.encode())


def post(x_deps, x_code=CODE, x_origin=ORIGIN, **x_inputs):
    """画面と同じように送る。(状態, 応答)。"""
    p_digest = target_form.toDigest(target_form.readBytes(x_deps.dataDir))
    p_body = urlencode({"code": x_code, "digest": p_digest, **x_inputs}).encode()
    p_status, p_type, p_text = server.answerSave(
        x_deps, HOST, x_origin, "/targets", p_body
    )
    return p_status, json.loads(p_text) if p_type == server.JSON else p_text.decode()


def ask(x_deps, x_target):
    p_status, _type, p_page = server.answer(x_deps, HOST, x_target)
    assert p_status == 200
    return unescape(p_page.decode())


# 価格の登録


def test_007_SPEC_22_a_new_company_is_added_without_touching_the_others(deps):
    writeFile(deps, FILE)
    assert "バフェットのルールで自動計算" in ask(deps, f"/?code={CODE}")

    p_status, p_state = post(
        deps, **PRICES, technical="25日線: '押し目' # 待ち", mode="manual"
    )

    assert (p_status, p_state["isSaved"]) == (200, True)
    p_text = getPath(deps).read_text(encoding="utf-8")
    assert p_text.startswith(FILE)
    p_entry = targets.readTargets(deps.dataDir).entries[CODE]
    assert p_entry == targets.Target(
        Decimal(1200),
        Decimal(1100),
        Decimal(1000),
        deps.clock.now().date(),
        technical="25日線: '押し目' # 待ち",
        isManual=True,
    )
    p_page = ask(deps, f"/?code={CODE}")
    assert "バフェットのルールで自動計算" not in p_page
    assert "計算した適正" in re.sub(r"<[^>]+>", "", p_page)
    assert getPath(deps).with_name("targets.yaml.bak").read_bytes() == FILE.encode()


def test_007_SPEC_22_the_first_company_makes_the_file(deps):
    assert post(deps, **PRICES)[0] == 200

    assert list(targets.readTargets(deps.dataDir).entries) == [CODE]
    assert getPath(deps).read_text(encoding="utf-8").startswith("#")


@pytest.mark.parametrize("p_break", ["\n", "\r\n"])
def test_007_SPEC_22_only_the_changed_values_are_rewritten(deps, p_break):
    p_file = FILE.replace("\n", p_break)
    writeFile(deps, p_file)
    p_inputs = {
        "fair": "950",
        "tentative": "800",
        "main": "700",
        "fundamental": "受注'を見る",
        "technical": "待つ",
    }

    assert post(deps, OTHER_CODE, **p_inputs)[0] == 200

    p_today = deps.clock.now().date().isoformat()
    p_expected = (
        p_file.replace("fair: 900", f"technical: '待つ'{p_break}  fair: 950")
    ).replace("2026-12-01", p_today)
    assert getPath(deps).read_bytes().decode() == p_expected

    # メモだけを変えたら、価格を決めた日は変えない。
    p_inputs["technical"] = ""
    p_before = targets.readTargets(deps.dataDir).entries[OTHER_CODE]
    assert post(deps, OTHER_CODE, **p_inputs)[1]["changes"] == [
        "テクニカルのメモを変えた"
    ]
    p_after = targets.readTargets(deps.dataDir).entries[OTHER_CODE]
    assert p_after == replace(p_before, technical="")


def test_007_SPEC_22_the_way_to_decide_can_be_switched(deps):
    writeFile(deps, FILE)
    p_inputs = {
        "fair": "900",
        "tentative": "800",
        "main": "700",
        "fundamental": "受注'を見る",
    }

    for mode, word in (("manual", "自分で決めた価格"), ("auto", "自動")):
        p_changes = post(deps, OTHER_CODE, **p_inputs, mode=mode)[1]["changes"]
        assert len(p_changes) == 1
        assert word in p_changes[0].split(" → ")[1]
        p_entry = targets.readTargets(deps.dataDir).entries[OTHER_CODE]
        # 価格は消さず、決めた日も変えない。
        assert (p_entry.isManual, p_entry.fair, p_entry.day) == (
            mode == "manual",
            900,
            date(2026, 12, 1),
        )
    assert post(deps, OTHER_CODE, **p_inputs, mode="x")[0] == 400


def test_007_SPEC_22_the_form_starts_with_the_calculated_prices(deps):
    p_page = ask(deps, f"/company?code={CODE}")

    assert 'value="auto" checked' in p_page
    assert re.search(r'name="fair"[^>]* value="\d+"', p_page)


def test_007_SPEC_22_a_one_line_entry_can_be_changed(deps):
    writeFile(
        deps,
        f"'{CODE}': {{fair: 1100, tentative: 1000, main: 900, date: 2026-12-01}}\n",
    )

    assert post(deps, **PRICES, technical="a, b}")[0] == 200
    assert targets.readTargets(deps.dataDir).entries[CODE].technical == "a, b}"


@pytest.mark.parametrize(
    "p_changes, p_field",
    [
        ({"main": ""}, "main"),
        ({"main": "abc"}, "main"),
        ({"main": "0"}, "main"),
        ({"main": "-5"}, "main"),
        ({"tentative": "1300"}, "tentative"),
        ({"main": "1150"}, "main"),
        ({"technical": "あ" * 1001}, "technical"),
    ],
)
def test_007_SPEC_22_wrong_prices_are_told_and_nothing_is_saved(
    deps, p_changes, p_field
):
    writeFile(deps, FILE)

    p_status, p_state = post(deps, **{**PRICES, **p_changes})

    assert p_status == 400
    assert list(p_state["errors"]) == [p_field]
    assert getPath(deps).read_bytes() == FILE.encode()


def test_007_SPEC_22_a_file_changed_elsewhere_is_not_overwritten(deps):
    writeFile(deps, FILE)

    p_status, p_state = post(deps, **PRICES, digest="前の印")

    assert p_status == 400
    assert "ほかで価格が変わった" in p_state["problem"]
    assert getPath(deps).read_bytes() == FILE.encode()


@pytest.mark.parametrize("p_text", ["'5802': [\n", "{'5802': {fair: 1}}\n", "- 並び\n"])
def test_007_SPEC_22_a_file_it_cannot_rewrite_is_left(deps, p_text):
    writeFile(deps, p_text)

    p_status, p_state = post(deps, **PRICES)

    assert (p_status, p_state["isSaved"]) == (400, False)
    assert p_state["problem"]
    assert getPath(deps).read_bytes() == p_text.encode()


def test_007_R_03_other_sites_and_unknown_companies_cannot_save(deps):
    assert post(deps, x_origin="http://example.com", **PRICES)[0] == 403
    assert post(deps, x_code="9999", **PRICES)[0] == 400
    assert not getPath(deps).exists()


def test_007_SPEC_15_the_saved_prices_are_in_the_log(deps):
    post(deps, **PRICES, technical="秘密のメモ")

    p_today = deps.clock.now().date()
    p_last = oplog.readHistory(deps.dataDir, p_today, 1).operations[0]
    p_text = " ".join(each.message for each in p_last.lines)
    assert p_last.name.endswith(target_form.TITLE)
    assert "適正：なし → 1,200円" in p_text
    assert "秘密のメモ" not in p_text


# 信用倍率の推移


def buildMargin(x_day, *x_volumes):
    return jquants.MarginRow(
        x_day, *(None if v is None else Decimal(v) for v in x_volumes)
    )


def saveMargins(x_deps):
    p_rows = [
        buildMargin(date(2026, 12, 11), 80, 0, 20, 10, 100, 10),
        buildMargin(date(2026, 12, 18), 80, 100, 30, 20, 1110, 120),
    ]
    p_price = jquants.PriceRow(
        date(2026, 12, 18),
        Decimal(1000),
        Decimal(500),
        Decimal(1),
        volume=Decimal(1980),
    )
    with closing(db.connect(x_deps.dataDir / "assethub.db")) as p_conn:
        saved.saveMargins(p_conn, CODE, p_rows, timing_builders.NOW)
        store.save_prices(p_conn, CODE, [p_price], timing_builders.NOW)
        return saved.loadData(p_conn, CODE)


def test_006_SPEC_25_the_history_has_the_ratios_of_each_day(deps):
    p_data = saveMargins(deps)

    p_first, p_last = margins.buildHistory(p_data, None, date(2026, 12, 1))

    assert p_first.ratios[0].value is None
    assert p_last.ratios[0].value == Decimal("0.8")
    assert p_last.ratios[1].value == Decimal("1.5")
    # その日の実際の株価と売買高。調整後の値は使わない。
    assert (p_last.close, p_last.volume) == (1000, 1980)
    assert p_last.volumeRatio.value == Decimal("0.5")
    assert p_last.listedRatios[0].value is None
    assert margins.buildHistory(p_data, None, date(2026, 12, 15)) == (p_last,)


def test_007_SPEC_23_one_chart_and_a_list_for_each_period(deps):
    saveMargins(deps)

    p_page = ask(deps, f"/company?code={CODE}")

    p_section = p_page.split('id="margins"')[1].split("</section>")[0]
    assert p_section.count("<svg") == p_section.count("<table") == 3
    assert p_section.count("data-first") == 1
    p_chart = p_section.split("<svg")[1].split("</svg>")[0]
    for tone in margin_chart.TONES:
        assert f'class="line {tone}"' in p_chart
    assert p_chart.count('class="hit"') == 2
    # 新しい日が上。売り残が0の日は計算できない。
    p_rows = re.findall(r'<tr><th scope="row">(.*?)</tr>', p_section)
    assert p_rows[0].startswith("2026-12-18")
    for text in ("0.80倍", "1,110", "1,980", "0.50倍", "1,000"):
        assert text in p_rows[0]
    assert "<b>-</b>" in p_rows[1]


def test_007_SPEC_23_nothing_is_shown_without_margins(deps):
    assert 'id="margins"' not in ask(deps, f"/company?code={CODE}")


@pytest.mark.parametrize(
    "p_top, p_ticks",
    [("38", [0, 10, 20, 30, 40]), ("0.9", [0, 0.5, 1]), ("40", [0, 10, 20, 30, 40])],
)
def test_007_SPEC_23_the_ticks_cover_the_largest_value(p_top, p_ticks):
    p_found = margin_chart.listTicks(Decimal(p_top))

    assert p_found[-1] >= Decimal(p_top)
    if p_top != "0.9":
        assert p_found == p_ticks
