"""架空の企業の値で、外部サービスの応答を組み立てる。"""

import io
import json
import zipfile
from xml.sax.saxutils import escape, quoteattr


def buildCompany(x_code, x_name="架空商事", x_sector="卸売業"):
    """上場企業の一覧の1行。"""
    return {
        "Date": "2026-12-22",
        "Code": x_code,
        "CoName": x_name,
        "S33": "6050",
        "S33Nm": x_sector,
    }


def buildBar(
    x_code, x_date, x_close=1000, x_adjClose=500, x_adjFactor=1, **x_overrides
):
    """日次の株価の1行。None は応答の null になる。

    四本値は、終値がなければ全部なし。x_overrides は応答の名前で上書きする。
    """
    p_hasBar = x_close is not None
    return {
        "Date": x_date,
        "Code": x_code,
        "O": 990 if p_hasBar else None,
        "H": 1010 if p_hasBar else None,
        "L": 980 if p_hasBar else None,
        "C": x_close,
        "AdjFactor": x_adjFactor,
        "AdjO": 495 if p_hasBar else None,
        "AdjH": 505 if p_hasBar else None,
        "AdjL": 490 if p_hasBar else None,
        "AdjC": x_adjClose,
        **x_overrides,
    }


def buildDocument(x_docId, x_seqNumber=1, **x_overrides):
    """EDINET の書類一覧の1行（有価証券報告書）。項目は応答の名前で上書きする。"""
    p_record = {
        "seqNumber": x_seqNumber,
        "docID": x_docId,
        "edinetCode": "E99999",
        "secCode": "99990",
        "ordinanceCode": "010",
        "docTypeCode": "120",
        "periodStart": "2025-04-01",
        "periodEnd": "2026-03-31",
        "submitDateTime": "2026-06-25 15:00",
        "parentDocID": None,
        "withdrawalStatus": "0",
        "docInfoEditStatus": "0",
        "disclosureStatus": "0",
        "xbrlFlag": "1",
    }
    p_record.update(x_overrides)
    return p_record


def buildWithdrawalNotice(x_docId, x_parentDocId, x_seqNumber=1):
    """取下書の行。府令コードや書類種別は空で返る。"""
    p_emptyKeys = (
        "edinetCode",
        "secCode",
        "ordinanceCode",
        "docTypeCode",
        "periodStart",
        "periodEnd",
    )
    return buildDocument(
        x_docId,
        x_seqNumber,
        **dict.fromkeys(p_emptyKeys),
        parentDocID=x_parentDocId,
        withdrawalStatus="1",
        xbrlFlag="0",
    )


def buildDocumentList(x_results, x_status="200", x_message="OK"):
    """EDINET の書類一覧の応答の本文。"""
    p_metadata = {"status": x_status, "message": x_message}
    p_payload = {"metadata": p_metadata, "results": x_results}
    return json.dumps(p_payload, ensure_ascii=False).encode()


def buildZip():
    """中身が1ファイルの、架空の書類の ZIP。"""
    p_buffer = io.BytesIO()
    with zipfile.ZipFile(p_buffer, "w") as p_zip:
        p_zip.writestr("XBRL/PublicDoc/dummy.xbrl", "<dummy/>")
    return p_buffer.getvalue()


