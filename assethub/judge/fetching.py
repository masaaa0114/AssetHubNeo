"""有価証券報告書の材料の取得（005-SPEC-04、05、08）。

索引から書類と訂正を選び、保存していない書類だけを読んで、1社ずつ保存する。
"""

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
from functools import partial
from pathlib import Path

from assethub import db
from assethub.clock import JST
from assethub.data import documents
from assethub.data import service as data_service
from assethub.data.raw_files import RawFiles
from assethub.evaluate import markdown
from assethub.integrations import edinet
from assethub.integrations.http import HttpClient
from assethub.judge import extraction, material_store, service
from assethub.logs import DayLog


@dataclass(frozen=True)
class UnavailablePart:
    periodEnd: date
    part: str
    reason: str


@dataclass(frozen=True)
class FetchFailure:
    # 1つの年度の失敗でなければ None。
    periodEnd: date | None
    reason: str


@dataclass(frozen=True)
class CompanyFetch:
    code: str
    # 使った決算期。新しい順。
    periodEnds: tuple[date, ...]
    unavailable: tuple[UnavailablePart, ...]
    # 空なら成功。
    failures: tuple[FetchFailure, ...] = ()


@dataclass(frozen=True)
class FetchRun:
    companies: tuple[CompanyFetch, ...]
    # 結果の文書。
    path: Path


def runFetch(x_deps: data_service.Deps, x_codes: Sequence[str]) -> FetchRun:
    """指定の順に各社の材料を保存し、結果の文書を作る。"""
    p_settings = x_deps.settings
    p_startedAt = x_deps.clock.now()
    p_dayLog = DayLog(p_settings.data_dir / "logs", x_deps.clock, p_settings.secrets())
    p_rawFiles = RawFiles(p_settings.data_dir / "raw", x_deps.clock, p_dayLog)
    p_client = data_service.createClient(x_deps, "EDINET", p_settings.edinet_interval)
    p_codes = list(dict.fromkeys(x_codes))
    p_dbPath = p_settings.data_dir / "assethub.db"
    # 保存データは data の命令が作る。ここでは新しく作らない。
    if p_dbPath.exists():
        with closing(db.connect(p_dbPath)) as p_conn:
            p_companies = tuple(
                fetchOrFail(x_deps, p_client, p_rawFiles, p_conn, code, p_startedAt)
                for code in p_codes
            )
    else:
        p_companies = tuple(
            buildFailed(code, buildDataFetchReason("保存データがない", code))
            for code in p_codes
        )
    p_path = service.writeNewFile(
        p_settings.data_dir / "judge" / "fetch",
        p_startedAt,
        "fetch",
        buildResultDocument(p_companies),
    )
    return FetchRun(p_companies, p_path)


def buildFailed(x_code: str, x_reason: str) -> CompanyFetch:
    """何も使えなかった会社。"""
    return CompanyFetch(x_code, (), (), (FetchFailure(None, x_reason),))


def buildDataFetchReason(x_reason: str, x_code: str) -> str:
    return (
        f"{x_reason}。先に次の命令を実行してください: "
        f"python -m assethub data fetch {x_code}"
    )


def fetchOrFail(
    x_deps: data_service.Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_conn: sqlite3.Connection,
    x_code: str,
    x_startedAt: datetime,
) -> CompanyFetch:
    """保存の失敗や想定外の例外は、その会社だけの失敗にする。中断は捕まえない。"""
    p_company, p_failure = data_service.runStage(
        x_code,
        "保存",
        partial(
            fetchCompany, x_deps, x_client, x_rawFiles, x_conn, x_code, x_startedAt
        ),
    )
    if p_failure is not None:
        return buildFailed(x_code, p_failure.reason)
    return p_company


def fetchCompany(
    x_deps: data_service.Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_conn: sqlite3.Connection,
    x_code: str,
    x_startedAt: datetime,
) -> CompanyFetch:
    """新しい順に最大5年分の有価証券報告書と訂正のうち、未保存のものを保存する。

    読めない書類がある年度は、その年度の書類を1つも足さない。
    """
    p_first = documents.firstDay(x_startedAt.astimezone(JST).date())
    # 使える書類と、決算期ごとの有価証券報告書（取下げと不開示を除く）。
    _, p_usable, p_reports = documents.loadCompany(x_conn, x_code, p_first)
    if not p_reports:
        p_reason = buildDataFetchReason("索引に有価証券報告書がない", x_code)
        return buildFailed(x_code, p_reason)
    p_periodEnds = tuple(sorted(p_reports, reverse=True)[: material_store.YEARS])
    p_savedIds = material_store.loadSavedDocIds(x_conn, x_code)
    p_documents = []
    p_failures = []
    for periodEnd in p_periodEnds:
        try:
            p_documents += readNewDocuments(
                x_deps,
                x_client,
                x_rawFiles,
                p_reports[periodEnd],
                p_usable,
                p_savedIds,
            )
        except data_service.DocumentError as p_err:
            p_failures.append(FetchFailure(periodEnd, p_err.reason))
    material_store.saveCompany(x_conn, x_code, p_documents)
    p_materials = {
        material.periodEnd: material
        for material in material_store.loadMaterials(x_conn, x_code)
    }
    # 取得に失敗し、前に保存した分もない年度は、使っていない。
    p_used = tuple(periodEnd for periodEnd in p_periodEnds if periodEnd in p_materials)
    p_unavailable = findUnavailableParts(p_materials, p_used)
    return CompanyFetch(x_code, p_used, p_unavailable, tuple(p_failures))


