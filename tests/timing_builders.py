"""006、007: 架空の株価、決算の要約、信用残高を保存する道具。"""

import re
import shutil
from contextlib import closing
from datetime import date, timedelta
from decimal import Decimal
from pathlib import Path

from assethub import db
from assethub.data import store
from assethub.integrations import jquants
from assethub.judge import service as judge_service
from assethub.timing import rules, saved
from tests import evaluate_builders, judge_builders

CONTEXT_DIR = Path(__file__).resolve().parents[1] / "context"
NOW = evaluate_builders.NOW
LAST_DAY = date(2026, 12, 24)


def copyContext(x_dir, x_changes=None):
    """本物のルールのファイルを写す。x_changes は {元の文字: 書き換える文字}。

    短期の損切りの割合は、利用者が変えてもテストが変わらないように「未定」にする。
    """
    shutil.copytree(CONTEXT_DIR, x_dir)
    p_path = x_dir / "rules-params.yaml"
    p_text = p_path.read_text(encoding="utf-8")
    p_text = re.sub(r"short_loss: [^}]+", "short_loss: 未定", p_text)
    for old, new in (x_changes or {}).items():
        assert p_text.count(old) == 1, old
        p_text = p_text.replace(old, new)
    p_path.write_text(p_text, encoding="utf-8")
    return x_dir


def readRules(x_dir, x_changes=None):
    return rules.readTimingRules(copyContext(x_dir, x_changes))


def listDays(x_count, x_last=LAST_DAY):
    """x_last までの平日を、古い順に x_count 日。"""
    p_days = []
    p_day = x_last
    while len(p_days) < x_count:
        if p_day.weekday() < 5:
            p_days.append(p_day)
        p_day -= timedelta(days=1)
    return p_days[::-1]


def buildBars(x_closes, x_last=LAST_DAY, x_gap="2"):
    """終値の並びから、高値と安値が x_gap だけ離れた日足。"""
    p_gap = None if x_gap is None else Decimal(x_gap)
    return tuple(
        saved.Bar(
            day,
            Decimal(str(close)),
            None if p_gap is None else Decimal(str(close)) + p_gap,
            None if p_gap is None else Decimal(str(close)) - p_gap,
        )
        for day, close in zip(listDays(len(x_closes), x_last), x_closes, strict=True)
    )


def buildData(x_closes, **x_options):
    return saved.TimingData(bars=buildBars(x_closes), **x_options)


def listWaves(x_count, x_base=1000, x_height=5):
    """上がりも下がりもしない、小さな波の終値。"""
    p_shape = (0, 1, 2, 1, 0, -1, -2, -1)
    return [
        x_base + x_height * p_shape[index % len(p_shape)] for index in range(x_count)
    ]


def listClimb(x_count, x_base=1000, x_step=3):
    """同じ幅で上がり続ける終値。どのサインも出ない。"""
    return [x_base + x_step * index for index in range(x_count)]


def buildStatement(
    x_discDate, x_period, x_fyEnd, x_numbers, x_docType=None, x_nextFyEnd=None
):
    """決算の要約の1件。x_numbers は {項目名: 数字}。"""
    p_type = x_docType or f"{x_period}FinancialStatements_Consolidated_JP"
    return jquants.StatementRow(
        disc_no=f"{x_discDate:%Y%m%d}{x_period}",
        disc_date=x_discDate,
        disc_time="15:00:00",
        doc_type=p_type,
        period_type=x_period,
        period_end=None,
        fy_end=x_fyEnd,
        next_fy_end=x_nextFyEnd,
        numbers={key: Decimal(str(value)) for key, value in x_numbers.items()},
    )


def listStatements():
    """2025年3月期の通期から2027年3月期の2Qまでと、上方修正の1件。"""
    p_statements = []
    for year, scale in ((2026, 100), (2027, 120)):
        p_fyEnd = date(year, 3, 31)
        p_days = (
            ("1Q", date(year - 1, 8, 7), 1),
            ("2Q", date(year - 1, 11, 7), 2),
            ("3Q", date(year, 2, 6), 3),
            ("FY", date(year, 5, 12), 4),
        )
        for period, day, count in p_days:
            if day > LAST_DAY:
                break
            p_numbers = {
                "Sales": scale * count * 1_000_000,
                "OP": scale * count * 100_000,
                "OdP": scale * count * 110_000,
                "NP": scale * count * 70_000,
            }
            p_forecast = {
                "FSales": scale * 4_000_000,
                "FOP": scale * 400_000,
                "FNP": scale * 280_000,
                "FDivAnn": 10,
            }
            p_next = None
            if period == "FY":
                p_forecast = {"NxFSales": 460_000_000, "NxFOP": 44_000_000}
                p_next = date(year + 1, 3, 31)
            p_statements.append(
                buildStatement(
                    day, period, p_fyEnd, p_numbers | p_forecast, x_nextFyEnd=p_next
                )
            )
    p_statements.append(
        buildStatement(
            date(2026, 12, 1),
            "2Q",
            date(2027, 3, 31),
            {"FSales": 480_000_000, "FOP": 60_000_000},
            "EarnForecastRevision",
        )
    )
    return p_statements


def savePrices(x_conn, x_code, x_closes, x_gap="2"):
    p_rows = [
        jquants.PriceRow(
            bar.day,
            bar.close,
            bar.close,
            Decimal(1),
            adj_high=bar.high,
            adj_low=bar.low,
        )
        for bar in buildBars(x_closes, x_gap=x_gap)
    ]
    store.save_prices(x_conn, x_code, p_rows, NOW)


def saveTimedCompany(x_dataDir, x_code, x_sector="非鉄金属", x_closes=None, **x_values):
    """財務、1年半分の株価、決算の要約がある会社。信用残高は契約外。"""
    x_dataDir.mkdir(parents=True, exist_ok=True)
    with closing(db.connect(x_dataDir / "assethub.db")) as p_conn:
        judge_builders.savePricedCompany(p_conn, x_code, x_sector, x_values)
        p_closes = listWaves(400) if x_closes is None else x_closes
        savePrices(p_conn, x_code, p_closes)
        saved.saveStatements(p_conn, x_code, listStatements(), NOW)
        saved.saveFailure(
            p_conn, x_code, saved.MARGINS, jquants.OUT_OF_PLAN_REASON, NOW
        )


def buildDeps(x_root, x_clock, x_changes=None):
    """本物のルールを写した judge_service.Deps。"""
    copyContext(x_root / "context", x_changes)
    return judge_service.Deps(x_root / "data", x_root / "context", x_clock)
