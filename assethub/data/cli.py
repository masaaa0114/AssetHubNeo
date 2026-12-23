"""`python -m assethub data ...` の書き方の確認、画面の表示、終了コード。"""

import sys
import time
from contextlib import suppress
from pathlib import Path

from assethub import config
from assethub.clock import SystemClock
from assethub.data import result, service
from assethub.integrations.http import buildOpener
from assethub.logs import DayLog
from assethub.masking import mask

# `.env`、config/、data/ はリポジトリの直下（どこから実行しても同じ場所）。
ROOT = Path(__file__).resolve().parents[2]
USAGE = (
    "使い方: python -m assethub data list\n"
    "        python -m assethub data fetch <証券コード>...\n"
    "        python -m assethub data fetch --refetch <証券コード>..."
)


def main(x_argv: list[str], x_deps: service.Deps | None = None) -> int:
    """`data` より後ろの語を受け取り、終了コードを返す。"""
    p_command, p_codes = x_argv[:1], x_argv[1:]
    # list では --refetch を取り除かないので、下で書き方の誤りになる。
    p_isRefetch = p_command == ["fetch"] and p_codes[:1] == ["--refetch"]
    if p_isRefetch:
        p_codes = p_codes[1:]
    p_isList = p_command == ["list"] and not p_codes
    p_isFetch = (
        p_command == ["fetch"]
        and bool(p_codes)
        and not any(code.startswith("-") for code in p_codes)
    )
    if not (p_isList or p_isFetch):
        # 書き方の誤りは、設定も読まず、何も呼ばず、何も作らない（002-SPEC-03）。
        print(USAGE, file=sys.stderr)
        return 2
    p_deps = buildDeps() if x_deps is None else x_deps
    try:
        if p_isList:
            p_run = service.run_list(p_deps)
        else:
            p_run = service.run_fetch(p_deps, p_codes, p_isRefetch)
        return showResult(p_run)
    except Exception as p_err:  # noqa: BLE001 予想外の例外も1行にする（plan §1.9）
        reportUnexpected(p_err, p_deps, f"data {x_argv[0]}")
        return 1


def buildDeps() -> service.Deps:
    """本物の時計、通信、待つ関数。"""
    p_settings = config.load_settings(
        ROOT / ".env", ROOT / "config" / "data.toml", ROOT / "data"
    )
    return service.Deps(
        p_settings, SystemClock(), buildOpener(), time.sleep, time.monotonic
    )


def showResult(x_run: result.RunResult) -> int:
    """足りない設定、成否の件数、結果ファイルのパスを表示する（002-SPEC-31）。"""
    for name in x_run.missingSettings:
        print(f"足りない設定：{name}")
    print(f"成功{x_run.successCount}件、失敗{x_run.failureCount}件")
    if x_run.resultError is not None:
        print(x_run.resultError, file=sys.stderr)
        return 1
    print(f"結果ファイル: {x_run.resultPath}")
    return 1 if x_run.failures else 0


def reportUnexpected(x_error: Exception, x_deps: service.Deps, x_place: str) -> None:
    """予想外の例外を、鍵を伏せた1行にして画面とログに出す（002-SPEC-27）。"""
    p_settings = x_deps.settings
    p_secrets = p_settings.secrets()
    p_text = f"予想外のエラー: {type(x_error).__name__}: {x_error}"
    # 伏せるのが先: 改行を変えた後では、鍵と一致しなくなる。
    p_message = " ".join(mask(p_text, p_secrets).splitlines())
    print(p_message, file=sys.stderr)
    # ログを書けないことが原因の場合もあるので、書けなければ画面だけにする。
    with suppress(OSError):
        p_dayLog = DayLog(p_settings.data_dir / "logs", x_deps.clock, p_secrets)
        p_dayLog.error(x_place, p_message)
