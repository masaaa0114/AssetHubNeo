"""命令の全体の流れ（取得、保存、結果ファイル、ログ）。"""

import sqlite3
import traceback
from collections.abc import Callable, Sequence
from contextlib import closing
from dataclasses import dataclass, replace
from datetime import datetime
from functools import partial
from pathlib import Path
from urllib.request import OpenerDirector

from assethub import config, db
from assethub.clock import Clock
from assethub.data import (
    derive,
    disclosure_store,
    documents,
    extract,
    items,
    result,
    store,
    xbrl,
)
from assethub.data.raw_files import RawFiles, parseFetchTime
from assethub.integrations import edinet, jquants
from assethub.integrations.http import FetchError, HttpClient
from assethub.logs import DayLog

MISSING_JQUANTS_KEY_REASON = f"足りない設定：{config.JQUANTS_KEY_NAME}"
MISSING_EDINET_KEY_REASON = f"足りない設定：{config.EDINET_KEY_NAME}"
NO_REPORT_REASON = "有価証券報告書がない"
ITEM_MAP_PATH = Path(__file__).with_name("item_map.toml")
PACKAGE_DIR = Path(__file__).resolve().parents[1]


@dataclass(frozen=True)
class Deps:
    """命令の部品。テストでは時計、通信、待つ関数を差し替える。"""

    settings: config.Settings
    clock: Clock
    opener: OpenerDirector
    sleep: Callable[[float], None]
    monotonic: Callable[[], float]


def run_list(x_deps: Deps) -> result.RunResult:
    """上場企業の一覧を取り直して保存し、結果ファイルを作る（002-SPEC-01）。"""
    p_startedAt = x_deps.clock.now()
    p_dayLog, p_rawFiles = startRun(x_deps, "list")

    p_client = createClient(x_deps, "J-Quants", x_deps.settings.jquants_interval)
    p_failures = []
    p_failure = updateCompanies(x_deps, p_client, p_rawFiles, p_dayLog)
    if p_failure is not None:
        addFailure(p_failures, p_dayLog, p_failure)
    p_run = result.RunResult(
        startedAt=p_startedAt,
        command="list",
        codes=[],
        companies=[],
        failures=p_failures,
        missingSettings=findMissingSettings(x_deps.settings),
    )
    return finishRun(x_deps, p_run, p_dayLog)


