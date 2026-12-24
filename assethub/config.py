"""鍵のファイル（`.env`）と `config/data.toml` の読み込み。"""

import tomllib
from dataclasses import dataclass, field
from pathlib import Path

from dotenv import dotenv_values

EDINET_KEY_NAME = "ASSETHUB_EDINET_API_KEY"
JQUANTS_KEY_NAME = "ASSETHUB_JQUANTS_API_KEY"


@dataclass(frozen=True)
class Settings:
    # 鍵は repr に出さない（002-SPEC-27）。
    edinet_api_key: str | None = field(repr=False)
    jquants_api_key: str | None = field(repr=False)
    edinet_interval: int
    jquants_interval: int
    retry_waits: tuple[int, int, int]
    rate_limit_wait: int
    timeout: int
    data_dir: Path

    def secrets(self) -> tuple[str | None, str | None]:
        """画面、ログ、結果ファイルで伏せる値。"""
        return (self.edinet_api_key, self.jquants_api_key)

    def missing_keys(self) -> list[str]:
        p_keys = (
            (EDINET_KEY_NAME, self.edinet_api_key),
            (JQUANTS_KEY_NAME, self.jquants_api_key),
        )
        return [name for name, value in p_keys if value is None]


def load_settings(x_envFile: Path, x_configFile: Path, x_dataDir: Path) -> Settings:
    """鍵は指定のファイルからだけ読む（OS の環境変数は見ない）。"""
    # interpolate=False: 鍵の中の ${...} を置き換えない。utf-8-sig: BOM を許す。
    p_env = dotenv_values(x_envFile, interpolate=False, encoding="utf-8-sig")
    with x_configFile.open("rb") as p_file:
        p_config = tomllib.load(p_file)
    p_http = p_config["http"]
    return Settings(
        edinet_api_key=readKey(p_env, EDINET_KEY_NAME),
        jquants_api_key=readKey(p_env, JQUANTS_KEY_NAME),
        edinet_interval=p_config["edinet"]["interval"],
        jquants_interval=p_config["jquants"]["interval"],
        retry_waits=tuple(p_http["retry_waits"]),
        rate_limit_wait=p_http["rate_limit_wait"],
        timeout=p_http["timeout"],
        data_dir=x_dataDir,
    )


def readKey(x_env: dict[str, str | None], x_name: str) -> str | None:
    """項目がない・空・空白だけのときは None。"""
    return (x_env.get(x_name) or "").strip() or None
