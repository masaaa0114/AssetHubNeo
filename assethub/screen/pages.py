"""「セクター比較」と「企業の詳細」の2つの画面（007-SPEC-02〜08）。

値は timing run、judge run と同じ計算と同じ文字の関数で出す。書き込むのは、
操作のログだけ。
"""

import re
import sqlite3
from collections.abc import Iterable
from contextlib import closing
from dataclasses import dataclass, replace
from decimal import Decimal
from html import escape
from urllib.parse import urlencode

from assethub import db
from assethub.data import store
from assethub.evaluate import company_report as evaluate_report
from assethub.evaluate import comparison, figures, markdown, overview_report
from assethub.judge import company_report as judge_report
from assethub.judge import criteria, sectors, summary_report, verdict
from assethub.judge.service import Deps
from assethub.screen import glossary, margin_chart, oplog, target_form, year_table
from assethub.screen.markup import Markup, fold, splitSections
from assethub.timing import cli as timing_cli
from assethub.timing import entry as timing_entry
from assethub.timing import judging, report, saved, service, targets

APP_NAME = "FinScope"
LOGO = '<img src="/logo.svg" width="32" height="32" alt="">'
# 画面には出さない、毎回同じ注意の行。レポートのファイルには残る。
HIDDEN_NOTES = (f"- {report.NOT_COUNTED}", f"- {report.ADVICE_NOTE}")
RUN_TIME = "- 実行日時："
CODE_PATTERN = re.compile(r"[0-9A-Za-z]{4}")
SEPARATOR_PATTERN = re.compile(r"[\s、,，]+")
SECTOR_TITLE = "セクター比較"
PICK_TITLE = "会社を選ぶ"
COMPANY_TITLE = "企業の詳細"
# 「判定できない」の短い理由を、何が足りないか分かる文にする。
UNDETERMINABLE_REASONS = {
    criteria.AWAITING: "堀や経営者を見る定性評価を、まだ確定していない",
    figures.MISSING: "財務か株価を、まだ取得していない",
}
MEDIAN_HEAD = '<th scope="col">中央値</th>'
# (比較の表の行, Timing の項目)。
MARGIN_ROWS = (
    ("制度信用倍率", "marginRatio"),
    ("一般信用倍率", "generalMarginRatio"),
    ("合算信用倍率", "totalMarginRatio"),
)
# 価格の帯で、文字どうしをこれより近づけない（帯の幅に対する%）。
GAUGE_SPACE = 26
LIST_COMMAND = "python -m assethub data list"
# アドバイスの欄で、自分で書いたメモの行の初め。
MEMO_STARTS = ("ファンダ：", "テクニカル：")
UNLISTED = "一覧にない"
NO_LIST = "企業の一覧が保存されていない"
EXIT_SECTION = "5. 利確・撤退の目安"
# 企業の詳細で、1つ目のタブの左に出す章（timing の文書の見出しの初め）。
# 右には EXIT_SECTION、ほかの章は「業績・データ根拠」のタブに出す。
STRATEGY_SECTIONS = ("1.", "2.", "3.", "4.")
# 項目ごとの比較の下ではなく、「ルール・ログ」の中に出す章。
NOTE_SECTIONS = ("区分の変化", "取得の命令", "ルールの版と読み取りの問題")
SUMMARY_FIELDS = (
    "会社の質と価格",
    "今が買い時か",
    "アドバイス",
    "価格",
    "25日線",
    "逆指値",
    "割安度",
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


@dataclass(frozen=True)
class Frame:
    """頁の上の帯と、右から開く「ルール・ログ」に出すもの。"""

    # 「この画面の補足」の中身（HTML）。
    notes: str = ""
    # ルールを変えたら計算し直す画面か。
    isComputed: bool = False


def buildPage(
    x_title: str,
    x_body: str,
    x_markup: Markup | None = None,
    x_frame: Frame | None = None,
) -> str:
    """頁の全体。"""
    p_tips = "" if x_markup is None else x_markup.buildTips()
    p_frame = x_frame or Frame()
    p_computed = ' class="computed"' if p_frame.isComputed else ""
    return (
        '<!DOCTYPE html><html lang="ja"><head><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        f"<title>{escape(x_title)}｜{APP_NAME}</title>"
        '<link rel="icon" href="/logo.svg" type="image/svg+xml">'
        '<link rel="stylesheet" href="/style.css">'
        f'<script src="/screen.js" defer></script></head><body{p_computed}>'
        f'<header class="top"><a class="brand" href="/">{LOGO}{APP_NAME}</a>'
        '<a class="open-drawer" href="/rules" data-pane="rules">⚙ ルール・ログ</a>'
        '</header><div id="fetch-state" role="status" hidden></div>'
        f'<main id="content">{x_body}</main>'
        f"{buildDrawer(p_frame.notes)}{p_tips}</body></html>"
    )


def buildDrawer(x_notes: str) -> str:
    """右から開く欄。ルールとログの中身は、開いたときに /rules と /logs から読む。"""
    p_tabs = [("rules", "ルール", ""), ("logs", "操作ログ・エラー", "")]
    if x_notes:
        p_tabs.append(("notes", "この画面の補足", x_notes))
    p_buttons = "".join(
        f'<button type="button" role="tab" data-pane="{name}">{label}</button>'
        for name, label, body in p_tabs
    )
    p_panes = "".join(
        f'<div class="pane" role="tabpanel" data-pane="{name}"'
        f"{'' if body else f' data-source="/{name}"'} hidden>{body}</div>"
        for name, _label, body in p_tabs
    )
    return (
        '<dialog id="drawer" aria-label="ルール・ログ"><div class="drawer-head">'
        f'<div class="tabs" role="tablist">{p_buttons}</div>'
        '<button type="button" class="close">閉じる</button></div>'
        f'<div class="drawer-body">{p_panes}</div></dialog>'
    )


def buildErrorPage(x_reason: str, x_isLogged: bool = False) -> str:
    p_link = (
        '<a class="button open-drawer" href="/logs" data-pane="logs">ログを見る</a>'
        if x_isLogged
        else ""
    )
    p_body = (
        '<div class="error card"><div class="error-icon" aria-hidden="true">!</div>'
        f'<h1>表示できません</h1><p class="error-reason">{escape(x_reason)}</p>'
        f'<p><a class="button main" href="/">← セクター比較へ戻る</a> {p_link}</p></div>'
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


def loadListing(x_deps: Deps, x_sector: str | None, x_codes: list[str]) -> Listing:
    """業種の会社と、ほかの業種から選んである会社。財務と株価がある会社が先。"""
    try:
        with closing(db.connectReadOnly(x_deps.dataDir / "assethub.db")) as p_conn:
            if not sectors.hasRow(p_conn, "SELECT 1 FROM company WHERE ? != ''", "-"):
                return Listing(isMissing=True)
            p_companies = []
            if x_sector is not None:
                p_companies += sectors.listSectorCompanies(p_conn, x_sector)
            p_listed = {each.code for each in p_companies}
            p_others = [code for code in x_codes if code not in p_listed]
            p_names = store.load_companies(p_conn) if p_others else {}
            p_companies += [
                sectors.checkSaved(
                    p_conn,
                    code,
                    p_names[code].name if code in p_names else UNLISTED,
                )
                for code in p_others
            ]
            p_companies.sort(
                key=lambda x_each: not (x_each.hasFinancials and x_each.hasPrices)
            )
            return Listing(tuple(p_companies))
    except (sqlite3.Error, OSError):
        return Listing(isMissing=True)


# セクター比較


def buildSectorPage(x_deps: Deps, x_query: dict[str, list[str]]) -> str:
    """比べている会社の一覧と、業種ごとの比較。指定がなければ、価格を登録した会社。"""
    p_targets = targets.readTargets(x_deps.dataDir)
    p_registered = [code for code in p_targets.entries if CODE_PATTERN.fullmatch(code)]
    p_codes = readCodes(x_query.get("code", [])) or readCodes(p_registered)
    p_markup = Markup(glossary.readNotes(x_deps.contextDir))
    p_listing = loadListing(x_deps, None, p_codes)
    p_parts = [f"<h1>{SECTOR_TITLE}</h1>"]
    if p_listing.isMissing:
        p_parts.append(buildNoList())
    p_parts += [
        f'<p class="alert">{escape(each)}</p>' for each in p_targets.listProblems()
    ]
    p_parts.append(buildChooser(p_listing, p_codes))
    if not p_codes:
        return buildPage(SECTOR_TITLE, "".join(p_parts), p_markup)
    p_run = service.runTiming(x_deps, p_codes, {})
    p_parts.append(buildResults(p_run, p_markup))
    p_notes = buildNotes(p_run, p_markup)
    recordRun(
        x_deps, SECTOR_TITLE, f"指定 {'、'.join(p_codes)}", p_run, p_run.companies
    )
    return buildPage(
        SECTOR_TITLE,
        "".join(p_parts),
        p_markup,
        Frame(p_notes, isComputed=True),
    )


def buildPickPage(x_deps: Deps, x_query: dict[str, list[str]]) -> str:
    """選び直す欄の中に読み込む、業種の会社（sector）か指定の会社（code）。"""
    p_sector = readSector(getText(x_query, "sector"))
    p_codes = readCodes(x_query.get("code", []))
    p_listing = loadListing(x_deps, p_sector, p_codes)
    p_body = buildBoxes(p_listing.companies, p_codes)
    if p_listing.isMissing:
        p_body = buildNoList()
    elif not p_listing.companies:
        p_body = "<p>この業種の会社は一覧にない</p>"
    return buildPage(PICK_TITLE, p_body)


def buildNoList() -> str:
    return f'<p class="alert">{NO_LIST}。先に {command(LIST_COMMAND)} を実行する</p>'


def resultUrl(x_codes: list[str]) -> str:
    return f"/?{urlencode([('code', code) for code in x_codes])}"


def recordRun(x_deps: Deps, x_name: str, x_detail: str, x_run, x_companies) -> None:
    """計算した操作を、その間に出た失敗と読み取りの問題と一緒に残す。"""
    p_failed = [each for each in x_companies if each.failureReasons]
    p_lines = [
        (oplog.ERROR, each.code, "、".join(each.failureReasons)) for each in p_failed
    ]
    p_lines += [
        (oplog.ERROR, "ルールと登録", problem)
        for problem in dict.fromkeys(
            (
                *summary_report.listReadingProblems(x_run.judgeRun),
                *report.listProblems(x_run),
            )
        )
    ]
    p_count = len(x_companies) - len(p_failed)
    p_ending = f"{p_count}社を表示、失敗{len(p_failed)}社"
    oplog.record(x_deps, x_name, x_detail, p_lines, p_ending)


def command(x_text: str) -> str:
    return f"<code>{escape(x_text)}</code>"


def buildChooser(x_listing: Listing, x_codes: list[str]) -> str:
    """今比べている会社と、会社を足す欄。足す会社は、画面を移らずに読み込む。"""
    # 一覧の表と同じ並び。
    p_companies = sorted(
        x_listing.companies, key=lambda x_each: x_codes.index(x_each.code)
    )
    p_summary = "比べる会社を選ぶ"
    if x_codes:
        p_summary = f"比べる会社を選び直す（今は{len(x_codes)}社）"
    return (
        f'<details class="card chooser"{"" if x_codes else " open"}>'
        f"<summary>{p_summary}</summary>"
        '<form class="compare" action="/" autocomplete="off">'
        '<h3>会社を追加する</h3><div class="by-code"><label class="sector">'
        '銘柄コード（空白で区切ると、まとめて足せる）<input type="text"'
        ' placeholder="例：7203 6758"></label>'
        '<button type="button" class="add-code">追加</button>'
        '<p class="code-message" role="status"></p></div>'
        '<div class="candidates" aria-live="polite"></div>'
        "<h3>今比べている会社</h3>"
        '<p class="none" hidden>まだない。上の銘柄コードから足す</p>'
        f'<div class="chosen-list">{buildBoxes(p_companies, x_codes)}</div>'
        '<div class="actions"><button class="main">選んだ会社で比べる</button>'
        '<button type="button" class="fetch chosen" hidden></button>'
        "</div></form></details>"
    )


def buildBoxes(x_companies: Iterable[sectors.SectorCompany], x_codes) -> str:
    """印を付けて選ぶ会社の並び。x_codes の会社には印を付けておく。"""
    p_boxes = []
    for each in x_companies:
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
            '<div class="box"><label><input type="checkbox" name="code"'
            f' value="{escape(each.code)}"'
            f"{' checked' if each.code in x_codes else ''}{' data-lacking' if p_gaps else ''}>"
            f"<span><b>{escape(each.name)}</b> <small>{escape(each.code)}</small>"
            f"{p_note}</span></label>{fetchButton([each.code]) if p_gaps else ''}</div>"
        )
    return f'<div class="boxes">{"".join(p_boxes)}</div>'


def buildResults(x_run: service.TimingRun, x_markup: Markup) -> str:
    p_judgeRun = x_run.judgeRun
    p_codes = [each.code for each in x_run.companies]
    p_failed = len(x_run.listFailed())
    p_lacking = [
        each.code for each in x_run.companies if each.judged.fetchCommand() is not None
    ]
    p_gaps = ""
    if p_lacking:
        p_gaps = (
            f'<div class="alert gaps"><p>{len(p_lacking)}社はデータがない</p>'
            f"{fetchButton(p_lacking, f'{len(p_lacking)}社のデータを取得')}</div>"
        )
    p_marginless = [
        each.code
        for each in x_run.companies
        if each.code not in p_lacking and isMarginLacking(each)
    ]
    if p_marginless:
        p_gaps += (
            f'<div class="alert gaps"><p>{len(p_marginless)}社は、信用残高か'
            "売買高をまだ取得していない</p>"
            f"{fetchButton(p_marginless, f'{len(p_marginless)}社の信用残高と売買高を取得')}</div>"
        )
    p_list = (
        f'<p class="meta">{len(p_codes) - p_failed}社を表示、失敗{p_failed}社 ／ '
        f"{x_run.startedAt:%Y-%m-%d %H:%M} に保存データから計算</p>"
        f"{p_gaps}{buildCompanyTable(x_run, p_codes, x_markup)}"
    )
    p_sectors = buildConclusions(p_judgeRun, x_markup) + "".join(
        buildSectors(x_run, p_codes, x_markup)
    )
    return (
        fold("会社の一覧", "<h2>会社の一覧</h2>", p_list)
        + buildCrossing(x_run, p_codes, x_markup)
        + fold("業種ごとの比較", "<h2>業種ごとの比較</h2>", p_sectors)
    )


def compareCompanies(x_run: service.TimingRun, x_companies):
    """画面に出す項目での比較。計算できた会社が1社もなければ None。"""
    p_evaluations = tuple(
        each.evaluation for each in x_companies if each.evaluation is not None
    )
    if not p_evaluations:
        return None
    return comparison.compareSector(
        p_evaluations,
        {
            each.code: describeFailure(each)
            for each in x_companies
            if each.evaluation is None
        },
        x_run.judgeRun.evaluateRun.rules,
        comparison.SCREEN_RULES,
    )


def describeFailure(x_company: service.TimedCompany) -> str:
    return "、".join(x_company.failureReasons or x_company.judged.failureReasons)


def buildCrossing(x_run: service.TimingRun, x_codes, x_markup: Markup) -> str:
    """業種をまたいだ、全部の会社の比較。業種が1つだけなら、下の表と同じなので出さない。"""
    p_sectors = {each.judged.sector for each in x_run.companies}
    p_compared = compareCompanies(x_run, x_run.companies)
    if len(p_sectors) < 2 or p_compared is None:
        return ""
    p_matrix = buildMatrix(p_compared, x_run, x_codes, x_markup, x_hasSectors=True)
    p_fold = fold("業種をまたいだ比較", "<h2>業種をまたいだ比較</h2>", p_matrix)
    return f'<section class="crossing">{p_fold}</section>'


def buildSectors(x_run: service.TimingRun, x_codes, x_markup: Markup) -> list[str]:
    """会社の一覧に出てきた順の、業種ごとの比較。1社だけの業種も、値を出す。"""
    p_sectors = {}
    for each in x_run.companies:
        p_sectors.setdefault(each.judged.sector, []).append(each)
    p_parts = []
    for sector, companies in p_sectors.items():
        p_add = ""
        if sectors.findSector(sector or "") is not None:
            p_add = (
                '<button type="button" class="add-peer" data-sector="'
                f'{escape(sectors.findSector(sector))}">この業種の会社を追加</button>'
            )
        p_name = sector or "業種が分からない"
        p_title = f"<h3>{escape(p_name)} <small>{len(companies)}社</small></h3>"
        p_compared = compareCompanies(x_run, companies)
        if p_compared is not None:
            p_body = buildMatrix(p_compared, x_run, x_codes, x_markup)
        else:
            p_body = "".join(
                f"<p>{escape(each.judged.name or each.code)}："
                f"{x_markup.value(describeFailure(each) or '-')}</p>"
                for each in companies
            )
        p_fold = fold(f"業種：{p_name}", p_title, p_body, p_add)
        p_parts.append(f'<section class="sector-block">{p_fold}</section>')
    return p_parts


def buildNotes(x_run: service.TimingRun, x_markup: Markup) -> str:
    """「ルール・ログ」の中の「この画面の補足」。"""
    p_judgeRun = x_run.judgeRun
    p_included = {each.sector for each in p_judgeRun.evaluateRun.comparisons}
    p_compared = splitSections(overview_report.buildComparison(p_judgeRun.evaluateRun))
    p_sections = splitSections(summary_report.buildSummary(p_judgeRun))
    return "".join(
        fold(f"補足：{title}", f"<h2>{escape(title)}</h2>", x_markup.document(body))
        for title, body in (
            # 表にした業種は画面に出したので、残りの章だけを足す。
            *(each for each in p_compared[1] if each[0] not in p_included),
            *(
                each
                for each in p_sections[1]
                if each[0] in NOTE_SECTIONS or each[0].startswith("付記")
            ),
        )
    )


def buildConclusions(x_judgeRun, x_markup: Markup) -> str:
    """業種ごとの「投資対象」の順と「投資対象なし」。"""
    p_blocks = summary_report.buildSectors(x_judgeRun)
    if not p_blocks:
        return ""
    # 最初のまとまりは `##` の見出し。
    p_title = escape(p_blocks[0][0].lstrip("# "))
    p_text = markdown.joinBlocks(p_blocks[1:])
    p_fold = fold("業種ごとの結論", f"<h2>{p_title}</h2>", x_markup.document(p_text))
    return f'<div class="card">{p_fold}</div>'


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
        "会社の質と価格": (
            p_row["区分"],
            f"5段階評価：{p_row['5段階評価'] or '-'}",
            *explainUndeterminable(p_judged.verdict),
        ),
        "割安度": (p_row["割安度"] or "-",),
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
        # 結果のすぐ下に理由を出す。アドバイスの欄で同じ文を繰り返さない。
        **(
            {
                "今が買い時か": (p_entry.result, f"理由：{p_entry.advice}"),
                "アドバイス": (
                    *report.listAdvice(p_entry)[1:],
                    *report.listMemos(p_entry),
                ),
            }
            if p_entry.result == judging.UNDETERMINABLE
            else {}
        ),
        "価格": (
            *joinPairs(report.listPrices(p_entry)),
            f"{x_company.timing.priceDate}の終値",
            *([p_entry.source] if p_entry.source else []),
        ),
        # 判定に使っていないときだけ、計算した価格も並べる。
        "割安度": (
            *p_found["割安度"],
            *(
                f"計算した{each}"
                for each in joinPairs(report.listCalculated(x_company))
                if p_entry.source == timing_entry.OWN
            ),
        ),
        "25日線": joinPairs(report.listLines(x_run, p_entry)),
        "逆指値": joinPairs(report.listStops(p_entry)),
    }


