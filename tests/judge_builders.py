"""005: 架空の保存データを一時フォルダに作る道具。"""

from contextlib import closing
from dataclasses import replace
from datetime import date, datetime
from urllib.parse import urlsplit
from xml.sax.saxutils import escape

import yaml
from conftest import FakeClock, FakeOpener

from assethub import config, db
from assethub.clock import JST
from assethub.data import documents, store, xbrl
from assethub.data import service as data_service
from assethub.evaluate import evaluation, saved
from assethub.integrations import edinet
from assethub.judge import extraction, material_store, rules
from assethub.judge import service as judge_service
from tests import builders, evaluate_builders

PERIOD_END = date(2026, 3, 31)
TRADE_DATE = date(2026, 12, 24)
# 書類一覧を引いた日（偽の時計の今日）。
INDEX_DAY = date(2026, 12, 22)
FAKE_EDINET_KEY = "fake-edinet-key"

# spec §3「rules-params.yaml に足す項目」の内容。利用者が本物のファイルを
# 書き換えてもテストが変わらないように、ここに持つ。
JUDGE_RULE_LINES = {
    "C-201": "{grades: [S, A], unmet_total_as: B}",
    "C-203": "{grades: [B, C, D]}",
    "B-450": "{income_drop: 0.30}",
    "B-451": "{required: [BS-14, BS-9, BS-10]}",
    "B-704": "{repay_years_over: 4, debt_ratio_over: 0.80, rising_times: 3}",
    "B-705": "{consecutive_periods: 2}",
    "B-706": "{below: 1.0}",
}

# 文章の部分の名前と、書類の要素名（plan §1.3）。
TEXT_ELEMENTS = {
    "事業の内容": "DescriptionOfBusiness",
    "事業等のリスク": "BusinessRisks",
    "経営方針": "BusinessPolicyBusinessEnvironmentIssuesToAddressEtc",
    "経営者による分析": (
        "ManagementAnalysisOfFinancialPositionOperatingResultsAndCashFlows"
    ),
    "役員の状況": "InformationAboutOfficers",
    "役員の報酬": "RemunerationForDirectorsAndOtherOfficers",
    "大株主の状況": "MajorShareholders",
}


def buildTextSections():
    """全部の文章の部分がある、{部分の名前: HTML}。"""
    return {x_part: f"<p>{x_part}の架空の文章。</p>" for x_part in TEXT_ELEMENTS}


def buildTextFiling(x_sections):
    """{部分の名前: HTML} の書類。(読み取った書類, ZIP) を返す。"""
    p_facts = [
        builders.buildFact(
            f"jpcrp_cor:{TEXT_ELEMENTS[x_part]}TextBlock",
            x_html,
            "FilingDateInstant",
            x_unit=None,
        )
        for x_part, x_html in x_sections.items()
    ]
    p_zip = builders.buildXbrlZip(p_facts)
    return xbrl.read_filing(p_zip), p_zip


# 事業のメンバー。会社独自のものは接頭辞が会社のもの、標準のものは jpcrp_cor。
def buildCompanyMember(x_name):
    return f"{builders.COMPANY_PREFIX}:{x_name}ReportableSegmentMember"


OTHER_MEMBER = (
    "jpcrp_cor:OperatingSegmentsNotIncludedInReportableSegmentsAndOtherRevenue"
    "GeneratingBusinessActivitiesMember"
)
SEGMENT_AXIS = "jpcrp_cor:OperatingSegmentsAxis"
SALES = "jpcrp_cor:RevenuesFromExternalCustomers"


def buildSegmentFact(
    x_concept,
    x_value,
    x_member=None,
    x_rowName=None,
    x_year="CurrentYear",
    x_extraMember=None,
):
    """期間の値1件。x_value が None なら「－」。x_rowName は本文の表の行の名前。"""
    return {
        "concept": x_concept,
        "value": x_value,
        "member": x_member,
        "rowName": x_rowName,
        "year": x_year,
        "extraMember": x_extraMember,
    }


