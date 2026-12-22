"""鍵の読み込みと伏せ字、鍵を Git に入れない設定（002-SPEC-27）。"""

import socket
import subprocess
from dataclasses import replace
from datetime import date, timedelta
from pathlib import Path
from urllib.error import URLError
from urllib.parse import quote, quote_plus

import pytest
from builders import buildCompany
from conftest import ExternalConnectionBlocked

from assethub import clock, config, masking

# isort: off
from test_cli_fetch import (
    FAKE_KEY,
    buildDeps,
    buildJapanZip,
    buildReport,
    markScanned,
    replyCompany,
    replyDocumentLists,
    replyList,
    saveCompanies,
)
from assethub import __main__ as entry
from assethub.data import cli, service
from assethub.integrations import jquants

# isort: on

ROOT = Path(__file__).resolve().parents[1]
EDINET_NAME = "ASSETHUB_EDINET_API_KEY"
JQUANTS_NAME = "ASSETHUB_JQUANTS_API_KEY"
FAKE_EDINET_KEY = "fake-edinet-key-0001"
FAKE_JQUANTS_KEY = "fake+jquants/key=02 $HOME"
SETTINGS_TOML = """
[edinet]
interval = 7

[jquants]
interval = 4

[http]
retry_waits = [1, 2, 3]
rate_limit_wait = 9
timeout = 11
"""


def loadWith(x_dir, x_envText):
    """一時フォルダに架空の設定を書いて読み込む。None なら鍵のファイルを作らない。"""
    p_envFile = x_dir / ".env"
    if x_envText is not None:
        p_envFile.write_text(x_envText, encoding="utf-8")
    p_configFile = x_dir / "data.toml"
    p_configFile.write_text(SETTINGS_TOML, encoding="utf-8")
    return config.load_settings(p_envFile, p_configFile, x_dir / "data")


def isIgnored(x_path):
    p_result = subprocess.run(
        ["git", "check-ignore", "--no-index", "-q", x_path], cwd=ROOT, check=False
    )
    assert p_result.returncode in (0, 1)
    return p_result.returncode == 0


@pytest.mark.parametrize(
    ("x_envText", "x_missing"),
    [
        (None, [EDINET_NAME, JQUANTS_NAME]),
        ("", [EDINET_NAME, JQUANTS_NAME]),
        (f"{EDINET_NAME}=\n{JQUANTS_NAME}=abc\n", [EDINET_NAME]),
        (f"{EDINET_NAME}=abc\n", [JQUANTS_NAME]),
        (f"{EDINET_NAME}\n{JQUANTS_NAME}=   \n", [EDINET_NAME, JQUANTS_NAME]),
        (f"{EDINET_NAME}=abc\n{JQUANTS_NAME}=def\n", []),
    ],
)
def test_002_AC_14_03_missing_key_names(tmp_path, x_envText, x_missing):
    assert loadWith(tmp_path, x_envText).missing_keys() == x_missing


def test_002_AC_14_03_missing_key_is_none(tmp_path):
    p_settings = loadWith(tmp_path, f"{EDINET_NAME}={FAKE_EDINET_KEY}\n")

    assert p_settings.edinet_api_key == FAKE_EDINET_KEY
    assert p_settings.jquants_api_key is None


def test_002_AC_14_03_environment_variables_are_not_used(tmp_path, monkeypatch):
    monkeypatch.setenv(EDINET_NAME, "from-os-environment")
    monkeypatch.setenv(JQUANTS_NAME, "from-os-environment")

    p_settings = loadWith(tmp_path, "")

    assert p_settings.missing_keys() == [EDINET_NAME, JQUANTS_NAME]


def test_002_SPEC_27_key_is_read_as_written(tmp_path):
    p_envText = f"\ufeff{EDINET_NAME}={FAKE_EDINET_KEY}\n"
    p_envText += f"{JQUANTS_NAME}='{FAKE_JQUANTS_KEY}'\n"
    p_envText += "UNRELATED=1\n"

    p_settings = loadWith(tmp_path, p_envText)

    assert p_settings.edinet_api_key == FAKE_EDINET_KEY
    assert p_settings.jquants_api_key == FAKE_JQUANTS_KEY


def test_002_SPEC_27_unquoted_dollar_is_not_expanded(tmp_path):
    p_settings = loadWith(tmp_path, f"{EDINET_NAME}=abc${{HOME}}def\n")

    assert p_settings.edinet_api_key == "abc${HOME}def"


def test_002_SPEC_27_settings_do_not_show_keys(tmp_path):
    p_envText = f"{EDINET_NAME}={FAKE_EDINET_KEY}\n"
    p_envText += f"{JQUANTS_NAME}=fake-jquants-key-0002\n"

    p_settings = loadWith(tmp_path, p_envText)

    for text in (repr(p_settings), str(p_settings)):
        assert FAKE_EDINET_KEY not in text
        assert "fake-jquants-key-0002" not in text


