"""「セクター比較」と「企業の詳細」の2つの画面（007-SPEC-02〜08）。

値は timing run、judge run と同じ計算と同じ文字の関数で出す。何も書き込まない。
"""

import re
import sqlite3
from contextlib import closing
from dataclasses import dataclass, replace
from html import escape
from urllib.parse import urlencode

from assethub import db
from assethub.evaluate import company_report as evaluate_report
from assethub.evaluate import comparison, markdown, overview_report
from assethub.judge import company_report as judge_report
from assethub.judge import sectors, summary_report
from assethub.judge.service import Deps
from assethub.screen import glossary
from assethub.screen.markup import Markup, splitSections
from assethub.timing import cli as timing_cli
from assethub.timing import judging, report, service, targets

APP_NAME = "企業分析"
CODE_PATTERN = re.compile(r"[0-9A-Za-z]{4}")
SEPARATOR_PATTERN = re.compile(r"[\s、,，]+")
SECTOR_TITLE = "セクター比較"
COMPANY_TITLE = "企業の詳細"
LIST_COMMAND = "python -m assethub data list"
NO_LIST = "企業の一覧が保存されていない"
# 企業の詳細で、はじめから開いておく章（timing の文書の見出しの初め）。
EXIT_SECTION = "5. 利確・撤退の目安"
OPEN_SECTIONS = ("1.", "5.")
SUMMARY_FIELDS = (
    "今が買い時か",
    "アドバイス",
    "価格",
    "25日線",
    "逆指値",
    "会社の質と価格",
    "計算した価格",
    "印",
    "失敗の理由",
)


class BadRequest(Exception):
    """入力の誤り。文は理由。"""


@dataclass(frozen=True)
class Listing:
    """選んだ業種の会社。一覧が保存されていなければ isMissing。"""

    companies: tuple[sectors.SectorCompany, ...] = ()
    isMissing: bool = False


def buildPage(x_title: str, x_body: str, x_markup: Markup | None = None) -> str:
    """頁の全体。"""
    p_tips = "" if x_markup is None else x_markup.buildTips()
    return (
        '<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(x_title)}｜{APP_NAME}</title>"
        '<link rel="icon" href="data:,"><link rel="stylesheet" href="/style.css">'
        '<script src="/screen.js" defer></script></head><body>'
        f'<header class="top"><a href="/">{APP_NAME}</a>'
        f"<small>{escape(report.ADVICE_NOTE)}</small></header>"
        f"<main>{x_body}</main>{p_tips}</body></html>"
    )


def buildErrorPage(x_reason: str) -> str:
    p_body = (
        f'<h1>表示できません</h1><p class="alert">{escape(x_reason)}</p>'
        '<p><a href="/">セクター比較へ戻る</a></p>'
    )
    return buildPage("表示できません", p_body)


def readCodes(x_texts: list[str]) -> list[str]:
    """入力の証券コード。空白と「、」で区切れる。同じコードは1つ。"""
    p_codes = [
        code for text in x_texts for code in SEPARATOR_PATTERN.split(text) if code
    ]
    for code in p_codes:
        if CODE_PATTERN.fullmatch(code) is None:
            raise BadRequest(f"証券コードは4文字の英数字で入れる：{code}")
    return list(dict.fromkeys(code.upper() for code in p_codes))


def readSector(x_text: str) -> str | None:
    if not x_text:
        return None
    p_sector = sectors.findSector(x_text)
    if p_sector is None:
        raise BadRequest(f"業種の名前が違う：{x_text}")
    return p_sector


def readPurchase(x_query: dict[str, list[str]]) -> judging.Purchase | None:
    """買値、根拠のラインの入力。期間は古い URL のために読むだけ。買値もラインも空なら指定なし。"""
    p_price, p_line = (
        getText(x_query, name).replace(",", "") for name in ("price", "line")
    )
    p_term = getText(x_query, "term")
    if not p_price and not p_line:
        return None
    try:
        if p_term not in ("", judging.SHORT_TERM, judging.LONG_TERM):
            raise timing_cli.UsageError
        p_purchase = judging.Purchase(term=p_term or None)
        if p_price:
            p_purchase = timing_cli.readPurchase(
                f"0={p_price}" + (f":{p_term}" if p_term else "")
            )[1]
        if p_line:
            p_purchase = replace(p_purchase, line=timing_cli.readLine(f"0={p_line}")[1])
    except timing_cli.UsageError:
        raise BadRequest(
            "買値と根拠のラインは0より大きい数字、期間は短期か長期で入れる"
        ) from None
    return p_purchase


