"""`python -m assethub` の入口。最初の語で振り分ける。"""

import sys

from assethub.data import cli, service


def main(x_argv: list[str], x_deps: service.Deps | None = None) -> int:
    """終了コードを返す。"""
    if x_argv[:1] != ["data"]:
        print(cli.USAGE, file=sys.stderr)
        return 2
    try:
        return cli.main(x_argv[1:], x_deps)
    except Exception as p_err:  # noqa: BLE001 予想外の例外も1行にする（plan §1.9）
        # ここに来るのは鍵を読む前の失敗で、伏せる値が分からないので種類だけ出す。
        print(f"予想外のエラー: {type(p_err).__name__}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
