"""1回の実行の結果の形（004-SPEC-02、29）。

service と文書を作るファイルの両方が読み込むので、service は読み込まない。
"""

from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from assethub.evaluate import comparison, evaluation, rules


@dataclass(frozen=True)
class FailedCompany:
    """失敗の会社。社名と業種は、一覧になければ None。"""

    code: str
    name: str | None
    sector: str | None
    reasons: tuple[str, ...]


@dataclass(frozen=True)
class EvaluateRun:
    startedAt: datetime
    # 指定した証券コード。
    codes: tuple[str, ...]
    # 指定した順。
    evaluations: tuple[evaluation.Evaluation, ...]
    comparisons: tuple[comparison.SectorComparison, ...]
    failures: tuple[FailedCompany, ...]
    rules: rules.Rules
    # 文書を書いた後に、どちらかを入れる。
    folder: Path | None = None
    writeError: str | None = None
