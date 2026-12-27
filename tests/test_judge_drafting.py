"""005: 下書きの材料の作業ファイル（005-SPEC-09、plan §1.5）。"""

from contextlib import closing
from datetime import datetime

import pytest

from assethub import db
from assethub.clock import JST
from assethub.judge import drafting, extraction, material_store
from tests import judge_builders

MDA = "経営者による分析"
# 前の年も載せる部分と、最新の年だけ載せる部分。
EVERY_YEAR_PARTS = ("事業の内容", "事業等のリスク", "経営方針", MDA)
LATEST_ONLY_PARTS = ("役員の状況", "役員の報酬", "大株主の状況")


def buildText(*x_materials):
    return drafting.buildMaterialText("5801", "架空の会社", x_materials)


def buildMdaText(x_content, x_year=2026):
    return buildText(judge_builders.buildYearMaterial(x_year, {MDA: x_content}))


def findHead(x_text):
    """最初の年度より前の部分。"""
    return x_text.split("\n## ", 1)[0]


def findYear(x_text, x_year):
    """x_year 年3月期の部分。"""
    return x_text.split(f"\n## {x_year}年3月期", 1)[1].split("\n## ", 1)[0]


@pytest.mark.parametrize(
    "x_cell",
    [
        "320,663",
        "+360",
        "▲200億円",
        "△5",
        "−12",
        "12.5％",
        "１２３",
        "1.5倍",
        "150.8円（152.5円）",
        "2022年度実績比▲200億円",
        "2025年度の目標 3,000億円",
        "受注12億円",
        "(500)",
        "（500）",
        "（12）",
        "（5）百万円",
        "1.",
        "①",
        "※10億円",
        "2,025",
    ],
)
def test_005_SPEC_09_cell_with_number(x_cell):
    assert drafting.isNumberCell(x_cell) is True


@pytest.mark.parametrize(
    "x_cell",
    [
        "",
        "百万円",
        "前期営業利益",
        "2026年3月期",
        "２０２６年３月期",
        "2025年度",
        "2025 年 3 月 31 日",
        "2025年3月末",
        "第125期",
        "第2四半期",
        "2026/3",
        "2026/3/31",
        "※1",
        "注2",
        "（注）1、2",
        "① 資産",
        "施策①の推進",
        "（1）売上高",
        "1. 経営成績",
        "（12）「中期経営計画」",
        "前連結会計年度末比2,223億円増加となりました。",
    ],
)
def test_005_SPEC_09_cell_without_number(x_cell):
    assert drafting.isNumberCell(x_cell) is False


@pytest.mark.parametrize(
    "x_row",
    [
        "前期営業利益|320,663|百万円",
        "価格対応|+360",
        "USD/JPY|150.8円（152.5円）",
        "ベース経費|2022年度実績比▲200億円",
        "利益率|12.5％",
        "調整額|(500)",
        "320,663|",
    ],
)
def test_005_SPEC_09_mda_number_rows_are_left_out(x_row):
    p_text = buildMdaText(f"前の文。\n{x_row}\n後の文。")

    assert x_row not in p_text
    assert "前の文。\n後の文。" in p_text
    p_head = findHead(p_text)
    assert "数字の行を省いた" in p_head
    assert "2026年3月期" in p_head


@pytest.mark.parametrize(
    "x_line",
    [
        "2025年3月期|2026年3月期|比較増減",
        "① 資産|前連結会計年度末比2,223億円増加の残高となりました。",
        "方針|2022年度実績比横ばい",
        "当期の売上高は320,663百万円です。",
        "当期の売上高は3,000億円",
        "事業の区分|内容|",
    ],
)
def test_005_SPEC_09_mda_other_lines_stay(x_line):
    p_text = buildMdaText(x_line)

    assert x_line in p_text
    assert "数字の行を省いた" not in p_text


def test_005_SPEC_09_mda_table_from_filing_html():
    p_content = extraction.toText(
        "<p>売上の状況を示します。</p>"
        "<table><tr><th>区分</th><th>2026年3月期</th></tr>"
        "<tr><td>売上高</td><td>1,234</td></tr>"
        "<tr><td>5,678</td></tr></table>"
    )

    p_text = buildMdaText(p_content)

    assert "売上の状況を示します。\n区分|2026年3月期" in p_text
    assert "1,234" not in p_text
    assert "5,678" not in p_text