def buildSegmentFiling(x_facts, x_labels=None):
    """事業の区分を持つ書類。(読み取った書類, ZIP) を返す。

    x_labels は {メンバー: 日本語の名前}。
    """
    p_contexts = {}
    p_values = []
    p_rows = []
    for number, fact in enumerate(x_facts):
        p_contextId = f"c{number}"
        p_contexts[p_contextId] = fact
        p_concept = fact["concept"]
        p_unit = "" if "Description" in p_concept else ' unitRef="JPY" decimals="-6"'
        p_body = (
            ' xsi:nil="true"/>'
            if fact["value"] is None
            else f">{fact['value']}</{p_concept}>"
        )
        p_values.append(
            f'<{p_concept} contextRef="{p_contextId}"{p_unit}{p_body}',
        )
        if fact["rowName"] is not None:
            p_mark = builders.buildInlineValue(p_concept, p_contextId)
            p_rows.append(f"<tr><td>{fact['rowName']}</td><td>{p_mark}</td></tr>")
    p_contextXmls = [
        buildContextXml(
            p_id,
            builders.XBRL_PERIODS[f"{fact['year']}Duration"],
            listSegmentMembers(fact),
        )
        for p_id, fact in p_contexts.items()
    ]
    return buildFilingFromParts(p_contextXmls, p_values, p_rows, x_labels)


def listSegmentMembers(x_fact):
    if x_fact["member"] is None:
        return []
    p_members = [(SEGMENT_AXIS, x_fact["member"])]
    if x_fact["extraMember"] is not None:
        p_members.append(x_fact["extraMember"])
    return p_members


def buildFilingFromParts(x_contextXmls, x_values, x_rows, x_labels=None):
    """文脈、値、本文の表の行から書類を作る。(読み取った書類, ZIP) を返す。"""
    p_name = f"{builders.PUBLIC_DOC}{builders.XBRL_NAME}.xbrl"
    p_zip = builders.buildXbrlZip(
        [],
        x_labels=x_labels,
        x_bodies=[f"<table>{''.join(x_rows)}</table>"],
        x_extraFiles={p_name: buildInstance(x_contextXmls, x_values)},
    )
    return xbrl.read_filing(p_zip), p_zip


# 役員の報酬、持株、大株主の要素と区分。
PAY_AMOUNT = (
    "jpcrp_cor:TotalAmountOfRemunerationEtcRemunerationEtc"
    "ByCategoryOfDirectorsAndOtherOfficers"
)
PAY_PEOPLE = (
    "jpcrp_cor:NumberOfDirectorsAndOtherOfficersRemunerationEtc"
    "ByCategoryOfDirectorsAndOtherOfficers"
)
PAY_AXIS = "jpcrp_cor:CategoriesOfDirectorsAndOtherOfficersAxis"
HOLDING = "jpcrp_cor:NumberOfSharesHeldOrdinarySharesInformationAbout"
OFFICER_HOLDING = f"{HOLDING}DirectorsAndCorporateAuditors"
EXECUTIVE_HOLDING = f"{HOLDING}ExecutiveDirectors"
OFFICER_AXIS = "jpcrp_cor:DirectorsAndOtherOfficersAxis"
HOLDER_NAME = "jpcrp_cor:NameMajorShareholders"
HOLDER_RATIO = "jpcrp_cor:ShareholdingRatio"
HOLDER_AXIS = "jpcrp_cor:MajorShareholdersAxis"


def buildNumberFact(
    x_concept, x_value, x_period, x_member=None, x_rowName=None, x_unit="JPY"
):
    """区分を1つ持てる値1件。

    x_period は XBRL_PERIODS の名前。x_member は (軸, 区分)。
    x_value が None なら「－」。x_unit が None なら数値でない項目。
    """
    return {
        "concept": x_concept,
        "value": x_value,
        "period": x_period,
        "member": x_member,
        "rowName": x_rowName,
        "unit": x_unit,
    }


def buildPayFacts(x_category, x_amount, x_people, x_rowName, x_year="CurrentYear"):
    """役員の区分1つの、報酬の総額と人数。"""
    p_member = (PAY_AXIS, f"jpcrp_cor:{x_category}Member")
    return [
        buildNumberFact(
            p_concept, p_value, f"{x_year}Duration", p_member, x_rowName, x_unit="JPY"
        )
        for p_concept, p_value in ((PAY_AMOUNT, x_amount), (PAY_PEOPLE, x_people))
    ]


