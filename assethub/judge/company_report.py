"""会社のレポート（005-SPEC-06、07、13、16、23〜27）。

受け取った値を文字にする。ここでの計算は、表の利益率と構成比、持株数の印だけ。
定性評価ファイルの文章は、書かれた文字のまま定性の欄にだけ入れる。
"""

from collections.abc import Callable
from dataclasses import dataclass, replace
from decimal import ROUND_HALF_UP, Decimal
from typing import TYPE_CHECKING

from assethub.evaluate import company_report, figures, markdown
from assethub.evaluate import rules as evaluate_rules
from assethub.judge import (
    criteria,
    extraction,
    qualitative,
    rules,
    signals,
    verdict,
)

if TYPE_CHECKING:
    from assethub.judge.service import JudgedCompany, JudgeRun, NewPeriodMark

CONFIRMED_MARK = "確定"
UNREADABLE = "読み取れない"
ESTIMATE_MARK = "推定"
NEW_PERIOD = "確定の後に新しい決算がある"
NEW_DRAFT = "確定していない新しい下書きがある"
MISSING = "データ不足"
NO_MATERIALS = "材料を取得していない"
NOT_IN_DOCUMENT = "書類に値がない"
SINGLE_BUSINESS = "単一の事業"
ABSENT_BUSINESS = "この年度の書類にこの事業がない"
HOLDING_MISMATCH = "個人の合計と合わない"
# 持株数の書類の合計と個人の合計の差が、この株数×人数を超えたら印を付ける。
HOLDING_TOLERANCE_PER_PERSON = 1000
# 大株主の持株比率（百分率）を丸める桁。
HOLDER_RATIO_STEP = Decimal("0.01")
NOTHING = "なし"
# 定性評価から決める買収基準と合図。
ASSESSED_CRITERIA_IDS = ("#4", "#5")
ASSESSED_SIGNAL_IDS = ("B-703", "B-707")

# (定性評価の欄の名前, 見出しの言葉)。
FILTERS = (
    ("business", "① 理解できる事業"),
    ("moat", "② 強いモート"),
    ("management", "③ 信頼できる経営陣"),
)
MOAT_TYPES = (
    ("brand", "ブランド・無形資産"),
    ("switching", "スイッチングコスト"),
    ("network", "ネットワーク効果"),
    ("cost", "コスト優位性・効率的規模"),
)


@dataclass(frozen=True)
class Texts:
    """定性の欄に出す、1社の定性評価の中身。"""

    # confirmed か draft の中身。どちらもなければ None。
    content: object
    # 中身の印（確定か未確定の下書き）。
    mark: str
    # 出すものがない欄の言葉。
    missing: str

    def buildEntry(self, x_label: str, x_name: str) -> list[str]:
        """文章か選択肢の欄1つ。"""
        p_value = qualitative.findValue(self.content, x_name)
        if not isWritten(p_value):
            return [self.buildMissing(x_label)]
        return buildLines(f"- {x_label}（{self.mark}）：", p_value)

    def listItems(self, x_name: str) -> list:
        """一覧の欄の中身。一覧でなければ空。"""
        p_value = qualitative.findValue(self.content, x_name)
        return p_value if isinstance(p_value, list) else []

    def buildPoints(self, x_label: str, x_name: str) -> list[str]:
        """文章の一覧の欄。"""
        p_lines = [
            line
            for item in self.listItems(x_name)
            if isWritten(item)
            for line in buildLines("  - ", item)
        ]
        if not p_lines:
            return [self.buildMissing(x_label)]
        return [f"- {x_label}（{self.mark}）：", *p_lines]

    def buildEstimates(self) -> list[str]:
        """推定の値。種類の順に出し、出典のある値に「推定」と出典を付ける。"""
        p_items = self.listItems(qualitative.ESTIMATES_NAME)
        p_lines = []
        for kind in qualitative.ESTIMATES.choices:
            p_texts = [
                describeEstimate(item)
                for item in p_items
                if isinstance(item, dict) and item.get("kind") == kind
            ]
            p_entries = [
                line
                for text in p_texts
                if text is not None
                for line in buildLines(f"- {kind}（{self.mark}）：", text)
            ]
            p_lines += p_entries or [self.buildMissing(kind)]
        return p_lines

    def buildMissing(self, x_label: str) -> str:
        return f"- {x_label}：{self.missing}"


