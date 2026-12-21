"""起動コマンド（001-SPEC-01・02・03・17）。hash-password、new-secret も受ける。"""

import dataclasses
import getpass
import os
import sys
from pathlib import Path

from dotenv import dotenv_values

from assethub.auth.passwords import MAX_PASSWORD_LENGTH, generate_secret, hash_password
from assethub.config import StartupError, load_settings
from assethub.db import init_db

REPO_ROOT = Path(__file__).resolve().parent.parent


def _read_password(prompt: str) -> str:
    if sys.stdin.isatty():
        return getpass.getpass(prompt)
    return sys.stdin.readline().rstrip("\r\n")


def _hash_password_command() -> None:
    first = _read_password("パスワード: ")
    second = _read_password("もう一度: ")
    if not first or first != second:
        raise StartupError("パスワードが空か、2回の入力が一致しません。")
    if len(first) > MAX_PASSWORD_LENGTH:
        raise StartupError(
            f"パスワードが長すぎます。{MAX_PASSWORD_LENGTH} 文字以内にしてください。"
        )
    print(hash_password(first))


def _start() -> None:
    # .env と相対パスの基準はカレントディレクトリではなくリポジトリ直下（001-R-01）
    # ASSETHUB_ENV_FILE があれば、その .env を読む（001-SPEC-02）
    env_file = os.environ.get("ASSETHUB_ENV_FILE") or REPO_ROOT / ".env"
    env = {**dotenv_values(env_file), **os.environ}
    settings = load_settings(env)
    settings = dataclasses.replace(settings, db_path=REPO_ROOT / settings.db_path)
    init_db(settings.db_path)
    from assethub.server import serve

    serve(settings)


def main(argv: list[str]) -> None:
    command = argv[0] if argv else None
    if command is None:
        _start()
    elif command == "hash-password":
        _hash_password_command()
    elif command == "new-secret":
        print(generate_secret())
    else:
        raise StartupError(f"不明なコマンドです: {command}")


if __name__ == "__main__":
    try:
        main(sys.argv[1:])
    except StartupError as e:
        print(e.message, file=sys.stderr)
        sys.exit(1)
