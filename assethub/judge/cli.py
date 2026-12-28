"""`python -m assethub judge ...` の書き方の確認、画面の表示、終了コード。"""

import sqlite3
import sys
import time
from collections.abc import Callable
from contextlib import closing
from pathlib import Path

from assethub import config, db
from assethub.clock import SystemClock
from assethub.data import service as data_service
from assethub.data import store
from assethub.evaluate import service as evaluate_service
from assethub.integrations.http import buildOpener
from assethub.judge import (
    drafting,
    fetching,
    qualitative,
    sectors,
    service,
    summary_report,
)
from assethub.masking import mask

# `.env`、config/、context/、data/ はリポジトリの直下
# （どこから実行しても同じ場所）。
ROOT = Path(__file__).resolve().parents[2]
COMMAND_LINE = (
    "python -m assethub judge list <業種名>\n"
    "        python -m assethub judge fetch <証券コード>...\n"
    "        python -m assethub judge draft <証券コード>...\n"
    "        python -m assethub judge save-draft <証券コード>\n"
    "        python -m assethub judge confirm <証券コード>\n"
    "        python -m assethub judge run <証券コード>..."
)
USAGE = f"使い方: {COMMAND_LINE}"
NOT_SAVED = (
    "企業の一覧が保存されていない。先に次の命令を実行してください: "
    "python -m assethub data list"
)
# 証券コードを1つ以上指定する命令。
MANY_CODE_COMMANDS = ("fetch", "draft", "run")
# 定性評価ファイルを書く命令の、名前と言葉、実行する関数。
QUALITATIVE_COMMANDS = {
    command.name: (command, function)
    for command, function in (
        (service.SAVE_DRAFT, service.runSaveDraft),
        (service.CONFIRM, service.runConfirm),
    )
}


def main(
    x_argv: list[str], x_deps: service.Deps | data_service.Deps | None = None
) -> int:
    """`judge` より後ろの語を受け取り、終了コードを返す。

    どの命令でも、中断は知らせて終了コード1にする（005-SPEC-31 の補足）。
    """
    try:
        return runCommand(x_argv, x_deps)
    except KeyboardInterrupt:
        # ログと書きかけの後始末は、書く側が済ませている。
        print(evaluate_service.INTERRUPTED, file=sys.stderr)
        return 1