def run_fetch(
    x_deps: Deps, x_codes: Sequence[str], x_refetch: bool
) -> result.RunResult:
    """一覧を取り直してから、指定の順に各社の財務と株価を保存する（002-SPEC-03）。

    x_refetch は書類の取り直しの指定（002-SPEC-30）。
    片方の連携先が失敗しても、もう片方は続ける（002-SPEC-28）。
    """
    p_startedAt = x_deps.clock.now()
    p_command = "refetch" if x_refetch else "fetch"
    p_dayLog, p_rawFiles = startRun(x_deps, p_command)

    p_client = createClient(x_deps, "J-Quants", x_deps.settings.jquants_interval)
    p_hasEdinetKey = x_deps.settings.edinet_api_key is not None
    p_edinetClient = createClient(x_deps, "EDINET", x_deps.settings.edinet_interval)
    p_itemMap = items.load_item_map(ITEM_MAP_PATH)
    p_failures = []
    p_listFailure = updateCompanies(x_deps, p_client, p_rawFiles, p_dayLog)
    if p_listFailure is not None:
        addFailure(p_failures, p_dayLog, p_listFailure)

    p_codes = list(dict.fromkeys(x_codes))
    p_companies = []
    # 保存した年度の変わった項目。後の処理が例外になっても残るように、ここで持つ。
    p_changes = []
    # 契約外と分かった口。この実行の残りの会社では呼ばない。
    p_outOfPlanKinds = set()
    with closing(db.connect(x_deps.settings.data_dir / "assethub.db")) as p_conn:
        p_listed = store.load_companies(p_conn)
        p_scanFailure = None
        # 指定がすべて「一覧にない」なら、書類一覧は引かない。
        if p_hasEdinetKey and any(code in p_listed for code in p_codes):
            p_scanFailure = updateDocumentList(
                x_deps, p_edinetClient, p_dayLog, p_conn, p_startedAt
            )
        for code in p_codes:
            p_companyFailures = []
            # 一覧が空なのは、今回の取得に失敗し、保存済みもないとき（002-SPEC-02）。
            if not p_listed:
                p_companyFailures.append(result.Failure(code, "企業の一覧がない"))
            elif code not in p_listed:
                p_companyFailures.append(result.Failure(code, "一覧にない"))
            else:
                p_updateEdinet = partial(
                    updateEdinetSide,
                    x_deps,
                    p_edinetClient,
                    p_rawFiles,
                    p_dayLog,
                    p_conn,
                    code,
                    p_itemMap,
                    p_scanFailure,
                    p_startedAt,
                    x_refetch,
                    p_changes,
                )
                p_updatePrices = partial(
                    updatePrices, x_deps, p_client, p_rawFiles, p_dayLog, p_conn, code
                )
                p_updateDisclosures = [
                    partial(
                        updateDisclosure,
                        x_deps,
                        p_client,
                        p_rawFiles,
                        p_dayLog,
                        p_conn,
                        code,
                        source,
                        p_outOfPlanKinds,
                    )
                    for source in DISCLOSURE_SOURCES
                ]
                p_companyFailures += updateCompanySides(
                    code, p_updateEdinet, [p_updatePrices, *p_updateDisclosures]
                )
            for failure in p_companyFailures:
                addFailure(p_failures, p_dayLog, failure)
            p_succeeded = not p_companyFailures
            p_company, p_loadError = runStage(
                code, "保存", partial(loadCompanyResult, p_conn, code, p_succeeded)
            )
            if p_loadError is not None:
                addFailure(p_failures, p_dayLog, p_loadError)
                p_company = result.CompanyResult(code, False, [], isUnreadable=True)
            for notice in p_company.notices:
                p_dayLog.warning(code, result.noticeText(notice))
            p_companies.append(p_company)
    p_run = result.RunResult(
        startedAt=p_startedAt,
        command=p_command,
        codes=p_codes,
        companies=p_companies,
        failures=p_failures,
        missingSettings=x_deps.settings.missing_keys(),
        changes=p_changes,
    )
    return finishRun(x_deps, p_run, p_dayLog)


def updateCompanySides(
    x_code: str,
    x_updateEdinet: Callable[[], list[result.Failure]],
    x_updateJquants: Sequence[Callable[[], result.Failure | None]],
) -> list[result.Failure]:
    """1社の財務と、J-Quants から取るもの（株価など）を順に進め、失敗を返す。

    1つの失敗や想定外の例外で、ほかを止めない（002-SPEC-04、002-SPEC-28、
    006-SPEC-04）。
    """
    p_failures, p_edinetError = runStage(x_code, "EDINET", x_updateEdinet)
    p_others = [p_edinetError]
    for update in x_updateJquants:
        p_others += runStage(x_code, "J-Quants", update)
    return (p_failures or []) + [failure for failure in p_others if failure is not None]


def runStage[T](
    x_code: str, x_side: str, x_stage: Callable[[], T]
) -> tuple[T | None, result.Failure | None]:
    """1社の処理の1段階の (戻り値, 失敗)。

    例外は、その企業の失敗にして、次に進めるようにする（002-SPEC-04）。中断
    （KeyboardInterrupt など）は捕まえない。
    """
    try:
        return x_stage(), None
    except (OSError, sqlite3.Error) as p_err:
        return None, saveFailure(x_code, p_err)
    except Exception as p_err:  # noqa: BLE001 その企業だけの失敗（002-SPEC-04）
        p_reason = unexpectedReason(p_err, [])
        return None, result.Failure(x_code, p_reason, x_side)