# ここから XBRL の ZIP。フォルダとファイル名は EDINET の書類取得 API（type=1）の形。
XBRL_NAME = "jpcrp030000-asr-001_E99999-000_2026-03-31_01_2026-06-25"
PUBLIC_DOC = "XBRL/PublicDoc/"
COMPANY_PREFIX = "jpcrp030000-asr_E99999-000"
_TAXONOMY = "http://disclosure.edinet-fsa.go.jp/taxonomy/"
XBRL_NAMESPACES = {
    "jpdei_cor": _TAXONOMY + "jpdei/2013-08-31/jpdei_cor",
    "jppfs_cor": _TAXONOMY + "jppfs/2025-11-01/jppfs_cor",
    "jpcrp_cor": _TAXONOMY + "jpcrp/2025-11-01/jpcrp_cor",
    "jpigp_cor": _TAXONOMY + "jpigp/2025-11-01/jpigp_cor",
    COMPANY_PREFIX: "http://disclosure.edinet-fsa.go.jp/jpcrp030000/asr/001/E99999-000",
}
# 文脈 ID の先頭の部分と、その期間（1つなら時点、2つなら期間）。
XBRL_PERIODS = {
    "FilingDateInstant": ("2026-06-25",),
    "CurrentYearDuration": ("2025-04-01", "2026-03-31"),
    "CurrentYearInstant": ("2026-03-31",),
    "Prior1YearDuration": ("2024-04-01", "2025-03-31"),
    "Prior1YearInstant": ("2025-03-31",),
    # 経営指標の表は、当期と前期より前の年度の値も持つ。
    "Prior2YearDuration": ("2023-04-01", "2024-03-31"),
    "Prior2YearInstant": ("2024-03-31",),
}
# 文脈 ID の後ろに付く区分と、その軸。
XBRL_MEMBER_AXES = {
    "NonConsolidatedMember": "jppfs_cor:ConsolidatedOrNonConsolidatedAxis",
    "OrdinaryShareMember": "jpcrp_cor:ClassesOfSharesAxis",
    "ClassAPreferredSharesMember": "jpcrp_cor:ClassesOfSharesAxis",
    # 表の行の番号。自己株式等の表の行に付く。
    "Row1Member": "jpcrp_cor:SequentialNumbersAxis",
    "Row2Member": "jpcrp_cor:SequentialNumbersAxis",
    "Row3Member": "jpcrp_cor:SequentialNumbersAxis",
}
_XML_HEAD = '<?xml version="1.0" encoding="UTF-8"?>\n'
_LINK_NAMESPACES = (
    'xmlns:link="http://www.xbrl.org/2003/linkbase" '
    'xmlns:xlink="http://www.w3.org/1999/xlink"'
)


def buildFact(
    x_concept,
    x_value,
    x_context="CurrentYearInstant",
    x_name=None,
    x_decimals="-6",
    x_unit="JPY",
):
    """値1件。

    x_value が None なら「－」（nil）。x_unit が None なら数値でない項目。
    x_name があれば、本文の表にその見出しの行を作る。x_decimals が None なら付けない。
    """
    return {
        "concept": x_concept,
        "value": x_value,
        "context": x_context,
        "name": x_name,
        "decimals": x_decimals,
        "unit": x_unit,
    }


def buildShareClass(x_member, x_name):
    """株式の明細の「種類」の値。実物と同じく、提出日の時点にタグ付けする。"""
    return buildFact(
        "jpcrp_cor:ClassIssuedSharesTotalNumberOfSharesEtc",
        x_name,
        f"FilingDateInstant_{x_member}",
        x_unit=None,
    )


def buildScheduleTable(x_rows):
    """社債明細表の表。セルは文字か (文字, 結合する行数, 結合する列数)。"""
    p_lines = []
    for x_cells in x_rows:
        p_line = ""
        for x_cell in x_cells:
            p_text, p_rows, p_columns = (
                x_cell if isinstance(x_cell, tuple) else (x_cell, 1, 1)
            )
            # 実物のセルは、段落と文字の飾りで包まれる。改行は <br/> になる。
            p_body = "<br/>".join(escape(x_part) for x_part in p_text.split("\n"))
            p_line += (
                f'<td rowspan="{p_rows}" colspan="{p_columns}">'
                f"<p><span>{p_body}</span></p></td>"
            )
        p_lines.append(f"<tr>\n{p_line}\n</tr>")
    return f"<table><tbody>{''.join(p_lines)}</tbody></table>"


def buildBondSchedule(x_html, x_single=False, x_context="CurrentYearDuration"):
    """社債明細表のテキストブロック。x_single は単体の財務諸表の明細表。"""
    p_name = (
        "AnnexedDetailedScheduleOfCorporateBondsFinancialStatementsTextBlock"
        if x_single
        else "AnnexedConsolidatedDetailedScheduleOfCorporateBondsTextBlock"
    )
    return buildFact(f"jpcrp_cor:{p_name}", x_html, x_context, x_unit=None)


# 借入金等明細表の、9社の書類と同じ列の見出し。"\n" は改行（別の部品）になる。
DEBT_HEADER = (
    "区分",
    "当期首残高\n(百万円)",
    "当期末残高\n(百万円)",
    "平均利率\n(％)",
    "返済期限",
)