def getText(x_query: dict[str, list[str]], x_name: str) -> str:
    return x_query.get(x_name, [""])[0].strip()


def loadListing(x_deps: Deps, x_sector: str | None) -> Listing:
    try:
        with closing(db.connectReadOnly(x_deps.dataDir / "assethub.db")) as p_conn:
            if not sectors.hasRow(p_conn, "SELECT 1 FROM company WHERE ? != ''", "-"):
                return Listing(isMissing=True)
            if x_sector is None:
                return Listing()
            return Listing(sectors.listSectorCompanies(p_conn, x_sector))
    except (sqlite3.Error, OSError):
        return Listing(isMissing=True)


# セクター比較


def buildSectorPage(x_deps: Deps, x_query: dict[str, list[str]]) -> str:
    p_sector = readSector(getText(x_query, "sector"))
    p_codes = readCodes([*x_query.get("code", []), getText(x_query, "extra")])
    p_markup = Markup(glossary.readNotes(x_deps.contextDir))
    p_listing = loadListing(x_deps, p_sector)
    p_parts = [f"<h1>{SECTOR_TITLE}</h1>"]
    if p_listing.isMissing:
        p_parts.append(
            f'<p class="alert">{NO_LIST}。先に {command(LIST_COMMAND)} を実行する</p>'
        )
    p_parts.append(buildRegistered(x_deps))
    p_parts.append(buildPicker(p_sector, p_listing, p_codes))
    if p_codes:
        p_run = service.runTiming(x_deps, p_codes, {})
        p_parts.append(buildResults(p_run, p_markup))
    return buildPage(SECTOR_TITLE, "".join(p_parts), p_markup)


def buildRegistered(x_deps: Deps) -> str:
    """価格を登録した会社をまとめて開くリンクと、読めない登録。"""
    p_targets = targets.readTargets(x_deps.dataDir)
    p_codes = [code for code in p_targets.entries if CODE_PATTERN.fullmatch(code)]
    p_link = ""
    if p_codes:
        p_url = f"/?{urlencode([('code', code) for code in p_codes])}"
        p_link = (
            f'<p><a href="{escape(p_url)}">価格を登録した{len(p_codes)}社を'
            "まとめて見る</a></p>"
        )
    return p_link + "".join(
        f'<p class="alert">{escape(each)}</p>' for each in p_targets.listProblems()
    )


def command(x_text: str) -> str:
    return f"<code>{escape(x_text)}</code>"


def buildPicker(x_sector: str | None, x_listing: Listing, x_codes: list[str]) -> str:
    """業種を選ぶ欄と、会社を選ぶ欄。"""
    p_options = "".join(
        f"<option{' selected' if name == x_sector else ''}>{escape(name)}</option>"
        for name in sectors.SECTORS
    )
    p_html = (
        '<form class="pick" action="/"><label>業種（東証33業種）'
        f'<select name="sector"><option value="">選ぶ</option>{p_options}</select>'
        "</label><button>会社を出す</button></form>"
    )
    p_listed = {each.code for each in x_listing.companies}
    p_extra = " ".join(code for code in x_codes if code not in p_listed)
    p_open = "" if x_codes else " open"
    p_sectorField = ""
    p_boxes = ""
    if x_sector is not None:
        p_sectorField = (
            f'<input type="hidden" name="sector" value="{escape(x_sector)}">'
        )
        p_boxes = buildBoxes(x_listing.companies, x_codes)
    return (
        f'{p_html}<details class="card"{p_open}><summary>比べる会社を選ぶ</summary>'
        f'<form class="companies" action="/">{p_sectorField}{p_boxes}'
        "<label>証券コードを直接入れる（空白で区切る）"
        f'<input name="extra" value="{escape(p_extra)}" autocomplete="off"'
        ' placeholder="例 5801 5803"></label>'
        '<button class="main">比べる</button></form></details>'
    )