def loadCompanyResult(
    x_conn: sqlite3.Connection, x_code: str, x_succeeded: bool
) -> result.CompanyResult:
    """結果ファイルに出す、1社の保存されている内容と書類の注意。"""
    p_margins = disclosure_store.loadMargins(x_conn, x_code)
    return result.CompanyResult(
        x_code,
        x_succeeded,
        store.load_prices(x_conn, x_code),
        store.load_years(x_conn, x_code),
        documents.find_notices(x_conn, x_code),
        statementCount=len(disclosure_store.loadStatements(x_conn, x_code)),
        latestMarginDate=p_margins[-1].balance_date if p_margins else None,
        fetchStates=disclosure_store.loadFetchStates(x_conn, x_code),
    )


def startRun(x_deps: Deps, x_command: str) -> tuple[DayLog, RawFiles]:
    """古い生ファイルとログを消し、始めのログを残す。"""
    p_settings = x_deps.settings
    p_dayLog = DayLog(p_settings.data_dir / "logs", x_deps.clock, p_settings.secrets())
    p_rawFiles = RawFiles(p_settings.data_dir / "raw", x_deps.clock, p_dayLog)
    p_rawFiles.deleteOld()
    p_dayLog.deleteOld()
    p_dayLog.info(f"data {x_command}", "始め")
    return p_dayLog, p_rawFiles


def addFailure(
    x_failures: list[result.Failure], x_dayLog: DayLog, x_failure: result.Failure
) -> None:
    """失敗を集め、ログにも残す。"""
    x_failures.append(x_failure)
    p_message = x_failure.reason
    if x_failure.period_end is not None:
        p_message = f"決算期 {x_failure.period_end.isoformat()} {p_message}"
    x_dayLog.error(x_failure.target, p_message)


def finishRun(
    x_deps: Deps, x_run: result.RunResult, x_dayLog: DayLog
) -> result.RunResult:
    """終わりのログを残し、結果ファイルを作る。"""
    p_settings = x_deps.settings
    x_dayLog.info(
        f"data {x_run.command}",
        f"終わり: 成功{x_run.successCount}件、失敗{x_run.failureCount}件",
    )
    try:
        p_path = result.writeResult(x_run, p_settings.data_dir, p_settings.secrets())
    except OSError as p_err:
        # 保存済みのデータは残し、理由を返して画面に出させる（002-SPEC-31）。
        p_reason = f"結果ファイルを書けない: {type(p_err).__name__}"
        x_dayLog.error("結果ファイル", p_reason)
        return replace(x_run, resultError=p_reason)
    return replace(x_run, resultPath=p_path)


def createClient(x_deps: Deps, x_name: str, x_interval: int) -> HttpClient:
    """1つの連携先の呼び出し。間隔を空けるため、1回の実行で1つを使い回す。"""
    p_settings = x_deps.settings
    return HttpClient(
        x_name,
        x_interval,
        p_settings.retry_waits,
        p_settings.rate_limit_wait,
        p_settings.timeout,
        x_deps.opener,
        x_deps.sleep,
        x_deps.monotonic,
    )


def updateDocumentList(
    x_deps: Deps,
    x_client: HttpClient,
    x_dayLog: DayLog,
    x_conn: sqlite3.Connection,
    x_startedAt: datetime,
) -> result.Failure | None:
    """書類一覧の差分を引く。失敗の対象（target）は、呼ぶ側が企業ごとに入れる。"""
    try:
        p_dayCount, p_documentCount = documents.scanDocuments(
            x_conn,
            x_client,
            x_deps.settings.edinet_api_key,
            x_deps.clock,
            x_startedAt,
        )
    except FetchError as p_err:
        return result.Failure("", f"EDINET の取得に失敗: {p_err.reason}", "EDINET")
    except sqlite3.Error as p_err:
        return saveFailure("", p_err)
    x_dayLog.info("書類一覧", f"成功 {p_dayCount}日 {p_documentCount}件")
    return None


