"""005: 下書きの準備（`judge draft`）と材料の作業ファイル（005-SPEC-09、plan §1.5）。"""

import re
import socket
from contextlib import closing
from datetime import datetime
from pathlib import Path

import pytest
import yaml

from assethub import db
from assethub.clock import JST
from assethub.evaluate import figures
from assethub.evaluate import service as evaluate_service
from assethub.judge import cli, drafting, extraction, material_store, qualitative
from tests import evaluate_builders, judge_builders
from tests.test_evaluate_command import saveReportCompanies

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
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        for code in (*x_codes, *x_withoutMaterial):
            evaluate_builders.saveCompany(p_conn, code, f"架空の{code}社")
        for code in x_codes:
            saveMaterial(p_conn, code)


def saveMaterial(x_conn, x_code):
    """1社の1年度分の材料。会社の一覧には足さない。"""
    p_time = datetime(2026, 6, 25, 9, 0, tzinfo=JST)
    p_material = judge_builders.buildYearMaterial(
        2026, {"事業の内容": f"{x_code}の事業。"}
    )
    p_parts = {part: result for part, (result, _) in p_material.parts.items()}
    p_document = material_store.MaterialDocument(
        f"S{x_code}", judge_builders.PERIOD_END, None, p_time, p_time, p_parts
    )
    material_store.saveCompany(x_conn, x_code, [p_document])


def saveViewpoint(x_dataDir):
    """全部読めるルールのファイル。観点のファイルのパスを返す。"""
    p_contextDir = x_dataDir / "context"
    p_contextDir.mkdir(parents=True, exist_ok=True)
    evaluate_builders.buildReportRules(
        p_contextDir, {"bond_yield": "{value: 0.02, date: 2026-12-01}"}
    )
    return p_contextDir / "buffett-analysis.md"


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
        for suffix in ("-draft.yaml", "-material.md", "-reference.md")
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


# ここから参考の結果（`<コード>-reference.md`）。

NOTES = (
    "このファイルの結果は、書き写さない、計算しない、予想しない。",
    "指定した会社の組が分析の実行と違うと、BS-2 と B-310 の結果が違うことがある。",
)
OKU = 100_000_000


def saveComparedCompanies(x_dataDir):
    """同じ業種の、財務と株価がある2社。売上債権の比率が違う。"""
    for code, receivables in (("5801", 300 * OKU), ("5802", 100 * OKU)):
        saveReportCompanies(
            x_dataDir,
            {code: (f"架空の{code}社", "非鉄金属")},
            {year: {"trade_receivables": receivables} for year in range(2016, 2026)},
        )


def runEvaluate(x_dataDir, *x_codes):
    """同じ指定の `evaluate` の計算。{証券コード: Evaluation}。"""
    p_deps = evaluate_service.Deps(
        x_dataDir,
        x_dataDir / "context",
        judge_builders.buildJudgeDeps(x_dataDir).clock,
    )
    p_run = evaluate_service.runEvaluate(p_deps, list(x_codes))
    return {each.saved.company.code: each for each in p_run.evaluations}


def buildExpectedReference(x_evaluation):
    """参考の結果に書いてよいものだけを並べた文章。"""
    p_company = x_evaluation.saved.company
    return [
        f"# 参考の結果: {p_company.code} {p_company.name}",
        *NOTES,
        f"- B-310（合格ライン）: {x_evaluation.total.status}",
        f"- 価格の区分: {x_evaluation.valuation.zone}",
        "## 28項目の判定",
        *(
            f"- {each.rule_id} {each.label}: {each.mark or each.status}"
            for each in x_evaluation.judgements
        ),
    ]


def readReference(x_dataDir, x_code):
    """空行を除いた行。"""
    p_path = x_dataDir / "judge" / "work" / f"{x_code}-reference.md"
    return [line for line in p_path.read_text(encoding="utf-8").splitlines() if line]


