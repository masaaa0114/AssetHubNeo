"""007: 画面からのデータの取得。"""

import json
import threading
from types import SimpleNamespace
from urllib.parse import urlencode

import pytest

from assethub.data import service as data_service
from assethub.screen import fetcher, oplog, server
from assethub.timing import fetching
from tests import judge_builders, timing_builders

CODE = "5801"
NEW_CODE = "5706"
HOST = "127.0.0.1:8765"
ORIGIN = f"http://{HOST}"
WAIT = 10


@pytest.fixture
def deps(fakeClock, tmp_path):
    timing_builders.saveTimedCompany(tmp_path / "data", CODE)
    return timing_builders.buildDeps(tmp_path, fakeClock)


@pytest.fixture
def job(deps, fakeClock, fakeOpener):
    return fetcher.FetchJob(
        deps,
        lambda: judge_builders.buildFetchDeps(
            fakeClock, fakeOpener, deps.dataDir, x_key=None
        ),
    )


def post(x_deps, x_job, x_codes, x_origin=ORIGIN):
    p_body = urlencode([("code", code) for code in x_codes]).encode()
    p_status, _type, p_text = server.answerSave(
        x_deps, HOST, x_origin, "/fetch", p_body, x_job
    )
    return p_status, p_text.decode()


def readState(x_deps, x_job):
    return json.loads(server.answer(x_deps, HOST, "/fetch", x_job)[2])


def waitEnd(x_job):
    p_gate = threading.Event()
    for _count in range(WAIT * 100):
        if not x_job.isRunning:
            return
        p_gate.wait(0.01)
    raise AssertionError("取得が終わらない")


def fakeCommands(monkeypatch, x_onData=lambda x_codes: None):
    """2つの命令の偽物。呼ばれた順を返す。"""
    p_calls = []

    def runData(x_deps, x_codes, x_refetch):
        p_calls.append(("data", list(x_codes), x_refetch))
        x_onData(x_codes)
        return SimpleNamespace(failures=[])

    def runTiming(x_deps, x_codes):
        p_calls.append(("timing", list(x_codes)))
        return SimpleNamespace(companies=())

    monkeypatch.setattr(data_service, "run_fetch", runData)
    monkeypatch.setattr(fetching, "runFetch", runTiming)
    return p_calls


def test_007_SPEC_18_both_commands_run_in_order(deps, job, monkeypatch):
    p_calls = fakeCommands(monkeypatch)

    p_status, _text = post(deps, job, [NEW_CODE, NEW_CODE])
    waitEnd(job)

    assert p_status == 200
    assert p_calls == [("data", [NEW_CODE], False), ("timing", [NEW_CODE])]
    p_state = readState(deps, job)
    assert p_state["resultId"]
    assert p_state["results"] == [{"code": NEW_CODE, "reasons": []}]


def test_007_SPEC_18_requests_while_running_wait_their_turn(deps, job, monkeypatch):
    p_started, p_gate = threading.Event(), threading.Event()

    def hold(x_codes):
        p_started.set()
        assert p_gate.wait(WAIT)

    p_calls = fakeCommands(monkeypatch, hold)
    post(deps, job, [NEW_CODE])
    assert p_started.wait(WAIT)
    post(deps, job, [NEW_CODE, "5707"])

    p_state = readState(deps, job)
    p_gate.set()
    waitEnd(job)

    assert (p_state["running"], p_state["waiting"]) == ([NEW_CODE], ["5707"])
    assert [codes for name, codes, *_rest in p_calls if name == "data"] == [
        [NEW_CODE],
        ["5707"],
    ]


def test_007_SPEC_18_missing_keys_are_told_for_each_company(deps, job):
    # 本物の2つの処理を、鍵なしで動かす。
    post(deps, job, [CODE, "9999"])
    waitEnd(job)

    p_results = {
        each["code"]: each["reasons"] for each in readState(deps, job)["results"]
    }
    assert data_service.MISSING_JQUANTS_KEY_REASON in p_results[CODE]
    assert data_service.MISSING_EDINET_KEY_REASON in p_results[CODE]
    assert "一覧にない" in p_results["9999"]
    p_names = [
        each.name
        for each in oplog.readHistory(
            deps.dataDir, deps.clock.now().date(), 1
        ).operations
    ]
    assert p_names == ["timing fetch", "data fetch", f"画面 {fetcher.TITLE}"]


def test_007_SPEC_18_an_unexpected_error_does_not_stop_later_requests(
    deps, job, monkeypatch
):
    def fail(x_codes):
        raise ValueError("秘密の中身")

    fakeCommands(monkeypatch, fail)
    post(deps, job, [NEW_CODE])
    waitEnd(job)
    p_text = json.dumps(readState(deps, job), ensure_ascii=False)
    fakeCommands(monkeypatch)
    post(deps, job, [NEW_CODE])
    waitEnd(job)

    assert "ValueError" in p_text
    assert "秘密" not in p_text
    assert readState(deps, job)["results"] == [{"code": NEW_CODE, "reasons": []}]


def test_007_SPEC_18_progress_counts_the_companies_in_the_log(deps, job):
    p_log = deps.dataDir / "logs" / f"{deps.clock.now().date().isoformat()}.log"
    p_log.parent.mkdir(exist_ok=True)
    p_log.write_text(
        "".join(
            f"10:00\t情報\t{place}\t{text}\n"
            for place, text in (
                ("data fetch", "始め"),
                ("企業の一覧", "成功 10社"),
                (CODE, "株価 成功 5日"),
                (CODE, "ほかの行"),
            )
        ),
        encoding="utf-8",
    )

    assert job.countDone("data fetch", [CODE, NEW_CODE]) == 1
    assert job.countDone("timing fetch", [CODE, NEW_CODE]) == 0


@pytest.mark.parametrize(
    "p_codes, p_origin, p_status",
    [
        ([NEW_CODE], "http://evil.example", 403),
        ([NEW_CODE], "", 403),
        ([], ORIGIN, 400),
        (["../etc"], ORIGIN, 400),
    ],
)
def test_007_R_03_wrong_requests_do_not_fetch(
    deps, job, monkeypatch, p_codes, p_origin, p_status
):
    p_calls = fakeCommands(monkeypatch)

    assert post(deps, job, p_codes, p_origin)[0] == p_status
    assert not job.isRunning
    assert p_calls == []
