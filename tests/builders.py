"""架空の企業の値で、外部サービスの応答を組み立てる。"""

import json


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


def buildPage(x_records, x_paginationKey=None):
    """J-Quants の応答の本文。続きがあるときだけ pagination_key を入れる。"""
    p_payload = {"data": x_records}
    if x_paginationKey is not None:
        p_payload["pagination_key"] = x_paginationKey
    return json.dumps(p_payload, ensure_ascii=False).encode()
