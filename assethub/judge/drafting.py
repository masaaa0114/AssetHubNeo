"""下書きの準備、材料の作業ファイル、参考の結果（005-SPEC-09、plan §1.5）。

省くのは作業ファイルの文章だけで、保存した材料は変えない。
参考の結果は AI が読むので、金額を書かない。
通信はせず、定性評価ファイルも変えない。
"""

import re
import sqlite3
import unicodedata
from contextlib import closing
from dataclasses import dataclass
from pathlib import Path

from assethub import db
from assethub.data import store
from assethub.evaluate import company_report, evaluation, run, saved
from assethub.evaluate import rules as evaluate_rules
from assethub.evaluate import service as evaluate_service
from assethub.judge import extraction, material_store, qualitative, service

# 下書きを一度に作れる会社の数。
MAX_COMPANIES = 10
# 評価の観点。読めなければ下書きを始めない。
VIEWPOINT_FILE = "buffett-analysis.md"
# judge draft が作り直す作業ファイルの、証券コードより後ろ。
MATERIAL_SUFFIX = "-material.md"
REFERENCE_SUFFIX = "-reference.md"
WORK_SUFFIXES = (MATERIAL_SUFFIX, qualitative.DRAFT_SUFFIX, REFERENCE_SUFFIX)
# 参考の結果の冒頭の注意。
REFERENCE_NOTES = (
    "このファイルの結果は、書き写さない、計算しない、予想しない。",
    "指定した会社の組が分析の実行と違うと、BS-2 と B-310 の結果が違うことがある。",
)

MDA = "経営者による分析"
# 前の年も載せる部分。
EVERY_YEAR_PARTS = ("事業の内容", "事業等のリスク", "経営方針", MDA)
# 見出しと、その下に載せる保存上の部分。
EVERY_YEAR_SECTIONS = tuple((part, (part,)) for part in EVERY_YEAR_PARTS)
LATEST_ONLY_SECTIONS = (
    ("役員の状況と報酬", ("役員の状況", "役員の報酬")),
    ("大株主の状況", ("大株主の状況",)),
)
SECTIONS = EVERY_YEAR_SECTIONS + LATEST_ONLY_SECTIONS

# 金額の単位。
AMOUNT_UNITS = "兆億万千百円"
# 項目の番号などの後ろに続く文字。数字と、金額の単位は含めない。
FOLLOWING_TEXT = rf"(?=[「『【]|[^\W\d{AMOUNT_UNITS}])"
# NFKC で数字に変わるので、変える前に除く。
CIRCLED_NUMBER = re.compile(r"[①-⑳]" + FOLLOWING_TEXT)
ITEM_NUMBER = re.compile(r"^(?:\(\d{1,2}\)|\d{1,2}[.)])" + FOLLOWING_TEXT)
# 年度、年月日、期。
PERIOD = re.compile(
    r"(?<![\d,.])(?:"
    r"(?:19|20)\d\d/(?:1[0-2]|0?[1-9])(?:/(?:3[01]|[12]\d|0?[1-9]))?(?![\d,.%])"
    r"|(?:(?:19|20)\d\d|(?:令和|平成)(?:\d{1,2}|元))年"
    r"(?:度|\d{1,2}月(?:期|\d{1,2}日)?)?"
    r"|(?:1[0-2]|[1-9])月(?:\d{1,2}日|期|末)"
    r")"
    r"|第\d{1,3}(?:四半)?期"
)
# 注の番号。「受注12億円」のような金額は除かない。
NOTE_NUMBER = re.compile(
    rf"(?:※|\*|(?<![一-鿿])注)\)?\d{{1,2}}(?![\d.%倍{AMOUNT_UNITS}])"
    rf"(?:[,、]\d{{1,2}}(?![\d,.%倍{AMOUNT_UNITS}]))*"
)


@dataclass(frozen=True)
class DraftRun:
    """下書きの準備の結果。problems が空なら失敗はない。"""

    paths: tuple[Path, ...] = ()
    problems: tuple[str, ...] = ()


