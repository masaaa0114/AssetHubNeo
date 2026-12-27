"""005: 材料の取得、保存と読み出し。"""

import sqlite3
from contextlib import closing
from datetime import date, datetime
from pathlib import Path

import pytest

from assethub import __main__ as entry
from assethub import db
from assethub.clock import JST
from assethub.data import service as data_service
from assethub.evaluate import service as evaluate_service
from assethub.integrations import edinet
from assethub.judge import cli, extraction, fetching, material_store
from tests import evaluate_builders, judge_builders

CODE = "5803"
OTHER_CODE = "9433"
THIRD_CODE = "8035"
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
        part: f"<p>{x_year}年の{part}。</p>" for part in judge_builders.TEXT_ELEMENTS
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
    p_documents = [buildYearDocument(year) for year in range(2022, 2027)]

    saveMaterials(tmp_path, p_documents)
    p_materials = loadMaterials(tmp_path)

    assert [(each.periodEnd, each.docId) for each in p_materials] == [
        (date(year, 3, 31), f"S{year}") for year in range(2026, 2021, -1)
    ]
    for material, year in zip(p_materials, range(2026, 2021, -1)):
        assert set(material.parts) == set(extraction.PARTS)
        for part in judge_builders.TEXT_ELEMENTS:
            p_result, p_sourceId = material.parts[part]
            assert p_result.status == extraction.AVAILABLE
            assert p_result.content == f"{year}年の{part}。"
            assert p_sourceId == f"S{year}"


def test_005_AC_04_01_numbers_and_unavailable_parts_are_read_back_as_saved(tmp_path):
    p_parts = buildParts({"事業の内容": "<p>架空の事業。</p>"})
    p_parts["大株主の数字"] = buildHolderNumbers("0.1234")

    saveMaterials(tmp_path, [buildDocument("S2026", 2026, p_parts)])
    [p_material] = loadMaterials(tmp_path)

    assert p_material.parts == {
        part: (result, "S2026") for part, result in p_parts.items()
    }
    p_result = p_material.parts["大株主の状況"][0]
    assert p_result.status == extraction.UNAVAILABLE
    assert p_result.content is None
    assert p_result.reason


def test_005_SPEC_04_only_the_newest_five_years_of_the_company_are_read(tmp_path):
    saveMaterials(tmp_path, [buildYearDocument(year) for year in range(2021, 2027)])
    saveMaterials(tmp_path, [buildDocument("OTHER", 2027, buildParts({}))], "9433")

    p_materials = loadMaterials(tmp_path)

    assert [each.docId for each in p_materials] == [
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
    for part, found in p_material.parts.items():
        if part in p_corrected:
            assert found == (p_correction.parts[part], "C1")
        else:
            assert found == (p_original.parts[part], "S2026")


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
        part: (result, "R2026") for part, result in p_refiled.parts.items()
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
    assert [line for line in p_after if line in p_before] == p_before
    p_added = [line for line in p_after if line not in p_before]
    assert p_added
    assert all("judge_" in line for line in p_added)
    with closing(db.connectReadOnly(tmp_path / "assethub.db")) as p_conn:
        assert p_conn.execute("PRAGMA user_version").fetchone()[0] == 1
    p_deps = evaluate_service.Deps(tmp_path, CONTEXT_DIR, fakeClock)
    p_run = evaluate_service.runEvaluate(p_deps, [CODE])
    assert p_run.failures == ()
    assert p_run.folder is not None


# ここから、材料の取得（fetching）。


def buildReports(x_code, x_years):
    """書類の索引の行。書類 ID は「〈証券コード〉-〈年〉」。"""
    return [
        judge_builders.buildReport(f"{x_code}-{year}", x_code, year) for year in x_years
    ]


def buildOpener(x_clock, x_rows):
    """索引の行の書類を全部返せる通信の偽物。文章は書類 ID を含む。"""
    p_zips = {row.doc_id: judge_builders.buildDocumentZip(row.doc_id) for row in x_rows}
    return judge_builders.DocumentOpener(x_clock, p_zips)


def runFetch(x_clock, x_opener, x_dataDir, x_codes):
    p_deps = judge_builders.buildFetchDeps(x_clock, x_opener, x_dataDir)
    return fetching.runFetch(p_deps, x_codes)


def saveRawFile(x_dataDir, x_docId, x_content, x_fetchedAt="20261201T100000"):
    p_folder = x_dataDir / "raw" / "edinet"
    p_folder.mkdir(parents=True, exist_ok=True)
    p_path = p_folder / f"{x_fetchedAt}_{x_docId}.zip"
    p_path.write_bytes(x_content)
    return p_path


def test_005_AC_04_01_fetch_saves_five_years_of_six_parts(tmp_path, fakeClock):
    p_rows = buildReports(CODE, range(2022, 2027))
    judge_builders.saveIndex(tmp_path, p_rows)

    runFetch(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE])
    p_materials = loadMaterials(tmp_path)

    assert [(each.periodEnd, each.docId) for each in p_materials] == [
        (date(year, 3, 31), f"{CODE}-{year}") for year in range(2026, 2021, -1)
    ]
    for material in p_materials:
        for part in judge_builders.TEXT_ELEMENTS:
            p_result, p_sourceId = material.parts[part]
            assert p_result.content == f"{material.docId}の{part}。"
            assert p_sourceId == material.docId


