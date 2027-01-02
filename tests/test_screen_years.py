"""企業の詳細の、年度ごとの財務データの一覧（007-SPEC-26）。"""

import re
from contextlib import closing

import evaluate_builders
import pytest
import timing_builders
from test_screen import ask, toText

from assethub import db
from assethub.data.items import ITEMS

CODE = "5803"


@pytest.fixture
def deps(fakeClock, tmp_path):
    p_deps = timing_builders.buildDeps(tmp_path, fakeClock)
    timing_builders.saveTimedCompany(p_deps.dataDir, CODE)
    return p_deps


def getSection(x_html):
    return re.search(
        r'<section class="card" id="years">.*?</section>', x_html, re.DOTALL
    )[0]


def listRows(x_section):
    """{項目名: セルの文字}。"""
    return {
        toText(name).strip(): [
            toText(cell).strip()
            for cell in re.findall(r"<td>(.*?)</td>", cells, re.DOTALL)
        ]
        for name, cells in re.findall(
            r'<tr><th scope="row">(.*?)</th>(.*?)</tr>', x_section, re.DOTALL
        )
    }


def listSavedYears(x_deps):
    with closing(db.connect(x_deps.dataDir / "assethub.db")) as p_conn:
        return sorted(
            int(end[:4]) - 1
            for (end,) in p_conn.execute("SELECT period_end FROM fin_year")
        )


def test_007_SPEC_26_every_item_is_listed_by_year(deps):
    p_years = listSavedYears(deps)

    p_status, p_html = ask(deps, "/company", ("code", CODE))

    assert p_status == 200
    p_section = getSection(p_html)
    p_rows = listRows(p_section)
    assert {item.label for item in ITEMS.values()} <= set(p_rows)
    p_heads = re.findall(r'<th scope="col">(\d{4})年度<small>(\d+)/45項目', p_section)
    p_first = min(p_years[0], p_years[-1] - 4)
    assert [int(year) for year, _ in p_heads] == list(
        range(p_years[-1], p_first - 1, -1)
    )
    for label in (item.label for item in ITEMS.values()):
        assert len(p_rows[label]) == len(p_heads), label
        assert all(p_rows[label]), label


def test_007_SPEC_26_missing_values_and_years_say_so(deps):
    """保存のない年度も列に出し、欠けた欄を「データ不足」にする。"""
    p_saved = listSavedYears(deps)
    with (
        closing(db.connect(deps.dataDir / "assethub.db")) as p_conn,
        db.transaction(p_conn),
    ):
        for table in ("fin_value", "fin_row", "fin_year"):
            p_conn.execute(
                f"DELETE FROM {table} WHERE period_end < ?",
                (f"{p_saved[-1] + 1}-01-01",),
            )

    _status, p_html = ask(deps, "/company", ("code", CODE))

    p_section = getSection(p_html)
    p_rows = listRows(p_section)
    assert all(cells[1:] == ["データ不足"] * 4 for cells in list(p_rows.values())[:45])
    assert any(cells[0] != "データ不足" for cells in p_rows.values())
    assert f"1年分（{p_saved[-1]}年度）のデータがある" in toText(p_section)
    assert f"財務データ：1年分（{p_saved[-1]}年度）" in toText(p_html)
    # 押すと理由が出る。
    assert "この年度の保存がない" in p_html


def test_007_SPEC_26_no_financials_has_no_table(fakeClock, tmp_path):
    p_deps = timing_builders.buildDeps(tmp_path, fakeClock)
    with evaluate_builders.openSavedDb(p_deps.dataDir) as p_conn:
        evaluate_builders.saveCompany(p_conn, CODE)

    _status, p_html = ask(p_deps, "/company", ("code", CODE))

    assert 'id="years"' not in p_html
