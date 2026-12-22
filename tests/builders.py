"""架空の企業の値で、外部サービスの応答を組み立てる。"""

import io
import json
import zipfile


def buildCompany(x_code, x_name="架空商事", x_sector="卸売業"):
    """上場企業の一覧の1行。"""
    return {
        "Date": "2026-12-22",
        "Code": x_code,
        "CoName": x_name,
        "S33": "6050",
        "S33Nm": x_sector,
    }


def buildBar(x_code, x_date, x_close=1000, x_adjClose=500, x_adjFactor=1):
    """日次の株価の1行。None は応答の null になる。"""
    return {
        "Date": x_date,
        "Code": x_code,
        "C": x_close,
        "AdjFactor": x_adjFactor,
        "AdjC": x_adjClose,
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


def buildPage(x_records, x_paginationKey=None):
    """J-Quants の応答の本文。続きがあるときだけ pagination_key を入れる。"""
    p_payload = {"data": x_records}
    if x_paginationKey is not None:
        p_payload["pagination_key"] = x_paginationKey
    return json.dumps(p_payload, ensure_ascii=False).encode()