def buildDebtTable(x_rows, x_header=DEBT_HEADER):
    """借入金等明細表の表。x_rows は見出しより下の行（セルの並び）。

    セルは文字か (文字, 結合する行数, 結合する列数)。"<" で始まる文字は、
    欄の中の HTML としてそのまま入れる。
    """
    p_lines = []
    for x_cells in (x_header, *x_rows):
        p_line = ""
        for x_cell in x_cells:
            p_text, p_rows, p_columns = (
                x_cell if isinstance(x_cell, tuple) else (x_cell, 1, 1)
            )
            if p_text.startswith("<"):
                p_body = p_text
            else:
                p_parts = "<br/>".join(escape(x_part) for x_part in p_text.split("\n"))
                p_body = f"<p><span>{p_parts}</span></p>"
            p_line += f'<td rowspan="{p_rows}" colspan="{p_columns}">{p_body}</td>'
        p_lines.append(f"<tr>\n{p_line}\n</tr>")
    return f"<table><tbody>{''.join(p_lines)}</tbody></table>"


def buildDebtRow(x_name, x_current="－", x_prior="－"):
    """借入金等明細表の1行。列は DEBT_HEADER の並び。"""
    return (x_name, x_prior, x_current, "1.5", "－")


def buildDebtSchedule(x_html, x_single=False, x_context="CurrentYearDuration"):
    """借入金等明細表のテキストブロック。x_single は単体の財務諸表の明細表。"""
    p_name = (
        "AnnexedDetailedScheduleOfBorrowingsFinancialStatementsTextBlock"
        if x_single
        else "AnnexedConsolidatedDetailedScheduleOfBorrowingsTextBlock"
    )
    return buildFact(f"jpcrp_cor:{p_name}", x_html, x_context, x_unit=None)


def buildXbrlZip(
    x_facts,
    x_sections=None,
    x_labels=None,
    x_standard="Japan GAAP",
    x_consolidated=True,
    x_bodies=None,
    x_extraFiles=None,
    x_yearsBack=0,
):
    """架空の有価証券報告書の XBRL の ZIP。

    x_yearsBack は、すべての期間を何年前にするか。

    x_sections は {role 名: {合計の要素名: {内訳の要素名: 符号}}}（計算リンク）。
    x_labels は {要素名: 日本語の名前}（名称リンク）。
    x_bodies は本文の HTML の断片の並び。なければ x_facts の x_name から表を作る。
    x_extraFiles は {ZIP の中の名前: 中身}。同じ名前があれば置き換える。
    """
    p_dei = [
        buildFact(
            "jpdei_cor:AccountingStandardsDEI",
            x_standard,
            "FilingDateInstant",
            x_unit=None,
        ),
        buildFact(
            "jpdei_cor:WhetherConsolidatedFinancialStatementsArePreparedDEI",
            "true" if x_consolidated else "false",
            "FilingDateInstant",
            x_unit=None,
        ),
    ]
    p_bodies = x_bodies if x_bodies is not None else [_buildTable(x_facts)]
    p_files = {
        f"{PUBLIC_DOC}{XBRL_NAME}.xbrl": _buildInstance(
            [*p_dei, *x_facts], x_yearsBack
        ),
        f"{PUBLIC_DOC}{XBRL_NAME}_cal.xml": _buildCalculation(x_sections or {}),
        f"{PUBLIC_DOC}{XBRL_NAME}_lab.xml": _buildLabels(x_labels or {}, "ja"),
        f"{PUBLIC_DOC}{XBRL_NAME}_lab-en.xml": _buildLabels(
            dict.fromkeys(x_labels or {}, "English name"), "en"
        ),
    }
    for number, body in enumerate(p_bodies):
        p_fileName = f"010{number + 1}010_honbun_{XBRL_NAME}_ixbrl.htm"
        p_files[PUBLIC_DOC + p_fileName] = _buildInline(body)
    p_files.update(x_extraFiles or {})

    p_buffer = io.BytesIO()
    with zipfile.ZipFile(p_buffer, "w") as p_zip:
        for name, content in p_files.items():
            p_zip.writestr(name, content)
    return p_buffer.getvalue()


