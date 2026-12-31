"""`python -m assethub timing ...` の書き方の確認、画面の表示、終了コード。"""

import re
import sys
from dataclasses import replace
from decimal import Decimal

from assethub.data import service as data_service
from assethub.evaluate import service as evaluate_service
from assethub.judge import cli as judge_cli
from assethub.judge import service as judge_service
from assethub.masking import mask
from assethub.timing import fetching, judging, report, service

COMMAND_LINE = (
    "python -m assethub timing fetch <証券コード>...\n"
    "        python -m assethub timing run"
    " [--buy <証券コード>=<買値>:<短期か長期>]..."
    " [--line <証券コード>=<根拠にしたラインの価格>]... <証券コード>..."
)
USAGE = f"使い方: {COMMAND_LINE}"
PRICE_TEXT = r"([0-9A-Za-z]+)=([0-9]+(?:\.[0-9]+)?)"
PURCHASE_PATTERN = re.compile(rf"{PRICE_TEXT}(?::(短期|長期))?")
LINE_PATTERN = re.compile(PRICE_TEXT)


class UsageError(Exception):
    """書き方の誤り。文は理由。"""


def main(
    x_argv: list[str],
    x_deps: judge_service.Deps | data_service.Deps | None = None,
) -> int:
    """`timing` より後ろの語を受け取り、終了コードを返す。"""
    try:
        p_codes, p_purchases = readArguments(x_argv)
    except UsageError as p_err:
        # 書き方の誤りは、何も読まず、何も作らない（006-SPEC-01）。
        print(p_err, file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    try:
        if x_argv[0] == "fetch":
            p_fetchDeps = judge_cli.buildFetchDeps() if x_deps is None else x_deps
            return runFetch(p_fetchDeps, p_codes)
        p_deps = judge_cli.buildDeps() if x_deps is None else x_deps
        return showRun(service.runAndWrite(p_deps, p_codes, p_purchases))
    except KeyboardInterrupt:
        print(evaluate_service.INTERRUPTED, file=sys.stderr)
        return 1


def readArguments(
    x_argv: list[str],
) -> tuple[list[str], dict[str, judging.Purchase]]:
    """(証券コード, {証券コード: 買値})。"""
    if x_argv[:1] not in (["fetch"], ["run"]):
        raise UsageError("fetch か run を指定してください")
    p_codes = []
    p_buys = {}
    p_lines = {}
    p_rest = iter(x_argv[1:])
    for word in p_rest:
        if word in ("--buy", "--line") and x_argv[0] == "run":
            p_found = p_buys if word == "--buy" else p_lines
            p_read = readPurchase if word == "--buy" else readLine
            p_code, p_value = p_read(next(p_rest, ""))
            if p_code in p_found:
                raise UsageError(f"同じ会社の {word} が2回ある: {p_code}")
            p_found[p_code] = p_value
        elif word.startswith("-"):
            raise UsageError(f"知らない指定: {word}")
        else:
            p_codes.append(word)
    if not p_codes:
        raise UsageError("証券コードを指定してください")
    p_given = list(dict.fromkeys([*p_buys, *p_lines]))
    p_unknown = [code for code in p_given if code not in p_codes]
    if p_unknown:
        raise UsageError(
            f"買値かラインの会社が証券コードの指定にない: {'、'.join(p_unknown)}"
        )
    return p_codes, {
        code: replace(p_buys.get(code, judging.Purchase()), line=p_lines.get(code))
        for code in p_given
    }


def readPurchase(x_text: str) -> tuple[str, judging.Purchase]:
    """買値。短期か長期がなければ、結果に足りないと出す。"""
    p_match = PURCHASE_PATTERN.fullmatch(x_text)
    if p_match is None or not Decimal(p_match[2]):
        raise UsageError(f"買値の書き方が違う: {x_text}（例: --buy 5803=1200:短期）")
    return p_match[1], judging.Purchase(Decimal(p_match[2]), p_match[3])


def readLine(x_text: str) -> tuple[str, Decimal]:
    """根拠にしたラインの価格。"""
    p_match = LINE_PATTERN.fullmatch(x_text)
    if p_match is None or not Decimal(p_match[2]):
        raise UsageError(f"ラインの書き方が違う: {x_text}（例: --line 5803=1150）")
    return p_match[1], Decimal(p_match[2])


def runFetch(x_deps: data_service.Deps, x_codes: list[str]) -> int:
    p_run = fetching.runFetch(x_deps, x_codes)
    p_lines = [fetching.describeCounts(p_run)]
    for company in p_run.companies:
        p_lines += [f"失敗: {company.code} {each}" for each in company.failures]
        p_lines += [
            f"{company.code} {label}：{text}"
            for label, text in company.results
            if text == judging.OUT_OF_PLAN
        ]
    if p_run.path is not None:
        p_lines.append(f"結果ファイル: {p_run.path}")
    print(mask("\n".join(p_lines), x_deps.settings.secrets()))
    if p_run.writeError is not None:
        print(f"結果を書けない: {p_run.writeError}", file=sys.stderr)
        return 1
    return 1 if p_run.countFailed() else 0


def showRun(x_run: service.TimingRun) -> int:
    """成否の件数、会社ごとの2つの判定、結果のフォルダを出す。"""
    p_failed = x_run.listFailed()
    print(f"成功{len(x_run.companies) - len(p_failed)}件、失敗{len(p_failed)}件")
    for company in x_run.companies:
        if company.timing is None:
            print(f"失敗: {company.code} {'、'.join(company.failureReasons)}")
        else:
            print(
                f"{company.code} {company.judged.name}："
                f"会社の質と価格 {report.describeQuality(company)}、"
                f"今が買い時か {company.timing.result}"
            )
    if x_run.folder is not None:
        print(f"結果のフォルダ: {x_run.folder}")
    p_problems = report.listProblems(x_run)
    for problem in p_problems:
        print(problem, file=sys.stderr)
    if x_run.writeError is not None:
        print(f"結果を書けない: {x_run.writeError}", file=sys.stderr)
        return 1
    return 1 if p_failed or p_problems else 0
