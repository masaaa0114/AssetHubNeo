"""有価証券報告書の材料の取得（005-SPEC-04、05、08）。

索引から書類を選び、保存していない書類だけを読んで、1社ずつ保存する。
"""

import sqlite3
from collections.abc import Sequence
from contextlib import closing
from dataclasses import dataclass
from datetime import date, datetime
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
class CompanyFetch:
    code: str
    # 使った決算期。新しい順。
    periodEnds: tuple[date, ...]
    unavailable: tuple[UnavailablePart, ...]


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
    with closing(db.connect(p_settings.data_dir / "assethub.db")) as p_conn:
        p_companies = tuple(
            fetchCompany(x_deps, p_client, p_rawFiles, p_conn, code, p_startedAt)
            for code in x_codes
        )
    p_path = service.writeNewFile(
        p_settings.data_dir / "judge" / "fetch",
        p_startedAt,
        "fetch",
        buildResultDocument(p_companies),
    )
    return FetchRun(p_companies, p_path)


def fetchCompany(
    x_deps: data_service.Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_conn: sqlite3.Connection,
    x_code: str,
    x_startedAt: datetime,
) -> CompanyFetch:
    """新しい順に最大5年分の有価証券報告書のうち、未保存のものを読んで保存する。"""
    p_first = documents.firstDay(x_startedAt.astimezone(JST).date())
    # 取下げと不開示を除いた、決算期ごとの有価証券報告書。
    p_reports = documents.loadCompany(x_conn, x_code, p_first)[2]
    p_periodEnds = tuple(sorted(p_reports, reverse=True)[: material_store.YEARS])
    p_savedIds = material_store.loadSavedDocIds(x_conn, x_code)
    p_documents = [
        readMaterial(x_deps, x_client, x_rawFiles, p_reports[periodEnd])
        for periodEnd in p_periodEnds
        if p_reports[periodEnd].doc_id not in p_savedIds
    ]
    material_store.saveCompany(x_conn, x_code, p_documents)
    p_unavailable = findUnavailableParts(x_conn, x_code, p_periodEnds)
    return CompanyFetch(x_code, p_periodEnds, p_unavailable)


def findUnavailableParts(
    x_conn: sqlite3.Connection, x_code: str, x_periodEnds: tuple[date, ...]
) -> tuple[UnavailablePart, ...]:
    """使った年度の材料のうち、取り出せない部分。前に保存した分も含む。"""
    p_materials = {
        material.periodEnd: material
        for material in material_store.loadMaterials(x_conn, x_code)
    }
    return tuple(
        UnavailablePart(periodEnd, part, result.reason)
        for periodEnd in x_periodEnds
        for part in extraction.PARTS
        for result, _ in [p_materials[periodEnd].parts[part]]
        if result.status == extraction.UNAVAILABLE
    )


def readMaterial(
    x_deps: data_service.Deps,
    x_client: HttpClient,
    x_rawFiles: RawFiles,
    x_report: edinet.DocumentRow,
) -> material_store.MaterialDocument:
    """書類1つを読んで、保存する形にする。生ファイルがなければダウンロードする。"""
    if x_report.has_xbrl:
        p_filing, p_fetchedAt = data_service.readDocument(
            x_deps, x_client, x_rawFiles, x_report.doc_id, {}, False
        )
        p_zip = x_rawFiles.findDocument(x_report.doc_id).read_bytes()
        p_parts = extraction.extractParts(p_filing, p_zip)
    else:
        p_fetchedAt = x_deps.clock.now()
        p_missing = extraction.buildUnavailable("読めるデータがない")
        p_parts = dict.fromkeys(extraction.PARTS, p_missing)
    return material_store.MaterialDocument(
        docId=x_report.doc_id,
        periodEnd=x_report.period_end,
        baseDocId=None,
        submittedAt=x_report.submitted_at,
        fetchedAt=p_fetchedAt,
        parts=p_parts,
    )


def buildResultDocument(x_companies: tuple[CompanyFetch, ...]) -> str:
    """会社ごとの使った年度、失敗の件数、取り出せない部分。"""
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
            ["失敗0件"],
            p_years,
            ["## 取り出せない部分"],
            p_unavailable,
        ]
    )
