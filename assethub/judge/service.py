"""`judge` の命令が使う場所と時計。

鍵も通信も持たないので、`.env` も設定も読まない。
"""

from dataclasses import dataclass
from pathlib import Path

from assethub.clock import Clock


@dataclass(frozen=True)
class Deps:
    dataDir: Path
    contextDir: Path
    clock: Clock
