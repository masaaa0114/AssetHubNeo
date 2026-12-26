"""`python -m assethub evaluate ...` の書き方の確認、画面の表示、終了コード。"""

import sys
from pathlib import Path

from assethub.clock import SystemClock
from assethub.evaluate import run, service

# context/ と data/ はリポジトリの直下（どこから実行しても同じ場所）。
ROOT = Path(__file__).resolve().parents[2]
COMMAND_LINE = "python -m assethub evaluate <証券コード>..."
USAGE = f"使い方: {COMMAND_LINE}"


def main(x_argv: list[str], x_deps: service.Deps | None = None) -> int:
    """`evaluate` より後ろの語を受け取り、終了コードを返す。"""
    if not x_argv or any(code.startswith("-") for code in x_argv):
        # 書き方の誤りは、何も読まず、何も作らない（004-SPEC-01）。
        print(USAGE, file=sys.stderr)
        return 2
    p_deps = buildDeps() if x_deps is None else x_deps
    try:
        p_run = service.runEvaluate(p_deps, x_argv)
    except KeyboardInterrupt:
        # 書きかけの一時フォルダは、書く側が消している（004-SPEC-37）。
        print(service.INTERRUPTED, file=sys.stderr)
        return 1
    return showResult(p_run)


def buildDeps() -> service.Deps:
    """本物の時計と場所。設定と `.env` は読まない。"""
    return service.Deps(ROOT / "data", ROOT / "context", SystemClock())


def showResult(x_run: run.EvaluateRun) -> int:
    """成否の件数、失敗の会社と理由、結果のフォルダを表示する（004-SPEC-02、29）。"""
    print(f"成功{len(x_run.evaluations)}件、失敗{len(x_run.failures)}件")
    p_order = x_run.codes.index
    for failure in sorted(x_run.failures, key=lambda x_each: p_order(x_each.code)):
        print(f"失敗: {failure.code} {'、'.join(failure.reasons)}")
    # 保存データを開けないとき、結果を書けないときは、フォルダがない。
    if x_run.folder is not None:
        print(f"結果のフォルダ: {x_run.folder}")
    if x_run.writeError is not None:
        print(f"結果を書けない: {x_run.writeError}", file=sys.stderr)
        return 1
    return 1 if x_run.failures or x_run.rules.problems else 0