def buildHolding(x_concept, x_shares, x_person=None):
    """役員の持株数。x_person がなければ書類の合計。提出日の時点。"""
    p_member = None
    if x_person is not None:
        p_member = (OFFICER_AXIS, f"{builders.COMPANY_PREFIX}:{x_person}Member")
    return buildNumberFact(x_concept, x_shares, "FilingDateInstant", p_member)


def buildHolderFacts(x_rank, x_name, x_ratio, x_period="CurrentYearInstant"):
    """大株主の No x_rank の、名前と持株比率。"""
    p_member = (HOLDER_AXIS, f"jpcrp_cor:No{x_rank}MajorShareholdersMember")
    return [
        buildNumberFact(HOLDER_NAME, x_name, x_period, p_member, x_unit=None),
        buildNumberFact(HOLDER_RATIO, x_ratio, x_period, p_member),
    ]


def buildNumberFiling(x_facts):
    """buildNumberFact の値を持つ書類。(読み取った書類, ZIP) を返す。"""
    p_contextXmls = []
    p_values = []
    p_rows = []
    for number, fact in enumerate(x_facts):
        p_contextId = f"c{number}"
        p_members = [] if fact["member"] is None else [fact["member"]]
        p_period = builders.XBRL_PERIODS[fact["period"]]
        p_contextXmls.append(buildContextXml(p_contextId, p_period, p_members))
        p_concept = fact["concept"]
        p_unit = "" if fact["unit"] is None else ' unitRef="JPY"'
        p_body = (
            ' xsi:nil="true"/>'
            if fact["value"] is None
            else f">{escape(str(fact['value']))}</{p_concept}>"
        )
        p_values.append(f'<{p_concept} contextRef="{p_contextId}"{p_unit}{p_body}')
        if fact["rowName"] is not None:
            p_mark = builders.buildInlineValue(p_concept, p_contextId)
            p_rows.append(f"<tr><td>{fact['rowName']}</td><td>{p_mark}</td></tr>")
    return buildFilingFromParts(p_contextXmls, p_values, p_rows)


def buildInstance(x_contextXmls, x_values):
    p_namespaces = " ".join(
        f'xmlns:{prefix}="{uri}"' for prefix, uri in builders.XBRL_NAMESPACES.items()
    )
    p_current = builders.XBRL_PERIODS["CurrentYearDuration"]
    p_parts = [*x_contextXmls, buildContextXml("CurrentYearDuration", p_current)]
    p_parts.append(
        '<xbrli:unit id="JPY"><xbrli:measure>iso4217:JPY</xbrli:measure></xbrli:unit>'
    )
    p_parts.extend(
        f'<jpdei_cor:{p_name} contextRef="CurrentYearDuration">{p_value}'
        f"</jpdei_cor:{p_name}>"
        for p_name, p_value in (
            ("AccountingStandardsDEI", "Japan GAAP"),
            ("WhetherConsolidatedFinancialStatementsArePreparedDEI", "true"),
        )
    )
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" '
        'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f"{p_namespaces}>{''.join(p_parts)}{''.join(x_values)}</xbrli:xbrl>"
    )


def buildContextXml(x_contextId, x_period, x_members=()):
    """x_period は日付の組（1つなら時点、2つなら期間）。x_members は (軸, 区分)。"""
    p_scenario = "".join(
        f'<xbrldi:explicitMember dimension="{p_axis}">{p_member}'
        "</xbrldi:explicitMember>"
        for p_axis, p_member in x_members
    )
    if p_scenario:
        p_scenario = f"<xbrli:scenario>{p_scenario}</xbrli:scenario>"
    if len(x_period) == 1:
        p_period = f"<xbrli:instant>{x_period[0]}</xbrli:instant>"
    else:
        p_period = (
            f"<xbrli:startDate>{x_period[0]}</xbrli:startDate>"
            f"<xbrli:endDate>{x_period[1]}</xbrli:endDate>"
        )
    return (
        f'<xbrli:context id="{x_contextId}"><xbrli:entity>'
        '<xbrli:identifier scheme="http://disclosure.edinet-fsa.go.jp">'
        "E99999-000</xbrli:identifier></xbrli:entity>"
        f"<xbrli:period>{p_period}</xbrli:period>{p_scenario}</xbrli:context>"
    )


