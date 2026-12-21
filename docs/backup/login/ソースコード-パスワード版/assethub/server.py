"""待ち受け（001-SPEC-01）。ソケットを先に bind し、uvicorn に渡す。"""

import socket
import sys

import uvicorn

from assethub.config import Settings, StartupError
from assethub.web.app import create_app


def bind_socket(host: str, port: int) -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    try:
        if sys.platform != "win32":
            # Windows では SO_REUSEADDR が使用中ポートの横取りを許すので付けない
            sock.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
        sock.bind((host, port))
        sock.listen(128)
    except OSError as e:
        sock.close()
        raise StartupError(
            f"ポート {port} で待ち受けできません。"
            "他のプロセスが使用中の可能性があります。"
        ) from e
    return sock


def serve(settings: Settings) -> None:
    sock = bind_socket(settings.host, settings.port)
    app = create_app(settings)
    config = uvicorn.Config(app, proxy_headers=False, log_level="warning")
    try:
        uvicorn.Server(config).run(sockets=[sock])
    except KeyboardInterrupt:
        pass  # Ctrl+C は通常の終了（uvicorn は停止処理のあと例外を投げ直す）
