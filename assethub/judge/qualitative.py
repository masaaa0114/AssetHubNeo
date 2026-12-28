"""定性評価の欄の定義、検査、ファイルの読み書き、下書きの保存、確定。

005-SPEC-11〜005-SPEC-15。
"""

import copy
import os
import sqlite3
import sys
import uuid
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

from assethub import db
from assethub.data import store

if TYPE_CHECKING:
    # service がこのモジュールを呼ぶので、実行時には読み込まない（循環を避ける）。
    from assethub.judge.service import Deps


@dataclass(frozen=True)
class FieldSpec:
    # 文章、選択肢、一覧のどれか。
    kind: str
    # 選択肢の欄の値。推定の値の一覧では、1件の種類（kind）の値。
    choices: tuple[str, ...] = ()
    # 文章の一覧の件数の下限と上限。
    minCount: int = 0
    maxCount: int = 0


@dataclass(frozen=True)
class FieldProblem:
    name: str
    reason: str


TEXT = FieldSpec("文章")
RATING = FieldSpec("選択肢", ("S", "A", "B", "C", "D"))
GRADE = FieldSpec("選択肢", ("◎", "○", "△", "×", "？"))
DEPTH = FieldSpec("選択肢", ("非常に深い", "深い", "普通", "浅い・なし"))
STRENGTH = FieldSpec("選択肢", ("強い", "ある", "弱い", "ない"))
APPLIES = FieldSpec("選択肢", ("該当", "非該当"))
POINTS = FieldSpec("一覧", minCount=3, maxCount=4)
ESTIMATES_NAME = "market.estimates"
ESTIMATES = FieldSpec("一覧", ("市場シェア", "順位", "市場の大きさ"))
# この値の推定は、出典が空でよい。
SOURCE_NOT_FOUND = "調べたが出典が見つからない"

# 欄の名前（「.」で入れ子をたどる）と定義。順は spec §3「定性評価の欄」の表。
FIELDS = {
    "rating": RATING,
    "overview": TEXT,
    "filters.business.grade": GRADE,
    "filters.business.reason": TEXT,
    "filters.moat.grade": GRADE,
    "filters.moat.reason": TEXT,
    "filters.management.grade": GRADE,
    "filters.management.reason": TEXT,
    "business.model": TEXT,
    "business.durability": TEXT,
    "market.position": TEXT,
    "market.pricing_power": TEXT,
    ESTIMATES_NAME: ESTIMATES,
    "moat.depth": DEPTH,
    "moat.brand.strength": STRENGTH,
    "moat.brand.basis": TEXT,
    "moat.brand.barrier": TEXT,
    "moat.switching.strength": STRENGTH,
    "moat.switching.basis": TEXT,
    "moat.switching.barrier": TEXT,
    "moat.network.strength": STRENGTH,
    "moat.network.basis": TEXT,
    "moat.network.barrier": TEXT,
    "moat.cost.strength": STRENGTH,
    "moat.cost.basis": TEXT,
    "moat.cost.barrier": TEXT,
    "moat.expansion": TEXT,
    "moat.erosion": TEXT,
    "competition.main_area": TEXT,
    "competition.advantage": TEXT,
    "finance.comment": TEXT,
    "finance.management": TEXT,
    "summary.strengths": POINTS,
    "summary.concerns": POINTS,
    "signals.B-703.applies": APPLIES,
    "signals.B-703.basis": TEXT,
    "signals.B-707.applies": APPLIES,
    "signals.B-707.basis": TEXT,
}

# 欄がないことを表す値。
MISSING = object()

# 下書きの作業ファイルの名前の、証券コードより後ろ。
DRAFT_SUFFIX = "-draft.yaml"

# 定性評価ファイルのキー。この順に書く（spec §3）。
FILE_KEYS = (
    "code",
    "name",
    "status",
    "updated_at",
    "confirmed_at",
    "confirmed_period_end",
    "draft",
    "confirmed",
)
# この長さを超える文章と、改行のある文章は「|」の形で書く。
LONG_TEXT_LENGTH = 40


@dataclass(frozen=True)
class Assessment:
    """定性評価ファイルの中身。値は全部、書かれた文字のまま。"""

    code: str
    name: str
    status: str
    updatedAt: str
    confirmedAt: str
    confirmedPeriodEnd: str
    # 欄がないか空なら None。中身の形は checkAssessment で確かめる。
    draft: object
    confirmed: object