def updateEdinetSide(
    x_deps: Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_dayLog: DayLog,
    x_conn: sqlite3.Connection,
    x_code: str,
    x_itemMap: items.ItemMap,
    x_scanFailure: result.Failure | None,
    x_startedAt: datetime,
    x_refetch: bool,
    x_changes: list[store.ItemChange],
) -> list[result.Failure]:
    """一覧にある1社の EDINET 側を進め、失敗を返す。変わった項目は x_changes に足す。

    鍵がない、書類一覧の失敗、有価証券報告書がないときは、財務を取らない
    （002-SPEC-05、002-SPEC-06、002-SPEC-27）。
    """
    if x_deps.settings.edinet_api_key is None:
        return [result.Failure(x_code, MISSING_EDINET_KEY_REASON, "EDINET")]
    if x_scanFailure is not None:
        return [replace(x_scanFailure, target=x_code)]
    if not documents.hasReportOrSavedYear(x_conn, x_code, x_startedAt):
        return [result.Failure(x_code, NO_REPORT_REASON, "EDINET")]
    return updateFinancials(
        x_deps,
        x_client,
        x_rawFiles,
        x_dayLog,
        x_conn,
        x_code,
        x_itemMap,
        x_startedAt,
        x_refetch,
        x_changes,
    )


@dataclass(frozen=True)
class PreparedYear:
    """書類をそろえて計算した、保存する前の1年度。"""

    plan: documents.YearPlan
    docIds: list[str]
    rows: extract.YearRows
    items: dict[str, derive.ItemResult]


class DocumentError(Exception):
    """書類1件を取得できないか、読み取れない。"""

    def __init__(self, x_reason: str, x_side: str) -> None:
        super().__init__(x_reason)
        self.reason = x_reason
        self.side = x_side


def updateFinancials(
    x_deps: Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_dayLog: DayLog,
    x_conn: sqlite3.Connection,
    x_code: str,
    x_itemMap: items.ItemMap,
    x_startedAt: datetime,
    x_refetch: bool,
    x_changes: list[store.ItemChange],
) -> list[result.Failure]:
    """1社の、まだ保存していない年度と、新しい訂正のある保存済みの年度を保存する。

    失敗を返す。対象は新しい順に10年度まで。保存済み、読めるデータがない、
    失敗した年度も数え、前期の値がない年度は数えない（002-SPEC-05、002-SPEC-21）。
    保存済みの年度の新しい訂正は、10年度より古くなっても重ねる（002-SPEC-17）。
    年度ごとに、書類をすべてそろえて訂正を重ね、1回だけ保存する。
    取り直し（x_refetch）では、保存済みの年度も元の書類からダウンロードして
    作り直す（002-SPEC-30）。
    読み取り、計算、保存の想定外の例外は、その年度だけの失敗にする。中断
    （KeyboardInterrupt など）は捕まえない（002-SPEC-04）。
    """
    p_readFailures = []
    # 書類 ID ごとの読み取りの結果か失敗。2つの年度で使う書類を1回だけ読む。
    p_filings = {}
    # 使う年度のどれかが失敗した書類は、取得済みにしない。
    p_failedIds = set()
    p_prepared = []
    p_yearCount = 0
    # 取り直しでは、保存してある行には重ねない。
    p_savedYears = [] if x_refetch else store.load_years(x_conn, x_code)
    p_savedRows = {year.rows.period_end: year.rows for year in p_savedYears}
    p_plans = {
        plan.period_end: plan
        for plan in documents.plan_years(x_conn, x_code, x_refetch, x_startedAt)
    }
    # 出どころが使えず計画にない保存済みの年度も、10年度に数える。
    p_allYears = dict.fromkeys(documents.loadSavedYears(x_conn, x_code)) | p_plans
    for _, plan in sorted(p_allYears.items(), reverse=True):
        p_isCorrected = plan is not None and plan.saved and bool(plan.corrections)
        if p_yearCount >= documents.YEARS and not p_isCorrected:
            continue
        p_yearCount += 1
        if plan is None:
            continue
        # 訂正のない保存済みの年度は変えない。読めるデータがない書類は
        # ダウンロードしない（注意は find_notices が出す）。
        p_isUnchanged = plan.saved and not p_isCorrected and not x_refetch
        if p_isUnchanged or not plan.base.has_xbrl:
            continue
        p_saved = p_savedRows.get(plan.period_end)
        p_docIds = [row.doc_id for row in documentsToRead(plan, p_saved)]
        try:
            p_rows = readYear(
                x_deps,
                x_client,
                x_rawFiles,
                plan,
                p_saved,
                x_itemMap,
                p_filings,
                x_refetch,
            )
            if p_rows is None:
                # 前期の値がない年度は作らず、次に古い決算期で補う。
                p_yearCount -= 1
                continue
            p_derived = derive.derive_items(p_rows, x_itemMap)
        except DocumentError as p_err:
            p_failedIds.update(p_docIds)
            p_readFailures.append(
                result.Failure(x_code, p_err.reason, p_err.side, plan.period_end)
            )
            continue
        except Exception as p_err:  # noqa: BLE001 その年度だけの失敗（002-SPEC-04）
            p_failedIds.update(p_docIds)
            p_reason = unexpectedReason(p_err, p_docIds)
            p_readFailures.append(
                result.Failure(x_code, p_reason, "EDINET", plan.period_end)
            )
            continue
        p_prepared.append(PreparedYear(plan, p_docIds, p_rows, p_derived))

    p_saveFailures = savePreparedYears(
        x_deps, x_dayLog, x_conn, x_code, p_prepared, p_failedIds, x_changes
    )
    return p_readFailures + p_saveFailures