def test_005_SPEC_09_number_rows_of_other_parts_stay():
    p_texts = {
        part: f"{part}の項目|1,234"
        for part in (*EVERY_YEAR_PARTS, *LATEST_ONLY_PARTS)
        if part != MDA
    }

    p_text = buildText(judge_builders.buildYearMaterial(2026, p_texts))

    for line in p_texts.values():
        assert line in p_text


def test_005_SPEC_09_latest_year_has_all_six_parts():
    p_texts = {
        part: f"{part}の架空の文章。"
        for part in (*EVERY_YEAR_PARTS, *LATEST_ONLY_PARTS)
    }

    p_text = buildText(judge_builders.buildYearMaterial(2026, p_texts))

    assert "5801" in findHead(p_text)
    assert "架空の会社" in findHead(p_text)
    p_year = findYear(p_text, 2026)
    p_headings = [
        line.removeprefix("### ")
        for line in p_year.splitlines()
        if line.startswith("### ")
    ]
    assert p_headings == [*EVERY_YEAR_PARTS, "役員の状況と報酬", "大株主の状況"]
    for line in p_texts.values():
        assert line in p_year


def test_005_SPEC_09_older_years_have_only_lines_unlike_newer_years():
    def buildMaterial(x_year, x_lines):
        p_texts = {part: f"{part}の{x_lines}" for part in LATEST_ONLY_PARTS}
        for part in EVERY_YEAR_PARTS:
            p_texts[part] = "\n".join(f"{part}の{line}" for line in x_lines)
        return judge_builders.buildYearMaterial(x_year, p_texts)

    p_text = buildText(
        buildMaterial(2026, ("同じ文。", "今の文。")),
        buildMaterial(2025, ("同じ文。", "前の文。")),
        buildMaterial(2024, ("同じ文。", "前の文。", "今の文。", "古い文。")),
    )

    for part in EVERY_YEAR_PARTS:
        assert p_text.count(f"{part}の同じ文。") == 1
        assert p_text.count(f"{part}の今の文。") == 1
        assert f"{part}の前の文。" in findYear(p_text, 2025)
        assert p_text.count(f"{part}の前の文。") == 1
        assert f"{part}の古い文。" in findYear(p_text, 2024)
    for year in (2025, 2024):
        p_year = findYear(p_text, year)
        assert "役員" not in p_year
        assert "大株主" not in p_year
    p_head = findHead(p_text)
    assert "役員の状況と報酬、大株主の状況" in p_head
    assert "新しい年と同じ行" in p_head
    assert "2025年3月期、2024年3月期" in p_head


def test_005_SPEC_09_head_names_only_years_with_number_rows_left_out():
    p_text = buildText(
        judge_builders.buildYearMaterial(2026, {MDA: "今の文。"}),
        judge_builders.buildYearMaterial(2025, {MDA: "売上高|1,234"}),
    )

    p_line = next(
        line for line in findHead(p_text).splitlines() if "数字の行を省いた" in line
    )
    assert "2025年3月期" in p_line
    assert "2026年3月期" not in p_line


def test_005_SPEC_09_missing_part_shows_reason():
    p_text = buildText(
        judge_builders.buildYearMaterial(2026, {"役員の報酬": "報酬の方針。"})
    )

    p_year = findYear(p_text, 2026)
    assert "事業の内容\n書類から取り出せない（該当の要素がない）" in p_year
    assert "役員の状況: 書類から取り出せない（該当の要素がない）" in p_year
    assert "報酬の方針。" in p_year


def test_005_SPEC_09_saved_materials_keep_full_text(tmp_path):
    p_content = "今の文。\n売上高|1,234"
    p_material = judge_builders.buildYearMaterial(2026, {MDA: p_content})
    p_parts = {part: result for part, (result, _) in p_material.parts.items()}
    p_time = datetime(2026, 6, 25, 9, 0, tzinfo=JST)
    p_document = material_store.MaterialDocument(
        "S100", judge_builders.PERIOD_END, None, p_time, p_time, p_parts
    )
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        material_store.saveCompany(p_conn, "5801", [p_document])

        p_text = buildText(*material_store.loadMaterials(p_conn, "5801"))

        p_saved = material_store.loadMaterials(p_conn, "5801")[0]
    assert "1,234" not in p_text
    assert p_saved.parts[MDA][0].content == p_content