def explainUndeterminable(x_verdict: verdict.Verdict | None) -> tuple[str, ...]:
    """「判定できない」の理由と、数字だけで出せた仮の結果。ほかの区分では空。"""
    if x_verdict is None or x_verdict.kind != verdict.UNDETERMINABLE:
        return ()
    p_lines = [
        f"理由：{UNDETERMINABLE_REASONS.get(x_verdict.reason, x_verdict.reason)}"
    ]
    p_found = x_verdict.provisional
    if p_found is not None:
        for label, text, reason in (
            ("財務の合格ライン（仮）", p_found.total, p_found.totalReason),
            ("価格の区分（仮）", p_found.zone, p_found.zoneReason),
        ):
            # 理由の文は、結果と同じ言葉で始まることがある。2回は出さない。
            p_reason = reason.removeprefix("B-310：").removeprefix(text).lstrip("、")
            if p_reason.startswith("（") and p_reason.endswith("）"):
                p_reason = p_reason[1:-1]
            p_lines.append(f"{label}：{text}" + (f"（{p_reason}）" if p_reason else ""))
    return tuple(p_lines)


def joinPairs(x_pairs: list[tuple[str, str]]) -> tuple[str, ...]:
    return tuple(f"{label}：{text}" for label, text in x_pairs)


