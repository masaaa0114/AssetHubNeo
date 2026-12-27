"""全体の一覧（005-SPEC-03、16、20、28〜30）。

受け取った値を文字にする。区分も順位もここでは決めない。
"""

from typing import TYPE_CHECKING

from assethub.evaluate import company_report, comparison, figures, markdown
from assethub.evaluate import rules as evaluate_rules
from assethub.judge import company_report as judge_company_report
from assethub.judge import history, verdict

if TYPE_CHECKING:
    from assethub.judge.service import JudgedCompany, JudgeRun

HEADER = (
    "証券コード",
    "社名",
    "業種",
    "区分",
    "5段階評価",
    "仮の結果",
    "株価",
    "打診買い価格",
    "割安度",
    "印",
    "失敗の理由",
)
CHANGE_HEADER = (
    "証券コード",
    "社名",
    "前の区分",
    "今の区分",
    "前の実行日時",
    "今の実行日時",
    "前のルールの版",
    "今のルールの版",
)
NO_TARGETS = "このセクターに投資対象なし"
NO_PREVIOUS_COMPANY = "前の結果がない"
NO_READING_PROBLEMS = "読み取りの問題なし"
NOTHING = company_report.NOTHING


def buildSummary(x_run: "JudgeRun") -> str:
    """spec §3 の `summary.md`。"""
    p_codes = [each.code for each in x_run.companies]
    p_failedCount = sum(1 for each in x_run.companies if each.failureReasons)
    p_problems = listReadingProblems(x_run)
    p_blocks = [
        ["# 全体の一覧"],
        [
            f"- 実行日時：{company_report.formatTime(x_run.evaluateRun.startedAt)}",
            f"- 指定した証券コード：{'、'.join(p_codes)}",
            f"- 成功{len(p_codes) - p_failedCount}件",
            f"- 失敗{p_failedCount}件",
            f"- 読み取りの問題{len(p_problems)}件",
        ],
        ["## 会社の一覧"],
        markdown.buildTable(HEADER, [buildRow(each) for each in x_run.companies]),
        *buildSectors(x_run),
        *buildChanges(x_run),
        ["## 取得の命令"],
        buildFetchCommands(x_run),
        ["## ルールの版と読み取りの問題"],
        [
            f"- ルールの版：{describeVersions(x_run.evaluateRun.rules.versions)}",
            *(f"- {each}" for each in p_problems or [NO_READING_PROBLEMS]),
        ],
        ["## 付記 rules-params.yaml の全文"],
        buildRulesText(x_run.evaluateRun.rules.text),
    ]
    return markdown.joinBlocks(p_blocks)


def describeCompany(x_company: "JudgedCompany") -> str:
    if x_company.name is None:
        return x_company.code
    return f"{x_company.name}（{x_company.code}）"


def buildRow(x_company: "JudgedCompany") -> tuple:
    """会社の表の1行。評価できなかった会社は、数字の欄が空。"""
    p_verdict = x_company.verdict
    p_evaluation = x_company.evaluation
    p_kind = p_rating = p_provisional = None
    if p_verdict is not None:
        p_kind = describeKind(p_verdict)
        p_rating = p_verdict.rating
        if p_verdict.provisional is not None:
            p_provisional = judge_company_report.describeProvisional(
                p_verdict.provisional
            )
    p_close = p_tentative = p_discount = None
    if p_evaluation is not None:
        p_close = company_report.formatSaved(
            p_evaluation.saved.latestPrice.close, figures.PRICE
        )
        p_tentative = company_report.formatCell(
            p_evaluation.valuation.tentative, figures.VALUE_PER_SHARE
        )
        p_discount = describeDiscount(x_company)
    return (
        x_company.code,
        x_company.name,
        x_company.sector,
        p_kind,
        p_rating,
        p_provisional,
        p_close,
        p_tentative,
        p_discount,
        "、".join(listMarks(x_company)) or None,
        "、".join(x_company.failureReasons) or None,
    )


def describeKind(x_verdict: verdict.Verdict) -> str:
    """区分。「判定できない」は理由を添え、区分を出せなければ理由だけ。"""
    if x_verdict.kind is None:
        return x_verdict.reason
    if x_verdict.kind == verdict.UNDETERMINABLE:
        return f"{x_verdict.kind}（{x_verdict.reason}）"
    return x_verdict.kind


def describeDiscount(x_company: "JudgedCompany") -> str:
    # 004 の比較の項目の計算。ルールは使わない。
    p_discount = comparison.priceDiscount(x_company.evaluation, None)
    return company_report.formatCell(p_discount, figures.PERCENT)