def readNewDocuments(
    x_deps: data_service.Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_report: edinet.DocumentRow,
    x_usable: list[edinet.DocumentRow],
    x_savedIds: set[str],
) -> list[material_store.MaterialDocument]:
    """1つの年度の有価証券報告書と訂正のうち、未保存のもの。

    1つでも読めなければ data_service.DocumentError。
    """
    p_targets = [(x_report, None)] + [
        (correction, x_report)
        for correction in documents.correctionsOf(x_report, x_usable)
    ]
    return [
        readMaterial(x_deps, x_client, x_rawFiles, row, base)
        for row, base in p_targets
        if row.doc_id not in x_savedIds
    ]


def findUnavailableParts(
    x_materials: dict[date, material_store.YearMaterial],
    x_periodEnds: tuple[date, ...],
) -> tuple[UnavailablePart, ...]:
    """使った年度の材料のうち、取り出せない部分。前に保存した分も含む。"""
    return tuple(
        UnavailablePart(periodEnd, part, result.reason)
        for periodEnd in x_periodEnds
        for part in extraction.PARTS
        for result, _ in [x_materials[periodEnd].parts[part]]
        if result.status == extraction.UNAVAILABLE
    )


def readMaterial(
    x_deps: data_service.Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_row: edinet.DocumentRow,
    x_base: edinet.DocumentRow | None,
) -> material_store.MaterialDocument:
    """書類1つを読んで、保存する形にする。生ファイルがなければダウンロードする。

    x_base は、訂正のときだけ元の書類。
    """
    if x_row.has_xbrl:
        p_hasKey = x_deps.settings.edinet_api_key is not None
        if not p_hasKey and x_rawFiles.findDocument(x_row.doc_id) is None:
            p_reason = data_service.MISSING_EDINET_KEY_REASON
            raise data_service.DocumentError(p_reason, "EDINET")
        p_filing, p_fetchedAt = data_service.readDocument(
            x_deps, x_client, x_rawFiles, x_row.doc_id, {}, False
        )
        p_zip = x_rawFiles.findDocument(x_row.doc_id).read_bytes()
        p_parts = extraction.extractParts(p_filing, p_zip)
    else:
        p_fetchedAt = x_deps.clock.now()
        p_missing = extraction.buildUnavailable("読めるデータがない")
        p_parts = dict.fromkeys(extraction.PARTS, p_missing)
    return material_store.MaterialDocument(
        docId=x_row.doc_id,
        # 訂正の決算期は索引では空のことがあるので、元の書類のものを使う。
        periodEnd=(x_base or x_row).period_end,
        baseDocId=None if x_base is None else x_base.doc_id,
        submittedAt=x_row.submitted_at,
        fetchedAt=p_fetchedAt,
        parts=p_parts,
    )


def buildResultDocument(x_companies: tuple[CompanyFetch, ...]) -> str:
    """会社ごとの使った年度、成否の件数と失敗の理由、取り出せない部分。"""
    p_failureRows = [
        [
            company.code,
            "－" if failure.periodEnd is None else failure.periodEnd.isoformat(),
            failure.reason,
        ]
        for company in x_companies
        for failure in company.failures
    ]
    p_failures = ["なし"]
    if p_failureRows:
        p_failures = markdown.buildTable(
            ["証券コード", "決算期", "理由"], p_failureRows
        )
    p_failedCount = sum(bool(company.failures) for company in x_companies)
    p_succeededCount = len(x_companies) - p_failedCount
    p_years = markdown.buildTable(
        ["証券コード", "使った決算期"],
        [
            [
                company.code,
                "、".join(periodEnd.isoformat() for periodEnd in company.periodEnds),
            ]
            for company in x_companies
        ],
    )
    p_rows = [
        [company.code, found.periodEnd.isoformat(), found.part, found.reason]
        for company in x_companies
        for found in company.unavailable
    ]
    p_unavailable = ["なし"]
    if p_rows:
        p_unavailable = markdown.buildTable(
            ["証券コード", "決算期", "部分", "理由"], p_rows
        )
    return markdown.joinBlocks(
        [
            ["# 材料の取得の結果"],
            [f"成功{p_succeededCount}件、失敗{p_failedCount}件"],
            p_years,
            ["## 失敗"],
            p_failures,
            ["## 取り出せない部分"],
            p_unavailable,
        ]
    )