def buildCell(
    x_content: str | tuple[str, ...] | None, x_markup: Markup, x_name: str = ""
) -> str:
    """1つの欄。x_name は項目名で、行ごとの見た目を決める。"""
    if x_name == "割安度" and isinstance(x_content, tuple):
        p_rest = x_markup.lines(x_content[1:]) if x_content[1:] else ""
        return f"<div>{x_markup.number(x_content[0], True)}</div>{p_rest}"
    if x_name == "価格" and isinstance(x_content, tuple):
        # 項目名のない行は、いつの終値か、どう決めた価格かの補足。
        p_prices = tuple(each for each in x_content if "：" in each)
        p_notes = "".join(
            f'<div class="side">{escape(each)}</div>'
            for each in x_content
            if "：" not in each
        )
        return x_markup.lines(p_prices) + p_notes
    if x_name == "アドバイス" and isinstance(x_content, tuple):
        return buildAdvice(x_content, x_markup)
    if isinstance(x_content, tuple):
        return x_markup.lines(tuple(each or "-" for each in x_content))
    return x_markup.value(x_content or "-")


def buildAdvice(x_lines: tuple[str, ...], x_markup: Markup) -> str:
    """することを先に大きく出し、自分で書いたメモはたたむ。"""
    p_memos = tuple(each for each in x_lines if each.startswith(MEMO_STARTS))
    p_actions = tuple(each for each in x_lines if each not in p_memos)
    p_html = f'<div class="action">{x_markup.lines(p_actions)}</div>'
    if p_memos:
        p_html += (
            '<details class="long memo"><summary>メモを読む</summary>'
            f"{x_markup.lines(p_memos)}</details>"
        )
    return p_html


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
            f"<div>{buildCell(row.get(name), x_markup, name)}"
            f"{buildMiniGauge(company.entry) if name == '価格' else ''}"
            f"{buildTargetLink(company, x_codes) if name == '今が買い時か' else ''}"
            "</div></td>"
            for name in p_fields
        )
        p_name = escape(row["社名"] or company.code)
        p_body.append(
            f'<tr data-code="{escape(company.code)}"><th scope="row">'
            f'<a href="{escape(companyUrl(company.code, x_codes))}"'
            f">{p_name}</a> <small>{escape(company.code)}"
            f"{'・' + escape(row['業種']) if row['業種'] else ''}</small>"
            f"{fetchButton([company.code]) if company.judged.fetchCommand() else ''}</th>"
            f"{p_cells}</tr>"
        )
    return (
        '<div class="scroll" tabindex="0"><table class="cards"><thead><tr>'
        f'<th scope="col">会社</th>{p_head}</tr></thead>'
        f"<tbody>{''.join(p_body)}</tbody></table></div>"
    )