def savePreparedYears(
    x_deps: Deps,
    x_dayLog: DayLog,
    x_conn: sqlite3.Connection,
    x_code: str,
    x_prepared: list[PreparedYear],
    x_failedIds: set[str],
    x_changes: list[store.ItemChange],
) -> list[result.Failure]:
    """そろった年度を1年度ずつ保存し、件数をログに残して、失敗を返す。

    保存できた年度の、変わった項目は x_changes に足す。

    書類は、それを使う最後の年度の保存と同じ取引で取得済みにする。
    x_failedIds の書類と、保存に失敗した年度の書類は、取得済みにしない。
    読み取りか保存に失敗があるときは、件数の行に「成功」と書かない。保存できた
    年度がなければ、件数の行は出さない（エラーの行は呼ぶ側が残す）。
    """
    p_lastUses = {
        docId: number for number, year in enumerate(x_prepared) for docId in year.docIds
    }
    p_failedIds = set(x_failedIds)
    p_failures = []
    p_savedCount = 0
    p_savedIds = set()
    for number, year in enumerate(x_prepared):
        p_fetchedIds = [
            docId
            for docId in year.docIds
            if p_lastUses[docId] == number and docId not in p_failedIds
        ]
        try:
            x_changes += store.save_year(
                x_conn,
                x_code,
                year.plan,
                year.rows,
                year.items,
                x_deps.clock.now(),
                p_fetchedIds,
            )
        except sqlite3.Error as p_err:
            p_failedIds.update(year.docIds)
            p_failure = saveFailure(x_code, p_err)
            p_failures.append(replace(p_failure, period_end=year.plan.period_end))
            continue
        except store.MissingDocumentId as p_err:
            p_failedIds.update(year.docIds)
            p_failures.append(result.missingIdFailure(p_err, year.plan.period_end))
            continue
        except Exception as p_err:  # noqa: BLE001 その年度だけの失敗（002-SPEC-04）
            p_failedIds.update(year.docIds)
            p_reason = unexpectedReason(p_err, year.docIds)
            p_failures.append(
                result.Failure(x_code, p_reason, "保存", year.plan.period_end)
            )
            continue
        p_savedCount += 1
        p_savedIds.update(year.docIds)

    # 読み取りの失敗があれば x_failedIds が、保存の失敗があれば p_failures がある。
    p_hasFailure = bool(x_failedIds or p_failures)
    if not p_hasFailure or p_savedCount:
        p_status = "一部失敗" if p_hasFailure else "成功"
        x_dayLog.info(
            x_code, f"財務 {p_status} 書類{len(p_savedIds)}件 {p_savedCount}年度"
        )
    return p_failures