def prepareDrafts(x_deps: service.Deps, x_codes: list[str]) -> DraftRun:
    """前の作業ファイルを消し、会社ごとの材料、空の下書き、参考の結果を作る。

    x_codes は重なりのない、MAX_COMPANIES 件以下の証券コード。
    観点のファイルか保存データが読めないときは、何も消さず、何も作らない。
    """
    p_viewpointPath = x_deps.contextDir / VIEWPOINT_FILE
    try:
        p_viewpointPath.read_text(encoding="utf-8-sig")
    except (OSError, ValueError) as p_err:
        return DraftRun(problems=(f"{p_viewpointPath}: 読めない: {p_err}",))

    p_problems = []
    p_codes = []
    for code in x_codes:
        p_codeProblems = qualitative.checkCode(code)
        if p_codeProblems:
            p_problems.append(f"{code}: {p_codeProblems[0].reason}")
        else:
            p_codes.append(code)
    p_dbPath = x_deps.dataDir / "assethub.db"
    # 材料がある会社がなければ、計算しない（保存データがないこともある）。
    p_evaluateRun = None
    try:
        p_companies = loadCompanyMaterials(p_dbPath, p_codes)
        if any(materials for _, materials in p_companies.values()):
            p_evaluateRun = calculateEvaluation(x_deps, tuple(p_codes))
    except sqlite3.Error as p_err:
        return DraftRun(problems=(f"assethub.db: 読めない: {p_err}",))

    p_workDir = qualitative.getWorkDir(x_deps.dataDir)
    try:
        removeWorkFiles(p_workDir)
    except OSError as p_err:
        # 前の内容が残ると、今回の下書きの材料に混ざる。
        return DraftRun(problems=(f"前の作業ファイルを消せない: {p_err}",))

    p_paths = []
    for code in p_codes:
        p_name, p_materials = p_companies[code]
        if not p_materials:
            p_problems.append(
                f"{code}: 材料を取得していない。先に次の命令を実行してください: "
                f"python -m assethub judge fetch {code}"
            )
            continue
        p_failure = next(
            (each for each in p_evaluateRun.failures if each.code == code), None
        )
        if p_failure is not None and not lacksSavedData(p_failure):
            p_problems.append(f"{code}: {'、'.join(p_failure.reasons)}")
        p_reference = buildReferenceText(code, p_name, p_evaluateRun, p_failure)
        try:
            p_paths += writeWorkFiles(p_workDir, code, p_name, p_materials, p_reference)
        except (OSError, UnicodeError) as p_err:
            p_problems.append(f"{code}: 結果を書けない: {p_err}")
    if p_evaluateRun is not None:
        p_problems += map(company_report.describeProblem, p_evaluateRun.rules.problems)
    return DraftRun(tuple(p_paths), tuple(p_problems))


def calculateEvaluation(
    x_deps: service.Deps, x_codes: tuple[str, ...]
) -> run.EvaluateRun:
    """指定した会社をまとめて、`evaluate` と同じ計算をする。何も書かない。

    保存データを開けなければ sqlite3.Error。
    """
    p_companies, p_failures = evaluate_service.loadCompanies(
        x_deps.dataDir / "assethub.db", x_codes
    )
    p_run = run.EvaluateRun(
        startedAt=x_deps.clock.now(),
        codes=x_codes,
        evaluations=(),
        comparisons=(),
        failures=p_failures,
        rules=evaluate_rules.readRules(x_deps.contextDir),
    )
    return evaluate_service.calculateRun(p_run, p_companies)[0]


def lacksSavedData(x_failure: run.FailedCompany) -> bool:
    """保存した財務か株価がないことだけが理由の失敗か。下書きの失敗にはしない。"""
    return set(x_failure.reasons) <= {saved.NO_FINANCIALS, saved.NO_PRICES}