def buildTargetLink(x_company: service.TimedCompany, x_codes: list[str]) -> str:
    """価格を計算できない会社から、自分で決める欄へのリンク。"""
    if x_company.entry is None or x_company.entry.target is not None:
        return ""
    p_url = escape(f"{companyUrl(x_company.code, x_codes)}#target")
    return f'<a class="button to-target" href="{p_url}">自分で価格を決める</a>'


@dataclass(frozen=True)
class Mark:
    """価格の帯に置く1つの価格。place は左からの割合（%）。"""

    label: str
    price: Decimal
    place: Decimal


def listGaugeMarks(x_entry, x_hasUpper: bool) -> list[Mark]:
    """判定に使う価格と終値の位置。どちらかがなければ空。"""
    if x_entry is None or x_entry.target is None:
        return []
    if x_entry.close.status != figures.HAS_VALUE:
        return []
    p_prices = [
        (label, Decimal(getattr(x_entry.target, name)))
        for name, label in targets.PRICE_FIELDS
    ]
    p_prices.append(("現在値", Decimal(x_entry.close.value)))
    if x_hasUpper and x_entry.upper.status == figures.HAS_VALUE:
        p_prices.append(("25日線の上限", Decimal(x_entry.upper.value)))
    p_low = min(price for _label, price in p_prices)
    p_width = max(price for _label, price in p_prices) - p_low
    return [
        Mark(
            label,
            price,
            # 両端の文字が切れないように、8%から92%の間に置く。
            Decimal(50)
            if not p_width
            else (8 + 84 * (price - p_low) / p_width).quantize(Decimal("0.1")),
        )
        for label, price in p_prices
    ]


