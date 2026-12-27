"""005: 書類からの文章の取り出し（005-SPEC-05、plan §1.3）。"""

import pytest

from assethub.judge import extraction
from tests import judge_builders


def extractSections(x_sections):
    p_filing, p_zip = judge_builders.buildTextFiling(x_sections)
    return extraction.extractParts(p_filing, p_zip)


def extractBusiness(x_html):
    return extractSections({"事業の内容": x_html})["事業の内容"].content


def assertUnavailable(x_result):
    assert x_result.status == "取り出せない"
    assert "書類から取り出せない" in x_result.reason
    assert x_result.content is None


def test_005_AC_04_02_parts_list_has_texts_and_numbers():
    assert extraction.PARTS == (
        *judge_builders.TEXT_ELEMENTS,
        "事業ごとの業績",
        "役員報酬の数字",
        "役員の持株数",
        "大株主の数字",
    )


def test_005_AC_04_02_missing_major_shareholders_keeps_other_parts():
    p_sections = judge_builders.buildTextSections()
    del p_sections["大株主の状況"]

    p_parts = extractSections(p_sections)

    assertUnavailable(p_parts["大株主の状況"])
    for part in p_sections:
        assert p_parts[part].status == "値あり"
        assert p_parts[part].content == f"{part}の架空の文章。"


@pytest.mark.parametrize(
    "x_html",
    ["", "<div>\n<p>\n<span> </span>\n</p>\n<p>\u3000&#160;</p>\n</div>"],
)
def test_005_AC_04_02_blank_part_is_not_saved_as_empty_text(x_html):
    p_sections = judge_builders.buildTextSections()
    p_sections["大株主の状況"] = x_html

    assertUnavailable(extractSections(p_sections)["大株主の状況"])


@pytest.mark.parametrize("x_missing", ["役員の状況", "役員の報酬"])
def test_005_AC_04_02_officers_and_pay_are_taken_separately(x_missing):
    p_sections = judge_builders.buildTextSections()
    del p_sections[x_missing]

    p_parts = extractSections(p_sections)

    assertUnavailable(p_parts[x_missing])
    p_other = "役員の報酬" if x_missing == "役員の状況" else "役員の状況"
    assert p_parts[p_other].content == f"{p_other}の架空の文章。"


def test_005_AC_04_02_paragraphs_and_table_rows_become_lines():
    p_html = """<h3>３【事業の内容】</h3>
<div>
<p>
<span>\u3000当社は、</span>
<span>A＆amp;B社と &lt;架空&gt; の事業を行う。</span>
</p>
<p><span> </span></p>
<p>一行目<br/>二行目</p>
<table>
<colgroup><col/><col/><col/></colgroup>
<tbody>
<tr>
<td><p>区分</p></td>
<td><p>所有株式数</p><p>(千株)</p></td>
<td><p>増減</p></td>
</tr>
<tr>
<td><p>甲</p></td>
<td><p> </p></td>
<td><p>△1,234</p></td>
</tr>
<tr><td><p> </p></td><td/><td/></tr>
<tr><td colspan="3"><p>合計の注記</p></td></tr>
</tbody>
</table>
<p>表の後の文。</p>
</div>"""

    assert extractBusiness(p_html).split("\n") == [
        "３【事業の内容】",
        "\u3000当社は、A＆amp;B社と <架空> の事業を行う。",
        "一行目",
        "二行目",
        "区分|所有株式数 (千株)|増減",
        "甲||△1,234",
        "合計の注記|",
        "表の後の文。",
    ]


def test_005_AC_04_02_table_inside_a_cell_stays_in_its_row():
    p_html = """<table>
<tr>
<td><p>取締役</p></td>
<td>
<table>
<tr><td><p>2000年4月</p></td><td><p>当社入社</p></td></tr>
<tr><td><p>2020年6月</p></td><td><p>当社取締役</p></td></tr>
</table>
</td>
<td><p>10</p></td>
</tr>
</table>"""

    assert extractBusiness(p_html) == (
        "取締役|2000年4月 当社入社 2020年6月 当社取締役|10"
    )


def test_005_AC_04_02_table_used_as_a_frame_keeps_inner_rows():
    p_html = """<table>
<tr>
<td><p> </p></td>
<td>
<p>内訳は次のとおり。</p>
<table>
<tr><td><p>区分</p></td><td><p>人数</p></td></tr>
<tr><td><p>監査役</p></td><td><p>3</p></td></tr>
</table>
</td>
</tr>
</table>"""

    assert extractBusiness(p_html).split("\n") == [
        "内訳は次のとおり。",
        "区分|人数",
        "監査役|3",
    ]