def test_002_SPEC_25_settings_come_from_config_file(tmp_path):
    p_settings = loadWith(tmp_path, "")

    assert p_settings.edinet_interval == 7
    assert p_settings.jquants_interval == 4
    assert p_settings.retry_waits == (1, 2, 3)
    assert p_settings.rate_limit_wait == 9
    assert p_settings.timeout == 11
    assert p_settings.data_dir == tmp_path / "data"


def test_002_SPEC_25_repository_config_has_planned_values(tmp_path, dataDir):
    p_settings = config.load_settings(
        tmp_path / "none", ROOT / "config" / "data.toml", dataDir
    )

    assert p_settings.edinet_interval == 3
    assert p_settings.jquants_interval == 2
    assert p_settings.retry_waits == (5, 15, 45)
    assert p_settings.rate_limit_wait == 65
    assert p_settings.timeout == 30


def test_002_SPEC_27_mask_replaces_every_key():
    p_text = f"a={FAKE_EDINET_KEY} b={FAKE_JQUANTS_KEY} c={FAKE_EDINET_KEY}"

    p_masked = masking.mask(p_text, [FAKE_EDINET_KEY, FAKE_JQUANTS_KEY])

    assert p_masked == "a=*** b=*** c=***"


@pytest.mark.parametrize(
    "x_encoded",
    [
        quote(FAKE_JQUANTS_KEY),
        quote(FAKE_JQUANTS_KEY, safe=""),
        quote_plus(FAKE_JQUANTS_KEY),
    ],
)
def test_002_SPEC_27_mask_replaces_url_encoded_key(x_encoded):
    p_text = f"https://example.invalid/?Subscription-Key={x_encoded}&type=2"

    p_masked = masking.mask(p_text, [FAKE_JQUANTS_KEY])

    assert p_masked == "https://example.invalid/?Subscription-Key=***&type=2"


def test_002_SPEC_27_mask_leaves_no_part_of_overlapping_keys():
    assert masking.mask("abc-def", ["abc", "abc-def"]) == "***"


def test_002_SPEC_27_mask_ignores_missing_keys():
    assert masking.mask("そのままの文", [None, ""]) == "そのままの文"


def test_002_SPEC_24_system_clock_is_japan_time():
    p_now = clock.SystemClock().now()

    assert p_now.utcoffset() == timedelta(hours=9)


def test_002_SPEC_27_secret_and_data_files_are_ignored_by_git():
    assert isIgnored(".env")
    assert isIgnored("data/assethub.db")
    assert isIgnored("data/raw/jquants/sample.json")
    assert not isIgnored("assethub/data/item_map.toml")
    assert not isIgnored("assethub/data/cli.py")
    assert not isIgnored(".env.example")


def test_002_SPEC_27_example_file_has_names_without_values():
    p_lines = (ROOT / ".env.example").read_text(encoding="utf-8").splitlines()
    p_items = [p for p in p_lines if p.strip() and not p.startswith("#")]

    assert p_items == [f"{EDINET_NAME}=", f"{JQUANTS_NAME}="]


def test_002_SPEC_27_tests_cannot_connect_outside():
    with pytest.raises(ExternalConnectionBlocked):
        socket.getaddrinfo("example.com", 443)
    with socket.socket() as p_socket, pytest.raises(ExternalConnectionBlocked):
        p_socket.connect(("192.0.2.1", 443))


def test_002_SPEC_27_unexpected_error_is_one_line_without_key(
    fakeClock, fakeOpener, dataDir, capsys
):
    p_deps = buildDeps(fakeClock, fakeOpener, dataDir)
    p_encoded = quote(FAKE_KEY, safe="")
    fakeOpener.fail(RuntimeError(f"壊れた {FAKE_KEY}\nkey={p_encoded}"))

    p_code = cli.main(["list"], p_deps)

    assert p_code == 1
    p_captured = capsys.readouterr()
    assert p_captured.out == ""
    p_message = "予想外のエラー: RuntimeError: 壊れた *** key=***"
    assert p_captured.err.splitlines() == [p_message]
    [p_logPath] = (dataDir / "logs").iterdir()
    p_log = p_logPath.read_text(encoding="utf-8")
    assert f"エラー\tdata list\t{p_message}" in p_log
    assert FAKE_KEY not in p_log
    assert p_encoded not in p_log


def test_002_SPEC_27_error_before_keys_are_known_shows_only_its_type(
    monkeypatch, capsys
):
    def failToBuild():
        raise ValueError(f"読めません {FAKE_KEY}\n2行目")

    monkeypatch.setattr(cli, "buildDeps", failToBuild)

    p_code = entry.main(["data", "list"])

    assert p_code == 1
    assert capsys.readouterr().err.splitlines() == ["予想外のエラー: ValueError"]