def buildTrack(x_marks: list[Mark], x_top: int, x_height: int) -> str:
    """打診までが緑、適正までが黄、それより上が赤の帯。"""
    p_places = {mark.label: mark.place for mark in x_marks}
    p_edges = (Decimal(0), p_places["打診"], p_places["適正"], Decimal(100))
    return "".join(
        f'<rect class="{tone}" x="{start}%" y="{x_top}" width="{end - start}%"'
        f' height="{x_height}"/>'
        for tone, start, end in zip(
            ("zone-good", "zone-wait", "zone-bad"), p_edges, p_edges[1:], strict=False
        )
    )


def buildMiniGauge(x_entry) -> str:
    """一覧の中の小さな帯。価格は上の文字にあるので、読み上げない。"""
    p_marks = listGaugeMarks(x_entry, False)
    if not p_marks:
        return ""
    p_now = next(mark for mark in p_marks if mark.label == "現在値")
    return (
        '<svg class="mini" width="100%" height="14" aria-hidden="true">'
        f'{buildTrack(p_marks, 4, 6)}<svg x="{p_now.place}%" overflow="visible">'
        '<rect class="pin" x="-2" y="0" width="4" height="14" rx="2"/></svg></svg>'
    )


def buildGauge(x_company: service.TimedCompany) -> str:
    """企業の詳細の、価格の位置。"""
    p_marks = listGaugeMarks(x_company.entry, True)
    if not p_marks:
        return ""
    p_marks.sort(key=lambda x_mark: x_mark.place)
    p_html = []
    # 近い価格の文字が重ならないように、下の段へずらす。{段: 最後の位置}。
    p_rows = {}
    for mark in p_marks:
        p_price = f"{judging.formatPrice(mark.price)}"
        if mark.label == "現在値":
            p_html.append(
                f'<svg x="{mark.place}%" overflow="visible">'
                '<circle class="dot now" cy="44" r="8"/>'
                f'<text class="now" y="22">現在 {escape(p_price)}</text></svg>'
            )
            continue
        p_row = next(
            row
            for row in range(len(p_marks))
            if row not in p_rows or mark.place - p_rows[row] >= GAUGE_SPACE
        )
        p_rows[p_row] = mark.place
        p_html.append(
            f'<svg x="{mark.place}%" overflow="visible">'
            '<circle class="dot" cy="44" r="5"/>'
            f'<text y="{72 + p_row * 20}">{escape(mark.label)} {escape(p_price)}'
            "</text></svg>"
        )
    p_height = 62 + 20 * len(p_rows)
    p_label = "、".join(
        f"{mark.label} {judging.formatPrice(mark.price)}" for mark in p_marks
    )
    return (
        f'<svg class="gauge" width="100%" height="{p_height}" role="img"'
        f' aria-label="{escape(p_label)}">{buildTrack(p_marks, 39, 10)}'
        f"{''.join(p_html)}</svg>"
    )


