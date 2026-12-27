"""`judge` の命令が使う場所と時計、結果のファイルの書き方、保存と確定のログ。

鍵も通信も持たないので、`.env` も設定も読まない。
"""

from collections.abc import Callable
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from assethub.clock import Clock
from assethub.evaluate import service as evaluate_service
from assethub.judge import qualitative
from assethub.logs import DayLog

FILE_TIME_FORMAT = "%Y-%m-%d_%H%M%S"


@dataclass(frozen=True)
class Deps:
    dataDir: Path
    contextDir: Path
    clock: Clock


@dataclass(frozen=True)
class QualitativeCommand:
    """定性評価ファイルを書く命令の、名前と言葉。"""

    name: str
    done: str
    # 検査するファイルの名前の、証券コードより後ろ。
    fileSuffix: str


SAVE_DRAFT = QualitativeCommand("save-draft", "下書きの保存", qualitative.DRAFT_SUFFIX)
CONFIRM = QualitativeCommand("confirm", "確定", ".yaml")


def runSaveDraft(x_deps: Deps, x_code: str) -> tuple[qualitative.FieldProblem, ...]:
    """下書きを保存し、ログを残す。空なら成功。"""
    return runLogged(x_deps, x_code, SAVE_DRAFT, qualitative.saveDraft)


def runConfirm(x_deps: Deps, x_code: str) -> tuple[qualitative.FieldProblem, ...]:
    """確定し、ログを残す。空なら成功。"""
    return runLogged(x_deps, x_code, CONFIRM, qualitative.confirm)


def runLogged(
    x_deps: Deps,
    x_code: str,
    x_command: QualitativeCommand,
    x_function: Callable[[Deps, str], tuple[qualitative.FieldProblem, ...]],
) -> tuple[qualitative.FieldProblem, ...]:
    """古いログを消し、始め、終わり、成功か失敗の理由を残す（005-SPEC-31）。"""
    # 鍵を持たないので、伏せる値はない。
    p_log = evaluate_service.SafeLog(DayLog(x_deps.dataDir / "logs", x_deps.clock, ()))
    p_place = f"judge {x_command.name}"
    p_log.deleteOld()
    p_log.info(p_place, f"始め: 指定 {x_code}")
    try:
        p_problems = x_function(x_deps, x_code)
    except Exception as p_err:
        p_log.error(x_code, evaluate_service.describeUnexpected(p_err))
        raise
    for problem in p_problems:
        p_log.error(x_code, describeProblem(x_code, x_command, problem))
    if not p_problems:
        p_log.info(x_code, f"{x_command.done} 成功")
    p_failedCount = int(bool(p_problems))
    p_log.info(p_place, f"終わり: 成功{1 - p_failedCount}件、失敗{p_failedCount}件")
    return p_problems


def describeProblem(
    x_code: str,
    x_command: QualitativeCommand,
    x_problem: qualitative.FieldProblem,
) -> str:
    """ファイル名、欄の名前、理由。

    ファイルの失敗は name がファイル名なので、欄の失敗にだけファイル名を添える。
    """
    p_text = f"{x_problem.name}: {x_problem.reason}"
    if x_problem.name.split("[")[0] in qualitative.FIELDS:
        return f"{x_code}{x_command.fileSuffix} {p_text}"
    return p_text


def writeNewFile(x_dir: Path, x_startedAt: datetime, x_label: str, x_text: str) -> Path:
    """実行日時の名前の新しいファイルに書く。前のファイルは上書きしない。"""
    x_dir.mkdir(parents=True, exist_ok=True)
    p_name = f"{x_startedAt.strftime(FILE_TIME_FORMAT)}-{x_label}"
    p_path = x_dir / f"{p_name}.md"
    p_number = 1
    while p_path.exists():
        p_number += 1
        p_path = x_dir / f"{p_name}-{p_number}.md"
    p_path.write_text(x_text, encoding="utf-8")
    return p_path