def isWritten(x_value: object) -> bool:
    return isinstance(x_value, str) and bool(x_value.strip())


def buildLines(x_head: str, x_text: str) -> list[str]:
    """x_head の後ろに文章を続ける。2行目からは字下げして、見出しにしない。"""
    p_first, *p_rest = x_text.rstrip("\n").split("\n")
    return [f"{x_head}{p_first}", *(f"  {line}" if line else "" for line in p_rest)]


def describeEstimate(x_item: dict) -> str | None:
    """推定の値1件の文字。出せない値（値がない、出典がない）は None。"""
    p_value = x_item.get("value")
    if not isWritten(p_value):
        return None
    if p_value.strip() == qualitative.SOURCE_NOT_FOUND:
        return p_value
    p_source = x_item.get("source")
    if not isWritten(p_source):
        return None
    return f"{p_value.rstrip()}（{ESTIMATE_MARK}、出典：{p_source.rstrip()}）"


def chooseTexts(x_company: "JudgedCompany") -> Texts:
    """確定があれば確定、なければ下書き。"""
    if x_company.assessmentProblem:
        return Texts(None, "", UNREADABLE)
    p_assessment = x_company.assessment
    if p_assessment is not None and p_assessment.confirmed is not None:
        return Texts(p_assessment.confirmed, CONFIRMED_MARK, signals.NO_DRAFT)
    p_draft = None if p_assessment is None else p_assessment.draft
    return Texts(p_draft, verdict.DRAFT_MARK, signals.NO_DRAFT)


def buildCompanyReport(x_run: "JudgeRun", x_company: "JudgedCompany") -> str:
    """1社のレポート。評価できた会社（evaluation がある会社）だけに使う。"""
    p_texts = chooseTexts(x_company)
    p_evaluation = x_company.evaluation
    p_blocks = [
        *buildHeading(x_run, x_company),
        *buildOverall(x_company, p_texts),
        *buildBusiness(x_company, p_texts),
        *buildMarket(p_texts),
        *buildMoat(p_texts),
        *buildCompetition(x_run, x_company, p_texts),
        *buildFinance(x_run, x_company, p_texts),
        *buildSummary(p_texts),
        *buildTiming(x_run, x_company),
        *company_report.buildImpacts(x_run.evaluateRun, p_evaluation),
        *company_report.buildSources(x_run.evaluateRun, p_evaluation),
    ]
    return markdown.joinBlocks(p_blocks)


def buildHeading(x_run: "JudgeRun", x_company: "JudgedCompany") -> list[list[str]]:
    """社名、データ、区分と理由か仮の結果、印。"""
    p_evaluation = x_company.evaluation
    p_verdict = x_company.verdict
    p_explanation = verdict.explainVerdict(
        p_evaluation,
        x_company.assessment,
        p_verdict,
        x_company.criteria,
        x_company.signals,
    )
    p_lines = [
        f"- 区分：{p_verdict.kind or p_verdict.reason}",
        "- 区分の理由：",
        *(line for reason in p_explanation.reasons for line in buildNested(reason)),
    ]
    if p_explanation.caught:
        p_lines.append("- 引っかかった項目：")
        p_lines += [line for item in p_explanation.caught for line in buildNested(item)]
    if p_verdict.provisional is not None:
        p_lines.append(f"- 仮の結果：{describeProvisional(p_verdict.provisional)}")
    return [
        [f"# {x_company.name}（{x_company.code}）"],
        company_report.listSourceLines(x_run.evaluateRun, p_evaluation),
        p_lines,
        buildStanding(x_run, x_company),
        *buildMarks(x_company),
    ]