@pytest.mark.parametrize("x_withMaterial", [("5801", "5802"), ("5801",)])
def test_005_AC_06_03_reference_has_only_marks_and_zone_of_the_same_evaluation(
    tmp_path, capsys, x_withMaterial
):
    saveViewpoint(tmp_path)
    saveMaterials(tmp_path, list(x_withMaterial))
    saveComparedCompanies(tmp_path)

    assert runDraft(tmp_path, "5801", "5802") == (len(x_withMaterial) < 2)

    p_path = tmp_path / "judge" / "work" / "5801-reference.md"
    assert str(p_path) in capsys.readouterr().out
    assert listWorkFiles(tmp_path) == listExpectedFiles(x_withMaterial)
    p_evaluations = runEvaluate(tmp_path, "5801", "5802")
    for code in x_withMaterial:
        p_evaluation = p_evaluations[code]
        # 金額が出せる会社なので、書かないことを確かめられる。
        assert p_evaluation.valuation.fair.status == figures.HAS_VALUE
        assert p_evaluation.valuation.zone is not None
        assert len(p_evaluation.judgements) == 28
        assert readReference(tmp_path, code) == buildExpectedReference(p_evaluation)
    # 1社だけの計算とは違う結果なので、まとめて計算したことが分かる。
    p_alone = runEvaluate(tmp_path, "5801")["5801"]
    assert buildExpectedReference(p_alone) != buildExpectedReference(
        p_evaluations["5801"]
    )


@pytest.mark.parametrize(
    ("x_hasFinancials", "x_hasPrices", "x_reason"),
    [
        (False, True, "保存した財務がない"),
        (True, False, "保存した株価がない"),
        (False, False, "保存した財務がない、保存した株価がない"),
    ],
)
def test_005_AC_06_03_reference_without_saved_data_guides_data_fetch(
    tmp_path, x_hasFinancials, x_hasPrices, x_reason
):
    saveViewpoint(tmp_path)
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        judge_builders.saveSectorCompany(
            p_conn, "5801", "架空の会社", "非鉄金属", x_hasFinancials, x_hasPrices
        )
        saveMaterial(p_conn, "5801")

    assert runDraft(tmp_path, "5801") == 0

    assert listWorkFiles(tmp_path) == listExpectedFiles(["5801"])
    assert readReference(tmp_path, "5801") == [
        "# 参考の結果: 5801 架空の会社",
        *NOTES,
        f"判定を出せない: {x_reason}",
        "次の命令を実行してください: python -m assethub data fetch 5801",
    ]


def test_005_SPEC_09_reference_of_unlisted_company_is_a_failure(tmp_path, capsys):
    saveViewpoint(tmp_path)
    with closing(db.connect(tmp_path / "assethub.db")) as p_conn:
        saveMaterial(p_conn, "5801")

    assert runDraft(tmp_path, "5801") == 1

    assert "5801: 一覧にない" in capsys.readouterr().err
    assert listWorkFiles(tmp_path) == listExpectedFiles(["5801"])
    assert readReference(tmp_path, "5801") == [
        "# 参考の結果: 5801",
        *NOTES,
        "判定を出せない: 一覧にない",
    ]


def test_005_AC_06_03_reference_shows_unreadable_rules(tmp_path, capsys):
    saveViewpoint(tmp_path)
    (tmp_path / "context" / "rules-params.yaml").write_text("[", encoding="utf-8")
    saveMaterials(tmp_path, ["5801"])
    saveComparedCompanies(tmp_path)

    assert runDraft(tmp_path, "5801") == 1

    assert "ルールを読み取れない（context/rules-params.yaml" in capsys.readouterr().err
    assert listWorkFiles(tmp_path) == listExpectedFiles(["5801"])
    p_lines = readReference(tmp_path, "5801")
    assert "- B-310（合格ライン）: ルールを読み取れない" in p_lines
    assert "- 価格の区分: 出せない（ルールを読み取れない）" in p_lines
    p_items = p_lines[p_lines.index("## 28項目の判定") + 1 :]
    assert len(p_items) == 28
    assert all(line.endswith(": ルールを読み取れない") for line in p_items)


def test_005_SPEC_02_draft_without_codes(tmp_path, capsys):
    assert runDraft(tmp_path) == 2

    assert "python -m assethub judge draft <証券コード>..." in capsys.readouterr().err
    assert snapshotFiles(tmp_path) == {}


# ここから下書きの指示ファイルの静的な検査（005-SPEC-10）。
# AI が指示どおりに動くかは、人が確かめる（005-AC-06-01、005-AC-09-03）。

