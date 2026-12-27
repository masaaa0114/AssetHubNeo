"""005: 下書きの準備（`judge draft`）と材料の作業ファイル（005-SPEC-09、plan §1.5）。"""

import socket
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from assethub import db
from assethub.clock import JST
from assethub.judge import cli, drafting, extraction, material_store, qualitative
from tests import evaluate_builders, judge_builders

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


# ここから `judge draft` の命令。

CODES = tuple(str(number) for number in range(1001, 1012))
STALE_NAMES = ("9999-material.md", "9999-draft.yaml", "9999-reference.md")


def saveMaterials(x_dataDir, x_codes, x_withoutMaterial=()):
    """会社の一覧と、x_withoutMaterial 以外の会社の1年度分の材料を保存する。"""
    p_time = datetime(2026, 6, 25, 9, 0, tzinfo=JST)
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        for code in (*x_codes, *x_withoutMaterial):
            evaluate_builders.saveCompany(p_conn, code, f"架空の{code}社")
        for code in x_codes:
            p_material = judge_builders.buildYearMaterial(
                2026, {"事業の内容": f"{code}の事業。"}
            )
            p_parts = {part: result for part, (result, _) in p_material.parts.items()}
            p_document = material_store.MaterialDocument(
                f"S{code}",
                judge_builders.PERIOD_END,
                None,
                p_time,
                p_time,
                p_parts,
            )
            material_store.saveCompany(p_conn, code, [p_document])


def saveViewpoint(x_dataDir):
    p_path = x_dataDir / "context" / "buffett-analysis.md"
    p_path.parent.mkdir(parents=True, exist_ok=True)
    p_path.write_text("架空の観点。", encoding="utf-8")
    return p_path


def saveStaleFiles(x_dataDir):
    """前の下書きの作業ファイル。"""
    p_workDir = x_dataDir / "judge" / "work"
    p_workDir.mkdir(parents=True, exist_ok=True)
    for name in STALE_NAMES:
        (p_workDir / name).write_text("前の内容", encoding="utf-8")


def snapshotFiles(x_dataDir):
    """{相対パス: 中身}。変わらないことを確かめるために使う。"""
    return {
        p_path.relative_to(x_dataDir).as_posix(): p_path.read_bytes()
        for p_path in x_dataDir.rglob("*")
        if p_path.is_file()
    }


def listWorkFiles(x_dataDir):
    p_workDir = x_dataDir / "judge" / "work"
    return sorted(p_path.name for p_path in p_workDir.glob("*"))


def listExpectedFiles(x_codes):
    return sorted(
        f"{code}{suffix}"
        for code in x_codes
        for suffix in ("-draft.yaml", "-material.md")
    )


def runDraft(x_dataDir, *x_codes):
    p_deps = judge_builders.buildJudgeDeps(x_dataDir)
    return cli.main(["draft", *x_codes], p_deps)


def test_005_SPEC_09_draft_creates_material_and_blank_draft(tmp_path, capsys):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, ["5801"])

    assert runDraft(tmp_path, "5801") == 0

    assert listWorkFiles(tmp_path) == listExpectedFiles(["5801"])
    p_workDir = tmp_path / "judge" / "work"
    p_material = (p_workDir / "5801-material.md").read_text(encoding="utf-8")
    assert p_material.startswith("# 材料: 5801 架空の5801社\n")
    assert "5801の事業。" in p_material
    p_output = capsys.readouterr()
    assert str(p_workDir / "5801-material.md") in p_output.out
    assert str(p_workDir / "5801-draft.yaml") in p_output.out


def test_005_SPEC_09_blank_draft_has_every_field(tmp_path):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, ["5801"])

    runDraft(tmp_path, "5801")

    p_path = judge_builders.getDraftWorkPath(tmp_path, "5801")
    p_draft = yaml.safe_load(p_path.read_text(encoding="utf-8"))
    for name in qualitative.FIELDS:
        p_value = qualitative.findValue(p_draft, name)
        if name == "market.estimates":
            assert p_value == [
                {"kind": kind, "value": "", "source": ""}
                for kind in ("市場シェア", "順位", "市場の大きさ")
            ]
        elif name in ("summary.strengths", "summary.concerns"):
            assert p_value == ["", "", ""]
        else:
            assert p_value == "", name
    # 空のままでは保存できない。欠けた欄はない。
    p_reasons = {problem.reason for problem in qualitative.checkAssessment(p_draft)}
    assert p_reasons == {"空", "推定の値に出典がない"}


def test_005_SPEC_09_draft_removes_previous_work_files(tmp_path):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, ["5801"])
    saveStaleFiles(tmp_path)
    p_path = judge_builders.getDraftWorkPath(tmp_path, "5801")
    p_path.write_text("前の下書き", encoding="utf-8")

    assert runDraft(tmp_path, "5801") == 0

    assert listWorkFiles(tmp_path) == listExpectedFiles(["5801"])
    assert "前の下書き" not in p_path.read_text(encoding="utf-8")