def saveMaterial(x_dataDir, x_code, x_year, x_built):
    """x_year 年3月期の書類から取り出した材料を、書類 ID「S〈年〉」で保存する。

    x_built は buildSegmentFiling などが返す (読み取った書類, ZIP)。
    """
    p_fetchedAt = datetime(2026, 12, 22, 9, 0, tzinfo=JST)
    p_document = material_store.MaterialDocument(
        f"S{x_year}",
        date(x_year, 3, 31),
        None,
        datetime(x_year, 6, 25, 15, 0, tzinfo=JST),
        p_fetchedAt,
        extraction.extractParts(*x_built),
    )
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        material_store.saveCompany(p_conn, x_code, [p_document])


def buildReport(x_docId, x_code, x_year, **x_overrides):
    """書類の索引の、x_year 年3月期の有価証券報告書の行。"""
    p_row = edinet.DocumentRow(
        doc_id=x_docId,
        edinet_code=f"E{x_code}0",
        sec_code=f"{x_code}0",
        doc_type="120",
        period_start=date(x_year - 1, 4, 1),
        period_end=date(x_year, 3, 31),
        submitted_at=datetime(x_year, 6, 25, 15, 0, tzinfo=JST),
        has_xbrl=True,
    )
    return replace(p_row, **x_overrides)


def buildCorrectionRow(x_docId, x_code, x_year, x_parentId):
    """書類の索引の、x_year 年3月期の有価証券報告書の訂正の行。決算期は空。"""
    return buildReport(
        x_docId,
        x_code,
        x_year,
        doc_type="130",
        parent_doc_id=x_parentId,
        period_start=None,
        period_end=None,
        submitted_at=datetime(x_year, 8, 1, 9, 0, tzinfo=JST),
    )


def saveIndex(x_dataDir, x_rows):
    """書類の索引に行を足す。withdrawn の行は、取下げの知らせになる。"""
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        p_scannedAt = datetime(2026, 12, 22, 9, 0, tzinfo=JST)
        documents.saveDay(p_conn, INDEX_DAY, x_rows, p_scannedAt)


def buildDocumentZip(x_text, x_without=()):
    """文章が「〈x_text〉の〈部分〉。」の書類の ZIP。x_without の部分はない。"""
    p_sections = {
        part: f"<p>{x_text}の{part}。</p>"
        for part in TEXT_ELEMENTS
        if part not in x_without
    }
    return buildTextFiling(p_sections)[1]


class DocumentOpener(FakeOpener):
    """書類の取得の偽物。呼ぶ順によらず、書類 ID に合う ZIP か例外を返す。"""

    def __init__(self, x_clock, x_documents):
        super().__init__(x_clock)
        self.documents = x_documents
        self.docIds = []

    def open(self, x_request, timeout=None):
        p_docId = urlsplit(x_request.full_url).path.rsplit("/", 1)[1]
        self.docIds.append(p_docId)
        p_found = self.documents[p_docId]
        if isinstance(p_found, BaseException):
            self.fail(p_found)
        else:
            self.reply(200, p_found, "application/octet-stream")
        return super().open(x_request, timeout)


def buildFetchDeps(x_clock, x_opener, x_dataDir, x_key=FAKE_EDINET_KEY):
    """偽の時計と通信と鍵を使う、材料の取得の部品。x_key が None なら鍵がない。"""
    p_settings = config.Settings(
        edinet_api_key=x_key,
        jquants_api_key=None,
        edinet_interval=3,
        jquants_interval=2,
        retry_waits=(5, 15, 45),
        rate_limit_wait=65,
        timeout=30,
        data_dir=x_dataDir,
    )
    return data_service.Deps(
        p_settings, x_clock, x_opener, x_clock.sleep, x_clock.monotonic
    )


def buildEstimate(x_kind, x_value=None, x_source="https://example.com/report"):
    """推定の値1件。"""
    p_value = f"{x_kind}の架空の値" if x_value is None else x_value
    return {"kind": x_kind, "value": p_value, "source": x_source}


