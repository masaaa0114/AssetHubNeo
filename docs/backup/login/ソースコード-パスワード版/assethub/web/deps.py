"""FastAPI の依存（001-SPEC-03・09）。"""

import sqlite3
from collections.abc import Iterator

from starlette.requests import Request

from assethub.clock import Clock
from assethub.db import connect


def get_conn(request: Request) -> Iterator[sqlite3.Connection]:
    conn = connect(request.app.state.settings.db_path)
    try:
        yield conn
    finally:
        conn.close()


def get_clock(request: Request) -> Clock:
    return request.app.state.clock
