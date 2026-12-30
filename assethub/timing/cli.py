"""`python -m assethub timing ...` の書き方の確認、画面の表示、終了コード。"""

import re
import sys
from dataclasses import dataclass, replace
from decimal import Decimal
from pathlib import Path

from assethub.clock import SystemClock
from assethub.timing import service
from assethub.timing.guides import TERMS, Position

# context/ と data/ はリポジトリの直下（どこから実行しても同じ場所）。
ROOT = Path(__file__).resolve().parents[2]
COMMAND_LINE = (
    "python -m assethub timing <証券コード>... [--buy <証券コード>=<買値>] "
    "[--term <証券コード>=短期か長期] [--line <証券コード>=<根拠のラインの価格>]"
)
USAGE = f"使い方: {COMMAND_LINE}"
# 指定と、Position の項目。
OPTIONS = {"--buy": "buyPrice", "--term": "term", "--line": "linePrice"}
PRICE_PATTERN = re.compile(r"[0-9]+(\.[0-9]+)?")


class UsageError(Exception):
    """命令の書き方の誤り。"""


@dataclass(frozen=True)
class Command:
    codes: list[str]
    positions: dict[str, Position]


def main(x_argv: list[str], x_deps: service.Deps | None = None) -> int:
    """`timing` より後ろの語を受け取り、終了コードを返す。"""
    try:
        p_command = parseArguments(x_argv)
    except UsageError as p_err:
        # 書き方の誤りは、何も読まず、何も作らない（006-SPEC-05）。
        print(p_err, file=sys.stderr)
        print(USAGE, file=sys.stderr)
        return 2
    p_deps = buildDeps() if x_deps is None else x_deps
    service.runTiming(p_deps, p_command.codes, p_command.positions)
    return 0


def buildDeps() -> service.Deps:
    """本物の時計と場所。設定と `.env` は読まない。"""
    return service.Deps(ROOT / "data", ROOT / "context", SystemClock())


def parseArguments(x_argv: list[str]) -> Command:
    p_codes = []
    # (指定, その値)。
    p_options = []
    p_words = iter(x_argv)
    for word in p_words:
        if word in OPTIONS:
            p_value = next(p_words, None)
            if p_value is None:
                raise UsageError(f"{word} の値がない")
            p_options.append((word, p_value))
        elif word.startswith("-"):
            raise UsageError(f"知らない指定: {word}")
        elif "=" in word:
            raise UsageError(
                "「コード=値」の形は、--buy、--term、--line のどれかの後に書く"
            )
        else:
            p_codes.append(word)
    if not p_codes:
        raise UsageError("証券コードを指定してください")
    p_positions = {}
    for option, text in p_options:
        p_code, p_separator, p_value = text.partition("=")
        if not p_separator:
            raise UsageError(f"{option} の値が「コード=値」の形でない")
        if p_code not in p_codes:
            raise UsageError(
                f"{option} の証券コードを判定の対象に指定していない: {p_code}"
            )
        p_position = p_positions.get(p_code, Position())
        p_field = OPTIONS[option]
        if getattr(p_position, p_field) is not None:
            raise UsageError(f"{option} を同じ会社に2回指定している: {p_code}")
        p_positions[p_code] = replace(
            p_position, **{p_field: readValue(option, p_value)}
        )
    return Command(p_codes, p_positions)


def readValue(x_option: str, x_text: str) -> Decimal | str:
    if x_option == "--term":
        if x_text not in TERMS:
            raise UsageError(f"{x_option} は「{'」か「'.join(TERMS)}」で書く")
        return x_text
    if not PRICE_PATTERN.fullmatch(x_text) or Decimal(x_text) == 0:
        raise UsageError(f"{x_option} の価格は0より大きい10進の数で書く")
    return Decimal(x_text)