def describeProvisional(x_provisional: verdict.Provisional) -> str:
    """仮の結果。B-310 と価格の区分。出せないときは、その状態と理由。"""
    p_total = x_provisional.totalReason or f"B-310：{x_provisional.total}"
    p_zone = x_provisional.zoneReason or x_provisional.zone
    return f"{p_total}、価格の区分：{p_zone}"


def buildNested(x_text: str) -> list[str]:
    """字下げした項目。2行目からは、項目の中に収まるように深く字下げする。"""
    p_first, *p_rest = buildLines("  - ", x_text)
    return [p_first, *(f"  {line}" if line else "" for line in p_rest)]


def buildStanding(x_run: "JudgeRun", x_company: "JudgedCompany") -> list[str]:
    """同じ業種の中で優れている点と劣っている点（005-SPEC-27）。"""
    p_standing = verdict.describeStanding(x_company.code, x_run.evaluateRun.comparisons)
    p_lines = []
    for title, items in (
        ("他社より優れている点", p_standing.strengths),
        ("劣っている点", p_standing.concerns),
    ):
        if not items:
            p_lines.append(f"- {title}：{'、'.join(p_standing.notes) or NOTHING}")
            continue
        p_lines.append(f"- {title}：")
        p_lines += [f"  - {describeComparedItem(item)}" for item in items]
        p_lines += [f"  - {note}" for note in p_standing.notes]
    return p_lines


def describeComparedItem(x_item: verdict.ComparedItem) -> str:
    p_value = markdown.formatFigure(x_item.value, x_item.unit)
    p_median = markdown.formatFigure(x_item.median, x_item.unit)
    p_difference = markdown.formatDifference(x_item.difference, x_item.unit)
    return (
        f"{x_item.label}：{p_value}（順位：{x_item.rank}位、"
        f"中央値：{p_median}、中央値との差：{p_difference}）"
    )


def describeNewPeriod(x_mark: "NewPeriodMark") -> str:
    """確定の後に新しい決算がある印と、2つの決算期。"""
    return (
        f"{NEW_PERIOD}（確定したときの決算期：{x_mark.confirmedPeriodEnd}、"
        f"保存した直近の決算期：{x_mark.latestPeriodEnd}）"
    )


def buildMarks(x_company: "JudgedCompany") -> list[list[str]]:
    """定性評価の印（005-SPEC-16、005-SPEC-17）。なければ、まとまりもない。"""
    p_lines = []
    if x_company.newPeriodMark is not None:
        p_lines.append(f"- {describeNewPeriod(x_company.newPeriodMark)}")
    if x_company.hasNewDraft:
        p_lines.append(f"- {NEW_DRAFT}")
    if x_company.assessmentProblem:
        p_problem = x_company.assessmentProblem
        p_lines.append(f"- {verdict.UNREADABLE_ASSESSMENT}（{p_problem}）")
    return [p_lines] if p_lines else []


def buildOverall(x_company: "JudgedCompany", x_texts: Texts) -> list[list[str]]:
    """項目1。④は価格の区分の名前で、記号を付けない。"""
    p_evaluation = x_company.evaluation
    p_valuation = p_evaluation.valuation
    p_zone = company_report.describeZone(p_valuation)
    p_close = company_report.formatSaved(
        p_evaluation.saved.latestPrice.close, figures.PRICE
    )
    p_fair, p_tentative = (
        company_report.formatCell(price, figures.VALUE_PER_SHARE)
        for price in (p_valuation.fair, p_valuation.tentative)
    )
    p_lines = [
        *x_texts.buildEntry("投資魅力度評価", "rating"),
        *x_texts.buildEntry("一言総評", "overview"),
        f"- 価格の区分：{p_zone}",
    ]
    for name, label in FILTERS:
        p_lines += x_texts.buildEntry(label, f"filters.{name}.grade")
        p_lines += x_texts.buildEntry(f"{label}の一言理由", f"filters.{name}.reason")
    p_lines.append(
        f"- ④ 割安な価格：{p_zone}"
        f"（株価：{p_close}、適正価格：{p_fair}、打診買い価格：{p_tentative}）"
    )
    if x_company.verdict.treatedAs:
        p_lines.append(f"- {x_company.verdict.reason}")
    return [["## 1. 総合判定"], [*p_lines, *buildCriteria(x_company)]]