def documentsToRead(
    x_plan: documents.YearPlan, x_savedRows: extract.YearRows | None
) -> list[edinet.DocumentRow]:
    """年度の行を作るために読む書類。

    保存してある行 x_savedRows に重ねるときは、元の書類を読まず、訂正だけを読む
    （002-SPEC-20）。
    """
    p_base = [] if x_savedRows is not None else [x_plan.base]
    return p_base + x_plan.corrections


def readYear(
    x_deps: Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_plan: documents.YearPlan,
    x_savedRows: extract.YearRows | None,
    x_itemMap: items.ItemMap,
    x_filings: dict,
    x_refetch: bool,
) -> extract.YearRows | None:
    """1年度の書類をそろえ、訂正を重ねた行を返す。

    保存してある行 x_savedRows があれば、それに重ねる。初めての年度と取り直しは
    None を渡し、元の書類に重ねる。
    元の書類に前期の値がなければ None。当期の値がなければ、読み取りの失敗にする。
    """
    p_documents = documentsToRead(x_plan, x_savedRows)
    p_read = []
    p_error = None
    # 失敗があっても残りの書類は取り、次の実行は取れなかった書類だけにする。
    for document in p_documents:
        try:
            p_read.append(
                readDocument(
                    x_deps,
                    x_client,
                    x_rawFiles,
                    document.doc_id,
                    x_filings,
                    x_refetch,
                )
            )
        except DocumentError as p_err:
            p_error = p_error or p_err
    if p_error is not None:
        raise p_error
    p_which = "current" if x_plan.value_kind == documents.CURRENT_VALUE else "prior"
    p_years = []
    for document, (filing, fetchedAt) in zip(p_documents, p_read, strict=True):
        p_isCorrection = document in x_plan.corrections
        p_rows = extract.extract_year(filing, x_itemMap, p_which, p_isCorrection)
        p_years.append(
            None if p_rows is None else addOrigin(p_rows, document, fetchedAt)
        )
    if x_savedRows is None:
        p_merged, *p_corrections = p_years
    else:
        p_merged, p_corrections = x_savedRows, p_years
    if p_merged is None:
        if x_plan.value_kind == documents.CURRENT_VALUE:
            raise DocumentError(
                f"書類を読み取れない: 当期の値がない（書類 ID {x_plan.base.doc_id}）",
                "EDINET",
            )
        return None
    for correction in p_corrections:
        if correction is not None:
            p_merged = derive.overlay(p_merged, correction)
    return p_merged


def readDocument(
    x_deps: Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_docId: str,
    x_filings: dict,
    x_refetch: bool,
) -> tuple[xbrl.Filing, datetime]:
    """書類の読み取り結果と取得日時。

    生ファイルがあれば、ダウンロードしない。取り直しでは、あってもダウンロードする。

    失敗も x_filings に覚え、同じ実行では取り直さない。
    """
    if x_docId not in x_filings:
        try:
            p_path = None if x_refetch else x_rawFiles.findDocument(x_docId)
            if p_path is None:
                p_key = x_deps.settings.edinet_api_key
                p_content = edinet.download(x_client, p_key, x_docId)
                p_path = x_rawFiles.saveDocument(x_docId, p_content)
            p_filing = xbrl.read_filing(p_path.read_bytes())
            x_filings[x_docId] = (p_filing, parseFetchTime(p_path.name))
        except FetchError as p_err:
            x_filings[x_docId] = DocumentError(
                f"EDINET の取得に失敗: {p_err.reason}（書類 ID {x_docId}）", "EDINET"
            )
        except xbrl.UnreadableFiling as p_err:
            x_filings[x_docId] = DocumentError(
                f"書類を読み取れない: {p_err}（書類 ID {x_docId}）", "EDINET"
            )
        except OSError as p_err:
            x_filings[x_docId] = DocumentError(
                f"保存に失敗: {type(p_err).__name__}（書類 ID {x_docId}）", "保存"
            )
        except Exception as p_err:  # noqa: BLE001 使う年度だけの失敗（002-SPEC-04）
            x_filings[x_docId] = DocumentError(
                unexpectedReason(p_err, [x_docId]), "EDINET"
            )
    p_read = x_filings[x_docId]
    if isinstance(p_read, DocumentError):
        raise p_read
    return p_read


