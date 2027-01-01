"""画面からのデータの取得（007-SPEC-18）。

`data fetch` と `timing fetch` と同じ処理を、裏で1回ずつ動かす。動いている間に
頼まれた会社は、終わった後に続けて取る。
"""

import threading
import time
from collections.abc import Callable

from assethub.data import service as data_service
from assethub.judge.service import Deps
from assethub.masking import mask
from assethub.screen import oplog
from assethub.timing import fetching

TITLE = "データの取得"
FINANCIALS = ("data fetch", "財務と株価")
TIMING = ("timing fetch", "決算の要約と信用残高")


class FetchJob:
    """1つのサーバーに1つ。取得は同時に2つ動かさない。"""

    def __init__(
        self, x_deps: Deps, x_buildDeps: Callable[[], data_service.Deps]
    ) -> None:
        self.deps = x_deps
        # 鍵の読み込みがあるので、取得を始めるときに作る。
        self.buildDeps = x_buildDeps
        self.lock = threading.Lock()
        self.isRunning = False
        self.running: list[str] = []
        self.waiting: list[str] = []
        self.step = FINANCIALS
        # 最後に終わった回の印。画面が、もう閉じた結果かどうかを見分けるため。
        self.resultId = ""
        # 最後に終わった回の {証券コード: 失敗の理由}。空の並びなら成功。
        self.results: dict[str, list[str]] = {}

    def request(self, x_codes: list[str]) -> None:
        """取得を頼む。すぐに戻る。"""
        with self.lock:
            p_known = {*self.running, *self.waiting}
            self.waiting += [code for code in x_codes if code not in p_known]
            if self.isRunning or not self.waiting:
                return
            self.isRunning = True
        threading.Thread(target=self.work, daemon=True).start()

    def work(self) -> None:
        """頼まれた会社がなくなるまで続ける。"""
        while True:
            with self.lock:
                self.running, self.waiting = self.waiting, []
                if not self.running:
                    self.isRunning = False
                    return
                p_codes = list(self.running)
                self.step = FINANCIALS
            p_results = self.fetch(p_codes)
            with self.lock:
                self.results = p_results
                # サーバーを始め直しても、前の回と同じにならない印にする。
                self.resultId = f"{time.time_ns()}"
                self.running = []

    def fetch(self, x_codes: list[str]) -> dict[str, list[str]]:
        """{証券コード: 失敗の理由}。予想外の失敗でも、裏の処理を止めない。"""
        p_results = {code: [] for code in x_codes}
        try:
            oplog.record(
                self.deps, TITLE, f"指定 {'、'.join(x_codes)}", [], "取得を始めた"
            )
            p_deps = self.buildDeps()
            p_secrets = p_deps.settings.secrets()
            p_run = data_service.run_fetch(p_deps, x_codes, False)
            for failure in p_run.failures:
                if failure.target in p_results:
                    p_results[failure.target].append(mask(failure.reason, p_secrets))
            self.step = TIMING
            for company in fetching.runFetch(p_deps, x_codes).companies:
                p_results[company.code] += [
                    mask(each, p_secrets) for each in company.failures
                ]
        except Exception as p_err:  # noqa: BLE001
            p_reason = oplog.describeError(p_err)
            for reasons in p_results.values():
                reasons.append(p_reason)
            self.recordError(p_reason)
        return {code: list(dict.fromkeys(each)) for code, each in p_results.items()}

    def recordError(self, x_reason: str) -> None:
        try:
            oplog.record(
                self.deps, TITLE, "", [(oplog.ERROR, TITLE, x_reason)], "止まった"
            )
        except OSError:
            # ログを書けないことが原因のときも、画面には理由を出す。
            return

    def describe(self) -> dict:
        """画面に出す、今の状態。"""
        with self.lock:
            p_running, p_waiting = list(self.running), list(self.waiting)
            p_isRunning, p_step = self.isRunning, self.step
            p_state = {
                "isRunning": p_isRunning,
                "running": p_running,
                "waiting": p_waiting,
                "resultId": self.resultId,
                "results": [
                    {"code": code, "reasons": reasons}
                    for code, reasons in self.results.items()
                ],
            }
        if p_running:
            p_state["step"] = p_step[1]
            p_state["done"] = self.countDone(p_step[0], p_running)
        return p_state

    def countDone(self, x_command: str, x_codes: list[str]) -> int:
        """動いている命令のログに出てきた会社の数。"""
        p_today = self.deps.clock.now().date()
        # 日をまたいでも読めるように、2日分を見る。
        p_operations = oplog.readHistory(self.deps.dataDir, p_today, 2).operations
        p_last = next((each for each in p_operations if each.name == x_command), None)
        if p_last is None or p_last.ending is not None:
            return 0
        return len({line.place for line in p_last.lines} & set(x_codes))