class UnreadableAssessment(Exception):
    def __init__(self, x_reason: str):
        super().__init__(x_reason)
        self.reason = x_reason


class TextLoader(yaml.BaseLoader):
    """全部の値を文字として読み、同じキーの重なりをエラーにする。"""

    def construct_mapping(self, x_node, x_deep=False):
        p_mapping = super().construct_mapping(x_node, deep=x_deep)
        if len(p_mapping) != len(x_node.value):
            raise yaml.constructor.ConstructorError(
                problem="同じキーが重なっている", problem_mark=x_node.start_mark
            )
        return p_mapping


class TextDumper(yaml.SafeDumper):
    pass


def representText(x_dumper: yaml.SafeDumper, x_text: str) -> yaml.ScalarNode:
    p_style = None
    if "\x85" in x_text:
        # この区切りは、ほかの形だと読み直すと改行に変わる。
        p_style = '"'
    elif "\n" in x_text or len(x_text) > LONG_TEXT_LENGTH:
        p_style = "|"
    return x_dumper.represent_scalar("tag:yaml.org,2002:str", x_text, style=p_style)


TextDumper.add_representer(str, representText)


def saveDraft(x_deps: "Deps", x_code: str) -> tuple[FieldProblem, ...]:
    """下書きの作業ファイルを検査し、定性評価ファイルの draft を置き換える。

    空なら成功。失敗のときは何も変えない。ファイルの失敗は、name がファイル名。
    """
    p_codeProblems = checkCode(x_code)
    if p_codeProblems:
        return p_codeProblems

    p_workPath = getWorkDir(x_deps.dataDir) / f"{x_code}{DRAFT_SUFFIX}"
    try:
        p_draft = loadYaml(p_workPath)
    except FileNotFoundError:
        return (FieldProblem(p_workPath.name, "作業ファイルがない"),)
    except UnreadableAssessment as p_err:
        return (FieldProblem(p_workPath.name, p_err.reason),)
    p_problems = checkAssessment(p_draft)
    if p_problems:
        return p_problems

    p_path = getQualitativePath(x_deps.dataDir, x_code)
    try:
        p_saved = loadMapping(p_path)
    except UnreadableAssessment as p_err:
        return (FieldProblem(p_path.name, p_err.reason),)

    # 確定の欄は、読んだ値のまま書き戻す。
    p_content = buildContent(p_saved or {})
    p_content["code"] = x_code
    p_content["name"] = findCompanyName(x_deps.dataDir, x_code) or p_content["name"]
    p_content["status"] = "draft"
    p_content["updated_at"] = formatNow(x_deps)
    p_content["draft"] = p_draft
    return writeQualitative(p_path, p_content)


def confirm(x_deps: "Deps", x_code: str) -> tuple[FieldProblem, ...]:
    """draft を検査し、全部の欄を confirmed に写す。

    空なら成功。失敗のときは何も変えない。ファイルの失敗は、name がファイル名。
    """
    p_codeProblems = checkCode(x_code)
    if p_codeProblems:
        return p_codeProblems

    p_path = getQualitativePath(x_deps.dataDir, x_code)
    try:
        p_saved = loadMapping(p_path)
    except UnreadableAssessment as p_err:
        return (FieldProblem(p_path.name, p_err.reason),)
    if p_saved is None:
        return (FieldProblem(p_path.name, "定性評価ファイルがない"),)
    p_draft = p_saved.get("draft")
    if not p_draft:
        return (FieldProblem(p_path.name, "draft がない"),)
    p_problems = checkAssessment(p_draft)
    if p_problems:
        return p_problems

    try:
        p_periodEnd = findLatestPeriodEnd(x_deps.dataDir, x_code)
    except sqlite3.Error as p_err:
        return (FieldProblem("assethub.db", f"読めない: {p_err}"),)

    p_now = formatNow(x_deps)
    p_content = buildContent(p_saved)
    p_content["status"] = "confirmed"
    p_content["updated_at"] = p_now
    p_content["confirmed_at"] = p_now
    p_content["confirmed_period_end"] = p_periodEnd
    # 同じ値のままだと YAML の参照になり、draft の直しが confirmed に効いてしまう。
    p_content["confirmed"] = copy.deepcopy(p_draft)
    return writeQualitative(p_path, p_content)