def test_005_AC_04_03_newest_five_years_are_used_and_shown(tmp_path, fakeClock):
    p_rows = buildReports(CODE, range(2021, 2027))
    p_rows += buildReports(OTHER_CODE, range(2025, 2027))
    judge_builders.saveIndex(tmp_path, p_rows)
    p_opener = buildOpener(fakeClock, p_rows)

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE, OTHER_CODE])

    p_fiveYears = tuple(date(year, 3, 31) for year in range(2026, 2021, -1))
    p_twoYears = (date(2026, 3, 31), date(2025, 3, 31))
    assert [(each.code, each.periodEnds) for each in p_run.companies] == [
        (CODE, p_fiveYears),
        (OTHER_CODE, p_twoYears),
    ]
    assert f"{CODE}-2021" not in p_opener.docIds
    assert len(p_opener.docIds) == 7
    assert [each.periodEnd for each in loadMaterials(tmp_path)] == list(p_fiveYears)
    p_lines = p_run.path.read_text(encoding="utf-8").splitlines()
    assert p_run.path.parent == tmp_path / "judge" / "fetch"
    for code, periodEnds in ((CODE, p_fiveYears), (OTHER_CODE, p_twoYears)):
        p_used = "、".join(each.isoformat() for each in periodEnds)
        assert f"| {code} | {p_used} |" in p_lines


def test_005_AC_04_04_only_documents_without_material_and_raw_file_are_downloaded(
    tmp_path, fakeClock
):
    p_rows = buildReports(CODE, range(2023, 2027))
    judge_builders.saveIndex(tmp_path, p_rows)
    p_saved = [
        buildDocument(f"{CODE}-{year}", year, buildParts({})) for year in (2025, 2024)
    ]
    saveMaterials(tmp_path, p_saved)
    # 保存済みの書類を読み直すと、壊れた生ファイルで失敗する。
    saveRawFile(tmp_path, f"{CODE}-2024", b"broken")
    saveRawFile(tmp_path, f"{CODE}-2023", judge_builders.buildDocumentZip("生ファイル"))
    p_opener = buildOpener(fakeClock, p_rows)

    runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert p_opener.docIds == [f"{CODE}-2026"]
    p_contents = {
        each.docId: each.parts["事業の内容"][0].content
        for each in loadMaterials(tmp_path)
    }
    assert p_contents == {
        f"{CODE}-2026": f"{CODE}-2026の事業の内容。",
        f"{CODE}-2025": None,
        f"{CODE}-2024": None,
        f"{CODE}-2023": "生ファイルの事業の内容。",
    }


def test_005_AC_04_04_second_fetch_downloads_nothing(tmp_path, fakeClock):
    p_rows = buildReports(CODE, range(2025, 2027))
    judge_builders.saveIndex(tmp_path, p_rows)
    runFetch(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE])
    p_before = dumpDb(tmp_path)
    p_opener = buildOpener(fakeClock, p_rows)

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert p_opener.docIds == []
    assert dumpDb(tmp_path) == p_before
    assert p_run.companies[0].periodEnds == (date(2026, 3, 31), date(2025, 3, 31))