def buildCriteria(x_company: "JudgedCompany") -> list[str]:
    """「〇/6 該当」と、該当ではない基準の状態と理由（005-SPEC-21、23）。"""
    p_count = criteria.countMet(x_company.criteria)
    p_lines = [f"- 買収基準：{p_count}/{len(x_company.criteria)} 該当"]
    for finding in maskUnreadable(x_company, x_company.criteria, ASSESSED_CRITERIA_IDS):
        if finding.status != criteria.MET:
            p_lines += buildNested(verdict.describeFinding(finding))
    return p_lines


def buildBusiness(x_company: "JudgedCompany", x_texts: Texts) -> list[list[str]]:
    return [
        ["## 2. 事業のシンプルさと将来性"],
        [
            *x_texts.buildEntry("ビジネスモデル", "business.model"),
            *x_texts.buildEntry("10年後の存続性", "business.durability"),
        ],
        ["### 事業ごとの業績"],
        buildSegments(x_company),
    ]


def buildNoMaterials(x_company: "JudgedCompany") -> list[str]:
    return [
        f"- {describeMissing(NO_MATERIALS)}",
        f"- 取得の命令：python -m assethub judge fetch {x_company.code}",
    ]


def describeMissing(x_reason: str) -> str:
    return f"{MISSING}（{x_reason}）"


def buildSegments(x_company: "JudgedCompany") -> list[str]:
    """事業ごとの売上、利益、利益率、構成比の表（005-SPEC-06）。古い年度から並べる。"""
    if not x_company.materials:
        return buildNoMaterials(x_company)
    p_periods = []
    # 年度ごとに、{事業の名前: 値} か、事業の値がない年度の言葉。
    p_years = []
    for material in reversed(x_company.materials):
        p_result = material.parts["事業ごとの業績"][0]
        p_periods.append(material.periodEnd.isoformat())
        if p_result.status != extraction.AVAILABLE:
            p_years.append(describeMissing(p_result.reason))
        elif p_result.content["single"]:
            p_years.append(SINGLE_BUSINESS)
        else:
            p_years.append(
                {each["name"]: each for each in p_result.content["segments"]}
            )
    # 行は、新しい年度に出る事業から。名前が違えば別の行。
    p_names = dict.fromkeys(
        name for year in reversed(p_years) if isinstance(year, dict) for name in year
    )
    if not p_names:
        return [
            f"- {period}：{year}"
            for period, year in zip(p_periods, p_years, strict=True)
        ]
    p_rows = [row for name in p_names for row in buildSegmentRows(name, p_years)]
    return markdown.buildTable(("事業", "数字", *p_periods), p_rows)


def buildSegmentRows(x_name: str, x_years: list) -> list[tuple]:
    """事業1つの、4つの数字の行。"""
    p_profitNames = figures.joinUnique(
        [
            [year[x_name]["profit_name"]]
            for year in x_years
            if isinstance(year, dict) and x_name in year and year[x_name]["profit_name"]
        ]
    )
    p_profitLabel = "利益"
    if p_profitNames:
        p_profitLabel = f"利益（{'、'.join(p_profitNames)}）"
    return [
        (
            x_name,
            label,
            *(describeSegmentCell(year, x_name, describe) for year in x_years),
        )
        for label, describe in (
            ("外部の顧客への売上高", describeSales),
            (p_profitLabel, describeSegmentProfit),
            ("利益率", describeMargin),
            ("構成比", describeShare),
        )
    ]