def buildReferenceText(
    x_code: str,
    x_name: str,
    x_run: run.EvaluateRun,
    x_failure: run.FailedCompany | None,
) -> str:
    """AI に読ませる財務と価格の結果。判定の記号、状態の名前、区分だけを書く。"""
    p_head = [f"# 参考の結果: {x_code} {x_name}".rstrip(), "", *REFERENCE_NOTES, ""]
    if x_failure is None:
        p_evaluation = next(
            each for each in x_run.evaluations if each.saved.company.code == x_code
        )
        p_body = buildReferenceResult(p_evaluation)
    else:
        p_body = [f"判定を出せない: {'、'.join(x_failure.reasons)}"]
        if lacksSavedData(x_failure):
            p_body.append(
                f"次の命令を実行してください: python -m assethub data fetch {x_code}"
            )
    return "\n".join([*p_head, *p_body]) + "\n"


def buildReferenceResult(x_evaluation: evaluation.Evaluation) -> list[str]:
    """B-310、価格の区分、28項目の判定。実績値と理由の文は書かない。"""
    p_valuation = x_evaluation.valuation
    # 区分がないときの理由の文は使わず、状態の名前だけを書く。
    p_zone = p_valuation.zone or f"出せない（{p_valuation.fair.status}）"
    return [
        f"- B-310（合格ライン）: {x_evaluation.total.status}",
        f"- 価格の区分: {p_zone}",
        "",
        "## 28項目の判定",
        "",
        *(
            f"- {each.rule_id} {each.label}: {each.mark or each.status}"
            for each in x_evaluation.judgements
        ),
    ]


def loadCompanyMaterials(
    x_dbPath: Path, x_codes: list[str]
) -> dict[str, tuple[str, tuple[material_store.YearMaterial, ...]]]:
    """証券コードごとの (社名, 材料)。保存データがなければ、材料はどれも空。

    保存データがあるのに読めなければ sqlite3.Error。
    """
    if not x_dbPath.exists():
        return {code: ("", ()) for code in x_codes}
    with closing(db.connectReadOnly(x_dbPath)) as p_conn:
        p_listed = store.load_companies(p_conn)
        return {
            code: (
                p_listed[code].name if code in p_listed else "",
                material_store.loadMaterials(p_conn, code),
            )
            for code in x_codes
        }


def removeWorkFiles(x_workDir: Path) -> None:
    for suffix in WORK_SUFFIXES:
        for path in x_workDir.glob(f"*{suffix}"):
            path.unlink()


def writeWorkFiles(
    x_workDir: Path,
    x_code: str,
    x_name: str,
    x_materials: tuple[material_store.YearMaterial, ...],
    x_reference: str,
) -> tuple[Path, Path, Path]:
    """1社の、材料の作業ファイル、空の下書き、参考の結果。"""
    p_materialPath = x_workDir / f"{x_code}{MATERIAL_SUFFIX}"
    p_draftPath = x_workDir / f"{x_code}{qualitative.DRAFT_SUFFIX}"
    p_referencePath = x_workDir / f"{x_code}{REFERENCE_SUFFIX}"
    p_text = buildMaterialText(x_code, x_name, x_materials)
    x_workDir.mkdir(parents=True, exist_ok=True)
    p_materialPath.write_text(p_text, encoding="utf-8")
    qualitative.writeFile(p_draftPath, buildBlankDraft())
    p_referencePath.write_text(x_reference, encoding="utf-8")
    return p_materialPath, p_draftPath, p_referencePath


def buildBlankDraft() -> dict:
    """定性評価の欄が全部あって、値が空の下書き。"""
    p_draft = {}
    for name, field in qualitative.FIELDS.items():
        *p_parents, p_key = name.split(".")
        p_group = p_draft
        for parent in p_parents:
            p_group = p_group.setdefault(parent, {})
        p_group[p_key] = buildBlankValue(name, field)
    return p_draft


def buildBlankValue(x_name: str, x_field: qualitative.FieldSpec) -> str | list:
    """1つの欄の空の値。推定の値は、要る種類を1件ずつ置く。"""
    if x_name == qualitative.ESTIMATES_NAME:
        return [{"kind": kind, "value": "", "source": ""} for kind in x_field.choices]
    if x_field.kind == "一覧":
        return [""] * x_field.minCount
    return ""