def buildBoxes(x_companies: tuple[sectors.SectorCompany, ...], x_codes) -> str:
    """業種の会社。まだ選んでいなければ、財務と株価がある会社に印を付けておく。"""
    if not x_companies:
        return "<p>この業種の会社は一覧にない</p>"
    p_boxes = []
    for each in x_companies:
        p_isReady = each.hasFinancials and each.hasPrices
        p_isChecked = each.code in x_codes if x_codes else p_isReady
        p_gaps = [
            name
            for name, isSaved in (
                ("財務", each.hasFinancials),
                ("株価", each.hasPrices),
            )
            if not isSaved
        ]
        p_note = f"<small>{'と'.join(p_gaps)}がない</small>" if p_gaps else ""
        p_boxes.append(
            f'<label><input type="checkbox" name="code" value="{escape(each.code)}"'
            f"{' checked' if p_isChecked else ''}>"
            f"<span>{escape(each.name)} <small>{escape(each.code)}</small>"
            f"{p_note}</span></label>"
        )
    return f'<div class="boxes">{"".join(p_boxes)}</div>'


def buildResults(x_run: service.TimingRun, x_markup: Markup) -> str:
    p_judgeRun = x_run.judgeRun
    p_codes = [each.code for each in x_run.companies]
    p_failed = len(x_run.listFailed())
    p_parts = [
        "<h2>会社の一覧</h2>",
        (
            f'<p class="meta">{len(p_codes) - p_failed}社を表示、失敗{p_failed}社。'
            f"{evaluate_report.formatTime(x_run.startedAt)} に保存データから計算</p>"
        ),
        buildConclusions(p_judgeRun, x_markup),
        buildCompanyTable(x_run, p_codes, x_markup),
        "<h2>項目ごとの比較</h2>",
        *(
            buildMatrix(each, x_run, p_codes, x_markup)
            for each in p_judgeRun.evaluateRun.comparisons
        ),
    ]
    p_intro, p_compared = splitSections(
        overview_report.buildComparison(p_judgeRun.evaluateRun)
    )
    p_included = {each.sector for each in p_judgeRun.evaluateRun.comparisons}
    if not p_included:
        p_parts.append(x_markup.document(p_intro))
    # 表にした業種は上に出したので、残りの章だけを足す。
    p_parts += [
        section(title, body, x_markup)
        for title, body in p_compared
        if title not in p_included
    ]
    p_sections = splitSections(summary_report.buildSummary(p_judgeRun))[1]
    p_parts += [
        section(title, body, x_markup)
        for title, body in p_sections
        if title in ("区分の変化", "取得の命令", "ルールの版と読み取りの問題")
        or title.startswith("付記")
    ]
    return "".join(p_parts)


def buildConclusions(x_judgeRun, x_markup: Markup) -> str:
    """業種ごとの「投資対象」の順と「投資対象なし」。"""
    p_blocks = summary_report.buildSectors(x_judgeRun)
    if not p_blocks:
        return ""
    # 最初のまとまりは `##` の見出し。
    p_title = escape(p_blocks[0][0].lstrip("# "))
    p_text = markdown.joinBlocks(p_blocks[1:])
    return f'<div class="card"><h2>{p_title}</h2>{x_markup.document(p_text)}</div>'


def describeCompany(
    x_run: service.TimingRun, x_company: service.TimedCompany
) -> dict[str, str | tuple[str, ...] | None]:
    """会社の一覧の1社。{項目名: 文字か、縦に並べる文字}。"""
    p_judged = x_company.judged
    p_row = dict(
        zip(summary_report.HEADER, summary_report.buildRow(p_judged), strict=True)
    )
    p_timing = dict(
        zip(
            report.SUMMARY_HEADER,
            report.buildSummaryRow(x_run, x_company),
            strict=True,
        )
    )
    p_marks = [mark for mark in (p_row["印"], p_timing["印"]) if mark]
    p_found = {
        "社名": p_row["社名"],
        "業種": p_row["業種"],
        "会社の質と価格": (p_row["区分"], f"5段階評価：{p_row['5段階評価'] or '-'}"),
        "計算した価格": (
            *joinPairs(report.listCalculated(x_company)),
            f"割安度：{p_row['割安度'] or '-'}",
        ),
        "印": "、".join(p_marks) or None,
        "失敗の理由": p_row["失敗の理由"] or p_timing["失敗の理由"],
    }
    p_entry = x_company.entry
    if p_entry is None:
        return p_found
    return {
        **p_found,
        "今が買い時か": p_entry.result,
        "アドバイス": (*report.listAdvice(p_entry), *report.listMemos(p_entry)),
        "価格": (
            *joinPairs(report.listPrices(p_entry)),
            f"{x_company.timing.priceDate}の終値",
        ),
        "25日線": joinPairs(report.listLines(x_run, p_entry)),
        "逆指値": joinPairs(report.listStops(p_entry)),
    }