def describeSegmentCell(
    x_year: dict | str, x_name: str, x_describe: Callable[[dict, dict], str]
) -> str:
    """事業の値がない年度はその言葉。x_describe は (事業, 年度の全事業) を受ける。"""
    if isinstance(x_year, str):
        return x_year
    if x_name not in x_year:
        return describeMissing(ABSENT_BUSINESS)
    return x_describe(x_year[x_name], x_year)


def describeSales(x_segment: dict, x_year: dict) -> str:
    return formatAmount(x_segment["sales"], figures.YEN, "書類に売上の値がない")


def describeSegmentProfit(x_segment: dict, x_year: dict) -> str:
    return formatAmount(x_segment["profit"], figures.YEN, "書類に利益の値がない")


def describeMargin(x_segment: dict, x_year: dict) -> str:
    """利益÷その事業の売上。"""
    if x_segment["sales"] is None or x_segment["profit"] is None:
        return describeMissing("売上か利益の値がない")
    return formatRatio(Decimal(x_segment["profit"]), Decimal(x_segment["sales"]))


def describeShare(x_segment: dict, x_year: dict) -> str:
    """その事業の売上÷事業の売上の合計。"""
    p_sales = [each["sales"] for each in x_year.values()]
    if None in p_sales:
        return describeMissing("売上か合計に値がない")
    with figures.exactContext():
        p_total = sum(map(Decimal, p_sales))
    return formatRatio(Decimal(x_segment["sales"]), p_total)


def formatRatio(x_top: Decimal, x_bottom: Decimal) -> str:
    if not x_bottom:
        return figures.UNCOMPUTABLE
    with figures.exactContext():
        p_ratio = x_top / x_bottom
    return company_report.formatSaved(p_ratio, figures.PERCENT)


def formatAmount(
    x_value: str | None, x_unit: str, x_reason: str = NOT_IN_DOCUMENT
) -> str:
    """材料の数字（文字の10進数）。ないものは 0 にせず、理由を出す。"""
    if x_value is None:
        return describeMissing(x_reason)
    return company_report.formatSaved(Decimal(x_value), x_unit)


def buildMarket(x_texts: Texts) -> list[list[str]]:
    return [
        ["## 3. 市場シェアと価格決定力"],
        [
            *x_texts.buildEntry("市場シェアと地位", "market.position"),
            *x_texts.buildEstimates(),
            *x_texts.buildEntry("価格決定力の実証", "market.pricing_power"),
        ],
    ]


def buildMoat(x_texts: Texts) -> list[list[str]]:
    p_lines = x_texts.buildEntry("堀の総合評価", "moat.depth")
    for name, label in MOAT_TYPES:
        p_lines += x_texts.buildEntry(f"{label}の強さ", f"moat.{name}.strength")
        p_lines += x_texts.buildEntry(f"{label}の根拠", f"moat.{name}.basis")
        p_lines += x_texts.buildEntry(
            f"{label}の模倣できない理由", f"moat.{name}.barrier"
        )
    p_lines += x_texts.buildEntry("堀が広がる要因", "moat.expansion")
    p_lines += x_texts.buildEntry("堀が崩れる筋書き", "moat.erosion")
    return [["## 4. 経済的な堀"], p_lines]