def companyUrl(x_code: str, x_codes: list[str]) -> str:
    """比べる会社を引き継ぐ。順位は、比べた会社の中で決まるため。"""
    p_query = [("code", x_code), *(("with", code) for code in x_codes)]
    return f"/company?{urlencode(p_query)}"


def buildMatrix(
    x_comparison: comparison.SectorComparison,
    x_run,
    x_codes,
    x_markup: Markup,
    x_hasSectors: bool = False,
) -> str:
    """会社どうしの比較。行が項目、列が会社。1社だけなら、中央値の列は出さない。"""
    p_isAlone = len(x_comparison.included) == 1
    p_names = {each.code: each.judged.name for each in x_run.companies}
    p_sectors = {each.code: each.judged.sector for each in x_run.companies}
    p_heads = []
    for code in x_comparison.included:
        p_marks = "、".join(x_comparison.marks.get(code, ()))
        p_sector = ""
        if x_hasSectors:
            p_sector = f"<small>{escape(p_sectors[code] or '業種が分からない')}</small>"
        p_mark = f"<small>{escape(p_marks)}</small>" if p_marks else ""
        p_heads.append(
            f'<th scope="col" data-code="{escape(code)}">'
            f'<a href="{escape(companyUrl(code, x_codes))}">'
            f"{escape(p_names[code] or code)}</a>{p_sector}{p_mark}</th>"
        )
    p_rows = "".join(
        buildMatrixRow(column, x_comparison.included, x_markup, p_isAlone)
        for column in x_comparison.columns
    ) + buildMarginRows(x_run, x_comparison.included, x_markup, p_isAlone)
    p_dropped = [
        ["証券コード", "社名", "理由"],
        *(
            [code, p_names[code] or "-", reason]
            for code, reason in x_comparison.dropped.items()
        ),
    ]
    p_table = "<h4>外した会社</h4>" + x_markup.table(p_dropped)
    return (
        '<div class="scroll" tabindex="0"><table class="matrix"><thead><tr>'
        f'<th scope="col">項目</th>{"" if p_isAlone else MEDIAN_HEAD}{"".join(p_heads)}'
        f"</tr></thead><tbody>{p_rows}</tbody></table></div>"
        f"{p_table if x_comparison.dropped else ''}"
    )


def buildMarginRows(x_run, x_codes, x_markup: Markup, x_isAlone: bool) -> str:
    """3つの信用倍率。良し悪しの決まりがないので、順位と色は付けない。"""
    p_timings = {each.code: each.timing for each in x_run.companies}
    p_rows = []
    for label, name in MARGIN_ROWS:
        p_cells = []
        for code in x_codes:
            p_timing = p_timings[code]
            p_text, p_day = "-", ""
            if p_timing is not None:
                p_text = report.formatFigure(getattr(p_timing, name), figures.TIMES)
                if p_timing.marginDate is not None:
                    p_day = f"<small>{p_timing.marginDate}の残高</small>"
            p_cells.append(
                f'<td><div class="figure">{x_markup.value(p_text)}</div>'
                f"<div>{p_day}</div></td>"
            )
        p_rows.append(
            f'<tr><th scope="row">{label}{x_markup.noteTip(label)}</th>'
            f"{'' if x_isAlone else '<td>順位なし（参考）</td>'}{''.join(p_cells)}</tr>"
        )
    return "".join(p_rows)