def isNumberCell(x_text: str) -> bool:
    """表の欄が数字の欄か。「。」のある欄は文とみなす。"""
    p_text = "".join(x_text.split())
    p_text = unicodedata.normalize("NFKC", CIRCLED_NUMBER.sub("", p_text))
    if "。" in p_text:
        return False
    for pattern in (PERIOD, NOTE_NUMBER, ITEM_NUMBER):
        p_text = pattern.sub("", p_text)
    return re.search(r"\d", p_text) is not None


def isNumberRow(x_line: str) -> bool:
    """数字の欄がある、表の行か。表の外の文には「|」がない。"""
    return "|" in x_line and any(map(isNumberCell, x_line.split("|")))


def buildMaterialText(
    x_code: str,
    x_name: str,
    x_materials: tuple[material_store.YearMaterial, ...],
) -> str:
    """1社の材料の作業ファイルの文章。x_materials は新しい年の順で、1つ以上。

    前の年は、新しい年のどれにもない行だけを載せる。
    """
    p_seenLines = {part: set() for part in EVERY_YEAR_PARTS}
    p_cutLabels = []
    p_body = []
    for index, material in enumerate(x_materials):
        p_label = formatPeriod(material)
        p_body += ["", f"## {p_label}"]
        for heading, parts in SECTIONS if index == 0 else EVERY_YEAR_SECTIONS:
            p_lines = []
            for part in parts:
                p_result = material.parts[part][0]
                if p_result.status != extraction.AVAILABLE:
                    p_name = f"{part}: " if len(parts) > 1 else ""
                    p_lines.append(f"{p_name}{p_result.reason}")
                    continue
                p_found = p_result.content.split("\n")
                if part == MDA:
                    p_kept = [line for line in p_found if not isNumberRow(line)]
                    if len(p_kept) < len(p_found):
                        p_cutLabels.append(p_label)
                    p_found = p_kept
                if part in p_seenLines:
                    p_found = takeUnseenLines(p_found, p_seenLines[part])
                p_lines += p_found
            p_body += ["", f"### {heading}", *(p_lines or ["（載せる行がない）"])]
    p_head = buildHead(x_code, x_name, x_materials, p_cutLabels)
    return "\n".join([*p_head, *p_body]) + "\n"


def takeUnseenLines(x_lines: list[str], x_seenLines: set[str]) -> list[str]:
    """新しい年にない行。x_lines は、次の年からは「ある行」になる。"""
    p_unseen = [line for line in x_lines if line not in x_seenLines]
    x_seenLines.update(x_lines)
    return p_unseen


def buildHead(
    x_code: str,
    x_name: str,
    x_materials: tuple[material_store.YearMaterial, ...],
    x_cutLabels: list[str],
) -> list[str]:
    """見出しと、作業ファイルで省いたもの。"""
    p_omitted = []
    if x_cutLabels:
        p_omitted.append(
            f"- {MDA}の表の、数字の欄がある行（数字の行を省いた）: "
            f"{'、'.join(x_cutLabels)}"
        )
    if len(x_materials) > 1:
        p_older = "、".join(map(formatPeriod, x_materials[1:]))
        p_latestOnly = "、".join(heading for heading, _ in LATEST_ONLY_SECTIONS)
        p_omitted += [
            f"- {'、'.join(EVERY_YEAR_PARTS)}の、新しい年と同じ行: {p_older}",
            f"- {p_latestOnly}: {p_older}",
        ]
    p_head = [f"# 材料: {x_code} {x_name}"]
    if p_omitted:
        p_head += ["", "省いたもの（保存した材料は全文のまま）:", *p_omitted]
    return p_head


def formatPeriod(x_material: material_store.YearMaterial) -> str:
    return f"{x_material.periodEnd.year}年{x_material.periodEnd.month}月期"