def _buildContext(x_contextId, x_yearsBack):
    p_base, *p_members = x_contextId.split("_")
    p_dates = [
        f"{int(x_date[:4]) - x_yearsBack}{x_date[4:]}"
        for x_date in XBRL_PERIODS[p_base]
    ]
    if len(p_dates) == 1:
        p_period = f"<xbrli:instant>{p_dates[0]}</xbrli:instant>"
    else:
        p_period = (
            f"<xbrli:startDate>{p_dates[0]}</xbrli:startDate>"
            f"<xbrli:endDate>{p_dates[1]}</xbrli:endDate>"
        )
    p_scenario = "".join(
        f'<xbrldi:explicitMember dimension="{XBRL_MEMBER_AXES[member]}">'
        f"jppfs_cor:{member}</xbrldi:explicitMember>"
        for member in p_members
    )
    if p_scenario:
        p_scenario = f"<xbrli:scenario>{p_scenario}</xbrli:scenario>"
    return (
        f'<xbrli:context id="{x_contextId}"><xbrli:entity>'
        '<xbrli:identifier scheme="http://disclosure.edinet-fsa.go.jp">'
        "E99999-000</xbrli:identifier></xbrli:entity>"
        f"<xbrli:period>{p_period}</xbrli:period>{p_scenario}</xbrli:context>"
    )


def _buildInstanceFact(x_fact):
    p_attributes = f' contextRef="{x_fact["context"]}"'
    if x_fact["unit"] is not None:
        p_attributes += f' unitRef="{x_fact["unit"]}"'
        if x_fact["decimals"] is not None and x_fact["value"] is not None:
            p_attributes += f' decimals="{x_fact["decimals"]}"'
    p_tag = x_fact["concept"]
    if x_fact["value"] is None:
        return f'<{p_tag}{p_attributes} xsi:nil="true"/>'
    return f"<{p_tag}{p_attributes}>{escape(str(x_fact['value']))}</{p_tag}>"


def _buildInstance(x_facts, x_yearsBack):
    p_namespaces = " ".join(
        f'xmlns:{prefix}="{uri}"' for prefix, uri in XBRL_NAMESPACES.items()
    )
    p_contextIds = dict.fromkeys(
        ["CurrentYearDuration", "Prior1YearDuration"]
        + [fact["context"] for fact in x_facts]
    )
    return (
        _XML_HEAD + '<xbrli:xbrl xmlns:xbrli="http://www.xbrl.org/2003/instance" '
        'xmlns:xbrldi="http://xbrl.org/2006/xbrldi" '
        'xmlns:xsi="http://www.w3.org/2001/XMLSchema-instance" '
        f"{p_namespaces}>"
        + "".join(_buildContext(contextId, x_yearsBack) for contextId in p_contextIds)
        + '<xbrli:unit id="JPY"><xbrli:measure>iso4217:JPY</xbrli:measure></xbrli:unit>'
        + "".join(_buildInstanceFact(fact) for fact in x_facts)
        + "</xbrli:xbrl>"
    )


def _buildHref(x_concept):
    p_prefix, p_name = x_concept.split(":")
    if p_prefix == COMPANY_PREFIX:
        return f"{XBRL_NAME}.xsd#{p_prefix}_{p_name}"
    return f"{XBRL_NAMESPACES[p_prefix]}.xsd#{p_prefix}_{p_name}"


def _buildLocator(x_concept):
    return (
        f'<link:loc xlink:type="locator" xlink:href="{_buildHref(x_concept)}" '
        f'xlink:label="{x_concept.replace(":", "_")}"/>'
    )


def _buildCalculation(x_sections):
    p_links = []
    for role, totals in x_sections.items():
        p_concepts = dict.fromkeys(
            concept for total, parts in totals.items() for concept in (total, *parts)
        )
        p_arcs = [
            '<link:calculationArc xlink:type="arc" '
            'xlink:arcrole="http://www.xbrl.org/2003/arcrole/summation-item" '
            f'xlink:from="{total.replace(":", "_")}" '
            f'xlink:to="{part.replace(":", "_")}" weight="{weight}"/>'
            for total, parts in totals.items()
            for part, weight in parts.items()
        ]
        p_links.append(
            '<link:calculationLink xlink:type="extended" xlink:role='
            f'"http://disclosure.edinet-fsa.go.jp/role/jppfs/{role}">'
            + "".join(_buildLocator(concept) for concept in p_concepts)
            + "".join(p_arcs)
            + "</link:calculationLink>"
        )
    return (
        f"{_XML_HEAD}<link:linkbase {_LINK_NAMESPACES}>"
        + "".join(p_links)
        + "</link:linkbase>"
    )