def buildCompetition(
    x_run: "JudgeRun", x_company: "JudgedCompany", x_texts: Texts
) -> list[list[str]]:
    """同じ業種の競合の表。表がなければ、自社の文章を項目にして出す。"""
    p_companies = {each.code: each for each in x_run.companies}
    p_peers = company_report.listPeers(x_run.evaluateRun, x_company.evaluation)
    p_cells = {
        each.saved.company.code: buildCompetitorCells(
            chooseTexts(p_companies[each.saved.company.code])
        )
        for each in p_peers
    }
    p_blocks = company_report.buildCompetitors(
        x_run.evaluateRun, x_company.evaluation, p_cells
    )
    if p_peers:
        return p_blocks
    return [
        *p_blocks,
        [
            *x_texts.buildEntry("主力領域・シェアの位置づけ", "competition.main_area"),
            *x_texts.buildEntry(
                "競争優位性・ポジショニングの違い", "competition.advantage"
            ),
        ],
    ]


def buildCompetitorCells(x_texts: Texts) -> tuple[str, str]:
    """表の定性の2列。文章の欄には印を付ける。"""
    p_values = (
        qualitative.findValue(x_texts.content, name)
        for name in ("competition.main_area", "competition.advantage")
    )
    return tuple(
        f"{value.rstrip()}（{x_texts.mark}）" if isWritten(value) else x_texts.missing
        for value in p_values
    )


def buildFinance(
    x_run: "JudgeRun", x_company: "JudgedCompany", x_texts: Texts
) -> list[list[str]]:
    """定性の文章、004 の項目6の数字と判定、役員と大株主の表。"""
    # 004 のまとまりの最初は、同じ章の見出し。
    p_title, *p_figures = company_report.buildStrength(
        x_run.evaluateRun, x_company.evaluation
    )
    return [
        p_title,
        [
            *x_texts.buildEntry("収益性と安全性", "finance.comment"),
            *x_texts.buildEntry("経営陣の資本配分", "finance.management"),
        ],
        *p_figures,
        *buildOfficers(x_company),
    ]


def buildOfficers(x_company: "JudgedCompany") -> list[list[str]]:
    """役員の報酬、持株、大株主の表（005-SPEC-07）。直近の書類だけを使う。"""
    if not x_company.materials:
        return [["### 役員の報酬と持株、大株主"], buildNoMaterials(x_company)]
    p_latest = x_company.materials[0]
    p_blocks = []
    for title, part, header, buildRow in (
        (
            "役員の報酬",
            "役員報酬の数字",
            ("役員の区分", "報酬の総額", "人数"),
            buildPayRow,
        ),
        (
            "役員の持株数",
            "役員の持株数",
            ("役員の区分", "持株数の合計"),
            buildHoldingRow,
        ),
        ("大株主", "大株主の数字", ("大株主", "持株比率"), buildHolderRow),
    ):
        p_result, p_docId = p_latest.parts[part]
        p_source = f"- 決算期：{p_latest.periodEnd}、書類 ID：{p_docId}"
        p_blocks += [[f"### {title}"], [p_source]]
        if p_result.status != extraction.AVAILABLE:
            p_blocks.append([f"- {describeMissing(p_result.reason)}"])
            continue
        p_rows = [buildRow(row) for row in p_result.content["rows"]]
        p_blocks.append(markdown.buildTable(header, p_rows))
    return p_blocks


def buildPayRow(x_row: dict) -> tuple[str, str, str]:
    p_amount = formatAmount(x_row["amount"], figures.YEN)
    return x_row["category"], p_amount, describeText(x_row["people"])


def describeText(x_value: str | None) -> str:
    """材料の文字。人数は丸めも単位もなく、書類の数のまま出す。"""
    return describeMissing(NOT_IN_DOCUMENT) if x_value is None else x_value


def buildHoldingRow(x_row: dict) -> tuple[str, str]:
    """書類の合計。個人の合計と大きく違えば、印と個人の合計を添える。"""
    p_text = formatAmount(x_row["total"], figures.SHARES)
    p_values = (x_row["total"], x_row["people_total"], x_row["people_count"])
    if None not in p_values:
        p_total, p_peopleTotal, p_count = map(Decimal, p_values)
        if abs(p_total - p_peopleTotal) > HOLDING_TOLERANCE_PER_PERSON * p_count:
            p_people = formatAmount(x_row["people_total"], figures.SHARES)
            p_text += f"（{HOLDING_MISMATCH}、個人の合計：{p_people}）"
    return x_row["group"], p_text