def checkCode(x_code: str) -> tuple[FieldProblem, ...]:
    """パスに使う前に確かめる（「../」などでほかの場所を見に行かない）。"""
    if x_code.isascii() and x_code.isalnum():
        return ()
    return (FieldProblem(x_code, "証券コードが英数字ではない"),)


def getWorkDir(x_dataDir: Path) -> Path:
    """AI が読み書きする作業ファイルのフォルダ。"""
    return x_dataDir / "judge" / "work"


def getQualitativePath(x_dataDir: Path, x_code: str) -> Path:
    return x_dataDir / "judge" / "qualitative" / f"{x_code}.yaml"


def formatNow(x_deps: "Deps") -> str:
    return x_deps.clock.now().isoformat(timespec="seconds")


def buildContent(x_saved: dict) -> dict:
    """書く内容の元。キーは FILE_KEYS の順で、保存した値を残す。"""
    p_content = dict.fromkeys(FILE_KEYS, "")
    p_content.update(x_saved)
    return p_content


def writeQualitative(x_path: Path, x_content: dict) -> tuple[FieldProblem, ...]:
    """定性評価ファイルを書く。空なら成功。"""
    try:
        writeFile(x_path, x_content)
    except (OSError, UnicodeError) as p_err:
        return (FieldProblem(x_path.name, f"書けない: {p_err}"),)
    return ()


def findLatestPeriodEnd(x_dataDir: Path, x_code: str) -> str:
    """保存した財務の最も新しい決算期。保存がなければ空。

    保存データがあるのに読めなければ sqlite3.Error。
    """
    p_dbPath = x_dataDir / "assethub.db"
    if not p_dbPath.exists():
        return ""
    with closing(db.connectReadOnly(p_dbPath)) as p_conn:
        p_years = store.load_years(p_conn, x_code)
    # load_years は新しい順。
    return p_years[0].rows.period_end.isoformat() if p_years else ""


def findCompanyName(x_dataDir: Path, x_code: str) -> str:
    """保存した一覧の社名。読めないか一覧になければ空。"""
    try:
        with closing(db.connectReadOnly(x_dataDir / "assethub.db")) as p_conn:
            p_company = store.load_companies(p_conn).get(x_code)
    except sqlite3.Error:
        return ""
    return "" if p_company is None else p_company.name


def readFile(x_path: Path) -> Assessment | None:
    """定性評価ファイル。なければ None。読めなければ UnreadableAssessment。"""
    p_content = loadMapping(x_path)
    if p_content is None:
        return None
    return Assessment(
        code=p_content.get("code", ""),
        name=p_content.get("name", ""),
        status=p_content.get("status", ""),
        updatedAt=p_content.get("updated_at", ""),
        confirmedAt=p_content.get("confirmed_at", ""),
        confirmedPeriodEnd=p_content.get("confirmed_period_end", ""),
        draft=p_content.get("draft") or None,
        confirmed=p_content.get("confirmed") or None,
    )


def loadMapping(x_path: Path) -> dict | None:
    """定性評価ファイルのキーと値。なければ None。"""
    try:
        p_content = loadYaml(x_path)
    except FileNotFoundError:
        return None
    if not isinstance(p_content, dict):
        raise UnreadableAssessment("読めない: 項目の組ではない")
    return p_content


def loadYaml(x_path: Path) -> object:
    """ファイルがなければ FileNotFoundError。読めなければ UnreadableAssessment。"""
    try:
        # utf-8-sig は、利用者のエディタが付けた BOM を除く。
        return yaml.load(x_path.read_text(encoding="utf-8-sig"), Loader=TextLoader)
    except FileNotFoundError:
        raise
    except (OSError, ValueError, yaml.YAMLError, RecursionError) as p_err:
        raise UnreadableAssessment(f"読めない: {p_err}") from p_err