def runCommand(
    x_argv: list[str], x_deps: service.Deps | data_service.Deps | None
) -> int:
    """書き方を確かめて、命令を実行する。

    鍵と通信を持つ部品（data_service.Deps）を使うのは `fetch` だけ。
    """
    p_error = findUsageError(x_argv)
    if p_error is not None:
        # 書き方の誤りは、何も読まず、何も作らない（005-SPEC-02）。
        print(p_error, file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    if x_argv[0] == "fetch":
        p_fetchDeps = buildFetchDeps() if x_deps is None else x_deps
        return runFetch(p_fetchDeps, x_argv[1:])
    p_deps = buildDeps() if x_deps is None else x_deps
    if x_argv[0] == "draft":
        return runDraft(p_deps, x_argv[1:])
    if x_argv[0] == "run":
        return runAnalysis(p_deps, x_argv[1:])
    if x_argv[0] in QUALITATIVE_COMMANDS:
        return runQualitative(p_deps, x_argv[1], *QUALITATIVE_COMMANDS[x_argv[0]])
    return runList(p_deps, sectors.findSector(x_argv[1]))


def findUsageError(x_argv: list[str]) -> str | None:
    """書き方の誤りの理由。誤りがなければ None。"""
    if not x_argv:
        return "命令の語がない"
    if x_argv[0] not in ("list", *MANY_CODE_COMMANDS, *QUALITATIVE_COMMANDS):
        return f"知らない命令の語: {x_argv[0]}"
    p_args = x_argv[1:]
    if any(p_arg.startswith("-") for p_arg in p_args):
        return "- で始まる指定はない"
    if x_argv[0] in MANY_CODE_COMMANDS:
        return None if p_args else "証券コードを指定してください"
    if x_argv[0] in QUALITATIVE_COMMANDS:
        return None if len(p_args) == 1 else "証券コードを1つ指定してください"
    if len(p_args) != 1:
        return "業種名を1つ指定してください"
    if sectors.findSector(p_args[0]) is None:
        return f"33業種にない名前: {p_args[0]}"
    return None


def buildDeps() -> service.Deps:
    """本物の時計と場所。設定と `.env` は読まない。"""
    return service.Deps(ROOT / "data", ROOT / "context", SystemClock())


def buildFetchDeps() -> data_service.Deps:
    """本物の時計、通信、待つ関数と、`.env` の鍵。"""
    p_settings = config.load_settings(
        ROOT / ".env", ROOT / "config" / "data.toml", ROOT / "data"
    )
    return data_service.Deps(
        p_settings, SystemClock(), buildOpener(), time.sleep, time.monotonic
    )


def runFetch(x_deps: data_service.Deps, x_codes: list[str]) -> int:
    """材料を取得し、会社ごとの使った年度、成否、結果のファイルを出す。"""
    p_run = fetching.runFetch(x_deps, x_codes)
    p_lines = [
        f"{company.code}: 使った決算期 {fetching.describePeriods(company) or 'なし'}"
        for company in p_run.companies
    ]
    p_lines.append(fetching.describeCounts(p_run.companies))
    p_lines += [
        f"失敗: {company.code} {fetching.describeFailure(failure)}"
        for company in p_run.companies
        for failure in company.failures
    ]
    if p_run.path is not None:
        p_lines.append(f"結果ファイル: {p_run.path}")
    print(mask("\n".join(p_lines), x_deps.settings.secrets()))
    if p_run.writeError is not None:
        print(f"結果を書けない: {p_run.writeError}", file=sys.stderr)
        return 1
    return 1 if any(company.failures for company in p_run.companies) else 0


def runDraft(x_deps: service.Deps, x_codes: list[str]) -> int:
    """下書きの準備をして、作ったファイルのパスと、失敗の理由を出す。"""
    # 同じコードは1社に数える。
    p_codes = list(dict.fromkeys(x_codes))
    if len(p_codes) > drafting.MAX_COMPANIES:
        print(
            f"下書きは1回{drafting.MAX_COMPANIES}社まで。指定は{len(p_codes)}社",
            file=sys.stderr,
        )
        return 2
    p_run = drafting.prepareDrafts(x_deps, p_codes)
    for path in p_run.paths:
        print(f"作業ファイル: {path}")
    for problem in p_run.problems:
        print(problem, file=sys.stderr)
    return 1 if p_run.problems else 0


def runAnalysis(x_deps: service.Deps, x_codes: list[str]) -> int:
    """分析して、成否の件数、失敗の会社と理由、結果のフォルダを出す。

    ルールと定性評価ファイルの読み取りの問題は、標準エラーに1件1行で出す。
    """
    p_run = service.analyzeAndWrite(x_deps, x_codes)
    p_failed = p_run.listFailed()
    print(f"成功{len(p_run.companies) - len(p_failed)}件、失敗{len(p_failed)}件")
    for company in p_failed:
        print(f"失敗: {company.code} {'、'.join(company.failureReasons)}")
    for company in p_failed:
        if company.fetchCommand():
            print(f"取得の命令: {company.fetchCommand()}")
    if p_run.folder is not None:
        print(f"結果のフォルダ: {p_run.folder}")
    p_problems = summary_report.listReadingProblems(p_run)
    for problem in p_problems:
        print(problem, file=sys.stderr)
    if p_run.writeError is not None:
        print(f"結果を書けない: {p_run.writeError}", file=sys.stderr)
        return 1
    return 1 if p_failed or p_problems else 0


def runQualitative(
    x_deps: service.Deps,
    x_code: str,
    x_command: service.QualitativeCommand,
    x_function: Callable[[service.Deps, str], tuple[qualitative.FieldProblem, ...]],
) -> int:
    """保存か確定をして、結果を出す。失敗は、ファイル名、欄の名前、理由。"""
    p_problems = x_function(x_deps, x_code)
    for problem in p_problems:
        print(service.describeProblem(x_code, x_command, problem), file=sys.stderr)
    if p_problems:
        return 1
    p_path = qualitative.getQualitativePath(x_deps.dataDir, x_code)
    print(f"{x_command.done}をしました: {p_path}")
    return 0


def runList(x_deps: service.Deps, x_sector: str) -> int:
    """業種の会社の一覧をファイルに書き、パスと社数を出す（005-SPEC-01）。"""
    p_companies = loadSectorCompanies(x_deps.dataDir / "assethub.db", x_sector)
    if p_companies is None:
        print(NOT_SAVED, file=sys.stderr)
        return 1
    p_document = sectors.buildListDocument(x_sector, p_companies)
    try:
        p_path = service.writeNewFile(
            x_deps.dataDir / "judge" / "lists",
            x_deps.clock.now(),
            x_sector,
            p_document,
        )
    except OSError as p_err:
        print(f"結果を書けない: {type(p_err).__name__}: {p_err}", file=sys.stderr)
        return 1
    if not p_companies:
        print("該当する会社なし")
    print(f"社数: {len(p_companies)}社")
    print(f"一覧のファイル: {p_path}")
    return 0


def loadSectorCompanies(
    x_dbPath: Path, x_sector: str
) -> tuple[sectors.SectorCompany, ...] | None:
    """業種の会社。企業の一覧が保存されていなければ None。"""
    try:
        with closing(db.connectReadOnly(x_dbPath)) as p_conn:
            if not store.load_companies(p_conn):
                return None
            return sectors.listSectorCompanies(p_conn, x_sector)
    except sqlite3.Error:
        return None
