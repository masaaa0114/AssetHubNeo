"""設定の読み込みと検査（001-SPEC-01・02・17）。"""

import os
from collections.abc import Mapping
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

# J-Quants の無料プランは1分に5回まで。13秒なら超えない
DEFAULT_JQUANTS_INTERVAL_SECONDS = 13
REQUIRED_KEYS = ("ASSETHUB_PASSWORD_HASH", "ASSETHUB_SESSION_SECRET")


class StartupError(Exception):
    """起動を中止する。message は標準エラーにそのまま出す文言。"""

    def __init__(self, message: str):
        super().__init__(message)
        self.message = message


@dataclass(frozen=True)
class Settings:
    host: str
    port: int
    db_path: Path
    fx_interval_seconds: int
    password_hash: str = field(repr=False)
    session_secret: str = field(repr=False)
    jquants_api_key: str = field(default="", repr=False)
    source_jquants_fin_enabled: bool = False
    source_yfinance_fin_enabled: bool = False
    auth_disabled: bool = False
    # 直接作るときは仕様の下限（006-NFR-04）。.env から読むときの既定は別
    jquants_interval_seconds: int = 1
    edinet_api_key: str = field(default="", repr=False)


def _int_or_none(raw: str) -> int | None:
    try:
        return int(raw)
    except ValueError:
        return None


def _flag(raw: str | None) -> bool:
    """「true」（大文字小文字は問わない）だけを有効とする（006-SPEC-22）。"""
    return (raw or "").lower() == "true"


def load_settings(env: Mapping[str, str] | None = None) -> Settings:
    if env is None:
        env = {**dotenv_values(".env"), **os.environ}

    missing = [k for k in REQUIRED_KEYS if not (env.get(k) or "").strip()]
    if missing:
        raise StartupError(f".env に必須の項目がありません: {','.join(missing)}")

    raw_port = env.get("ASSETHUB_PORT") or "8000"
    port = _int_or_none(raw_port)
    if port is None or not 1 <= port <= 65535:
        raise StartupError(f"待ち受けのポートが不正です: {raw_port}")

    raw_interval = env.get("ASSETHUB_FX_INTERVAL_SECONDS") or "3600"
    interval = _int_or_none(raw_interval)
    if interval is None or interval < 1:
        raise StartupError(f"取得間隔が不正です: {raw_interval}")

    raw_jquants = env.get("ASSETHUB_JQUANTS_INTERVAL_SECONDS") or str(
        DEFAULT_JQUANTS_INTERVAL_SECONDS
    )
    jquants_interval = _int_or_none(raw_jquants)
    if jquants_interval is None or jquants_interval < 1:
        raise StartupError(f"J-Quants の要求の間隔が不正です: {raw_jquants}")

    host = env.get("ASSETHUB_HOST") or "127.0.0.1"
    auth_disabled = _flag(env.get("ASSETHUB_AUTH_DISABLED"))
    # ログインなしで LAN などに公開しないよう、この PC 内の待ち受けに限る
    if auth_disabled and host not in ("127.0.0.1", "localhost"):
        raise StartupError(
            "ログインを無効にできるのは、待ち受けアドレスが 127.0.0.1 のときだけです。"
        )

    return Settings(
        host=host,
        port=port,
        db_path=Path(env.get("ASSETHUB_DB_PATH") or "data/assethub.db"),
        fx_interval_seconds=interval,
        password_hash=env["ASSETHUB_PASSWORD_HASH"],
        session_secret=env["ASSETHUB_SESSION_SECRET"],
        jquants_api_key=(env.get("ASSETHUB_JQUANTS_API_KEY") or "").strip(),
        source_jquants_fin_enabled=_flag(
            env.get("ASSETHUB_SOURCE_JQUANTS_FIN_ENABLED")
        ),
        source_yfinance_fin_enabled=_flag(
            env.get("ASSETHUB_SOURCE_YFINANCE_FIN_ENABLED")
        ),
        auth_disabled=auth_disabled,
        jquants_interval_seconds=jquants_interval,
        edinet_api_key=(env.get("ASSETHUB_EDINET_API_KEY") or "").strip(),
    )