def buildMatrixRow(
    x_column: comparison.ComparisonColumn, x_codes, x_markup, x_isAlone: bool
) -> str:
    p_median = f"順位なし（{x_column.problem}）"
    if x_column.problem is None:
        p_median = evaluate_report.formatCell(x_column.median, x_column.unit)
    p_rule = next(
        (rule for rule in comparison.SCREEN_RULES if rule.label == x_column.label), None
    )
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
            p_notes.append(f'<small class="gap-size">差 {escape(p_difference)}</small>')
        p_notes += [
            f'<small class="side">{escape(mark)}</small>'
            for mark in x_column.marks.get(code, ())
        ]
        p_tone = compareToMedian(x_column, code, p_rule)
        p_cells.append(
            f'<td{p_tone}><div class="figure">{x_markup.value(p_value)}</div>'
            f"<div>{' '.join(p_notes)}</div></td>"
        )
    return (
        f'<tr><th scope="row">{escape(x_column.label)}'
        f"{x_markup.noteTip(x_column.label)}</th>"
        f"{'' if x_isAlone else f'<td>{x_markup.value(p_median)}</td>'}"
        f"{''.join(p_cells)}</tr>"
    )


def compareToMedian(x_column: comparison.ComparisonColumn, x_code: str, x_rule) -> str:
    """中央値より良いか悪いかの色。順位がない会社には付けない。"""
    if x_rule is None or x_code not in x_column.ranks:
        return ""
    p_value, p_median = x_column.values[x_code].value, x_column.median.value
    if p_value is None or p_median is None or p_value == p_median:
        return ""
    p_isBetter = x_rule.better(p_value, p_median)
    return f' class="{"heat-good" if p_isBetter else "heat-bad"}"'


def section(x_title: str, x_body: str, x_markup: Markup) -> str:
    """1つの章の札。"""
    # 買値を入れた後に、撤退の目安まで動く。
    p_id = ' id="exit"' if x_title == EXIT_SECTION else ""
    p_fold = fold(x_title, f"<h2>{escape(x_title)}</h2>", x_markup.document(x_body))
    return f'<section class="card"{p_id}>{p_fold}</section>'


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
    p_back = resultUrl(p_all)
    p_parts = [
        f'<p class="back"><a href="{escape(p_back)}">← セクター比較へ戻る</a></p>',
        (
            f"<h1>{escape(p_name)} <small>{escape(p_code)}"
            f"{'・' + escape(p_judged.sector) if p_judged.sector else ''}</small></h1>"
        ),
        buildGaps(p_company),
        buildPanels(p_run, p_company, p_markup),
    ]
    if p_company.evaluation is not None:
        p_parts.append(year_table.buildSection(p_company.evaluation, p_markup))
    if p_company.entry is not None:
        p_parts.append(buildPrices(p_run, p_company, p_markup))
        p_parts.append(
            target_form.buildForm(
                x_deps.dataDir, p_code, p_run.targets.get(p_code), p_company.entry
            )
        )
    if p_company.timing is not None:
        p_parts.append(buildPurchaseForm(p_code, p_peers, p_purchase))
    p_parts.append(margin_chart.buildSection(p_company))
    p_parts.append(buildTabs(p_run, p_company, p_markup))
    # 買値とラインは残さない。
    p_detail = f"指定 {p_code}" + ("（買値かラインの入力あり）" if p_purchase else "")
    recordRun(x_deps, COMPANY_TITLE, p_detail, p_run, (p_company,))
    return buildPage(p_name, "".join(p_parts), p_markup, Frame(isComputed=True))


def buildTabs(x_run, x_company: service.TimedCompany, x_markup: Markup) -> str:
    """根拠の全部の章を、3つのタブに分ける。"""
    p_tabs = []
    p_sources = []
    if x_company.timing is not None:
        p_left, p_right = [], []
        for title, body in splitSections(report.buildCompany(x_run, x_company))[1]:
            p_place = p_sources
            if title == EXIT_SECTION:
                p_place = p_right
            elif title.startswith(STRATEGY_SECTIONS):
                p_place = p_left
            p_place.append(section(title, body, x_markup))
        p_tabs.append(
            (
                "strategy",
                "売買戦略・タイミング",
                (
                    f'<div class="columns"><div>{"".join(p_left)}</div>'
                    f"<div>{''.join(p_right)}</div></div>"
                ),
            )
        )
    if x_company.evaluation is not None:
        p_report = judge_report.buildCompanyReport(x_run.judgeRun, x_company.judged)
        p_tabs.append(
            ("quality", "企業の質・バフェット分析", buildChapters(p_report, x_markup))
        )
    if p_sources:
        p_tabs.append(("sources", "業績・データ根拠", "".join(p_sources)))
    if not p_tabs:
        return ""
    p_buttons = "".join(
        f'<button type="button" role="tab" data-pane="{name}">{label}</button>'
        for name, label, _body in p_tabs
    )
    p_panes = "".join(
        f'<div class="pane" role="tabpanel" data-pane="{name}">{body}</div>'
        for name, _label, body in p_tabs
    )
    return (
        f'<div class="tabbed"><div class="tabs" role="tablist">{p_buttons}</div>'
        f"{p_panes}</div>"
    )


def buildChapters(x_text: str, x_markup: Markup) -> str:
    """左に目次、右に章。目次を押すと、その章だけを出す。"""
    p_sections = splitSections(x_text)[1]
    p_links = "".join(
        f'<button type="button" data-chapter="{index}">{escape(title)}</button>'
        for index, (title, _body) in enumerate(p_sections)
    )
    p_chapters = "".join(
        f'<section class="card chapter" data-chapter="{index}">'
        f"{fold(f'質：{title}', f'<h2>{escape(title)}</h2>', x_markup.document(body))}"
        "</section>"
        for index, (title, body) in enumerate(p_sections)
    )
    return (
        '<div class="chapters"><nav class="card" aria-label="目次">'
        f"{p_links}</nav><div>{p_chapters}</div></div>"
    )