def test_005_SPEC_04_withdrawn_and_undisclosed_reports_are_not_used(
    tmp_path, fakeClock
):
    p_rows = buildReports(CODE, range(2024, 2027))
    p_rows[1] = judge_builders.buildReport(f"{CODE}-2025", CODE, 2025, available=False)
    judge_builders.saveIndex(tmp_path, p_rows)
    p_notice = edinet.DocumentRow(f"{CODE}-2026", withdrawn=True)
    judge_builders.saveIndex(tmp_path, [p_notice])
    p_opener = buildOpener(fakeClock, p_rows)

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert p_opener.docIds == [f"{CODE}-2024"]
    assert p_run.companies[0].periodEnds == (date(2024, 3, 31),)


def test_005_SPEC_04_downloads_are_three_seconds_apart(tmp_path, fakeClock):
    p_rows = buildReports(CODE, range(2025, 2027))
    p_rows += buildReports(OTHER_CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    p_opener = buildOpener(fakeClock, p_rows)

    runFetch(fakeClock, p_opener, tmp_path, [CODE, OTHER_CODE])

    assert p_opener.startTimes == [0, 3, 6]
    assert len(list((tmp_path / "raw" / "edinet").glob("*.zip"))) == 3


def test_005_AC_11_01_three_companies_are_saved_with_no_failure(tmp_path, fakeClock):
    p_codes = [CODE, OTHER_CODE, THIRD_CODE]
    p_rows = [row for code in p_codes for row in buildReports(code, [2026])]
    judge_builders.saveIndex(tmp_path, p_rows)

    p_run = runFetch(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, p_codes)

    for code in p_codes:
        assert [each.docId for each in loadMaterials(tmp_path, code)] == [
            f"{code}-2026"
        ]
    assert "失敗0件" in p_run.path.read_text(encoding="utf-8")


def test_005_AC_11_01_each_company_is_saved_before_the_next(tmp_path, fakeClock):
    p_rows = buildReports(CODE, [2026]) + buildReports(OTHER_CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    p_opener = buildOpener(fakeClock, p_rows)
    p_opener.documents[f"{OTHER_CODE}-2026"] = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        runFetch(fakeClock, p_opener, tmp_path, [CODE, OTHER_CODE])

    assert [each.docId for each in loadMaterials(tmp_path)] == [f"{CODE}-2026"]
    assert loadMaterials(tmp_path, OTHER_CODE) == ()


def test_005_SPEC_05_unavailable_part_is_shown_with_company_year_and_reason(
    tmp_path, fakeClock
):
    p_rows = buildReports(CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    p_zip = judge_builders.buildDocumentZip("架空", x_without=("大株主の状況",))
    p_opener = judge_builders.DocumentOpener(fakeClock, {f"{CODE}-2026": p_zip})

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    [p_material] = loadMaterials(tmp_path)
    p_reason = p_material.parts["大株主の状況"][0].reason
    p_text = p_run.path.read_text(encoding="utf-8")
    assert f"| {CODE} | 2026-03-31 | 大株主の状況 | {p_reason} |" in p_text
    assert "| 事業の内容 |" not in p_text
    assert "失敗0件" in p_text


def test_005_SPEC_05_report_without_readable_data_is_not_downloaded(
    tmp_path, fakeClock
):
    p_row = judge_builders.buildReport(f"{CODE}-2026", CODE, 2026, has_xbrl=False)
    judge_builders.saveIndex(tmp_path, [p_row])
    p_opener = judge_builders.DocumentOpener(fakeClock, {})

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert p_opener.docIds == []
    [p_material] = loadMaterials(tmp_path)
    assert set(p_material.parts) == set(extraction.PARTS)
    for result, _ in p_material.parts.values():
        assert result.status == extraction.UNAVAILABLE
        assert "読めるデータがない" in result.reason
    assert "読めるデータがない" in p_run.path.read_text(encoding="utf-8")


def buildCorrectionZip(x_sections):
    return judge_builders.buildTextFiling(x_sections)[1]


def loadContents(x_dataDir, x_part, x_code=CODE):
    """{決算期の年: (部分の内容, 出どころの書類 ID)}。"""
    return {
        each.periodEnd.year: (each.parts[x_part][0].content, each.parts[x_part][1])
        for each in loadMaterials(x_dataDir, x_code)
    }


def test_005_AC_04_05_correction_in_the_index_replaces_its_parts(tmp_path, fakeClock):
    p_rows = buildReports(CODE, [2026])
    p_correction = judge_builders.buildCorrectionRow("C1", CODE, 2026, f"{CODE}-2026")
    judge_builders.saveIndex(tmp_path, [*p_rows, p_correction])
    p_opener = buildOpener(fakeClock, p_rows)
    p_opener.documents["C1"] = buildCorrectionZip(
        {"大株主の状況": "<p>直した大株主。</p>"}
    )

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert loadContents(tmp_path, "大株主の状況") == {2026: ("直した大株主。", "C1")}
    assert loadContents(tmp_path, "事業の内容") == {
        2026: (f"{CODE}-2026の事業の内容。", f"{CODE}-2026")
    }
    assert p_run.companies[0].failures == ()


def test_005_AC_04_05_only_the_new_correction_is_downloaded(tmp_path, fakeClock):
    p_rows = buildReports(CODE, range(2025, 2027))
    judge_builders.saveIndex(tmp_path, p_rows)
    runFetch(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE])
    p_correction = judge_builders.buildCorrectionRow("C1", CODE, 2025, f"{CODE}-2025")
    judge_builders.saveIndex(tmp_path, [p_correction])
    p_zip = buildCorrectionZip({"経営方針": "<p>直した方針。</p>"})
    p_opener = judge_builders.DocumentOpener(fakeClock, {"C1": p_zip})

    runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert p_opener.docIds == ["C1"]
    assert loadContents(tmp_path, "経営方針") == {
        2026: (f"{CODE}-2026の経営方針。", f"{CODE}-2026"),
        2025: ("直した方針。", "C1"),
    }


def test_005_SPEC_05_failed_correction_keeps_the_saved_content(tmp_path, fakeClock):
    p_rows = buildReports(CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    runFetch(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE])
    p_correction = judge_builders.buildCorrectionRow("C1", CODE, 2026, f"{CODE}-2026")
    judge_builders.saveIndex(tmp_path, [p_correction])
    p_before = dumpDb(tmp_path)
    p_opener = judge_builders.DocumentOpener(fakeClock, {"C1": ConnectionResetError()})

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert dumpDb(tmp_path) == p_before
    [p_company] = p_run.companies
    assert p_company.periodEnds == (date(2026, 3, 31),)
    [p_failure] = p_company.failures
    assert p_failure.periodEnd == date(2026, 3, 31)
    assert "EDINET の取得に失敗" in p_failure.reason
    assert "失敗1件" in p_run.path.read_text(encoding="utf-8")


def test_005_SPEC_05_new_year_with_a_failed_correction_is_left_out(tmp_path, fakeClock):
    p_rows = buildReports(CODE, range(2025, 2027))
    p_correction = judge_builders.buildCorrectionRow("C1", CODE, 2026, f"{CODE}-2026")
    judge_builders.saveIndex(tmp_path, [*p_rows, p_correction])
    p_opener = buildOpener(fakeClock, p_rows)
    p_opener.documents["C1"] = ConnectionResetError()

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert [each.docId for each in loadMaterials(tmp_path)] == [f"{CODE}-2025"]
    assert p_run.companies[0].periodEnds == (date(2025, 3, 31),)


def test_005_AC_11_02_failed_company_is_shown_and_the_others_are_saved(
    tmp_path, fakeClock
):
    p_codes = [CODE, OTHER_CODE, THIRD_CODE]
    p_rows = [row for code in p_codes for row in buildReports(code, [2025, 2026])]
    judge_builders.saveIndex(tmp_path, p_rows)
    p_opener = buildOpener(fakeClock, p_rows)
    p_opener.documents[f"{OTHER_CODE}-2026"] = ConnectionResetError()

    p_run = runFetch(fakeClock, p_opener, tmp_path, p_codes)

    p_saved = {
        code: [each.docId for each in loadMaterials(tmp_path, code)] for code in p_codes
    }
    assert p_saved == {
        CODE: [f"{CODE}-2026", f"{CODE}-2025"],
        OTHER_CODE: [f"{OTHER_CODE}-2025"],
        THIRD_CODE: [f"{THIRD_CODE}-2026", f"{THIRD_CODE}-2025"],
    }
    assert [bool(each.failures) for each in p_run.companies] == [False, True, False]
    [p_failure] = p_run.companies[1].failures
    assert p_failure.periodEnd == date(2026, 3, 31)
    assert "EDINET の取得に失敗" in p_failure.reason
    assert "ConnectionResetError" in p_failure.reason
    p_text = p_run.path.read_text(encoding="utf-8")
    assert "成功2件、失敗1件" in p_text
    assert f"| {OTHER_CODE} | 2026-03-31 | {p_failure.reason} |" in p_text


def test_005_SPEC_04_company_without_a_report_in_the_index_shows_data_fetch(
    tmp_path, fakeClock
):
    p_rows = buildReports(OTHER_CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    p_opener = buildOpener(fakeClock, p_rows)

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE, OTHER_CODE])

    assert p_opener.docIds == [f"{OTHER_CODE}-2026"]
    [p_failure] = p_run.companies[0].failures
    assert p_failure.periodEnd is None
    assert f"python -m assethub data fetch {CODE}" in p_failure.reason
    assert p_run.companies[1].failures == ()
    assert p_failure.reason in p_run.path.read_text(encoding="utf-8")


def test_005_SPEC_04_without_the_key_only_documents_to_download_fail(
    tmp_path, fakeClock
):
    p_rows = buildReports(CODE, range(2025, 2027))
    judge_builders.saveIndex(tmp_path, p_rows)
    saveRawFile(tmp_path, f"{CODE}-2025", judge_builders.buildDocumentZip("生ファイル"))
    p_opener = judge_builders.DocumentOpener(fakeClock, {})
    p_deps = judge_builders.buildFetchDeps(fakeClock, p_opener, tmp_path, x_key=None)

    p_run = fetching.runFetch(p_deps, [CODE])

    assert p_opener.docIds == []
    assert [each.docId for each in loadMaterials(tmp_path)] == [f"{CODE}-2025"]
    [p_failure] = p_run.companies[0].failures
    assert p_failure.periodEnd == date(2026, 3, 31)
    assert p_failure.reason == "足りない設定：ASSETHUB_EDINET_API_KEY"


def test_005_SPEC_04_without_the_database_nothing_is_created_in_its_place(
    tmp_path, fakeClock
):
    p_opener = judge_builders.DocumentOpener(fakeClock, {})

    p_run = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert not (tmp_path / "assethub.db").exists()
    assert p_opener.docIds == []
    [p_failure] = p_run.companies[0].failures
    assert f"python -m assethub data fetch {CODE}" in p_failure.reason


def test_005_SPEC_08_company_stopped_on_the_way_is_not_changed(tmp_path, fakeClock):
    p_rows = buildReports(CODE, [2026]) + buildReports(OTHER_CODE, [2025, 2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    p_opener = buildOpener(fakeClock, p_rows)
    # 新しい年度を読んだ後、古い年度で中断する。
    p_opener.documents[f"{OTHER_CODE}-2025"] = KeyboardInterrupt()

    with pytest.raises(KeyboardInterrupt):
        runFetch(fakeClock, p_opener, tmp_path, [CODE, OTHER_CODE])

    assert [each.docId for each in loadMaterials(tmp_path)] == [f"{CODE}-2026"]
    assert loadMaterials(tmp_path, OTHER_CODE) == ()


def test_005_SPEC_08_company_that_cannot_be_saved_does_not_stop_the_others(
    tmp_path, fakeClock, monkeypatch
):
    p_rows = buildReports(CODE, [2026]) + buildReports(OTHER_CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    p_save = material_store.saveCompany

    def saveCompany(x_conn, x_code, x_documents):
        if x_code == CODE:
            raise sqlite3.OperationalError("database is locked")
        p_save(x_conn, x_code, x_documents)

    monkeypatch.setattr(material_store, "saveCompany", saveCompany)

    p_run = runFetch(
        fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE, OTHER_CODE]
    )

    [p_failure] = p_run.companies[0].failures
    assert p_failure.reason == "保存に失敗: OperationalError"
    assert [each.docId for each in loadMaterials(tmp_path, OTHER_CODE)] == [
        f"{OTHER_CODE}-2026"
    ]


def test_005_SPEC_04_the_same_code_twice_is_fetched_once(tmp_path, fakeClock):
    p_rows = buildReports(CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)

    p_run = runFetch(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE, CODE])

    assert [each.code for each in p_run.companies] == [CODE]


def test_005_SPEC_04_each_run_writes_a_new_result_file(tmp_path, fakeClock):
    p_rows = buildReports(CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    p_opener = buildOpener(fakeClock, p_rows)

    p_first = runFetch(fakeClock, p_opener, tmp_path, [CODE])
    p_firstText = p_first.path.read_text(encoding="utf-8")
    p_second = runFetch(fakeClock, p_opener, tmp_path, [CODE])

    assert p_first.path != p_second.path
    assert p_first.path.read_text(encoding="utf-8") == p_firstText


# ここから、`judge fetch` の命令。

FETCH_USAGE = "python -m assethub judge fetch <証券コード>..."


def runCommand(x_clock, x_opener, x_dataDir, x_codes):
    p_deps = judge_builders.buildFetchDeps(x_clock, x_opener, x_dataDir)
    return entry.main(["judge", "fetch", *x_codes], p_deps)


def readLogLines(x_dataDir):
    """全部のログの行を [重さ, 場所, 内容] にする。"""
    return [
        line.split("\t")[1:]
        for path in sorted((x_dataDir / "logs").glob("*.log"))
        for line in path.read_text(encoding="utf-8").splitlines()
    ]


def readResultFile(x_dataDir):
    [p_path] = (x_dataDir / "judge" / "fetch").glob("*.md")
    return p_path, p_path.read_text(encoding="utf-8")


def saveThreeCompanies(x_dataDir):
    p_codes = [CODE, OTHER_CODE, THIRD_CODE]
    p_rows = [row for code in p_codes for row in buildReports(code, [2025, 2026])]
    judge_builders.saveIndex(x_dataDir, p_rows)
    return p_codes, p_rows


def test_005_AC_11_01_command_shows_years_no_failure_and_the_result_file(
    tmp_path, fakeClock, capsys
):
    p_codes, p_rows = saveThreeCompanies(tmp_path)

    p_code = runCommand(
        fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [*p_codes, CODE]
    )

    p_output = capsys.readouterr()
    p_path, p_document = readResultFile(tmp_path)
    assert p_code == 0
    assert p_output.err == ""
    p_lines = p_output.out.splitlines()
    for code in p_codes:
        assert p_lines.count(f"{code}: 使った決算期 2026-03-31、2025-03-31") == 1
    assert "成功3件、失敗0件" in p_lines
    assert f"結果ファイル: {p_path}" in p_lines
    assert "失敗0件" in p_document


def test_005_AC_11_02_command_shows_the_failed_company_and_ends_with_code_1(
    tmp_path, fakeClock, capsys
):
    p_codes, p_rows = saveThreeCompanies(tmp_path)
    p_opener = buildOpener(fakeClock, p_rows)
    p_opener.documents[f"{OTHER_CODE}-2026"] = ConnectionResetError()

    p_code = runCommand(fakeClock, p_opener, tmp_path, p_codes)

    p_lines = capsys.readouterr().out.splitlines()
    assert p_code == 1
    assert "成功2件、失敗1件" in p_lines
    [p_failureLine] = [line for line in p_lines if line.startswith("失敗: ")]
    assert p_failureLine.startswith(
        f"失敗: {OTHER_CODE} 決算期 2026-03-31 EDINET の取得に失敗"
    )
    assert f"{OTHER_CODE}: 使った決算期 2025-03-31" in p_lines
    for code in (CODE, THIRD_CODE):
        assert len(loadMaterials(tmp_path, code)) == 2


@pytest.mark.parametrize(
    "x_argv",
    [["fetch"], ["fetch", "--all"], ["fetch", CODE, "-v"]],
)
def test_005_SPEC_02_wrong_fetch_command_prepares_nothing(monkeypatch, capsys, x_argv):
    def failToBuild():
        raise AssertionError("書き方の誤りでは、何も用意しない")

    monkeypatch.setattr(cli, "buildDeps", failToBuild)
    monkeypatch.setattr(cli, "buildFetchDeps", failToBuild, raising=False)

    p_code = entry.main(["judge", *x_argv])

    p_output = capsys.readouterr()
    assert p_code == 2
    assert FETCH_USAGE in p_output.err
    assert "知らない命令の語" not in p_output.err
    assert p_output.out == ""


def test_005_SPEC_04_command_builds_the_key_and_the_network_from_the_settings(
    tmp_path, monkeypatch
):
    p_key = judge_builders.FAKE_EDINET_KEY
    (tmp_path / ".env").write_text(
        f"ASSETHUB_EDINET_API_KEY={p_key}\n", encoding="utf-8"
    )
    p_config = Path(__file__).resolve().parents[1] / "config" / "data.toml"
    (tmp_path / "config").mkdir()
    (tmp_path / "config" / "data.toml").write_bytes(p_config.read_bytes())
    monkeypatch.setattr(cli, "ROOT", tmp_path)

    p_deps = cli.buildFetchDeps()

    assert p_deps.settings.edinet_api_key == p_key
    assert p_deps.settings.data_dir == tmp_path / "data"
    assert p_deps.settings.edinet_interval == 3
    assert p_deps.opener is not None


def test_005_SPEC_31_fetch_logs_start_end_success_and_failure(tmp_path, fakeClock):
    p_codes, p_rows = saveThreeCompanies(tmp_path)
    p_opener = buildOpener(fakeClock, p_rows)
    p_opener.documents[f"{OTHER_CODE}-2026"] = ConnectionResetError()

    runCommand(fakeClock, p_opener, tmp_path, p_codes)

    p_lines = readLogLines(tmp_path)
    assert p_lines[0] == [
        "情報",
        "judge fetch",
        f"始め: 指定 {CODE}、{OTHER_CODE}、{THIRD_CODE}",
    ]
    assert p_lines[-1] == ["情報", "judge fetch", "終わり: 成功2件、失敗1件"]
    for code in (CODE, THIRD_CODE):
        assert ["情報", code, "材料の取得 成功"] in p_lines
    [p_error] = [line for line in p_lines if line[0] == "エラー"]
    assert p_error[1] == OTHER_CODE
    assert p_error[2].startswith("決算期 2026-03-31 EDINET の取得に失敗")
    assert ["情報", OTHER_CODE, "材料の取得 成功"] not in p_lines


def test_005_SPEC_31_logs_older_than_90_days_are_deleted_at_the_start(
    tmp_path, fakeClock
):
    p_rows = buildReports(CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    (tmp_path / "logs").mkdir()
    # 偽の時計は 2026-12-22。9/22 は91日前、9/24 は89日前。
    p_old = tmp_path / "logs" / "2026-09-22.log"
    p_recent = tmp_path / "logs" / "2026-09-24.log"
    p_old.write_text("古い\n", encoding="utf-8")
    p_recent.write_text("残る\n", encoding="utf-8")

    runCommand(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE])

    assert not p_old.exists()
    assert p_recent.exists()


def test_005_SPEC_31_raw_files_of_90_days_are_deleted_and_materials_stay(
    tmp_path, fakeClock
):
    p_rows = buildReports(CODE, range(2025, 2027))
    judge_builders.saveIndex(tmp_path, p_rows)
    saveMaterials(tmp_path, [buildDocument(f"{CODE}-2025", 2025, buildParts({}))])
    # 偽の時計は 2026-12-22 10:00。ちょうど90日前と、それより1秒新しい日時。
    p_zip = judge_builders.buildDocumentZip("生ファイル")
    p_old = saveRawFile(tmp_path, f"{CODE}-2026", p_zip, "20260923T100000")
    p_recent = saveRawFile(tmp_path, "OTHER", p_zip, "20260923T100001")
    p_opener = buildOpener(fakeClock, p_rows)

    p_code = runCommand(fakeClock, p_opener, tmp_path, [CODE])

    assert p_code == 0
    assert not p_old.exists()
    assert p_recent.exists()
    # 古い生ファイルは読まず、ダウンロードし直す。
    assert p_opener.docIds == [f"{CODE}-2026"]
    assert [each.docId for each in loadMaterials(tmp_path)] == [
        f"{CODE}-2026",
        f"{CODE}-2025",
    ]


def test_005_SPEC_31_the_key_is_not_shown_or_written(
    tmp_path, fakeClock, capsys, monkeypatch
):
    p_key = judge_builders.FAKE_EDINET_KEY
    p_codes, p_rows = saveThreeCompanies(tmp_path)
    p_opener = buildOpener(fakeClock, p_rows)
    p_opener.documents[f"{OTHER_CODE}-2026"] = ConnectionResetError(f"key={p_key}")
    p_read = data_service.readDocument

    def readDocument(x_deps, x_client, x_rawFiles, x_docId, *x_args):
        if x_docId == f"{THIRD_CODE}-2026":
            raise data_service.DocumentError(f"理由に {p_key} が入る", "EDINET")
        return p_read(x_deps, x_client, x_rawFiles, x_docId, *x_args)

    monkeypatch.setattr(data_service, "readDocument", readDocument)

    runCommand(fakeClock, p_opener, tmp_path, p_codes)

    p_output = capsys.readouterr()
    assert "理由に *** が入る" in p_output.out
    assert p_key not in p_output.out + p_output.err
    assert "理由に *** が入る" in readResultFile(tmp_path)[1]
    for path in tmp_path.rglob("*"):
        if path.is_file():
            assert p_key.encode() not in path.read_bytes(), path


def test_005_SPEC_31_unwritable_log_is_reported_and_the_fetch_goes_on(
    tmp_path, fakeClock, capsys
):
    p_rows = buildReports(CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    (tmp_path / "logs").write_text("フォルダではない", encoding="utf-8")

    p_code = runCommand(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE])

    p_output = capsys.readouterr()
    assert p_code == 0
    assert "ログを書けない" in p_output.err
    assert "成功1件、失敗0件" in p_output.out
    assert len(loadMaterials(tmp_path)) == 1


def test_005_SPEC_04_database_that_cannot_be_opened_is_reported(
    tmp_path, fakeClock, capsys
):
    (tmp_path / "assethub.db").write_text("SQLite ではない", encoding="utf-8")
    p_opener = judge_builders.DocumentOpener(fakeClock, {})

    p_code = runCommand(fakeClock, p_opener, tmp_path, [CODE])

    p_out = capsys.readouterr().out
    assert p_code == 1
    assert f"失敗: {CODE} 保存データを開けない: DatabaseError" in p_out
    assert "保存データを開けない" in readResultFile(tmp_path)[1]
    assert p_opener.docIds == []


def test_005_SPEC_04_unwritable_result_file_is_reported_with_code_1(
    tmp_path, fakeClock, capsys
):
    p_rows = buildReports(CODE, [2026])
    judge_builders.saveIndex(tmp_path, p_rows)
    (tmp_path / "judge").write_text("フォルダではない", encoding="utf-8")

    p_code = runCommand(fakeClock, buildOpener(fakeClock, p_rows), tmp_path, [CODE])

    p_output = capsys.readouterr()
    assert p_code == 1
    assert "結果を書けない" in p_output.err
    assert "成功1件、失敗0件" in p_output.out
    assert "結果ファイル:" not in p_output.out
    assert len(loadMaterials(tmp_path)) == 1
    assert any(line[1] == "結果ファイル" for line in readLogLines(tmp_path))
