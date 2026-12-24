"""日ごとのログ。1行の形、鍵を伏せること、90日の削除（002-SPEC-24、002-SPEC-27）。"""

from datetime import datetime
from urllib.parse import quote, quote_plus

import pytest
from conftest import JST

from assethub import logs

FAKE_EDINET_KEY = "fake-edinet-key-0001"
FAKE_JQUANTS_KEY = "fake+jquants/key=02 $HOME"


def makeLog(x_dataDir, x_clock, x_secrets=()):
    return logs.DayLog(x_dataDir / "logs", x_clock, x_secrets)


def readLines(x_dataDir, x_name="2026-12-22.log"):
    p_text = (x_dataDir / "logs" / x_name).read_text(encoding="utf-8")
    return p_text.splitlines()


def createLogFiles(x_dataDir, x_names):
    p_logDir = x_dataDir / "logs"
    p_logDir.mkdir(parents=True)
    for name in x_names:
        (p_logDir / name).write_text("古い行\n", encoding="utf-8")
    return p_logDir


def listNames(x_logDir):
    return sorted(path.name for path in x_logDir.iterdir())


def test_002_SPEC_24_line_has_time_level_place_and_message(dataDir, fakeClock):
    p_log = makeLog(dataDir, fakeClock)

    p_log.info("取り込み", "企業の一覧: 成功 3社")
    fakeClock.advance(1)
    p_log.warning("削除", "削除できませんでした")
    fakeClock.advance(1)
    p_log.error("株価", "取り込みの失敗")

    assert readLines(dataDir) == [
        "2026-12-22T10:00:00+09:00\t情報\t取り込み\t企業の一覧: 成功 3社",
        "2026-12-22T10:00:01+09:00\t注意\t削除\t削除できませんでした",
        "2026-12-22T10:00:02+09:00\tエラー\t株価\t取り込みの失敗",
    ]


def test_002_SPEC_24_newlines_and_tabs_become_spaces(dataDir, fakeClock):
    p_log = makeLog(dataDir, fakeClock)

    p_log.error("場所\t1", "1行目\r\n2行目\n3行目\r4行目\t終わり")

    assert readLines(dataDir) == [
        "2026-12-22T10:00:00+09:00\tエラー\t場所 1\t1行目 2行目 3行目 4行目 終わり"
    ]


def test_002_SPEC_24_file_is_split_by_day(dataDir, fakeClock):
    fakeClock.current = datetime(2026, 12, 22, 23, 59, 59, tzinfo=JST)
    p_log = makeLog(dataDir, fakeClock)

    p_log.info("命令", "始め")
    fakeClock.advance(1)
    p_log.info("命令", "終わり")

    assert [line.split("\t")[3] for line in readLines(dataDir)] == ["始め"]
    p_nextLines = readLines(dataDir, "2026-12-23.log")
    assert [line.split("\t")[3] for line in p_nextLines] == ["終わり"]


@pytest.mark.parametrize(
    "x_keyInUrl",
    [
        FAKE_JQUANTS_KEY,
        quote(FAKE_JQUANTS_KEY),
        quote(FAKE_JQUANTS_KEY, safe=""),
        quote_plus(FAKE_JQUANTS_KEY),
    ],
)
def test_002_AC_14_02_log_has_no_key(dataDir, fakeClock, x_keyInUrl):
    p_log = makeLog(dataDir, fakeClock, [FAKE_EDINET_KEY, FAKE_JQUANTS_KEY, None])
    p_url = f"https://example.invalid/?Subscription-Key={x_keyInUrl}&type=2"

    p_log.error(f"通信 {FAKE_EDINET_KEY}", f"失敗: {p_url}\n鍵 {FAKE_EDINET_KEY}")

    p_message = "失敗: https://example.invalid/?Subscription-Key=***&type=2 鍵 ***"
    assert readLines(dataDir) == [
        f"2026-12-22T10:00:00+09:00\tエラー\t通信 ***\t{p_message}"
    ]


def test_002_SPEC_24_logs_are_deleted_90_days_after_the_day_ends(dataDir, fakeClock):
    # 2026-09-22 の終わり（09-23 の 0 時）から 12-22 の 0 時までが 90×24時間。
    fakeClock.current = datetime(2026, 12, 22, 0, 0, 0, tzinfo=JST)
    p_logDir = createLogFiles(
        dataDir,
        ["2026-01-05.log", "2026-09-22.log", "2026-09-23.log", "2026-12-22.log"],
    )

    makeLog(dataDir, fakeClock).deleteOld()

    assert listNames(p_logDir) == ["2026-09-23.log", "2026-12-22.log"]


def test_002_SPEC_24_log_is_kept_just_before_90_days(dataDir, fakeClock):
    fakeClock.current = datetime(2026, 12, 21, 23, 59, 59, tzinfo=JST)
    p_logDir = createLogFiles(dataDir, ["2026-09-22.log"])

    makeLog(dataDir, fakeClock).deleteOld()

    assert listNames(p_logDir) == ["2026-09-22.log"]


def test_002_SPEC_24_other_files_are_not_deleted(dataDir, fakeClock):
    p_names = ["2026-01-05.txt", "20260105.log", "2026-13-01.log", "memo.log"]
    p_logDir = createLogFiles(dataDir, p_names)

    makeLog(dataDir, fakeClock).deleteOld()

    assert listNames(p_logDir) == sorted(p_names)


def test_002_SPEC_24_delete_without_log_folder_does_nothing(dataDir, fakeClock):
    makeLog(dataDir, fakeClock).deleteOld()

    assert not (dataDir / "logs").exists()


def test_002_SPEC_24_delete_failure_is_logged_and_rest_continues(dataDir, fakeClock):
    p_logDir = createLogFiles(dataDir, ["2026-01-06.log"])
    # ファイルとして削除できないもの（同じ名前の形のフォルダ）。
    (p_logDir / "2026-01-05.log").mkdir()

    makeLog(dataDir, fakeClock).deleteOld()

    assert listNames(p_logDir) == ["2026-01-05.log", "2026-12-22.log"]
    p_fields = [line.split("\t") for line in readLines(dataDir)]
    assert len(p_fields) == 1
    assert p_fields[0][1] == "注意"
    assert "2026-01-05.log" in p_fields[0][3]
    assert "Error" in p_fields[0][3]
