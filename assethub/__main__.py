"""`python -m assethub` の入口。最初の語で振り分ける。"""

import sys

from assethub.data import cli, service
from assethub.evaluate import cli as evaluate_cli
from assethub.evaluate import service as evaluate_service
from assethub.judge import cli as judge_cli
from assethub.judge import service as judge_service
from assethub.screen import cli as screen_cli
from assethub.timing import cli as timing_cli

COMMANDS = {
    "data": cli,
    "evaluate": evaluate_cli,
    "judge": judge_cli,
    "timing": timing_cli,
    "screen": screen_cli,
}
USAGE = (
    f"{cli.USAGE}\n        {evaluate_cli.COMMAND_LINE}"
    f"\n        {judge_cli.COMMAND_LINE}"
    f"\n        {timing_cli.COMMAND_LINE}"
    f"\n        {screen_cli.COMMAND_LINE}"
)


def main(
    x_argv: list[str],
    x_deps: service.Deps | evaluate_service.Deps | judge_service.Deps | None = None,
) -> int:
    """終了コードを返す。"""
    p_command = COMMANDS.get(x_argv[0]) if x_argv else None
    if p_command is None:
        print(USAGE, file=sys.stderr)
        return 2
    try:
        return p_command.main(x_argv[1:], x_deps)
    except Exception as p_err:  # noqa: BLE001 予想外の例外も1行にする（plan §1.9）
        # ここに来るのは鍵を読む前の失敗で、伏せる値が分からないので種類だけ出す。
        print(f"予想外のエラー: {type(p_err).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
