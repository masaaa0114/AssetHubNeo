"""結果ファイル（Markdown の表）。実行ごとに新しく作る（002-SPEC-31）。"""

from collections.abc import Sequence
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from assethub.data import store
from assethub.data.raw_files import TIME_FORMAT
from assethub.masking import mask

LIST_TARGET = "企業の一覧"
COMMAND_LABELS = {"list": "一覧", "fetch": "取得", "refetch": "取り直し"}
PRICE_LABELS = dict(
    zip(store.PRICE_ITEMS, ("終値", "調整後終値", "調整の係数"), strict=True)
)


@dataclass(frozen=True)
class Failure:
    # 企業の一覧（LIST_TARGET）か証券コード。
    target: str
    reason: str
    # EDINET、J-Quants、保存。どれでもない失敗（一覧にない、など）は None。
    side: str | None = None


@dataclass(frozen=True)
class CompanyResult:
    code: str
    succeeded: bool
    # 保存されている株価の全件。
    prices: Sequence[store.Price]


@dataclass(frozen=True)
class RunResult:
    startedAt: datetime
    # COMMAND_LABELS のキー。結果ファイルの名前にも使う。
    command: str
    codes: Sequence[str]
    companies: Sequence[CompanyResult]
    failures: Sequence[Failure]
    missingSettings: Sequence[str]
    # 結果ファイルを書いた後に、どちらかを入れる。
    resultPath: Path | None = None
    resultError: str | None = None

    @property
    def successCount(self) -> int:
        """画面とログに出す成功の件数。一覧の取得は全体で1件、ほかは企業ごと。"""
        if self.command == "list":
            return 0 if self.failures else 1
        return sum(company.succeeded for company in self.companies)


def writeResult(
    x_result: RunResult, x_dataDir: Path, x_secrets: Sequence[str | None]
) -> Path:
    """鍵を伏せた結果ファイルを新しく作り、そのパスを返す。"""
    p_text = buildText(x_result, x_secrets)
    p_folder = x_dataDir / "results"
    p_folder.mkdir(parents=True, exist_ok=True)
    p_stem = f"{x_result.startedAt.strftime(TIME_FORMAT)}_{x_result.command}"
    p_path = p_folder / f"{p_stem}.md"
    p_number = 1
    while True:
        try:
            # "x": 同じ名前があれば、上書きせずに例外にする。
            with p_path.open("x", encoding="utf-8") as p_file:
                p_file.write(p_text)
            return p_path
        except FileExistsError:
            p_number += 1
            p_path = p_folder / f"{p_stem}_{p_number}.md"


def buildText(x_result: RunResult, x_secrets: Sequence[str | None]) -> str:
    p_listReasons = [
        failure.reason for failure in x_result.failures if failure.target == LIST_TARGET
    ]
    p_runRow = (
        x_result.startedAt.isoformat(timespec="seconds"),
        COMMAND_LABELS[x_result.command],
        " ".join(x_result.codes) or None,
    )
    p_listRow = (
        "失敗" if p_listReasons else "成功",
        " / ".join(p_listReasons) or None,
    )
    p_sections = (
        ("実行", ("実行日時", "命令の種類", "指定した証券コード"), [p_runRow]),
        ("一覧の取得", ("成否", "理由"), [p_listRow]),
        (
            "企業ごと",
            ("証券コード", "成否", "株価の最新の取引日"),
            [companyRow(company) for company in x_result.companies],
        ),
        (
            "失敗",
            ("対象", "失敗した側", "理由"),
            [
                (failure.target, failure.side, failure.reason)
                for failure in x_result.failures
            ],
        ),
        (
            "データ不足・要確認",
            ("証券コード", "決算期または取引日", "項目", "状態", "理由"),
            missingPriceRows(x_result.companies),
        ),
        (
            "足りない設定",
            ("項目の名前",),
            [(name,) for name in x_result.missingSettings],
        ),
    )
    p_lines = ["# 実行の結果"]
    for title, header, rows in p_sections:
        p_lines.extend(("", f"## {title}", ""))
        if not rows:
            p_lines.append("なし")
            continue
        p_lines.append(tableLine(header, x_secrets))
        p_lines.append(tableLine(["---"] * len(header), x_secrets))
        p_lines.extend(tableLine(row, x_secrets) for row in rows)
    return "\n".join(p_lines) + "\n"


def companyRow(x_company: CompanyResult) -> tuple[str, str, str]:
    p_latest = max((price.trade_date for price in x_company.prices), default=None)
    return (
        x_company.code,
        "成功" if x_company.succeeded else "失敗",
        "保存なし" if p_latest is None else p_latest.isoformat(),
    )


def missingPriceRows(x_companies: Sequence[CompanyResult]) -> list[tuple[str, ...]]:
    """値がない株価を、1項目1行にする。"""
    p_rows = []
    for company in x_companies:
        for price in company.prices:
            for item, label in PRICE_LABELS.items():
                p_status = getattr(price, f"{item}_status")
                if p_status == store.HAS_VALUE:
                    continue
                p_rows.append(
                    (
                        company.code,
                        price.trade_date.isoformat(),
                        label,
                        p_status,
                        getattr(price, f"{item}_reason"),
                    )
                )
    return p_rows


def tableLine(x_cells: Sequence[str | None], x_secrets: Sequence[str | None]) -> str:
    """表の1行。None は「-」。"""
    p_texts = []
    for cell in x_cells:
        # 伏せるのが先: 改行や | を変えた後では、鍵と一致しなくなる。
        p_masked = mask("-" if cell is None else cell, x_secrets)
        p_texts.append(" ".join(p_masked.splitlines()).replace("|", r"\|"))
    return f"| {' | '.join(p_texts)} |"