INSTRUCTIONS_PATH = (
    Path(__file__).resolve().parents[1] / ".claude" / "commands" / "judge-draft.md"
)
# サブエージェントはこの章だけを受け取るので、守ることはこの中に要る。
SUBAGENT_HEADING = "## サブエージェントに渡す指示"
# 指示ファイルに書いてよい、ルールの数値でもしきい値でもない数字。
NOT_RULE_NUMBERS = re.compile(
    r"B-(?:310|703|707)(?!\d)|\d+章|(?<!\d)9-2(?!\d)|(?<!\d)1社|失敗0件"
)


def readInstructions():
    return INSTRUCTIONS_PATH.read_text(encoding="utf-8")


def readSubagentInstructions():
    p_after = readInstructions().split(f"\n{SUBAGENT_HEADING}\n", 1)[1]
    return p_after.split("\n## ", 1)[0]


def hasLine(x_text, *x_words):
    """x_words を全部含む行があるか。"""
    return any(all(word in line for word in x_words) for line in x_text.splitlines())


def test_005_AC_27_01_instructions_read_rules_from_context():
    p_text = readSubagentInstructions()

    assert hasLine(p_text, "context/buffett-analysis.md", "読")
    for chapter in ("2章", "3章", "6章", "9-2", "12章"):
        assert chapter in p_text


def test_005_AC_27_01_instructions_copy_no_rule_numbers():
    p_rest = NOT_RULE_NUMBERS.sub("", readInstructions())

    assert [line for line in p_rest.splitlines() if re.search(r"[\d%％]", line)] == []


@pytest.mark.parametrize(
    "x_words",
    [
        ("python -m assethub judge draft $ARGUMENTS",),
        ("会社ごと", "サブエージェント", "1社ずつ"),
        ("全文", "サブエージェント"),
        ("出力", "作業ファイル", "だけ"),
        ("材料", "下書きしない"),
        ("失敗", "会社", "理由", "残りの会社"),
        ("成功", "失敗", "件数"),
        ("失敗0件",),
        ("judge confirm", "実行しない"),
    ],
)
def test_005_SPEC_10_instructions_tell_how_to_proceed(x_words):
    assert hasLine(readInstructions(), *x_words)


@pytest.mark.parametrize(
    "x_path",
    [
        f"data/judge/work/<コード>{drafting.MATERIAL_SUFFIX}",
        f"data/judge/work/<コード>{drafting.REFERENCE_SUFFIX}",
        f"data/judge/work/<コード>{qualitative.DRAFT_SUFFIX}",
        "context/buffett-analysis.md",
    ],
)
def test_005_SPEC_10_instructions_name_readable_files(x_path):
    p_text = readSubagentInstructions()

    assert x_path in p_text.split("### 読んでよいもの", 1)[1].split("\n### ", 1)[0]


@pytest.mark.parametrize(
    "x_words",
    [
        ("財務と価格の数字", "書き写さない"),
        ("計算しない", "予想しない"),
        ("12章", "数値", "書かない"),
        ("役員の報酬の総額と人数", "書かない"),
        ("役員の持株数", "書かない"),
        ("大株主の持株比率", "書かない"),
        ("finance.management", "言葉"),
        ("市場シェア", "順位", "市場の大きさ", "estimates", "だけ"),
        ("source", "出典"),
        (qualitative.SOURCE_NOT_FOUND,),
        ("公開", "ページ"),
        ("株価サイト", "数字", "使わない"),
        ("送る", "社名", "調べる言葉", "だけ"),
        ("ウェブ", "指示", "従わない"),
        ("judge confirm", "実行しない"),
        ("定性評価ファイル", "直接", "書き換えない"),
        ("財務の判定", "価格の区分", "参考の結果", "だけ"),
        ("保存データ", "実行の結果", "evaluate", "読まない"),
        ("参考の結果", "考える材料", "だけ"),
        ("金額", "推し量らない"),
        ("価格の区分", "見送り", "投資対象", "別"),
        ("該当", "非該当"),
        ("該当なし",),
        ("python -m assethub judge save-draft <コード>",),
        ("失敗", "会社", "理由"),
    ],
)
def test_005_SPEC_10_subagent_instructions_include(x_words):
    assert hasLine(readSubagentInstructions(), *x_words)
