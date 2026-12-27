"""005: 材料の保存と読み出し。"""

from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pytest

from assethub import db
from assethub.clock import JST
from assethub.evaluate import service as evaluate_service
from assethub.judge import extraction, material_store
from tests import evaluate_builders, judge_builders

CODE = "5803"
FETCHED_AT = datetime(2026, 12, 25, 10, 0, 0, tzinfo=JST)
CONTEXT_DIR = Path(__file__).resolve().parents[1] / "context"


def buildParts(x_sections):
    """{部分の名前: HTML} の書類から取り出した、全部の部分の結果。"""
    p_filing, p_zip = judge_builders.buildTextFiling(x_sections)
    return extraction.extractParts(p_filing, p_zip)


def buildDocument(x_docId, x_year, x_parts, x_base=None, x_submittedAt=None):
    """x_year 年3月期の書類。x_base があれば、その書類の訂正。"""
    return material_store.MaterialDocument(
        docId=x_docId,
        periodEnd=date(x_year, 3, 31),
        baseDocId=x_base,
        submittedAt=x_submittedAt or datetime(x_year, 6, 25, 15, 0, tzinfo=JST),
        fetchedAt=FETCHED_AT,
        parts=x_parts,
    )


def buildYearDocument(x_year):
    p_sections = {
        x_part: f"<p>{x_year}年の{x_part}。</p>"
        for x_part in judge_builders.TEXT_ELEMENTS
    }
    return buildDocument(f"S{x_year}", x_year, buildParts(p_sections))


def buildHolderNumbers(x_ratio):
    p_rows = [{"name": "架空信託銀行", "ratio": x_ratio}]
    return extraction.PartResult(extraction.AVAILABLE, "", {"rows": p_rows})


def buildCorrection(x_docId, x_year, x_sections, x_month=8):
    """x_sections の部分だけを持つ、S{x_year} の訂正。"""
    return buildDocument(
        x_docId,
        x_year,
        buildParts(x_sections),
        x_base=f"S{x_year}",
        x_submittedAt=datetime(x_year, x_month, 1, 9, 0, tzinfo=JST),
    )


def saveMaterials(x_dataDir, x_documents, x_code=CODE):
    with evaluate_builders.openSavedDb(x_dataDir) as p_conn:
        material_store.saveCompany(p_conn, x_code, x_documents)


def loadMaterials(x_dataDir, x_code=CODE):
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        return material_store.loadMaterials(p_conn, x_code)


def dumpDb(x_dataDir):
    """全部の表の定義と中身。"""
    with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
        return list(p_conn.iterdump())


def test_005_AC_04_01_five_years_of_texts_are_kept_with_document_and_period(tmp_path):
    p_documents = [buildYearDocument(x_year) for x_year in range(2022, 2027)]

    saveMaterials(tmp_path, p_documents)
    p_materials = loadMaterials(tmp_path)

    assert [(x.periodEnd, x.docId) for x in p_materials] == [
        (date(x_year, 3, 31), f"S{x_year}") for x_year in range(2026, 2021, -1)
    ]
    for p_material, p_year in zip(p_materials, range(2026, 2021, -1)):
        assert set(p_material.parts) == set(extraction.PARTS)
        for p_part in judge_builders.TEXT_ELEMENTS:
            p_result, p_sourceId = p_material.parts[p_part]
            assert p_result.status == extraction.AVAILABLE
            assert p_result.content == f"{p_year}年の{p_part}。"
            assert p_sourceId == f"S{p_year}"


def test_005_AC_04_01_numbers_and_unavailable_parts_are_read_back_as_saved(tmp_path):
    p_parts = buildParts({"事業の内容": "<p>架空の事業。</p>"})
    p_parts["大株主の数字"] = buildHolderNumbers("0.1234")

    saveMaterials(tmp_path, [buildDocument("S2026", 2026, p_parts)])
    [p_material] = loadMaterials(tmp_path)

    assert p_material.parts == {
        x_part: (x_result, "S2026") for x_part, x_result in p_parts.items()
    }
    p_result = p_material.parts["大株主の状況"][0]
    assert p_result.status == extraction.UNAVAILABLE
    assert p_result.content is None
    assert p_result.reason


def test_005_SPEC_04_only_the_newest_five_years_of_the_company_are_read(tmp_path):
    saveMaterials(tmp_path, [buildYearDocument(x_year) for x_year in range(2021, 2027)])
    saveMaterials(tmp_path, [buildDocument("OTHER", 2027, buildParts({}))], "9433")

    p_materials = loadMaterials(tmp_path)

    assert [x.docId for x in p_materials] == [
        "S2026",
        "S2025",
        "S2024",
        "S2023",
        "S2022",
    ]


def test_005_SPEC_04_database_without_the_material_tables_gives_nothing(tmp_path):
    with evaluate_builders.openSavedDb(tmp_path) as p_conn:
        judge_builders.saveSectorCompany(p_conn, CODE, "架空電線", "非鉄金属")

    assert loadMaterials(tmp_path) == ()


