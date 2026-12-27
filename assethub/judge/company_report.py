"""会社のレポート（005-SPEC-13、005-SPEC-16、005-SPEC-25、005-SPEC-26）。

受け取った値を文字にするだけで、計算しない。定性評価ファイルの文章は、
書かれた文字のまま定性の欄にだけ入れる。
"""

from dataclasses import dataclass
from typing import TYPE_CHECKING

from assethub.evaluate import company_report, figures, markdown
from assethub.judge import qualitative, signals, verdict

if TYPE_CHECKING:
    from assethub.judge.service import JudgedCompany, JudgeRun

CONFIRMED_MARK = "確定"
UNREADABLE = "読み取れない"
ESTIMATE_MARK = "推定"
NEW_PERIOD = "確定の後に新しい決算がある"
NEW_DRAFT = "確定していない新しい下書きがある"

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

    def buildPoints(self, x_label: str, x_name: str) -> list[str]:
        """文章の一覧の欄。"""
        p_value = qualitative.findValue(self.content, x_name)
        p_items = p_value if isinstance(p_value, list) else []
        p_lines = [
            line
            for item in p_items
            if isWritten(item)
            for line in buildLines("  - ", item)
        ]
        if not p_lines:
            return [self.buildMissing(x_label)]
        return [f"- {x_label}（{self.mark}）：", *p_lines]

    def buildEstimates(self) -> list[str]:
        """推定の値。種類の順に出し、出典のある値に「推定」と出典を付ける。"""
        p_value = qualitative.findValue(self.content, qualitative.ESTIMATES_NAME)
        p_items = p_value if isinstance(p_value, list) else []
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
    p_value = p_value.rstrip("\n")
    return f"{p_value}（{ESTIMATE_MARK}、出典：{p_source.rstrip()}）"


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
        *buildBusiness(p_texts),
        *buildMarket(p_texts),
        *buildMoat(p_texts),
        *buildCompetition(p_texts),
        *buildFinance(p_texts),
        *buildSummary(p_texts),
        *buildTiming(p_texts),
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
        *(f"  - {reason}" for reason in p_explanation.reasons),
    ]
    if p_explanation.caught:
        p_lines.append("- 引っかかった項目：")
        p_lines += [f"  - {item}" for item in p_explanation.caught]
    p_provisional = p_verdict.provisional
    if p_provisional is not None:
        p_total = p_provisional.totalReason or f"B-310：{p_provisional.total}"
        p_zone = p_provisional.zoneReason or p_provisional.zone
        p_lines.append(f"- 仮の結果：{p_total}、価格の区分：{p_zone}")
    return [
        [f"# {x_company.name}（{x_company.code}）"],
        company_report.listSourceLines(x_run.evaluateRun, p_evaluation),
        p_lines,
        *buildMarks(x_company),
    ]


def buildMarks(x_company: "JudgedCompany") -> list[list[str]]:
    """定性評価の印（005-SPEC-16、005-SPEC-17）。なければ、まとまりもない。"""
    p_lines = []
    p_mark = x_company.newPeriodMark
    if p_mark is not None:
        p_lines.append(
            f"- {NEW_PERIOD}（確定したときの決算期：{p_mark.confirmedPeriodEnd}、"
            f"保存した直近の決算期：{p_mark.latestPeriodEnd}）"
        )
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
    return [["## 1. 総合判定"], p_lines]


def buildBusiness(x_texts: Texts) -> list[list[str]]:
    return [
        ["## 2. 事業のシンプルさと将来性"],
        [
            *x_texts.buildEntry("ビジネスモデル", "business.model"),
            *x_texts.buildEntry("10年後の存続性", "business.durability"),
        ],
    ]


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


def buildCompetition(x_texts: Texts) -> list[list[str]]:
    return [
        ["## 5. 競合他社との比較"],
        [
            *x_texts.buildEntry("主力領域・シェアの位置づけ", "competition.main_area"),
            *x_texts.buildEntry(
                "競争優位性・ポジショニングの違い", "competition.advantage"
            ),
        ],
    ]


def buildFinance(x_texts: Texts) -> list[list[str]]:
    return [
        ["## 6. 財務の健全性と稼ぐ力"],
        [
            *x_texts.buildEntry("収益性と安全性", "finance.comment"),
            *x_texts.buildEntry("経営陣の資本配分", "finance.management"),
        ],
    ]


def buildSummary(x_texts: Texts) -> list[list[str]]:
    return [
        ["## 7. まとめ"],
        [
            *x_texts.buildPoints("ここが優れている", "summary.strengths"),
            *x_texts.buildPoints("ここは要注意", "summary.concerns"),
        ],
    ]


def buildTiming(x_texts: Texts) -> list[list[str]]:
    p_lines = []
    for ruleId in ("B-703", "B-707"):
        p_lines += x_texts.buildEntry(f"{ruleId} の該当", f"signals.{ruleId}.applies")
        p_lines += x_texts.buildEntry(f"{ruleId} の根拠", f"signals.{ruleId}.basis")
    return [["## 8. 買い時の値段"], p_lines]