def writeFile(x_path: Path, x_content: dict) -> None:
    """同じフォルダの一時ファイルに書き終えてから、名前を変える。"""
    p_text = yaml.dump(
        x_content,
        Dumper=TextDumper,
        allow_unicode=True,
        sort_keys=False,
        # 文章を途中で折り返さない。
        width=sys.maxsize,
    )
    x_path.parent.mkdir(parents=True, exist_ok=True)
    p_tempPath = x_path.with_name(f".{x_path.name}.{uuid.uuid4().hex}.tmp")
    try:
        p_tempPath.write_text(p_text, encoding="utf-8")
        os.replace(p_tempPath, x_path)
    finally:
        # 名前を変えた後は、もう無い。失敗と中断では書きかけを消す。
        p_tempPath.unlink(missing_ok=True)


def checkAssessment(x_data: object) -> tuple[FieldProblem, ...]:
    """draft か confirmed の中身の、通らない欄の全部。空なら検査に通る。"""
    p_problems = []
    for name, field in FIELDS.items():
        p_value = findValue(x_data, name)
        if field.kind == "一覧":
            p_problems.extend(checkList(name, p_value, field))
        else:
            p_problems.extend(checkScalar(name, p_value, field))
    return tuple(p_problems)


def findValue(x_data: object, x_name: str) -> object:
    p_value = x_data
    for key in x_name.split("."):
        if not isinstance(p_value, dict) or key not in p_value:
            return MISSING
        p_value = p_value[key]
    return p_value


def isBlank(x_value: object) -> bool:
    return isinstance(x_value, str) and not x_value.strip()


def checkScalar(x_name: str, x_value: object, x_field: FieldSpec) -> list[FieldProblem]:
    """文章か選択肢の欄1つ。"""
    p_reason = None
    if x_value is MISSING:
        p_reason = "ない"
    elif isBlank(x_value):
        p_reason = "空"
    elif x_field.kind == "選択肢":
        if x_value not in x_field.choices:
            p_reason = "選択肢にない値"
    elif not isinstance(x_value, str):
        p_reason = "文章ではない"
    return [] if p_reason is None else [FieldProblem(x_name, p_reason)]


def checkList(x_name: str, x_value: object, x_field: FieldSpec) -> list[FieldProblem]:
    if x_value is MISSING:
        return [FieldProblem(x_name, "ない")]
    if isBlank(x_value):
        return [FieldProblem(x_name, "空")]
    if not isinstance(x_value, list):
        return [FieldProblem(x_name, "一覧ではない")]
    if x_name == ESTIMATES_NAME:
        return checkEstimates(x_value, x_field.choices)

    p_problems = []
    if not x_field.minCount <= len(x_value) <= x_field.maxCount:
        p_problems.append(FieldProblem(x_name, "件数が合わない"))
    for number, item in enumerate(x_value, start=1):
        p_problems.extend(checkScalar(f"{x_name}[{number}]", item, TEXT))
    return p_problems


def checkEstimates(x_items: list, x_kinds: tuple[str, ...]) -> list[FieldProblem]:
    """推定の値の一覧。3つの種類がそれぞれ1件以上要る。"""
    p_problems = []
    p_foundKinds = []
    for number, item in enumerate(x_items, start=1):
        p_name = f"{ESTIMATES_NAME}[{number}]"
        if not isinstance(item, dict):
            p_problems.append(FieldProblem(p_name, "項目の組ではない"))
            continue
        p_foundKinds.append(item.get("kind"))
        p_problems.extend(checkEstimate(p_name, item, x_kinds))
    p_problems.extend(
        FieldProblem(ESTIMATES_NAME, f"件数が合わない（{p_kind}がない）")
        for p_kind in x_kinds
        if p_kind not in p_foundKinds
    )
    return p_problems


def checkEstimate(
    x_name: str, x_item: dict, x_kinds: tuple[str, ...]
) -> list[FieldProblem]:
    p_kind = x_item.get("kind", MISSING)
    p_value = x_item.get("value", MISSING)
    p_source = x_item.get("source", "")
    p_problems = [
        *checkScalar(f"{x_name}.kind", p_kind, FieldSpec("選択肢", x_kinds)),
        *checkScalar(f"{x_name}.value", p_value, TEXT),
    ]
    p_isNotFound = isinstance(p_value, str) and p_value.strip() == SOURCE_NOT_FOUND
    if not isinstance(p_source, str):
        p_problems.append(FieldProblem(f"{x_name}.source", "文章ではない"))
    elif isBlank(p_source) and not p_isNotFound:
        p_problems.append(FieldProblem(f"{x_name}.source", "推定の値に出典がない"))
    return p_problems
