"""`python -m assethub screen` の書き方の確認と、サーバーの始めと終わり。"""

import re
import sys

from assethub.judge import cli as judge_cli
from assethub.judge import service as judge_service
from assethub.screen import server

COMMAND_LINE = "python -m assethub screen [--port <番号>]"
USAGE = f"使い方: {COMMAND_LINE}"
DEFAULT_PORT = 8765


def main(x_argv: list[str], x_deps: judge_service.Deps | None = None) -> int:
    """`screen` より後ろの語を受け取り、終了コードを返す。"""
    p_port = readPort(x_argv)
    if p_port is None:
        print(USAGE, file=sys.stderr)
        return 2
    p_deps = judge_cli.buildDeps() if x_deps is None else x_deps
    try:
        p_server = server.ScreenServer(p_deps, p_port)
    except OSError as p_err:
        print(
            f"ポート {p_port} で始められない: {type(p_err).__name__}"
            "（ほかの番号を --port で指定する）",
            file=sys.stderr,
        )
        return 1
    with p_server:
        # 案内は、待たせずに出す。
        print(f"画面: http://{server.HOST}:{p_server.server_port}/", flush=True)
        print("終わるときは Ctrl+C を押す", flush=True)
        try:
            p_server.serve_forever()
        except KeyboardInterrupt:
            print("画面を終わりました")
            if p_server.job.isRunning:
                print(
                    "データの取得は途中で止まりました。もう一度ボタンを押してください"
                )
    return 0


def readPort(x_argv: list[str]) -> int | None:
    """ポートの番号。書き方の誤りは None。"""
    if not x_argv:
        return DEFAULT_PORT
    if len(x_argv) != 2 or x_argv[0] != "--port":
        return None
    if re.fullmatch(r"[0-9]{1,5}", x_argv[1]) is None:
        return None
    p_port = int(x_argv[1])
    return p_port if 1 <= p_port <= 65535 else None
