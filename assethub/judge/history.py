"""verdicts.json の読み書きと、前の実行との比較（005-SPEC-30）。"""

import json
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from assethub.evaluate import output
from assethub.judge import verdict

VERDICTS_FILE = "verdicts.json"
NO_PREVIOUS = "比べる前の結果がない"
UNCHANGED = "区分が変わった会社なし"
KINDS = (verdict.TARGET, verdict.WAITING, verdict.REJECTED, verdict.UNDETERMINABLE)
# 実行のフォルダの名前。同じ日時の2つ目からは、末尾に番号が付く。
FOLDER_PATTERN = re.compile(r"(.*_\d{6})(?:-(\d+))?")


@dataclass(frozen=True)
class VerdictChange:
    code: str
    before: str
    after: str
    beforeStartedAt: datetime
    afterStartedAt: datetime
    # {ルールのファイル名: 版}。
    beforeRules: dict[str, str | None]
    afterRules: dict[str, str | None]


@dataclass(frozen=True)
class HistoryResult:
    changes: tuple[VerdictChange, ...]
    # 前の結果がない会社の証券コード。
    newCodes: tuple[str, ...]
    # {証券コード: 比べない理由}。
    skipped: dict[str, str]
    # {フォルダ名: 理由}。
    unreadable: dict[str, str]
    # NO_PREVIOUS か UNCHANGED。どちらでもなければ None。
    notice: str | None


@dataclass(frozen=True)
class PreviousVerdict:
    kind: str
    startedAt: datetime
    rules: dict[str, str | None]


def buildVerdictsFile(x_startedAt, x_versions, x_companies):
    """区分を出していない会社は入れない。"""
    p_verdicts = {
        each.code: verdict.kindOf(each)
        for each in x_companies
        if verdict.kindOf(each) is not None
    }
    p_content = {
        "started_at": x_startedAt.isoformat(timespec="seconds"),
        "rules": x_versions,
        "verdicts": p_verdicts,
    }
    return json.dumps(p_content, ensure_ascii=False, indent=2) + "\n"


def compareWithPrevious(x_runsDir, x_startedAt, x_versions, x_companies):
    """会社ごとに、区分が残る最も新しい前の実行と比べる。前の結果は読むだけ。"""
    p_codes = {each.code for each in x_companies}
    p_previous, p_unreadable = findPrevious(x_runsDir, p_codes)
    p_changes = []
    p_newCodes = []
    p_skipped = {}
    p_comparedCount = 0
    for company in x_companies:
        p_kind = verdict.kindOf(company)
        if p_kind is None:
            p_skipped[company.code] = describeSkipped(company)
            continue
        p_before = p_previous.get(company.code)
        if p_before is None:
            p_newCodes.append(company.code)
            continue
        p_comparedCount += 1
        if p_before.kind != p_kind:
            p_changes.append(
                VerdictChange(
                    company.code,
                    p_before.kind,
                    p_kind,
                    p_before.startedAt,
                    x_startedAt,
                    p_before.rules,
                    x_versions,
                )
            )
    p_notice = None
    if not p_previous:
        p_notice = NO_PREVIOUS
    elif p_comparedCount and not p_changes:
        p_notice = UNCHANGED
    return HistoryResult(
        tuple(p_changes), tuple(p_newCodes), p_skipped, p_unreadable, p_notice
    )


def describeSkipped(x_company):
    """今回の区分がない理由。"""
    if x_company.verdict is None:
        return "、".join(x_company.failureReasons)
    return x_company.verdict.reason


def findPrevious(x_runsDir, x_codes):
    """({証券コード: PreviousVerdict}, {読めないフォルダ名: 理由})。

    新しい実行から読み、全部の会社が見つかったら、それより前は読まない。
    """
    p_previous = {}
    p_unreadable = {}
    for folder in listRuns(x_runsDir):
        p_missing = x_codes - p_previous.keys()
        if not p_missing:
            break
        try:
            p_startedAt, p_rules, p_verdicts = readVerdictsFile(folder / VERDICTS_FILE)
        except UnreadableVerdicts as p_err:
            p_unreadable[folder.name] = str(p_err)
            continue
        for code in p_missing & p_verdicts.keys():
            p_previous[code] = PreviousVerdict(p_verdicts[code], p_startedAt, p_rules)
    return p_previous, p_unreadable


def listRuns(x_runsDir: Path):
    """実行のフォルダ。新しい順。書きかけの一時フォルダは除く。"""
    if not x_runsDir.is_dir():
        return []
    p_folders = [
        path
        for path in x_runsDir.iterdir()
        if path.is_dir() and not path.name.startswith(output.TEMP_PREFIX)
    ]
    return sorted(p_folders, key=orderOf, reverse=True)


def orderOf(x_folder: Path):
    """(実行日時の名前, 番号)。番号は数として比べる。"""
    p_match = FOLDER_PATTERN.fullmatch(x_folder.name)
    if p_match is None:
        return x_folder.name, 1
    return p_match[1], int(p_match[2] or 1)


class UnreadableVerdicts(Exception):
    """verdicts.json を読めない理由。"""


def readVerdictsFile(x_path: Path):
    """(実行日時, ルールの版, {証券コード: 区分})。"""
    try:
        p_content = json.loads(x_path.read_text(encoding="utf-8"))
    except FileNotFoundError as p_err:
        raise UnreadableVerdicts(f"{VERDICTS_FILE} がない") from p_err
    except OSError as p_err:
        p_reason = f"{VERDICTS_FILE} を開けない（{type(p_err).__name__}）"
        raise UnreadableVerdicts(p_reason) from p_err
    # 文字コードの誤りと JSON の誤りは、どちらも ValueError。
    except ValueError as p_err:
        raise UnreadableVerdicts(f"{VERDICTS_FILE} を JSON として読めない") from p_err
    p_badShape = UnreadableVerdicts(f"{VERDICTS_FILE} の形が違う")
    try:
        p_startedAt = datetime.fromisoformat(p_content["started_at"])
        p_rules = p_content["rules"]
        p_verdicts = p_content["verdicts"]
    except (KeyError, TypeError, ValueError) as p_err:
        raise p_badShape from p_err
    if not isinstance(p_rules, dict) or not isinstance(p_verdicts, dict):
        raise p_badShape
    if any(kind not in KINDS for kind in p_verdicts.values()):
        raise p_badShape
    return p_startedAt, p_rules, p_verdicts