def unexpectedReason(x_error: Exception, x_docIds: Sequence[str]) -> str:
    """想定外の例外の理由。種類名、書類 ID（分かるときだけ）、起きた場所。

    例外の文は、鍵や書類の中身が入りうるので出さない。
    """
    p_frames = traceback.extract_tb(x_error.__traceback__)
    # 捕まえた場所がこのファイルなので、自分のコードの行は必ず1つ以上ある。
    p_own = [
        frame
        for frame in p_frames
        if Path(frame.filename).resolve().is_relative_to(PACKAGE_DIR)
    ][-1]
    p_path = Path(p_own.filename).resolve().relative_to(PACKAGE_DIR.parent)
    p_place = f"{p_path.as_posix()}:{p_own.lineno}"
    # 例外が部品の中で起きたときは、その場所も出す。
    p_last = p_frames[-1]
    if (p_last.filename, p_last.lineno) != (p_own.filename, p_own.lineno):
        p_place += f"、発生元 {Path(p_last.filename).name}:{p_last.lineno}"
    p_details = [p_place]
    if x_docIds:
        p_details.insert(0, f"書類 ID {'、'.join(x_docIds)}")
    return f"予想外のエラー: {type(x_error).__name__}（{'、'.join(p_details)}）"


def addOrigin(
    x_rows: extract.YearRows, x_document: edinet.DocumentRow, x_fetchedAt: datetime
) -> extract.YearRows:
    """行に、出どころの書類の情報を入れる。"""
    p_lines = [
        replace(
            row,
            doc_id=x_document.doc_id,
            source=store.EDINET_SOURCE,
            fetched_at=x_fetchedAt,
            submitted_at=x_document.submitted_at,
        )
        for row in x_rows.rows
    ]
    return replace(x_rows, rows=p_lines)


def updatePrices(
    x_deps: Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_dayLog: DayLog,
    x_conn: sqlite3.Connection,
    x_code: str,
) -> result.Failure | None:
    """1社の株価を取り直して保存する（002-SPEC-22）。

    失敗のときは保存済みの株価を変えずに返す。
    """
    p_key = x_deps.settings.jquants_api_key
    if p_key is None:
        return result.Failure(x_code, MISSING_JQUANTS_KEY_REASON, "J-Quants")
    try:
        p_prices, p_bodies = jquants.fetch_prices(x_client, p_key, x_code)
    except FetchError as p_err:
        return fetchFailure(x_code, p_err.reason)

    try:
        for page, body in enumerate(p_bodies, start=1):
            x_rawFiles.saveResponse("prices", x_code, page, body)
        store.save_prices(x_conn, x_code, p_prices, x_deps.clock.now())
    except (OSError, sqlite3.Error) as p_err:
        return saveFailure(x_code, p_err)

    x_dayLog.info(x_code, f"株価 成功 {len(p_prices)}日")
    return None


@dataclass(frozen=True)
class DisclosureSource:
    """株価のほかに、会社ごとに J-Quants から取るもの。"""

    # 取得の状態の種類。
    kind: str
    label: str
    rawName: str
    # 通信と保存の関数。テストで差し替えられるように、呼ぶときに引く。
    fetch: Callable
    save: Callable


DISCLOSURE_SOURCES = (
    DisclosureSource(
        disclosure_store.STATEMENT,
        "決算と予想",
        "statements",
        lambda *x_args: jquants.fetch_statements(*x_args),
        disclosure_store.saveStatements,
    ),
    DisclosureSource(
        disclosure_store.MARGIN,
        "信用残高",
        "margins",
        lambda *x_args: jquants.fetch_margins(*x_args),
        disclosure_store.saveMargins,
    ),
)


