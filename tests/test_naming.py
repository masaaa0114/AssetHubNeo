"""命名規則（002-R-02 の再発防止）。引数は x_、関数内の変数は p_。

対象にしないもの:
- self・cls
- for の見出し（内包表記を含む）で宣言するループ変数と、その変数への代入し直し
- 引数への代入し直し、global 宣言した名前
- 規則から読み取れないもの: `_`、関数内の def・class・import の名前
"""

import ast
from pathlib import Path

import pytest

PACKAGE_DIR = Path(__file__).resolve().parent.parent / "assethub"
TESTS_DIR = Path(__file__).resolve().parent

# 002-AC-13-01（同じ連携先の呼び出しの間隔）を確かめるテスト。
INTERVAL_TEST_NAMES = {
    "test_002_AC_13_01_interval_is_counted_from_end_of_previous_call",
    "test_002_AC_13_01_waits_only_the_remaining_seconds",
    "test_002_AC_13_01_interval_applies_after_a_failed_fetch",
    "test_002_AC_13_01_retry_keeps_interval_longer_than_retry_wait",
}

FUNCTION_TYPES = (ast.FunctionDef, ast.AsyncFunctionDef, ast.Lambda)


def listArguments(x_function):
    p_args = x_function.args
    p_all = [
        *p_args.posonlyargs,
        *p_args.args,
        p_args.vararg,
        *p_args.kwonlyargs,
        p_args.kwarg,
    ]
    return [p_arg for p_arg in p_all if p_arg is not None]


def walkOwnScope(x_node):
    """x_node より下を返す。中の関数とクラスの中身には入らない。"""
    for child in ast.iter_child_nodes(x_node):
        if isinstance(child, (*FUNCTION_TYPES, ast.ClassDef)):
            continue
        yield child
        yield from walkOwnScope(child)


def declaredName(x_node):
    """その節が名前を宣言・代入するなら、その名前。"""
    if isinstance(x_node, ast.Name) and isinstance(x_node.ctx, ast.Store):
        return x_node.id
    if isinstance(x_node, (ast.ExceptHandler, ast.MatchAs, ast.MatchStar)):
        return x_node.name
    if isinstance(x_node, ast.MatchMapping):
        return x_node.rest
    return None


def findBadVariables(x_function):
    p_nodes = list(walkOwnScope(x_function))
    p_argNames = {p_arg.arg for p_arg in listArguments(x_function)}
    p_globalNames = set()
    p_loopTargets = []
    for node in p_nodes:
        if isinstance(node, ast.Global):
            p_globalNames.update(node.names)
        if isinstance(node, (ast.For, ast.AsyncFor, ast.comprehension)):
            p_names = [
                p_name
                for p_name in ast.walk(node.target)
                if isinstance(p_name, ast.Name) and isinstance(p_name.ctx, ast.Store)
            ]
            p_loopTargets.append((node, p_names))
    p_targetIds = {id(p_name) for _, names in p_loopTargets for p_name in names}
    # 内包表記の変数は外に出ないので、代入し直しの対象にするのは for 文だけ。
    p_loopLines = {}
    for loop, names in p_loopTargets:
        if not isinstance(loop, ast.comprehension):
            for name in names:
                p_loopLines.setdefault(name.id, loop.lineno)

    p_bad = []
    for node in p_nodes:
        p_name = declaredName(node)
        if p_name is None or p_name == "_" or p_name.startswith("p_"):
            continue
        if id(node) in p_targetIds or p_name in p_argNames | p_globalNames:
            continue
        if p_name in p_loopLines and p_loopLines[p_name] <= node.lineno:
            continue
        p_bad.append((node.lineno, "変数", p_name))
    return p_bad


def findViolations(x_source):
    """(行, 種類, 名前) の一覧。"""
    p_violations = []
    for node in ast.walk(ast.parse(x_source)):
        if not isinstance(node, FUNCTION_TYPES):
            continue
        for arg in listArguments(node):
            if arg.arg not in ("self", "cls") and not arg.arg.startswith("x_"):
                p_violations.append((arg.lineno, "引数", arg.arg))
        if not isinstance(node, ast.Lambda):
            p_violations.extend(findBadVariables(node))
    return sorted(set(p_violations))


