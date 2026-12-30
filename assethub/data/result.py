"""結果ファイル（Markdown の表）。実行ごとに新しく作る（002-SPEC-31）。"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field
from datetime import date, datetime
from pathlib import Path

from assethub.data import disclosure_store, documents, store
from assethub.data.items import ITEMS
from assethub.data.raw_files import TIME_FORMAT
from assethub.masking import mask

LIST_TARGET = "企業の一覧"
COMMAND_LABELS = {"list": "一覧", "fetch": "取得", "refetch": "取り直し"}
PRICE_LABELS = dict(
    zip(store.PRICE_ITEMS, ("終値", "調整後終値", "調整の係数"), strict=True)
)
# 保存されている年度や株価がないときの表示。
NOT_SAVED = "保存なし"
OUT_OF_PLAN_TEXT = f"{store.MISSING}（{disclosure_store.OUT_OF_PLAN}）"
# J-Quants に、貸株注意喚起を取る口がない（006-SPEC-03）。
NO_LENDING_SOURCE_TEXT = f"{store.MISSING}（取得元がない）"
# 「取り直しで変わった項目」の章の列。
CHANGE_HEADER = ("証券コード", "決算期", "項目", "変更前", "変更後", "書類 ID", "対象")


@dataclass(frozen=True)
class Failure:
    # 企業の一覧（LIST_TARGET）か証券コード。
    target: str
    reason: str
    # EDINET、J-Quants、保存。どれでもない失敗（一覧にない、など）は None。
    side: str | None = None
    # 失敗した年度の決算期。分からないとき、年度の失敗でないときは None。
    period_end: date | None = None


@dataclass(frozen=True)
class CompanyResult:
    code: str
    succeeded: bool
    # 保存されている株価の全件。
    prices: Sequence[store.Price]
    # 保存されている財務の全件。決算期の新しい順。
    years: Sequence[store.FinYear] = ()
    # 書類の注意。成否には影響しない。
    notices: Sequence[documents.Notice] = ()
    # 保存されている内容を読み出せなかった。年度と株価は「保存なし」にしない。
    isUnreadable: bool = False
    # 保存されている決算と予想の公表の件数、信用残高の最新の時点、取得の状態。
    statementCount: int = 0
    latestMarginDate: date | None = None
    fetchStates: Mapping[str, disclosure_store.FetchState] = field(default_factory=dict)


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
    # 保存で値か状態が変わった項目。結果ファイルには取り直しのときだけ出す。
    changes: Sequence[store.ItemChange] = ()

    @property
    def successCount(self) -> int:
        """画面とログに出す成功の件数。一覧の取得は全体で1件、ほかは企業ごと。"""
        if self.command == "list":
            return 0 if self.failures else 1
        return sum(company.succeeded for company in self.companies)

    @property
    def failureCount(self) -> int:
        """画面とログに出す失敗の件数。1社で年度や側がいくつ失敗しても1件。"""
        return len({failure.target for failure in self.failures})


def missingIdFailure(
    x_error: store.MissingDocumentId, x_periodEnd: date | None
) -> Failure:
    """書類 ID がなくて保存しなかった年度の失敗（002-SPEC-08）。"""
    # 行（「行:<科目名>」）は項目の一覧にないので、そのまま出す。
    p_names = [ITEMS[name].label if name in ITEMS else name for name in x_error.names]
    p_reason = f"書類 ID がない: {', '.join(p_names)}"
    return Failure(x_error.code, p_reason, "保存", x_periodEnd)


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
    p_sections = [
        ("実行", ("実行日時", "命令の種類", "指定した証券コード"), [p_runRow]),
        ("一覧の取得", ("成否", "理由"), [p_listRow]),
        (
            "企業ごと",
            ("証券コード", "成否", "保存されている年度", "株価の最新の取引日", "注意"),
            [companyRow(company) for company in x_result.companies],
        ),
        (
            "業績と予想・信用残高",
            ("証券コード", "業績と予想", "信用残高の最新の時点", "貸株注意喚起"),
            [
                disclosureRow(company)
                for company in x_result.companies
                if not company.isUnreadable
            ],
        ),
        (
            "失敗",
            ("対象", "失敗した側", "失敗した年度", "理由"),
            [failureRow(failure) for failure in x_result.failures],
        ),
        (
            "データ不足・要確認",
            ("証券コード", "決算期または取引日", "項目", "状態", "理由"),
            missingRows(x_result.companies),
        ),
        (
            "足りない設定",
            ("項目の名前",),
            [(name,) for name in x_result.missingSettings],
        ),
    ]
    if x_result.command == "refetch":
        p_rows = [changeRow(change) for change in x_result.changes]
        p_sections.append(("取り直しで変わった項目", CHANGE_HEADER, p_rows))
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


def changeRow(x_change: store.ItemChange) -> tuple[str, ...]:
    return (
        x_change.code,
        x_change.period_end.isoformat(),
        ITEMS[x_change.item].label,
        x_change.old_value,
        x_change.new_value,
        x_change.doc_id,
        "対象" if x_change.isTarget else "対象外",
    )


def companyRow(x_company: CompanyResult) -> tuple[str | None, ...]:
    p_years = " ".join(year.rows.period_end.isoformat() for year in x_company.years)
    p_latest = max((price.trade_date for price in x_company.prices), default=None)
    p_savedYears = p_years or NOT_SAVED
    p_latestDate = NOT_SAVED if p_latest is None else p_latest.isoformat()
    return (
        x_company.code,
        "成功" if x_company.succeeded else "失敗",
        None if x_company.isUnreadable else p_savedYears,
        None if x_company.isUnreadable else p_latestDate,
        " / ".join(noticeText(notice) for notice in x_company.notices) or None,
    )


def disclosureRow(x_company: CompanyResult) -> tuple[str, ...]:
    """決算と予想の件数、信用残高の最新の時点。契約外はその理由を添える。"""
    p_states = x_company.fetchStates
    p_statementState = p_states.get(disclosure_store.STATEMENT)
    # 取得できて0件のときは「0件」。取っていないか契約外なら、件数を出さない。
    p_isFetched = (
        p_statementState is not None
        and p_statementState.state == disclosure_store.FETCHED
    )
    p_hasCount = x_company.statementCount > 0 or p_isFetched
    p_count = f"{x_company.statementCount}件" if p_hasCount else None
    p_margin = x_company.latestMarginDate
    return (
        x_company.code,
        describeSaved(p_count, p_statementState),
        describeSaved(
            None if p_margin is None else p_margin.isoformat(),
            p_states.get(disclosure_store.MARGIN),
        ),
        NO_LENDING_SOURCE_TEXT,
    )


def describeSaved(
    x_saved: str | None, x_state: disclosure_store.FetchState | None
) -> str:
    if x_state is None or x_state.state != disclosure_store.OUT_OF_PLAN:
        return x_saved or NOT_SAVED
    # 契約外になる前に取れた値は残っている。
    return OUT_OF_PLAN_TEXT if x_saved is None else f"{x_saved} {OUT_OF_PLAN_TEXT}"


def noticeText(x_notice: documents.Notice) -> str:
    """注意の種類と、決算期（分かるときだけ）、書類 ID。"""
    p_details = [f"書類 ID {x_notice.doc_id}"]
    if x_notice.period_end is not None:
        p_details.insert(0, f"決算期 {x_notice.period_end.isoformat()}")
    return f"{x_notice.kind}（{'、'.join(p_details)}）"


def failureRow(x_failure: Failure) -> tuple[str | None, ...]:
    p_periodEnd = x_failure.period_end
    return (
        x_failure.target,
        x_failure.side,
        None if p_periodEnd is None else p_periodEnd.isoformat(),
        x_failure.reason,
    )


def missingRows(x_companies: Sequence[CompanyResult]) -> list[tuple[str | None, ...]]:
    """値がないか確かでない財務の項目と株価を、1項目1行にする。企業ごとに並べる。"""
    p_rows = []
    for company in x_companies:
        p_rows.extend(missingItemRows(company))
        p_rows.extend(missingPriceRows(company))
    return p_rows


def missingItemRows(x_company: CompanyResult) -> list[tuple[str | None, ...]]:
    """保存されている全年度の「データ不足」「要確認」。項目は ITEMS の順。"""
    p_rows = []
    for year in x_company.years:
        for item, definition in ITEMS.items():
            p_result = year.items.get(item)
            if p_result is None or p_result.status == store.HAS_VALUE:
                continue
            p_rows.append(
                (
                    x_company.code,
                    year.rows.period_end.isoformat(),
                    definition.label,
                    p_result.status,
                    p_result.reason,
                )
            )
    return p_rows


def missingPriceRows(x_company: CompanyResult) -> list[tuple[str | None, ...]]:
    """値がない株価。"""
    p_rows = []
    for price in x_company.prices:
        for item, label in PRICE_LABELS.items():
            p_status = getattr(price, f"{item}_status")
            if p_status == store.HAS_VALUE:
                continue
            p_rows.append(
                (
                    x_company.code,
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