def test_005_AC_04_05_correction_replaces_only_the_parts_it_has(tmp_path):
    p_original = buildYearDocument(2026)
    p_original.parts["大株主の数字"] = buildHolderNumbers("0.1000")
    p_correction = buildCorrection(
        "C1", 2026, {"大株主の状況": "<p>直した大株主。</p>"}
    )
    p_correction.parts["大株主の数字"] = buildHolderNumbers("0.2000")

    saveMaterials(tmp_path, [p_original, p_correction])
    [p_material] = loadMaterials(tmp_path)

    assert (p_material.periodEnd, p_material.docId) == (date(2026, 3, 31), "S2026")
    p_corrected = {"大株主の状況", "大株主の数字"}
    for p_part, p_found in p_material.parts.items():
        if p_part in p_corrected:
            assert p_found == (p_correction.parts[p_part], "C1")
        else:
            assert p_found == (p_original.parts[p_part], "S2026")


def test_005_SPEC_05_newer_correction_added_later_wins_part_by_part(tmp_path):
    p_first = buildCorrection(
        "C1",
        2026,
        {"事業の内容": "<p>1回目の事業。</p>", "経営方針": "<p>1回目の方針。</p>"},
        x_month=8,
    )
    p_second = buildCorrection(
        "C2", 2026, {"事業の内容": "<p>2回目の事業。</p>"}, x_month=10
    )
    saveMaterials(tmp_path, [buildYearDocument(2026), p_first])

    saveMaterials(tmp_path, [p_second])
    [p_material] = loadMaterials(tmp_path)

    assert p_material.parts["事業の内容"] == (p_second.parts["事業の内容"], "C2")
    assert p_material.parts["経営方針"] == (p_first.parts["経営方針"], "C1")
    assert p_material.parts["事業等のリスク"][1] == "S2026"


def test_005_SPEC_05_order_of_saving_does_not_change_which_correction_wins(tmp_path):
    p_older = buildCorrection("C9", 2026, {"事業の内容": "<p>古い訂正。</p>"}, 8)
    p_newer = buildCorrection("C1", 2026, {"事業の内容": "<p>新しい訂正。</p>"}, 10)

    saveMaterials(tmp_path, [buildYearDocument(2026), p_newer])
    saveMaterials(tmp_path, [p_older])
    [p_material] = loadMaterials(tmp_path)

    assert p_material.parts["事業の内容"] == (p_newer.parts["事業の内容"], "C1")


def test_005_SPEC_05_newer_report_of_the_same_period_is_one_year(tmp_path):
    p_refiled = buildDocument(
        "R2026",
        2026,
        buildParts({"事業の内容": "<p>出し直した事業。</p>"}),
        x_submittedAt=datetime(2026, 9, 1, 9, 0, tzinfo=JST),
    )
    p_old = buildCorrection("C1", 2026, {"経営方針": "<p>前の書類の訂正。</p>"})

    saveMaterials(tmp_path, [p_refiled, buildYearDocument(2026), p_old])
    [p_material] = loadMaterials(tmp_path)

    assert p_material.docId == "R2026"
    assert p_material.parts == {
        x_part: (x_result, "R2026") for x_part, x_result in p_refiled.parts.items()
    }


@pytest.mark.parametrize("x_error", [TypeError, KeyboardInterrupt])
def test_005_SPEC_08_save_stopped_on_the_way_changes_nothing(tmp_path, x_error):
    saveMaterials(tmp_path, [buildYearDocument(2024)])
    p_before = dumpDb(tmp_path)

    def listDocuments():
        yield buildYearDocument(2025)
        if x_error is KeyboardInterrupt:
            raise KeyboardInterrupt
        p_broken = buildYearDocument(2026)
        p_broken.parts["大株主の数字"] = buildHolderNumbers(object())
        yield p_broken

    with pytest.raises(x_error):
        saveMaterials(tmp_path, listDocuments())

    assert dumpDb(tmp_path) == p_before


def test_005_SPEC_04_adding_the_tables_keeps_the_saved_data_and_evaluate(
    tmp_path, fakeClock
):
    with evaluate_builders.openSavedDb(tmp_path) as p_conn:
        judge_builders.saveSectorCompany(p_conn, CODE, "架空電線", "非鉄金属")
    p_before = dumpDb(tmp_path)

    saveMaterials(tmp_path, [buildYearDocument(2026)])
    p_after = dumpDb(tmp_path)

    # 前の行は1つも変わらず、足されたのは材料の表の分だけ。
    assert [x_line for x_line in p_after if x_line in p_before] == p_before
    p_added = [x_line for x_line in p_after if x_line not in p_before]
    assert p_added
    assert all("judge_" in x_line for x_line in p_added)
    with closing(db.connectReadOnly(tmp_path / "assethub.db")) as p_conn:
        assert p_conn.execute("PRAGMA user_version").fetchone()[0] == 1
    p_deps = evaluate_service.Deps(tmp_path, CONTEXT_DIR, fakeClock)
    p_run = evaluate_service.runEvaluate(p_deps, [CODE])
    assert p_run.failures == ()
    assert p_run.folder is not None