def updateDisclosure(
    x_deps: Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_dayLog: DayLog,
    x_conn: sqlite3.Connection,
    x_code: str,
    x_source: DisclosureSource,
    x_outOfPlanKinds: set[str],
) -> result.Failure | None:
    """1社の決算と予想か、信用残高を取って保存する（006-SPEC-02、006-SPEC-03）。

    契約外は失敗にせず、取得の状態に残す。鍵がないことは、株価の失敗で出す。
    """
    p_key = x_deps.settings.jquants_api_key
    if p_key is None:
        return None
    p_label = x_source.label
    p_rows = None
    if x_source.kind not in x_outOfPlanKinds:
        try:
            p_rows, p_bodies = x_source.fetch(x_client, p_key, x_code)
        except jquants.OutOfPlanError:
            x_outOfPlanKinds.add(x_source.kind)
        except FetchError as p_err:
            return fetchFailure(x_code, p_err.reason, f"（{p_label}）")
    p_now = x_deps.clock.now()
    try:
        if p_rows is None:
            disclosure_store.saveOutOfPlan(x_conn, x_code, x_source.kind, p_now)
            x_dayLog.warning(x_code, f"{p_label} 契約外")
            return None
        for page, body in enumerate(p_bodies, start=1):
            x_rawFiles.saveResponse(x_source.rawName, x_code, page, body)
        x_source.save(x_conn, x_code, p_rows, p_now)
    except (OSError, sqlite3.Error) as p_err:
        return saveFailure(x_code, p_err, f"（{p_label}）")
    x_dayLog.info(x_code, f"{p_label} 成功 {len(p_rows)}件")
    return None


def fetchFailure(x_target: str, x_detail: str, x_what: str = "") -> result.Failure:
    """J-Quants の取得の失敗。"""
    p_reason = f"J-Quants の取得に失敗{x_what}: {x_detail}"
    return result.Failure(x_target, p_reason, "J-Quants")


def saveFailure(x_target: str, x_error: Exception, x_what: str = "") -> result.Failure:
    """生ファイルか保存データに書けない失敗。例外の文は出さず、種類だけを出す。"""
    p_reason = f"保存に失敗{x_what}: {type(x_error).__name__}"
    return result.Failure(x_target, p_reason, "保存")


def findMissingSettings(x_settings: config.Settings) -> list[str]:
    """一覧の命令が呼び出す連携先のうち、`.env` に鍵がないものの項目名。"""
    return [config.JQUANTS_KEY_NAME] if x_settings.jquants_api_key is None else []


def updateCompanies(
    x_deps: Deps, x_client: HttpClient, x_rawFiles: RawFiles, x_dayLog: DayLog
) -> result.Failure | None:
    """一覧を取得して保存する。失敗のときは保存済みの一覧を変えずに返す。"""
    p_settings = x_deps.settings
    if p_settings.jquants_api_key is None:
        return result.Failure(
            result.LIST_TARGET, MISSING_JQUANTS_KEY_REASON, "J-Quants"
        )
    try:
        p_companies, p_bodies = jquants.fetch_companies(
            x_client, p_settings.jquants_api_key
        )
    except FetchError as p_err:
        return fetchFailure(result.LIST_TARGET, p_err.reason)

    try:
        for page, body in enumerate(p_bodies, start=1):
            x_rawFiles.saveResponse("master", "all", page, body)
        if not p_companies:
            return fetchFailure(result.LIST_TARGET, "一覧が0件")
        with closing(db.connect(p_settings.data_dir / "assethub.db")) as p_conn:
            store.save_companies(p_conn, p_companies, x_deps.clock.now())
    except (OSError, sqlite3.Error) as p_err:
        return saveFailure(result.LIST_TARGET, p_err)

    x_dayLog.info(result.LIST_TARGET, f"成功 {len(p_companies)}社")
    return None
