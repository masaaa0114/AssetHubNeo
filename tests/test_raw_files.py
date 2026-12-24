"""生ファイル。保存、書類 ID での検索、90日の削除（002-SPEC-24）。"""

from datetime import datetime, timedelta
from pathlib import Path

# ruff は、まだ作っていないサブパッケージを外部の部品とみなすので、並びの検査を止める。
# isort: off
import pytest
from conftest import JST

from assethub import logs
from assethub.data import raw_files
# isort: on

DOC_ID = "S100TEST"


def makeRawFiles(x_dataDir, x_clock):
    p_log = logs.DayLog(x_dataDir / "logs", x_clock, ())
    return raw_files.RawFiles(x_dataDir / "raw", x_clock, p_log)


def saveAt(x_rawFiles, x_clock, x_time, x_docId, x_content=b"zip"):
    p_now = x_clock.current
    x_clock.current = x_time
    p_path = x_rawFiles.saveDocument(x_docId, x_content)
    x_clock.current = p_now
    return p_path


def listNames(x_folder):
    return sorted(path.name for path in x_folder.iterdir())


def test_002_SPEC_24_document_is_saved_with_fetch_time_in_name(dataDir, fakeClock):
    p_path = makeRawFiles(dataDir, fakeClock).saveDocument(DOC_ID, b"zip-body")

    assert p_path == dataDir / "raw" / "edinet" / "20261222T100000_S100TEST.zip"
    assert p_path.read_bytes() == b"zip-body"
    assert listNames(p_path.parent) == [p_path.name]


def test_002_SPEC_24_response_is_saved_with_kind_code_and_page(dataDir, fakeClock):
    p_rawFiles = makeRawFiles(dataDir, fakeClock)

    p_path = p_rawFiles.saveResponse("prices", "8035", 2, b'{"data": []}')

    p_name = "20261222T100000_prices_8035_2.json"
    assert p_path == dataDir / "raw" / "jquants" / p_name
    assert p_path.read_bytes() == b'{"data": []}'
    assert listNames(p_path.parent) == [p_name]


def test_002_SPEC_24_file_stopped_before_naming_stays_as_part(
    dataDir, fakeClock, monkeypatch
):
    p_rawFiles = makeRawFiles(dataDir, fakeClock)

    def stopBeforeNaming(self, x_target):
        raise KeyboardInterrupt

    monkeypatch.setattr(Path, "replace", stopBeforeNaming)

    with pytest.raises(KeyboardInterrupt):
        p_rawFiles.saveDocument(DOC_ID, b"zip-body")

    p_names = listNames(dataDir / "raw" / "edinet")
    assert p_names == ["20261222T100000_S100TEST.zip.part"]
    assert p_rawFiles.findDocument(DOC_ID) is None


def test_002_SPEC_24_find_returns_newest_file_of_the_document(dataDir, fakeClock):
    p_rawFiles = makeRawFiles(dataDir, fakeClock)
    p_newTime = datetime(2026, 12, 21, 9, 0, 0, tzinfo=JST)
    p_newPath = saveAt(p_rawFiles, fakeClock, p_newTime, DOC_ID, b"new")
    saveAt(p_rawFiles, fakeClock, p_newTime - timedelta(days=1), DOC_ID, b"old")
    saveAt(p_rawFiles, fakeClock, fakeClock.current, "S100ELSE")

    assert p_rawFiles.findDocument(DOC_ID) == p_newPath


def test_002_SPEC_24_find_returns_none_without_the_document(dataDir, fakeClock):
    p_rawFiles = makeRawFiles(dataDir, fakeClock)

    assert p_rawFiles.findDocument(DOC_ID) is None

    p_rawFiles.saveDocument("X_" + DOC_ID, b"zip")

    assert p_rawFiles.findDocument(DOC_ID) is None


def test_002_AC_12_02_89_days_is_kept_and_90_days_is_deleted(dataDir, fakeClock):
    p_rawFiles = makeRawFiles(dataDir, fakeClock)
    p_now = fakeClock.current
    p_kept = saveAt(p_rawFiles, fakeClock, p_now - timedelta(days=89), "S100KEEP")
    p_old = saveAt(p_rawFiles, fakeClock, p_now - timedelta(days=90), "S100OLD")
    fakeClock.current = p_now - timedelta(days=90)
    p_oldResponse = p_rawFiles.saveResponse("master", "all", 1, b"{}")
    fakeClock.current = p_now

    p_rawFiles.deleteOld()

    assert p_kept.exists()
    assert not p_old.exists()
    assert not p_oldResponse.exists()


def test_002_AC_12_02_file_is_kept_one_second_before_90_days(dataDir, fakeClock):
    p_rawFiles = makeRawFiles(dataDir, fakeClock)
    p_time = fakeClock.current - timedelta(days=90) + timedelta(seconds=1)
    p_path = saveAt(p_rawFiles, fakeClock, p_time, DOC_ID)

    p_rawFiles.deleteOld()

    assert p_path.exists()


def test_002_AC_12_03_delete_failure_is_logged_and_rest_continues(dataDir, fakeClock):
    p_rawFiles = makeRawFiles(dataDir, fakeClock)
    p_time = datetime(2026, 1, 6, 9, 0, 0, tzinfo=JST)
    p_path = saveAt(p_rawFiles, fakeClock, p_time, DOC_ID)
    # ファイルとして削除できないもの（同じ名前の形のフォルダ）。
    p_stuckName = "20260105T090000_S100STUCK.zip"
    (p_path.parent / p_stuckName).mkdir()

    p_rawFiles.deleteOld()

    assert not p_path.exists()
    assert listNames(p_path.parent) == [p_stuckName]
    p_logText = (dataDir / "logs" / "2026-12-22.log").read_text(encoding="utf-8")
    p_fields = [line.split("\t") for line in p_logText.splitlines()]
    assert len(p_fields) == 1
    assert p_fields[0][1] == "注意"
    assert p_stuckName in p_fields[0][3]
    assert "Error" in p_fields[0][3]


def test_002_SPEC_24_part_files_are_deleted_regardless_of_age(dataDir, fakeClock):
    p_folders = [dataDir / "raw" / "edinet", dataDir / "raw" / "jquants"]
    p_names = [
        "20261222T095959_S100TEST.zip.part",
        "20261222T095959_master_all_1.json.part",
    ]
    for folder, name in zip(p_folders, p_names):
        folder.mkdir(parents=True)
        (folder / name).write_bytes(b"half")

    makeRawFiles(dataDir, fakeClock).deleteOld()

    assert [listNames(folder) for folder in p_folders] == [[], []]


def test_002_SPEC_24_other_files_are_not_deleted(dataDir, fakeClock):
    p_folder = dataDir / "raw" / "edinet"
    p_folder.mkdir(parents=True)
    p_names = ["20260105_S100TEST.zip", "20261301T000000_S100TEST.zip", "memo.txt"]
    for name in p_names:
        (p_folder / name).write_bytes(b"x")

    makeRawFiles(dataDir, fakeClock).deleteOld()

    assert listNames(p_folder) == sorted(p_names)


def test_002_SPEC_24_delete_without_raw_folder_does_nothing(dataDir, fakeClock):
    makeRawFiles(dataDir, fakeClock).deleteOld()

    assert not dataDir.exists()