def isMarginLacking(x_company: service.TimedCompany) -> bool:
    """信用残高があるのに、後から読むようにした値（合算と売買高）がないか。"""
    p_data = x_company.data
    return bool(
        p_data is not None
        and p_data.margins
        and (saved.readTotal(p_data.margins[-1]) == (None, None) or not p_data.volumes)
    )


def buildGaps(x_company: service.TimedCompany) -> str:
    """取得のボタン。いつも出し、足りないデータがあればそう書く（007-SPEC-18）。"""
    p_isLacking = x_company.judged.fetchCommand() is not None or (
        x_company.data is not None
        and (not x_company.data.states or isMarginLacking(x_company))
    )
    if not p_isLacking:
        p_state = "データは取得済み"
        if x_company.evaluation is not None:
            p_day = x_company.evaluation.saved.latestPrice.trade_date
            p_state += f"（株価は{p_day}まで）"
        return (
            f'<div class="gaps"><small>{p_state}</small>'
            f"{fetchButton([x_company.code], '最新のデータを取得')}</div>"
        )
    return (
        '<div class="alert gaps"><p>足りないデータがある</p>'
        f"{fetchButton([x_company.code])}</div>"
    )


def fetchButton(x_codes: list[str], x_label: str = "データを取得") -> str:
    """押すと、裏で取得を始める。"""
    return (
        f'<button type="button" class="fetch" data-codes="{escape(" ".join(x_codes))}">'
        f"{escape(x_label)}</button>"
    )


def buildPanels(x_run, x_company: service.TimedCompany, x_markup: Markup) -> str:
    """2つの判定を、混ぜずに並べる。"""
    p_judged = x_company.judged
    p_reasons = "、".join(x_company.failureReasons or p_judged.failureReasons)
    p_qualityBody = f"<p>{x_markup.value(p_reasons)}</p>"
    p_grade = ""
    if x_company.evaluation is not None:
        p_row = describeCompany(x_run, x_company)
        p_head = splitSections(
            judge_report.buildCompanyReport(x_run.judgeRun, p_judged)
        )[0]
        p_short = (
            *p_row["会社の質と価格"][1:],
            f"割安度：{p_row['割安度'][0]}",
            f"財務データ：{year_table.describeYears(x_company.evaluation)}",
        )
        p_qualityBody = (
            f"<ul>{''.join(f'<li>{x_markup.labeled(line)}</li>' for line in p_short)}"
            '</ul><details class="long"><summary>区分の理由と、他社との差</summary>'
            f"{x_markup.document(dropLines(p_head, ('- 区分：',)))}</details>"
        )
        p_letter = p_row["会社の質と価格"][1].partition("：")[2]
        if p_letter != "-":
            p_grade = f'<span class="grade" title="5段階評価">{escape(p_letter)}</span>'
    p_kind = None if p_judged.verdict is None else p_judged.verdict.kind
    p_timingBody = f"<p>{x_markup.value(p_reasons)}</p>"
    p_result = None
    if x_company.timing is not None:
        p_result = x_company.entry.result
        p_head = splitSections(report.buildCompany(x_run, x_company))[0]
        p_timingBody = x_markup.document(
            dropLines(p_head, ("- 会社の質と価格：", RUN_TIME, *HIDDEN_NOTES)).replace(
                f"- 今が買い時か：{p_result}", "- 理由："
            )
        )
        # 計算した日時は、判断の材料ではないので最後に小さく出す。
        p_timingBody += "".join(
            f'<p class="meta">{escape(line.removeprefix("- "))}</p>'
            for line in p_head.splitlines()
            if line.startswith(RUN_TIME)
        )
    return (
        '<div class="panels">'
        f"{panel('会社の質と価格', p_kind, p_qualityBody, x_markup, p_grade)}"
        f"{panel('今が買い時か', p_result, p_timingBody, x_markup)}</div>"
    )


def dropLines(x_text: str, x_starts: tuple[str, ...]) -> str:
    """大きく出した行を、下の一覧から外す。"""
    return "\n".join(
        line for line in x_text.splitlines() if not line.startswith(x_starts)
    )


def panel(
    x_title: str,
    x_result: str | None,
    x_body: str,
    x_markup: Markup,
    x_grade: str = "",
) -> str:
    p_result = x_markup.value(x_result) if x_result else "結果なし"
    p_heading = f"<h2>{escape(x_title)}{x_markup.noteTip(x_title)}</h2>"
    p_body = (
        f'<div class="verdict-row"><p class="verdict">{p_result}</p>{x_grade}</div>'
        f"{x_body}"
    )
    return f'<section class="card">{fold(x_title, p_heading, p_body)}</section>'


def buildPrices(x_run, x_company: service.TimedCompany, x_markup: Markup) -> str:
    p_row = describeCompany(x_run, x_company)
    p_items = "".join(
        f"<div><dt>{escape(name)}{x_markup.noteTip(name)}</dt>"
        f"<dd>{buildCell(p_row.get(name), x_markup, name)}</dd></div>"
        for name in ("価格", "25日線", "逆指値", "割安度")
    )
    p_title = "価格の位置と主なライン"
    p_body = f'{buildGauge(x_company)}<dl class="prices">{p_items}</dl>'
    return f'<section class="card">{fold(p_title, f"<h2>{p_title}</h2>", p_body)}</section>'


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
        '<button class="main">撤退と利確の目安を出す</button>'
        "</form>"
    )
