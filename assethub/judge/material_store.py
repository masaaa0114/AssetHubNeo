"""材料の表を作る、書く、訂正を重ねて読む（005-SPEC-04、05、08、plan §1.4、§3）。

書類ごとに保存し、保存した行は書き換えない。訂正は読むときに部分ごとに重ねる。
"""

import json
import sqlite3
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime

from assethub import db
from assethub.judge import extraction

# 今ある表は変えず、表の版も上げない（版を上げると evaluate が開けない）。
SCHEMA = (
    """
    CREATE TABLE IF NOT EXISTS judge_document (
        doc_id TEXT NOT NULL PRIMARY KEY,
        code TEXT NOT NULL,
        period_end TEXT NOT NULL,
        base_doc_id TEXT,
        submitted_at TEXT NOT NULL,
        fetched_at TEXT NOT NULL
    )
    """,
    """
    CREATE TABLE IF NOT EXISTS judge_material (
        doc_id TEXT NOT NULL,
        part TEXT NOT NULL,
        status TEXT NOT NULL,
        reason TEXT NOT NULL,
        content TEXT,
        PRIMARY KEY (doc_id, part)
    )
    """,
)
# 読み出す年度の数。
YEARS = 5


@dataclass(frozen=True)
class MaterialDocument:
    """保存する書類1つ。"""

    docId: str
    # 訂正では、元の書類の決算期。
    periodEnd: date
    # 訂正のときだけ、元の書類。
    baseDocId: str | None
    submittedAt: datetime
    fetchedAt: datetime
    parts: dict[str, extraction.PartResult]


@dataclass(frozen=True)
class YearMaterial:
    """訂正を重ねた後の1年度分。docId は元の書類。"""

    periodEnd: date
    docId: str
    # 部分の名前から、(結果, 出どころの書類 ID)。
    parts: dict[str, tuple[extraction.PartResult, str]]


def saveCompany(
    x_conn: sqlite3.Connection, x_code: str, x_documents: Iterable[MaterialDocument]
) -> None:
    """1社の書類を1つの取引で足す。途中で止まれば何も変わらない。"""
    with db.transaction(x_conn):
        for statement in SCHEMA:
            x_conn.execute(statement)
        for document in x_documents:
            saveDocument(x_conn, x_code, document)


def saveDocument(
    x_conn: sqlite3.Connection, x_code: str, x_document: MaterialDocument
) -> None:
    """書類1つと、その部分を足す。取引の中で呼ぶ。"""
    x_conn.execute(
        "INSERT INTO judge_document (doc_id, code, period_end, base_doc_id,"
        " submitted_at, fetched_at) VALUES (?, ?, ?, ?, ?, ?)",
        (
            x_document.docId,
            x_code,
            x_document.periodEnd.isoformat(),
            x_document.baseDocId,
            x_document.submittedAt.isoformat(timespec="seconds"),
            x_document.fetchedAt.isoformat(timespec="seconds"),
        ),
    )
    x_conn.executemany(
        "INSERT INTO judge_material (doc_id, part, status, reason, content)"
        " VALUES (?, ?, ?, ?, ?)",
        [
            (
                x_document.docId,
                x_part,
                x_result.status,
                x_result.reason,
                toStoredContent(x_result.content),
            )
            for x_part, x_result in x_document.parts.items()
        ],
    )


def toStoredContent(x_content: str | dict | None) -> str | None:
    """文章はそのまま、数字は JSON の文字にする。"""
    if isinstance(x_content, dict):
        return json.dumps(x_content, ensure_ascii=False)
    return x_content


def loadMaterials(x_conn: sqlite3.Connection, x_code: str) -> tuple[YearMaterial, ...]:
    """決算期の新しい順に最大5年分。材料の表がなければ空。"""
    p_table = x_conn.execute(
        "SELECT 1 FROM sqlite_master WHERE type = 'table' AND name = 'judge_document'"
    ).fetchone()
    if p_table is None:
        return ()
    p_documents = x_conn.execute(
        "SELECT doc_id, period_end, base_doc_id FROM judge_document WHERE code = ?"
        " ORDER BY submitted_at, doc_id",
        (x_code,),
    ).fetchall()
    # 同じ決算期の有価証券報告書が2件以上あれば、提出の新しいもの（002 と同じ）。
    p_bases = {
        p_periodEnd: p_docId
        for p_docId, p_periodEnd, p_baseDocId in p_documents
        if p_baseDocId is None
    }
    p_materials = []
    for periodEnd in sorted(p_bases, reverse=True)[:YEARS]:
        p_docId = p_bases[periodEnd]
        p_parts = loadParts(x_conn, p_docId)
        # 提出の古い順に重ねるので、新しい訂正の「値あり」が残る。
        for correctionId, _, baseDocId in p_documents:
            if baseDocId != p_docId:
                continue
            p_parts.update(
                (x_part, x_found)
                for x_part, x_found in loadParts(x_conn, correctionId).items()
                if x_found[0].status == extraction.AVAILABLE
            )
        p_materials.append(
            YearMaterial(date.fromisoformat(periodEnd), p_docId, p_parts)
        )
    return tuple(p_materials)


def loadParts(
    x_conn: sqlite3.Connection, x_docId: str
) -> dict[str, tuple[extraction.PartResult, str]]:
    """書類1つの、部分の名前ごとの (結果, 書類 ID)。"""
    p_rows = x_conn.execute(
        "SELECT part, status, reason, content FROM judge_material WHERE doc_id = ?",
        (x_docId,),
    )
    p_parts = {}
    for part, status, reason, content in p_rows:
        if part in extraction.NUMBER_PARTS and content is not None:
            content = json.loads(content)
        p_parts[part] = (extraction.PartResult(status, reason, content), x_docId)
    return p_parts