def listMarks(x_company: "JudgedCompany") -> list[str]:
    """定性評価の印（005-SPEC-16）。"""
    p_marks = []
    p_newPeriod = x_company.newPeriodMark
    if p_newPeriod is not None:
        p_marks.append(judge_company_report.describeNewPeriod(p_newPeriod))
    if x_company.hasNewDraft:
        p_marks.append(judge_company_report.NEW_DRAFT)
    return p_marks


def buildSectors(x_run: "JudgeRun") -> list[list[str]]:
    """業種ごとの「投資対象」の順と「投資対象なし」（005-SPEC-28）。

    どちらもない業種は出さない。どの業種にもなければ、章ごと出さない。
    """
    p_companies = {each.code: each for each in x_run.companies}
    p_blocks = []
    for outcome in x_run.sectors:
        p_lines = [
            f"{number}. {describeTarget(p_companies[code])}"
            for number, code in enumerate(outcome.targets, start=1)
        ]
        if outcome.hasNoTargets:
            p_lines.append(f"{NO_TARGETS}（{outcome.sector}）")
        if p_lines:
            p_blocks += [[f"### {outcome.sector}"], p_lines]
    if not p_blocks:
        return []
    return [["## 業種ごとの「投資対象」"], *p_blocks]


def describeTarget(x_company: "JudgedCompany") -> str:
    return (
        f"{describeCompany(x_company)}：5段階評価 {x_company.verdict.rating}、"
        f"割安度 {describeDiscount(x_company)}"
    )


def buildChanges(x_run: "JudgeRun") -> list[list[str]]:
    """前の実行からの区分の変化（005-SPEC-30）。"""
    p_history = x_run.history
    p_companies = {each.code: each for each in x_run.companies}
    p_blocks = [["## 区分の変化"]]
    if p_history.notice:
        p_blocks.append([p_history.notice])
    if p_history.changes:
        p_rows = [
            (
                each.code,
                p_companies[each.code].name,
                each.before,
                each.after,
                company_report.formatTime(each.beforeStartedAt),
                company_report.formatTime(each.afterStartedAt),
                describeVersions(each.beforeRules),
                describeVersions(each.afterRules),
            )
            for each in p_history.changes
        ]
        p_blocks.append(markdown.buildTable(CHANGE_HEADER, p_rows))
    p_lines = []
    # どの会社にも前の結果がなければ、会社ごとには出さない。
    if p_history.notice != history.NO_PREVIOUS:
        p_lines += [
            f"- {describeCompany(p_companies[code])}：{NO_PREVIOUS_COMPANY}"
            for code in p_history.newCodes
        ]
    p_lines += [
        f"- {describeCompany(p_companies[code])}：比べない（{reason}）"
        for code, reason in p_history.skipped.items()
    ]
    p_lines += [
        f"- 読めない前の結果：{folder}（{reason}）"
        for folder, reason in p_history.unreadable.items()
    ]
    if p_lines:
        p_blocks.append(p_lines)
    return p_blocks


def buildFetchCommands(x_run: "JudgeRun") -> list[str]:
    """保存した財務か株価がない会社の、取得の命令。"""
    p_lines = [
        f"- {describeCompany(each)}：{each.fetchCommand()}"
        for each in x_run.companies
        if each.fetchCommand()
    ]
    return p_lines or [NOTHING]


def describeVersions(x_versions: dict[str, str | None]) -> str:
    return "、".join(
        f"{file} {version or evaluate_rules.VERSION_UNREADABLE}"
        for file, version in x_versions.items()
    )


def listReadingProblems(x_run: "JudgeRun") -> list[str]:
    """ルールと定性評価ファイルの読み取りの問題（005-SPEC-29）。"""
    p_problems = list(x_run.evaluateRun.rules.problems)
    # ファイル全体の失敗は 004 が1件で出すので、項目ごとには繰り返さない。
    p_wholeFiles = {
        (each.file, each.reason)
        for each in p_problems
        if each.rule_id == evaluate_rules.ALL_RULES
    }
    p_problems += [
        entry
        for entry in x_run.judgeRules.entries.values()
        if isinstance(entry, evaluate_rules.RuleProblem)
        and (entry.file, entry.reason) not in p_wholeFiles
    ]
    return [
        *(company_report.describeProblem(each) for each in p_problems),
        # YAML の誤りの理由は何行にもなるので、1件を1行にする。
        *(
            f"{verdict.UNREADABLE_ASSESSMENT}"
            f"（{' '.join(each.assessmentProblem.split())}）"
            for each in x_run.companies
            if each.assessmentProblem
        ),
    ]


def buildRulesText(x_text: str | None) -> list[str]:
    """rules-params.yaml の全文。読めなければ「なし」。"""
    if x_text is None:
        return [NOTHING]
    p_body = x_text.rstrip("\n")
    return [f"```yaml\n{p_body}\n```"]
