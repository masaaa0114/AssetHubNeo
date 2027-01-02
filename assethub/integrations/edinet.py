"""EDINET API v2 の書類一覧と書類の取得（002-SPEC-05）。

EDINET は失敗でも HTTP 200 を返すので、本文と Content-Type で判定する。
"""

import io
import json
import zipfile
from dataclasses import dataclass
from datetime import date, datetime
from urllib.parse import quote, urlencode

from assethub.clock import JST
from assethub.integrations.http import FetchError, HttpClient, Response

BASE_URL = "https://api.edinet-fsa.go.jp/api/v2"
# 府令コード（企業内容等の開示に関する内閣府令）と、有価証券報告書・訂正の書類種別。
ORDINANCE_CODE = "010"
DOC_TYPES = ("120", "130")
# 新規公開時の有価証券届出書と、その訂正（002-SPEC-34）。届出書の書類種別は増資なども
# 含むので、様式コード（第二号の四様式）でも絞る。
REGISTRATION_TYPES = ("030", "040")
REGISTRATION_FORMS = ("024000", "024001")
WITHDRAWAL_NOTICE = "1"
# 不開示の開始（1）と、不開示中の書類（2）。解除（3）は取得できる扱い。
UNDISCLOSED_STATUSES = ("1", "2")
ZIP_CONTENT_TYPE = "application/octet-stream"
BAD_FORMAT_REASON = "応答の形が想定と違います"
NOT_ZIP_REASON = "書類が ZIP ではありません"


@dataclass(frozen=True)
class DocumentRow:
    """書類一覧の1行。

    withdrawn が True の行は「doc_id の書類が取り下げられた」という知らせで、
    ほかの項目は持たない。
    """

    doc_id: str
    edinet_code: str | None = None
    sec_code: str | None = None
    doc_type: str | None = None
    parent_doc_id: str | None = None
    period_start: date | None = None
    period_end: date | None = None
    submitted_at: datetime | None = None
    has_xbrl: bool = False
    withdrawn: bool = False
    available: bool = True


def list_documents(x_client: HttpClient, x_key: str, x_day: date) -> list[DocumentRow]:
    """その日の有価証券報告書、新規公開時の届出書、それぞれの訂正、取下げの知らせ。

    連番の順で返す。
    """
    p_params = {"date": x_day.isoformat(), "type": "2", "Subscription-Key": x_key}
    p_url = f"{BASE_URL}/documents.json?{urlencode(p_params)}"
    p_lists = []

    def checkResponse(x_response: Response) -> None:
        if 200 <= x_response.status < 300:
            p_lists.append(parseList(x_response.body))

    x_client.get(p_url, {}, checkResponse)
    return p_lists[-1]


def download(x_client: HttpClient, x_key: str, x_docId: str) -> bytes:
    """提出本文書と XBRL の ZIP。"""
    p_params = {"type": "1", "Subscription-Key": x_key}
    p_url = f"{BASE_URL}/documents/{quote(x_docId, safe='')}?{urlencode(p_params)}"
    return x_client.get(p_url, {}, checkDownload).body


def checkDownload(x_response: Response) -> None:
    if not 200 <= x_response.status < 300:
        return
    p_mediaType = x_response.content_type.split(";")[0].strip().lower()
    if p_mediaType == ZIP_CONTENT_TYPE and isZip(x_response.body):
        return
    # エラーの本文は JSON。ステータスが読めれば、それを理由にする。
    _, p_status = readStatus(x_response.body)
    if p_status is not None:
        raiseIfError(p_status)
    raise FetchError(NOT_ZIP_REASON)


def isZip(x_body: bytes) -> bool:
    try:
        with zipfile.ZipFile(io.BytesIO(x_body)):
            return True
    except (zipfile.BadZipFile, ValueError, NotImplementedError, OSError):
        return False


def readStatus(x_body: bytes) -> tuple[dict | None, str | None]:
    """JSON の本文と、そのステータス。どちらの形でもなければ (None, None)。"""
    try:
        p_payload = json.loads(x_body)
        # 鍵の誤りと呼び出し過多は、metadata のない StatusCode の形で返る。
        if "StatusCode" in p_payload:
            return p_payload, str(p_payload["StatusCode"])
        return p_payload, str(p_payload["metadata"]["status"])
    except (ValueError, KeyError, TypeError):
        return None, None


def raiseIfError(x_status: str) -> None:
    """本文の message は外部の文なので、理由には入れない。"""
    if x_status != "200":
        p_reason = f"EDINET のエラー（{x_status}）"
        raise FetchError(p_reason, x_rateLimited=x_status == "429")


def parseList(x_body: bytes) -> list[DocumentRow]:
    p_payload, p_status = readStatus(x_body)
    if p_status is None:
        raise FetchError(BAD_FORMAT_REASON)
    raiseIfError(p_status)
    try:
        p_records = p_payload["results"]
        if not isinstance(p_records, list):
            raise FetchError(BAD_FORMAT_REASON)
        p_ordered = sorted(p_records, key=lambda x_record: int(x_record["seqNumber"]))
        p_parsed = [parseDocument(record) for record in p_ordered]
    except (ValueError, KeyError, TypeError):
        raise FetchError(BAD_FORMAT_REASON) from None
    return [row for row in p_parsed if row is not None]


def parseDocument(x_record: dict) -> DocumentRow | None:
    """使わない行は None。"""
    # 取下書は府令コードと書類種別が空なので、絞り込みの前に読む。
    if x_record["withdrawalStatus"] == WITHDRAWAL_NOTICE:
        p_targetId = x_record["parentDocID"]
        return DocumentRow(p_targetId, withdrawn=True) if p_targetId else None
    if x_record["ordinanceCode"] != ORDINANCE_CODE:
        return None
    p_docType = x_record["docTypeCode"]
    if p_docType in REGISTRATION_TYPES:
        if x_record["formCode"] not in REGISTRATION_FORMS:
            return None
    elif p_docType not in DOC_TYPES:
        return None
    p_submitted = datetime.strptime(x_record["submitDateTime"], "%Y-%m-%d %H:%M")
    return DocumentRow(
        doc_id=x_record["docID"],
        edinet_code=x_record["edinetCode"],
        sec_code=x_record["secCode"],
        doc_type=x_record["docTypeCode"],
        parent_doc_id=x_record["parentDocID"],
        period_start=readDate(x_record["periodStart"]),
        period_end=readDate(x_record["periodEnd"]),
        submitted_at=p_submitted.replace(tzinfo=JST),
        has_xbrl=x_record["xbrlFlag"] == "1",
        available=x_record["disclosureStatus"] not in UNDISCLOSED_STATUSES,
    )


def readDate(x_value: str | None) -> date | None:
    return date.fromisoformat(x_value) if x_value else None