def buildMoatType():
    return {"strength": "ある", "basis": "架空の根拠", "barrier": "架空の理由"}


def buildAssessment():
    """全部の欄が検査に通る、定性評価の draft / confirmed の中身。"""
    return {
        "rating": "A",
        "overview": "架空の総評の1文目。2文目。",
        "filters": {
            p_name: {"grade": "○", "reason": "架空の理由"}
            for p_name in ("business", "moat", "management")
        },
        "business": {"model": "架空のモデル", "durability": "架空の存続性"},
        "market": {
            "position": "架空の地位",
            "pricing_power": "架空の実証",
            "estimates": [
                buildEstimate(p_kind)
                for p_kind in ("市場シェア", "順位", "市場の大きさ")
            ],
        },
        "moat": {
            "depth": "深い",
            "brand": buildMoatType(),
            "switching": buildMoatType(),
            "network": buildMoatType(),
            "cost": buildMoatType(),
            "expansion": "架空の要因",
            "erosion": "架空の筋書き",
        },
        "competition": {"main_area": "架空の領域", "advantage": "架空の優位性"},
        "finance": {"comment": "架空の説明", "management": "架空の資本配分"},
        "summary": {
            "strengths": ["長所1", "長所2", "長所3"],
            "concerns": ["注意1", "注意2", "注意3"],
        },
        "signals": {
            "B-703": {"applies": "非該当", "basis": "架空の根拠"},
            "B-707": {"applies": "該当", "basis": "架空の根拠"},
        },
    }


def buildJudgeDeps(
    x_dataDir, x_now=datetime(2026, 12, 27, 10, 30, 15, 500000, tzinfo=JST)
):
    """偽の時計を使う、judge の命令の部品。"""
    return judge_service.Deps(x_dataDir, x_dataDir / "context", FakeClock(x_now))


def getDraftWorkPath(x_dataDir, x_code):
    return x_dataDir / "judge" / "work" / f"{x_code}-draft.yaml"


def getQualitativePath(x_dataDir, x_code):
    return x_dataDir / "judge" / "qualitative" / f"{x_code}.yaml"


def saveYaml(x_path, x_content):
    """x_content が文字ならそのまま、ほかは YAML にして書く。"""
    p_text = x_content if isinstance(x_content, str) else yaml.safe_dump(x_content)
    x_path.parent.mkdir(parents=True, exist_ok=True)
    x_path.write_text(p_text, encoding="utf-8")


def buildQualitative(x_code, **x_overrides):
    """確定した評価と、それを直した下書きを持つ定性評価ファイルの中身。"""
    p_confirmed = buildAssessment()
    p_confirmed["rating"] = "B"
    p_content = {
        "code": x_code,
        "name": "架空の会社",
        "status": "confirmed",
        "updated_at": "2026-10-01T09:00:00+09:00",
        "confirmed_at": "2026-10-01T09:00:00+09:00",
        "confirmed_period_end": "2026-03-31",
        "draft": buildAssessment(),
        "confirmed": p_confirmed,
    }
    p_content.update(x_overrides)
    return p_content


def buildYearMaterial(x_year, x_texts):
    """x_year 年3月期の、訂正を重ねた後の1年度分。

    x_texts は {部分の名前: 文章}。ない部分は「取り出せない」。
    """
    p_docId = f"S{x_year}"
    p_parts = {}
    for part in TEXT_ELEMENTS:
        if part in x_texts:
            p_result = extraction.PartResult(extraction.AVAILABLE, "", x_texts[part])
        else:
            p_result = extraction.buildUnavailable("該当の要素がない")
        p_parts[part] = (p_result, p_docId)
    return material_store.YearMaterial(date(x_year, 3, 31), p_docId, p_parts)


def buildJudgeRules(x_dir, x_changes=None, x_hasComparison=True):
    """JUDGE_RULE_LINES を書いた rules-params.yaml を読んだ JudgeRules。

    x_changes は {番号: 書く文字 か None（行なし）}。B-507 は読み取れないになる。
    x_hasComparison が False なら、rules-comparison.md を書かない。
    """
    x_dir.mkdir(exist_ok=True)
    if x_hasComparison:
        evaluate_builders.writeComparisonDocument(x_dir)
    p_lines = {**JUDGE_RULE_LINES, **(x_changes or {})}
    p_params = "".join(
        f"{p_ruleId}: {p_line}\n"
        for p_ruleId, p_line in p_lines.items()
        if p_line is not None
    )
    (x_dir / "rules-params.yaml").write_text(p_params, encoding="utf-8")
    return rules.readJudgeRules(x_dir)