def joinPairs(x_pairs: list[tuple[str, str]]) -> tuple[str, ...]:
    return tuple(f"{label}：{text}" for label, text in x_pairs)


def buildCell(x_content: str | tuple[str, ...] | None, x_markup: Markup) -> str:
    if isinstance(x_content, tuple):
        return x_markup.lines(tuple(each or "-" for each in x_content))
    return x_markup.value(x_content or "-")


def buildCompanyTable(x_run, x_codes: list[str], x_markup: Markup) -> str:
    """会社の一覧。狭い画面では、1社を1枚の札にする。"""
    p_rows = [(each, describeCompany(x_run, each)) for each in x_run.companies]
    # どの会社にもない欄は出さない。
    p_fields = [
        name
        for name in SUMMARY_FIELDS
        if name not in ("印", "失敗の理由")
        or any(row.get(name) for each, row in p_rows)
    ]
    p_head = "".join(
        f'<th scope="col">{escape(name)}{x_markup.noteTip(name)}</th>'
        for name in p_fields
    )
    p_body = []
    for company, row in p_rows:
        p_cells = "".join(
            f'<td><span class="label">{escape(name)}{x_markup.noteTip(name)}</span>'
            f"<div>{buildCell(row.get(name), x_markup)}</div></td>"
            for name in p_fields
        )
        p_name = escape(row["社名"] or company.code)
        p_body.append(
            f'<tr><th scope="row"><a href="{escape(companyUrl(company.code, x_codes))}"'
            f">{p_name}</a> <small>{escape(company.code)}"
            f"{'・' + escape(row['業種']) if row['業種'] else ''}</small></th>"
            f"{p_cells}</tr>"
        )
    return (
        '<div class="scroll" tabindex="0"><table class="cards"><thead><tr>'
        f'<th scope="col">会社</th>{p_head}</tr></thead>'
        f"<tbody>{''.join(p_body)}</tbody></table></div>"
    )


def companyUrl(x_code: str, x_codes: list[str]) -> str:
    """比べる会社を引き継ぐ。順位は、比べた会社の中で決まるため。"""
    p_query = [("code", x_code), *(("with", code) for code in x_codes)]
    return f"/company?{urlencode(p_query)}"


def buildMatrix(
    x_comparison: comparison.SectorComparison, x_run, x_codes, x_markup: Markup
) -> str:
    """1業種の比較。行が項目、列が会社。"""
    p_names = {each.code: each.judged.name for each in x_run.companies}
    p_heads = []
    for code in x_comparison.included:
        p_marks = "、".join(x_comparison.marks.get(code, ()))
        p_mark = f"<small>{escape(p_marks)}</small>" if p_marks else ""
        p_heads.append(
            f'<th scope="col"><a href="{escape(companyUrl(code, x_codes))}">'
            f"{escape(p_names[code] or code)}</a>{p_mark}</th>"
        )
    p_rows = "".join(
        buildMatrixRow(column, x_comparison.included, x_markup)
        for column in x_comparison.columns
    )
    p_dropped = [
        ["証券コード", "社名", "理由"],
        *(
            [code, p_names[code] or "-", reason]
            for code, reason in x_comparison.dropped.items()
        ),
    ]
    p_table = "<h4>外した会社</h4>" + x_markup.table(p_dropped)
    return (
        f"<h3>{escape(x_comparison.sector)}</h3>"
        '<div class="scroll" tabindex="0"><table class="matrix"><thead><tr>'
        f'<th scope="col">項目</th><th scope="col">中央値</th>{"".join(p_heads)}'
        f"</tr></thead><tbody>{p_rows}</tbody></table></div>"
        f"{p_table if x_comparison.dropped else ''}"
    )