def test_002_SPEC_25_fake_clock_advances_without_waiting(fakeClock):
    p_start = fakeClock.now()

    fakeClock.sleep(65)

    assert fakeClock.now() - p_start == timedelta(seconds=65)
    assert fakeClock.monotonic() == 65
    assert fakeClock.waits == [65]


# ここから命令の通し（002-T-34）。EDINET の鍵は URL に、J-Quants の鍵はヘッダーに載る。
URL_EDINET_KEY = "fake edinet/+|key=0003"
BOTH_KEYS = (URL_EDINET_KEY, FAKE_KEY)


def buildBothKeyDeps(x_clock, x_opener, x_dataDir):
    markScanned(x_dataDir, x_clock, date(2026, 12, 20))
    p_deps = buildDeps(x_clock, x_opener, x_dataDir)
    p_settings = replace(p_deps.settings, edinet_api_key=URL_EDINET_KEY)
    return replace(p_deps, settings=p_settings)


def assertNoKeys(x_dataDir, x_captured):
    """結果ファイル、ログ、画面に、鍵がそのままでも URL 用の形でも出ない。"""
    p_paths = [*x_dataDir.glob("results/*.md"), *x_dataDir.glob("logs/*.log")]
    assert p_paths
    p_texts = [path.read_text(encoding="utf-8") for path in p_paths]
    p_texts += [x_captured.out, x_captured.err]
    for key in BOTH_KEYS:
        for form in (key, quote(key), quote(key, safe=""), quote_plus(key)):
            assert not [text for text in p_texts if form in text]


def test_002_AC_14_01_successful_fetch_shows_no_keys(
    fakeClock, fakeOpener, dataDir, capsys
):
    p_deps = buildBothKeyDeps(fakeClock, fakeOpener, dataDir)
    replyList(fakeOpener, buildCompany("13010"))
    replyDocumentLists(fakeOpener, buildReport("S100JPAA", "1301"))
    replyCompany(fakeOpener, "1301", buildJapanZip())

    p_code = cli.main(["fetch", "1301"], p_deps)

    assert p_code == 0
    # 鍵は実際に使われている。
    p_urls = [request.full_url for request in fakeOpener.requests]
    assert any(quote_plus(URL_EDINET_KEY) in url for url in p_urls)
    assertNoKeys(dataDir, capsys.readouterr())


def failWithUrl(x_opener):
    """URL と両方の鍵を含む文の通信エラーを、再試行の分まで登録する。"""
    p_url = f"https://example.invalid/?Subscription-Key={quote_plus(URL_EDINET_KEY)}"
    for _ in range(4):
        x_opener.fail(URLError(OSError(f"{p_url} {URL_EDINET_KEY} {FAKE_KEY}")))


@pytest.mark.parametrize("x_failsList", [True, False])
def test_002_AC_14_02_failed_calls_show_no_keys(
    fakeClock, fakeOpener, dataDir, capsys, x_failsList
):
    p_deps = buildBothKeyDeps(fakeClock, fakeOpener, dataDir)
    saveCompanies(dataDir, fakeClock, [jquants.CompanyRow("1301", "架空水産", "水産")])
    # 一覧、書類一覧か書類、株価の順にすべて失敗する。
    failWithUrl(fakeOpener)
    if not x_failsList:
        replyDocumentLists(fakeOpener, buildReport("S100JPAA", "1301"))
    failWithUrl(fakeOpener)
    failWithUrl(fakeOpener)

    p_run = service.run_fetch(p_deps, ["1301"], False)

    assert {failure.side for failure in p_run.failures} == {"EDINET", "J-Quants"}
    p_reasons = " ".join(failure.reason for failure in p_run.failures)
    assert "fake" not in p_reasons
    # エラーの文がログに実際に出たうえで、鍵がないこと。
    [p_logPath] = (dataDir / "logs").iterdir()
    p_log = p_logPath.read_text(encoding="utf-8")
    assert all(failure.reason in p_log for failure in p_run.failures)
    assertNoKeys(dataDir, capsys.readouterr())


def test_002_AC_14_02_unexpected_error_of_an_edinet_call_shows_no_keys(
    fakeClock, fakeOpener, dataDir, capsys
):
    p_deps = buildBothKeyDeps(fakeClock, fakeOpener, dataDir)
    replyList(fakeOpener, buildCompany("13010"))
    p_url = f"https://example.invalid/?Subscription-Key={quote_plus(URL_EDINET_KEY)}"
    fakeOpener.fail(RuntimeError(f"壊れた {p_url} {URL_EDINET_KEY} {FAKE_KEY}"))

    p_code = cli.main(["fetch", "1301"], p_deps)

    assert p_code == 1
    p_captured = capsys.readouterr()
    assert "予想外のエラー: RuntimeError" in p_captured.err
    assertNoKeys(dataDir, p_captured)