def buildEvaluation(
    x_dir, x_years, x_sector="卸売業", x_ruleChanges=None, x_prices=None
):
    """架空の1社を x_dir に保存して評価した Evaluation と、使った 004 の Rules。

    x_years は {年度: {項目名: 値}}。書かない項目は値がない。
    x_ruleChanges は evaluate_builders.buildRules の x_changes と同じ。
    x_prices を省けば、TRADE_DATE の株価1つ。
    """
    x_dir.mkdir(exist_ok=True)
    p_rules = evaluate_builders.buildRules(x_dir, x_ruleChanges)
    with evaluate_builders.openSavedDb(x_dir) as p_conn:
        evaluate_builders.saveCompany(p_conn, "1001", x_sector=x_sector)
        for year, values in x_years.items():
            p_periodEnd = date(year + 1, 3, 31)
            evaluate_builders.saveYear(p_conn, "1001", p_periodEnd, values)
        p_prices = x_prices or [evaluate_builders.buildPrice(TRADE_DATE)]
        evaluate_builders.savePrices(p_conn, "1001", p_prices)
        p_saved = saved.loadCompany(p_conn, store.load_companies(p_conn), "1001")
    return evaluation.evaluateCompany(p_saved, p_rules, None), p_rules


def saveJudgeContext(x_contextDir, x_changes=None, x_evaluateChanges=None):
    """`judge run` が読む、3つのルールのファイル。

    x_changes は buildJudgeRules と同じで、7項目の行だけに効く。
    x_evaluateChanges は evaluate_builders.buildRules の x_changes と同じ。
    """
    x_contextDir.mkdir(parents=True, exist_ok=True)
    evaluate_builders.buildReportRules(x_contextDir, x_evaluateChanges)
    p_lines = {**JUDGE_RULE_LINES, **(x_changes or {})}
    p_judgeText = "".join(
        f"{p_ruleId}: {p_line}\n"
        for p_ruleId, p_line in p_lines.items()
        if p_line is not None
    )
    p_path = x_contextDir / "rules-params.yaml"
    p_path.write_text(
        p_path.read_text(encoding="utf-8") + p_judgeText, encoding="utf-8"
    )


def savePricedCompany(x_conn, x_code, x_sector, x_values=None):
    """打診買い価格を出せる5年度分の財務と、1日分の株価を持つ会社。

    x_values は、全部の年度で足すか差し替える {項目名: 値}。
    """
    saveSectorCompany(
        x_conn, x_code, f"架空の{x_code}社", x_sector, x_hasFinancials=False
    )
    p_values = {
        "net_income": 100_000,
        "equity": 1_000_000,
        "cash_and_deposits": 3_000_000,
        "securities": 0,
        "short_term_borrowings": 0,
        "commercial_papers": 0,
        "current_portion_of_long_term_borrowings": 0,
        "long_term_borrowings": 0,
        "bonds": 0,
        "lease_obligations": 0,
        "shares_issued": 100,
        "treasury_share_count": 0,
        "dividends_paid": 10_000,
        **(x_values or {}),
    }
    for year in range(PERIOD_END.year - 4, PERIOD_END.year + 1):
        evaluate_builders.saveYear(x_conn, x_code, date(year, 3, 31), p_values)


def saveSectorCompany(
    x_conn, x_code, x_name, x_sector, x_hasFinancials=True, x_hasPrices=True
):
    """一覧の1社と、指定に応じて1年度分の財務と1日分の株価を保存する。"""
    evaluate_builders.saveCompany(x_conn, x_code, x_name, x_sector)
    if x_hasFinancials:
        evaluate_builders.saveYear(x_conn, x_code, PERIOD_END)
    if x_hasPrices:
        p_price = evaluate_builders.buildPrice(TRADE_DATE)
        evaluate_builders.savePrices(x_conn, x_code, [p_price])