def buildMatrixRow(x_column: comparison.ComparisonColumn, x_codes, x_markup) -> str:
    p_median = f"順位なし（{x_column.problem}）"
    if x_column.problem is None:
        p_median = evaluate_report.formatCell(x_column.median, x_column.unit)
    p_cells = []
    for code in x_codes:
        p_value = evaluate_report.formatCell(x_column.values[code], x_column.unit)
        p_notes = []
        if code in x_column.ranks:
            p_rank = x_column.ranks[code]
            p_class = "rank first" if p_rank == 1 else "rank"
            p_notes.append(f'<span class="{p_class}">{p_rank}位</span>')
        if code in x_column.differences:
            p_difference = markdown.formatDifference(
                x_column.differences[code], x_column.unit
            )
            p_notes.append(f"<small>差 {escape(p_difference)}</small>")
        p_notes += [
            f"<small>{escape(mark)}</small>" for mark in x_column.marks.get(code, ())
        ]
        p_cells.append(
            f"<td>{x_markup.value(p_value)}<div>{' '.join(p_notes)}</div></td>"
        )
    return (
        f'<tr><th scope="row">{escape(x_column.label)}'
        f"{x_markup.noteTip(x_column.label)}</th>"
        f"<td>{x_markup.value(p_median)}</td>{''.join(p_cells)}</tr>"
    )


def section(x_title: str, x_body: str, x_markup: Markup, x_isOpen: bool = False) -> str:
    """たたんである章。"""
    # 買値を入れた後に、撤退の目安まで動く。
    p_id = ' id="exit"' if x_title == EXIT_SECTION else ""
    return (
        f'<details class="card"{p_id}{" open" if x_isOpen else ""}>'
        f"<summary>{escape(x_title)}</summary>{x_markup.document(x_body)}</details>"
    )


# 企業の詳細


def buildCompanyPage(x_deps: Deps, x_query: dict[str, list[str]]) -> str:
    p_codes = readCodes(x_query.get("code", []))
    if len(p_codes) != 1:
        raise BadRequest("証券コードを1つ指定する")
    p_code = p_codes[0]
    p_peers = readCodes(x_query.get("with", []))
    p_purchase = readPurchase(x_query)
    p_markup = Markup(glossary.readNotes(x_deps.contextDir))
    # 画面なしの実行と同じ順で計算する。
    p_all = p_peers if p_code in p_peers else [p_code, *p_peers]
    p_run = service.runTiming(
        x_deps, p_all, {} if p_purchase is None else {p_code: p_purchase}
    )
    p_company = next(each for each in p_run.companies if each.code == p_code)
    p_judged = p_company.judged
    p_name = p_judged.name or p_code
    p_back = f"/?{urlencode([('sector', p_judged.sector or ''), *(('code', code) for code in p_all)])}"
    p_parts = [
        f'<p><a href="{escape(p_back)}">← セクター比較</a></p>',
        (
            f"<h1>{escape(p_name)} <small>{escape(p_code)}"
            f"{'・' + escape(p_judged.sector) if p_judged.sector else ''}</small></h1>"
        ),
        buildCommands(p_company),
        buildPanels(p_run, p_company, p_markup),
    ]
    if p_company.entry is not None:
        p_parts.append(buildPrices(p_run, p_company, p_markup))
    if p_company.timing is not None:
        p_parts.append(buildPurchaseForm(p_code, p_peers, p_purchase))
        p_parts.append("<h2>買い方・利確・撤退と、買い時の根拠</h2>")
        p_parts += buildSections(
            report.buildCompany(p_run, p_company), p_markup, OPEN_SECTIONS
        )
    if p_company.evaluation is not None:
        p_parts.append("<h2>会社の質と価格の根拠</h2>")
        p_parts += buildSections(
            judge_report.buildCompanyReport(p_run.judgeRun, p_judged), p_markup, ()
        )
    return buildPage(p_name, "".join(p_parts), p_markup)