def test_005_SPEC_09_draft_keeps_qualitative_file_and_stays_offline(
    tmp_path, monkeypatch
):
    def refuseConnection(*x_args, **x_kwargs):
        raise AssertionError("通信した")

    monkeypatch.setattr(socket.socket, "connect", refuseConnection)
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, ["5801"])
    p_path = judge_builders.getQualitativePath(tmp_path, "5801")
    judge_builders.saveYaml(p_path, judge_builders.buildQualitative("5801"))
    p_before = p_path.read_bytes()

    assert runDraft(tmp_path, "5801") == 0

    assert p_path.read_bytes() == p_before
    assert not (tmp_path / "logs").exists()


def test_005_AC_10_01_draft_accepts_ten_companies(tmp_path):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, CODES[:10])

    # 同じコードは1社に数える。
    assert runDraft(tmp_path, *CODES[:10], CODES[0]) == 0

    assert listWorkFiles(tmp_path) == listExpectedFiles(CODES[:10])


def test_005_AC_10_02_draft_rejects_eleven_companies(tmp_path, capsys):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, CODES)
    saveStaleFiles(tmp_path)
    p_before = snapshotFiles(tmp_path)

    assert runDraft(tmp_path, *CODES) == 2

    assert "下書きは1回10社まで。指定は11社" in capsys.readouterr().err
    assert snapshotFiles(tmp_path) == p_before


def test_005_AC_06_02_draft_without_material_guides_fetch(tmp_path, capsys):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, ["5801"], x_withoutMaterial=["5802"])

    assert runDraft(tmp_path, "5802", "5801") == 1

    assert "python -m assethub judge fetch 5802" in capsys.readouterr().err
    assert listWorkFiles(tmp_path) == listExpectedFiles(["5801"])


@pytest.mark.parametrize("x_hasDb", [False, True])
def test_005_AC_06_02_draft_before_any_fetch(tmp_path, capsys, x_hasDb):
    """保存データがないときと、材料の表がないとき。"""
    saveViewpoint(tmp_path)
    if x_hasDb:
        saveMaterials(tmp_path, [], x_withoutMaterial=["5801"])

    assert runDraft(tmp_path, "5801") == 1

    assert "python -m assethub judge fetch 5801" in capsys.readouterr().err
    assert listWorkFiles(tmp_path) == []
    assert (tmp_path / "assethub.db").exists() == x_hasDb


@pytest.mark.parametrize("x_content", [None, b"\xff\xfe\xfd"])
def test_005_AC_27_02_draft_needs_viewpoint_file(tmp_path, capsys, x_content):
    p_path = saveViewpoint(tmp_path)
    if x_content is None:
        p_path.unlink()
    else:
        p_path.write_bytes(x_content)
    saveMaterials(tmp_path, ["5801"])
    saveStaleFiles(tmp_path)
    p_before = snapshotFiles(tmp_path)

    assert runDraft(tmp_path, "5801") == 1

    assert "buffett-analysis.md" in capsys.readouterr().err
    assert snapshotFiles(tmp_path) == p_before


def test_005_SPEC_09_draft_with_unreadable_saved_data_changes_nothing(tmp_path, capsys):
    saveViewpoint(tmp_path)
    (tmp_path / "assethub.db").write_bytes(b"not a database" * 100)
    saveStaleFiles(tmp_path)
    p_before = snapshotFiles(tmp_path)

    assert runDraft(tmp_path, "5801") == 1

    assert "assethub.db" in capsys.readouterr().err
    assert snapshotFiles(tmp_path) == p_before


def test_005_SPEC_09_draft_does_not_use_bad_code_as_path(tmp_path, capsys):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, ["5801"])

    assert runDraft(tmp_path, "../5801", "5801") == 1

    assert "証券コードが英数字ではない" in capsys.readouterr().err
    assert listWorkFiles(tmp_path) == listExpectedFiles(["5801"])


def test_005_SPEC_09_draft_stops_when_old_file_cannot_be_removed(tmp_path, capsys):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, ["5801"])
    # 同じ名前のフォルダは消せない。
    (tmp_path / "judge" / "work" / "9999-material.md").mkdir(parents=True)

    assert runDraft(tmp_path, "5801") == 1

    assert "9999-material.md" in capsys.readouterr().err
    assert listWorkFiles(tmp_path) == ["9999-material.md"]


def test_005_SPEC_09_draft_reports_write_failure_and_continues(
    tmp_path, capsys, monkeypatch
):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, ["5801", "5802"])
    p_writeText = Path.write_text

    def failForFirst(x_path, *x_args, **x_kwargs):
        if x_path.name == "5801-material.md":
            raise OSError("架空の失敗")
        return p_writeText(x_path, *x_args, **x_kwargs)

    monkeypatch.setattr(Path, "write_text", failForFirst)

    assert runDraft(tmp_path, "5801", "5802") == 1

    assert "5801: 結果を書けない" in capsys.readouterr().err
    assert listWorkFiles(tmp_path) == listExpectedFiles(["5802"])


def test_005_SPEC_02_draft_without_codes(tmp_path, capsys):
    assert runDraft(tmp_path) == 2

    assert "python -m assethub judge draft <証券コード>..." in capsys.readouterr().err
    assert snapshotFiles(tmp_path) == {}