def listTestNames():
    """tests/ にあるテストの関数の名前。"""
    return [
        p_node.name
        for p_file in sorted(TESTS_DIR.rglob("*.py"))
        for p_node in ast.walk(ast.parse(p_file.read_text(encoding="utf-8")))
        if isinstance(p_node, (ast.FunctionDef, ast.AsyncFunctionDef))
        and p_node.name.startswith("test_")
    ]


def test_003_AC_12_01_interval_id_is_only_on_interval_tests():
    p_names = {p_name for p_name in listTestNames() if "002_AC_13_01" in p_name}

    assert p_names
    assert p_names - INTERVAL_TEST_NAMES == set()


def test_003_AC_12_02_rule_check_tests_carry_the_finding_id():
    # 命名規則を確かめるテストは、名前に naming_rule か naming_check を持つ。
    p_names = [
        p_name
        for p_name in listTestNames()
        if "naming_rule" in p_name or "naming_check" in p_name
    ]

    assert len(p_names) >= 4
    assert [p_name for p_name in p_names if "002_AC_13_01" in p_name] == []
    assert [p_name for p_name in p_names if "002_R_02" not in p_name] == []


def test_002_R_02_assethub_follows_naming_rule():
    p_files = sorted(PACKAGE_DIR.rglob("*.py"))
    p_violations = [
        f"{p_file.relative_to(PACKAGE_DIR.parent).as_posix()}:{p_line} {p_kind} {p_name}"
        for p_file in p_files
        for p_line, p_kind, p_name in findViolations(p_file.read_text(encoding="utf-8"))
    ]

    assert p_files
    assert p_violations == []


@pytest.mark.parametrize(
    ("x_source", "x_badName"),
    [
        ("def f(rate_limited): pass", "rate_limited"),
        ("def f(x_a, /, b): pass", "b"),
        ("def f(*args): pass", "args"),
        ("def f(*, key): pass", "key"),
        ("def f(**kwargs): pass", "kwargs"),
        ("g = lambda item: item", "item"),
        ("class C:\n    def f(self, value): pass", "value"),
        ("def f():\n    total = 1", "total"),
        ("def f():\n    total: int = 1", "total"),
        ("def f():\n    p_a, rest = 1, 2", "rest"),
        ("def f(x_a):\n    with x_a as handle:\n        pass", "handle"),
        (
            "def f():\n    try:\n        pass\n    except OSError as err:\n        pass",
            "err",
        ),
        ("def f():\n    if (found := 1):\n        pass", "found"),
        ("def f(x_a):\n    for item in x_a:\n        total = item", "total"),
        ("def f(x_a):\n    [item for item in x_a]\n    item = 1", "item"),
        (
            "def f(x_a):\n    match x_a:\n        case [*others]:\n            pass",
            "others",
        ),
    ],
)
def test_002_R_02_naming_check_finds_violation(x_source, x_badName):
    assert [p_name for _, _, p_name in findViolations(x_source)] == [x_badName]


@pytest.mark.parametrize(
    "x_source",
    [
        "TOTAL = 1",
        "class C:\n    name: str\n    def f(self): pass\n    @classmethod\n    def g(cls): pass",
        "def f(x_a):\n    p_b = x_a\n    x_a = p_b",
        "def f(x_a):\n    for key, value in x_a:\n        value = key",
        "def f(x_a):\n    return [item for item in x_a]",
        "def f(x_a):\n    x_a.name = 1\n    x_a['key'] = 2",
        "def f():\n    global TOTAL\n    TOTAL = 2",
        "def f(x_a):\n    p_a, _ = x_a",
        "def f():\n    import os\n    def helper(): pass\n    class Local:\n        name = 1",
    ],
)
def test_002_R_02_naming_check_accepts_names_outside_rule(x_source):
    assert findViolations(x_source) == []