def buildHolderRow(x_row: dict) -> tuple[str, str]:
    return describeText(x_row["name"]), formatHolderRatio(x_row["ratio"])


def formatHolderRatio(x_value: str | None) -> str:
    """持株比率は、書類と見比べられるように小数第2位まで（005-SPEC-07 の補足）。"""
    if x_value is None:
        return describeMissing(NOT_IN_DOCUMENT)
    with figures.exactContext():
        p_percent = Decimal(x_value).scaleb(2)
        p_rounded = p_percent.quantize(HOLDER_RATIO_STEP, rounding=ROUND_HALF_UP)
    return f"{p_rounded:,f}％"


def buildSummary(x_texts: Texts) -> list[list[str]]:
    return [
        ["## 7. まとめ"],
        [
            *x_texts.buildPoints("ここが優れている", "summary.strengths"),
            *x_texts.buildPoints("ここは要注意", "summary.concerns"),
        ],
    ]


def maskUnreadable(
    x_company: "JudgedCompany", x_findings: tuple, x_ruleIds: tuple[str, ...]
) -> list:
    """定性評価ファイルを読めない会社は、定性で決める x_ruleIds を読み取れないにする。"""
    if not x_company.assessmentProblem:
        return list(x_findings)
    return [
        replace(each, status=UNREADABLE, basis=verdict.UNREADABLE_ASSESSMENT)
        if each.ruleId in x_ruleIds
        else each
        for each in x_findings
    ]


def buildTiming(x_run: "JudgeRun", x_company: "JudgedCompany") -> list[list[str]]:
    """項目8。004 の内容、決算の合図、安全域の調整の目安（005-SPEC-23、24）。"""
    p_signals = ["- 決算の合図："]
    for finding in maskUnreadable(x_company, x_company.signals, ASSESSED_SIGNAL_IDS):
        p_text = verdict.describeFinding(finding)
        # 定性評価から出す合図は、下書きでなければ確定の内容。
        if (
            finding.ruleId in ASSESSED_SIGNAL_IDS
            and finding.status in signals.APPLIED_STATUSES.values()
            and not finding.isDraft
        ):
            p_text += f"（{CONFIRMED_MARK}）"
        p_signals += buildNested(p_text)
    p_title, p_lines = company_report.buildPricing(
        x_run.evaluateRun, x_company.evaluation, p_signals
    )
    return [p_title, [*p_lines, *buildSafetyMargin(x_run, x_company)]]


def buildSafetyMargin(x_run: "JudgeRun", x_company: "JudgedCompany") -> list[str]:
    """B-507 の文と、確定したフィルター②と堀の深さ。価格は変えない。"""
    p_rule = x_run.judgeRules.get(rules.SAFETY_RULE_ID)
    if isinstance(p_rule, evaluate_rules.RuleProblem):
        p_lines = [f"- 安全域の調整の目安：{figures.unreadableText(p_rule)}"]
    else:
        p_label = f"安全域の調整の目安（{rules.SAFETY_RULE_ID}）"
        p_lines = [f"- {p_label}：{p_rule.values['text']}"]
    p_assessment = x_company.assessment
    p_confirmed = None if p_assessment is None else p_assessment.confirmed
    for label, name in (
        ("フィルター②", "filters.moat.grade"),
        ("堀の深さ", "moat.depth"),
    ):
        if x_company.assessmentProblem:
            p_lines.append(f"  - {label}：{UNREADABLE}")
        elif p_confirmed is None:
            p_lines.append(f"  - {label}：{criteria.AWAITING}")
        else:
            p_value = qualitative.findValue(p_confirmed, name)
            p_lines.append(f"  - {label}（{CONFIRMED_MARK}）：{p_value}")
    return p_lines
