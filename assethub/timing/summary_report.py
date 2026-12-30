"""一覧の文書（spec §3「結果のフォルダ」）。

受け取った値を文字にするだけで、計算しない。
"""

from typing import TYPE_CHECKING

from assethub.evaluate import markdown
from assethub.evaluate.company_report import formatTime, formatVersions
from assethub.evaluate.rules import PARAMS_FILE
from assethub.timing import company_report, guides
from assethub.timing.rules import describeProblem

if TYPE_CHECKING:
    from assethub.timing.service import TimedCompany, TimingRun

HEADER = (
    "証券コード",
    "社名",
    "判定日",
    "終値",
    "買い時の区分",
    "理由のルール番号",
    "価格の区分",
    "印",
)
NOTHING = company_report.NOTHING


def buildSummary(x_run: "TimingRun") -> str:
    p_note = guides.buildSeasonNote(x_run.startedAt.date(), x_run.rules)
    p_text = x_run.evaluateRules.text
    p_params = NOTHING if p_text is None else f"```yaml\n{p_text.rstrip()}\n```"
    return markdown.joinBlocks(
        [
            ["# 買い時の判定の一覧"],
            *([[f"> {p_note}"]] if p_note else []),
            [
                f"- 実行日時：{formatTime(x_run.startedAt)}",
                f"- 成功{len(x_run.companies)}件、失敗{len(x_run.failures)}件",
                f"- {company_report.SCOPE_NOTE}",
            ],
            ["## 会社の一覧"],
            buildCompanies(x_run),
            ["## 失敗した会社"],
            buildFailures(x_run),
            ["## ルールの読み取り"],
            listProblems(x_run) or [NOTHING],
            [f"- ルールの版：{formatVersions(x_run.rules.versions)}"],
            ["## 未対応のルール"],
            listUnsupported(x_run) or [NOTHING],
            [f"## 付記 {PARAMS_FILE} の全文"],
            [p_params],
        ]
    )


def buildCompanies(x_run: "TimingRun") -> list[str]:
    if not x_run.companies:
        return [NOTHING]
    return markdown.buildTable(HEADER, [buildRow(each) for each in x_run.companies])


def buildRow(x_company: "TimedCompany") -> tuple[str | None, ...]:
    p_guide = x_company.priceGuide
    p_reasons = dict.fromkeys(each.ruleId for each in x_company.verdict.reasons)
    return (
        x_company.company.code,
        x_company.company.name,
        x_company.series.judgeDate.isoformat(),
        company_report.formatPrice(x_company.series.close),
        x_company.verdict.kind,
        "、".join(p_reasons),
        p_guide.zone or f"出せない（{p_guide.zoneReason}）",
        company_report.STALE if x_company.isStale else None,
    )


def buildFailures(x_run: "TimingRun") -> list[str]:
    if not x_run.failures:
        return [NOTHING]
    return markdown.buildTable(
        ("証券コード", "社名", "理由"),
        [(each.code, each.name, "、".join(each.reasons)) for each in x_run.failures],
    )


def listProblems(x_run: "TimingRun") -> list[str]:
    return [
        f"- {describeProblem(each.file, each.rule_id)}：{each.reason}"
        for each in x_run.problems
    ]


def listUnsupported(x_run: "TimingRun") -> list[str]:
    p_items = (*x_run.rules.unsupported, *x_run.evaluateRules.unsupported)
    return [f"- {item} は未対応" for item in dict.fromkeys(p_items)]