def buildCommands(x_company: service.TimedCompany) -> str:
    """足りないデータを取る命令。画面からは取得しない。"""
    p_commands = [x_company.judged.fetchCommand()]
    if x_company.data is not None and not x_company.data.states:
        p_commands.append(f"python -m assethub timing fetch {x_company.code}")
    p_items = "".join(f"<li>{command(each)}</li>" for each in p_commands if each)
    if not p_items:
        return ""
    return (
        '<div class="alert"><p>足りないデータがある。次の命令で取得する</p>'
        f"<ul>{p_items}</ul></div>"
    )


def buildPanels(x_run, x_company: service.TimedCompany, x_markup: Markup) -> str:
    """2つの判定を、混ぜずに並べる。"""
    p_judged = x_company.judged
    p_reasons = "、".join(x_company.failureReasons or p_judged.failureReasons)
    p_qualityBody = f"<p>{x_markup.value(p_reasons)}</p>"
    if x_company.evaluation is not None:
        p_head = splitSections(
            judge_report.buildCompanyReport(x_run.judgeRun, p_judged)
        )[0]
        p_qualityBody = x_markup.document(dropLines(p_head, ("- 区分：",)))
    p_kind = None if p_judged.verdict is None else p_judged.verdict.kind
    p_timingBody = f"<p>{x_markup.value(p_reasons)}</p>"
    p_result = None
    if x_company.timing is not None:
        p_result = x_company.entry.result
        p_head = splitSections(report.buildCompany(x_run, x_company))[0]
        p_timingBody = x_markup.document(
            dropLines(p_head, ("- 会社の質と価格：",)).replace(
                f"- 今が買い時か：{p_result}", "- 理由："
            )
        )
    return (
        '<div class="panels">'
        f"{panel('会社の質と価格', p_kind, p_qualityBody, x_markup)}"
        f"{panel('今が買い時か', p_result, p_timingBody, x_markup)}</div>"
    )


def dropLines(x_text: str, x_starts: tuple[str, ...]) -> str:
    """大きく出した行を、下の一覧から外す。"""
    return "\n".join(
        line for line in x_text.splitlines() if not line.startswith(x_starts)
    )


def panel(x_title: str, x_result: str | None, x_body: str, x_markup: Markup) -> str:
    p_result = x_markup.value(x_result) if x_result else "結果なし"
    return (
        f'<section class="card"><h2>{escape(x_title)}{x_markup.noteTip(x_title)}</h2>'
        f'<p class="verdict">{p_result}</p>{x_body}</section>'
    )


def buildPrices(x_run, x_company: service.TimedCompany, x_markup: Markup) -> str:
    p_row = describeCompany(x_run, x_company)
    p_items = "".join(
        f"<div><dt>{escape(name)}{x_markup.noteTip(name)}</dt>"
        f"<dd>{buildCell(p_row.get(name), x_markup)}</dd></div>"
        for name in ("価格", "25日線", "逆指値", "計算した価格")
    )
    return f'<dl class="prices card">{p_items}</dl>'


def buildPurchaseForm(
    x_code: str, x_peers: list[str], x_purchase: judging.Purchase | None
) -> str:
    """買値から撤退ラインを出す欄。買値は保存しない。"""
    p_hidden = f'<input type="hidden" name="code" value="{escape(x_code)}">' + "".join(
        f'<input type="hidden" name="with" value="{escape(code)}">' for code in x_peers
    )
    p_given = x_purchase or judging.Purchase()
    p_price, p_line = (
        "" if each is None else f"{each:f}" for each in (p_given.price, p_given.line)
    )
    return (
        f'<form class="card buy" action="/company#exit">{p_hidden}'
        "<label>買値（1株、円）"
        f'<input name="price" inputmode="decimal" autocomplete="off"'
        f' value="{escape(p_price)}"></label>'
        "<label>根拠にしたライン（円、なくてもよい）"
        f'<input name="line" inputmode="decimal" autocomplete="off"'
        f' value="{escape(p_line)}"></label>'
        "<button>撤退と利確の目安を出す</button><small>入れた値は保存しない</small></form>"
    )


def buildSections(
    x_text: str, x_markup: Markup, x_openStarts: tuple[str, ...]
) -> list[str]:
    p_sections = splitSections(x_text)[1]
    return [
        section(title, body, x_markup, title.startswith(tuple(x_openStarts)))
        for title, body in p_sections
    ]