def _buildLabels(x_labels, x_language):
    p_parts = []
    for concept, name in x_labels.items():
        p_from = concept.replace(":", "_")
        p_parts.append(
            _buildLocator(concept) + '<link:label xlink:type="resource" '
            f'xlink:label="label_{p_from}" '
            'xlink:role="http://www.xbrl.org/2003/role/label" '
            f"xml:lang={quoteattr(x_language)}>{escape(name)}</link:label>"
            '<link:labelArc xlink:type="arc" '
            'xlink:arcrole="http://www.xbrl.org/2003/arcrole/concept-label" '
            f'xlink:from="{p_from}" xlink:to="label_{p_from}"/>'
        )
    return (
        f"{_XML_HEAD}<link:linkbase {_LINK_NAMESPACES}>"
        '<link:labelLink xlink:type="extended" '
        'xlink:role="http://www.xbrl.org/2003/role/link">'
        + "".join(p_parts)
        + "</link:labelLink></link:linkbase>"
    )


def buildInlineValue(x_concept, x_context="CurrentYearInstant", x_text="1,000"):
    """本文の中の値の印（インライン XBRL）。"""
    return (
        f'<ix:nonFraction name="{x_concept}" contextRef="{x_context}" '
        f'unitRef="JPY" decimals="-6">{escape(x_text)}</ix:nonFraction>'
    )


def _buildTable(x_facts):
    """見出しのある値を、同じ見出しごとに1行（見出し、値の列）にする。"""
    p_rows = {}
    for fact in x_facts:
        if fact["name"] is not None:
            p_value = buildInlineValue(fact["concept"], fact["context"])
            p_rows.setdefault(fact["name"], []).append(p_value)
    # 実物の見出しは、字下げの空白と入れ子の印を含む。
    return (
        "<table>"
        + "".join(
            f"<tr><td><p><span>\u3000{escape(name)}</span></p></td>"
            + "".join(f"<td><p><span>{value}</span></p></td>" for value in values)
            + "</tr>"
            for name, values in p_rows.items()
        )
        + "</table>"
    )


def _buildInline(x_body):
    p_namespaces = " ".join(
        f'xmlns:{prefix}="{uri}"' for prefix, uri in XBRL_NAMESPACES.items()
    )
    return (
        _XML_HEAD + '<html xmlns="http://www.w3.org/1999/xhtml" '
        'xmlns:ix="http://www.xbrl.org/2008/inlineXBRL" '
        f"{p_namespaces}><body>{x_body}</body></html>"
    )


def buildPage(x_records, x_paginationKey=None):
    """J-Quants の応答の本文。続きがあるときだけ pagination_key を入れる。"""
    p_payload = {"data": x_records}
    if x_paginationKey is not None:
        p_payload["pagination_key"] = x_paginationKey
    return json.dumps(p_payload, ensure_ascii=False).encode()


def buildStatement(x_code, x_number, x_date="2026-08-07", **x_overrides):
    """決算と予想の公表の1行（第1四半期の決算短信）。項目は応答の名前で上書きする。

    数は文字で、値がない項目は空の文字で返る。
    """
    p_record = {
        "DiscDate": x_date,
        "DiscTime": "15:00:00",
        "Code": x_code,
        "DiscNo": x_number,
        "DocType": "1QFinancialStatements_Consolidated_JP",
        "CurPerType": "1Q",
        "CurPerSt": "2026-04-01",
        "CurPerEn": "2026-06-30",
        "CurFYSt": "2026-04-01",
        "CurFYEn": "2027-03-31",
        "NxtFYSt": "",
        "NxtFYEn": "",
        "Sales": "1000",
        "OP": "200",
        "OdP": "210",
        "NP": "140",
        "FSales": "4000",
        "FOP": "800",
        "FOdP": "820",
        "FNP": "560",
        "NxFSales": "",
        "NxFOP": "",
        "NxFOdP": "",
        "NxFNp": "",
        "FSales2Q": "",
        "FOP2Q": "",
        "FOdP2Q": "",
        "FNP2Q": "",
        "NxFSales2Q": "",
        "NxFOP2Q": "",
        "NxFOdP2Q": "",
        "NxFNp2Q": "",
    }
    p_record.update(x_overrides)
    return p_record


def buildMargin(x_code, x_date, x_long=3000, x_short=2000, **x_overrides):
    """信用残高の1行。x_long と x_short は制度信用の買い残と売り残。"""
    p_record = {
        "PubDate": x_date,
        "Date": x_date,
        "Code": x_code,
        "IssType": "2",
        "ShrtVol": x_short + 100,
        "LongVol": x_long + 500,
        "ShrtNegVol": 100,
        "LongNegVol": 500,
        "ShrtStdVol": x_short,
        "LongStdVol": x_long,
    }
    p_record.update(x_overrides)
    return p_record
