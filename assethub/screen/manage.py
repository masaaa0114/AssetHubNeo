"""「ルール・ログ」の中身：ルールの変更と、操作ログ（007-SPEC-13〜16）。

どちらも1つの頁として返す。画面では、その中身だけを右の欄に入れる。
"""

from html import escape

from assethub.evaluate import rules as evaluate_rules
from assethub.judge.service import Deps
from assethub.screen import glossary, oplog, pages, rule_form, target_form

RULES_TITLE = "ルールの変更"
LOGS_TITLE = "操作ログ・エラー"
PERIODS = {"1": "今日", "7": "7日間", "30": "30日間", "90": "90日間"}
DEFAULT_PERIOD = "7"
# これより多い操作は、新しいほうだけを出す。
MAX_OPERATIONS = 200
SOURCES = {"": "すべて", "screen": "画面だけ", "command": "命令だけ"}
# ルールの表の、文が入る欄の名前。
TEXT_HEADERS = ("ルール", "条件", "目安【B】", "目安")
TITLE_HEADERS = ("項目", "結果", "ゾーン")
BLOCK_TITLES = {
    "timing": "線と期間",
    "common": "数える年数",
    "bond_yield": "長期国債の利回り",
    "excluded_sectors": "外す業種",
}


# ルール


def buildRulesPage(x_deps: Deps, x_query: dict[str, list[str]]) -> str:
    return renderRules(x_deps, {}, None)


def saveRules(x_deps: Deps, x_form: dict[str, list[str]]) -> tuple[bool, str]:
    """(保存できたか, 頁)。変更と失敗を、操作ログに残す。"""
    p_inputs = {name: values[0] for name, values in x_form.items()}
    p_result = rule_form.save(
        x_deps.contextDir,
        p_inputs,
        p_inputs.get("digest", ""),
        x_deps.clock.now().date(),
    )
    p_lines = [(oplog.INFO, "ルール", change) for change in p_result.changes]
    p_labels = {field.name: field for field in rule_form.FIELDS}
    for name, reason in (p_result.errors or {}).items():
        p_field = p_labels[name]
        p_lines.append(
            (oplog.ERROR, "ルール", f"{p_field.ruleId} {p_field.label}：{reason}")
        )
    if p_result.problem is not None and not p_result.errors:
        p_lines.append((oplog.ERROR, "ルール", p_result.problem))
    if p_lines:
        p_ending = (
            f"{len(p_result.changes)}件を保存" if p_result.isSaved else "保存していない"
        )
        oplog.record(x_deps, RULES_TITLE, "", p_lines, p_ending)
    return p_result.isSaved, renderRules(
        x_deps, {} if p_result.isSaved else p_inputs, p_result
    )


def saveTarget(x_deps: Deps, x_form: dict[str, list[str]]) -> target_form.SaveResult:
    """1社の、自分で決めた価格を保存する。変更と失敗を、操作ログに残す。"""
    p_inputs = {name: values[0] for name, values in x_form.items()}
    p_codes = pages.readCodes([p_inputs.get("code", "")])
    if len(p_codes) != 1:
        raise pages.BadRequest("証券コードを1つ指定する")
    p_listed = pages.loadListing(x_deps, None, p_codes).companies
    if not p_listed or p_listed[0].name == pages.UNLISTED:
        raise pages.BadRequest(f"会社の一覧にない：{p_codes[0]}")
    p_result = target_form.save(
        x_deps.dataDir,
        p_codes[0],
        p_listed[0].name,
        p_inputs,
        x_deps.clock.now().date(),
    )
    p_labels = dict((*target_form.PRICES, *target_form.MEMOS))
    p_lines = [(oplog.INFO, p_codes[0], change) for change in p_result.changes]
    p_lines += [
        (oplog.ERROR, p_codes[0], f"{p_labels[name]}：{reason}")
        for name, reason in p_result.errors.items()
    ]
    if p_result.problem is not None:
        p_lines.append((oplog.ERROR, p_codes[0], p_result.problem))
    if p_lines:
        oplog.record(
            x_deps,
            target_form.TITLE,
            f"指定 {p_codes[0]}",
            p_lines,
            "保存した" if p_result.isSaved else "保存していない",
        )
    return p_result


def renderRules(
    x_deps: Deps, x_inputs: dict[str, str], x_result: rule_form.SaveResult | None
) -> str:
    """x_inputs は、保存できなかったときに入れ直さなくてよいように残す入力。"""
    p_title = f"<h1>{RULES_TITLE}</h1>"
    try:
        p_file = rule_form.readFile(x_deps.contextDir)
    except evaluate_rules.Unreadable as p_err:
        p_body = (
            f'{p_title}<p class="alert">{evaluate_rules.PARAMS_FILE}：'
            f"{escape(str(p_err))}。ファイルを直すまで、画面からは変えられない</p>"
        )
        return pages.buildPage(RULES_TITLE, p_body)
    p_notes = glossary.readNotes(x_deps.contextDir)
    p_errors = {} if x_result is None else x_result.errors or {}
    p_groups = []
    for index, group in enumerate(rule_form.GROUPS):
        p_isOpen = index == 0 or any(each.name in p_errors for each in group.fields)
        p_groups.append(
            f'<details class="card"{" open" if p_isOpen else ""}>'
            f"<summary>{escape(group.title)}</summary>"
            f"{buildBlocks(group, p_file, x_inputs, p_errors, p_notes)}</details>"
        )
    p_body = (
        f'{p_title}<p class="meta">{evaluate_rules.PARAMS_FILE} の版 '
        f"{escape(p_file.version)}。保存すると、次の計算から使う。"
        f"「{rule_form.UNDECIDED}」と入れられる項目は、判定を止められる。"
        "灰色の文は context/ のルールの文書のままで、数値を変えても書き換わらない</p>"
        f"{buildMessage(x_result)}"
        '<form class="rules" method="post" action="/rules" autocomplete="off">'
        f'<input type="hidden" name="digest" value="{p_file.digest}">'
        f"{''.join(p_groups)}"
        '<div class="save"><span class="changed" role="status"></span>'
        '<button class="main">変更を保存する</button></div></form>'
    )
    return pages.buildPage(RULES_TITLE, p_body)


def buildMessage(x_result: rule_form.SaveResult | None) -> str:
    if x_result is None:
        return ""
    if not x_result.isSaved:
        p_reason = x_result.problem or "保存していない。赤い欄を直す"
        return f'<p class="message failed" role="alert">{escape(p_reason)}</p>'
    if not x_result.changes:
        return '<p class="message" role="status">変わった値はない</p>'
    p_items = "".join(f"<li>{escape(each)}</li>" for each in x_result.changes)
    return (
        f'<div class="message saved" role="status"><b>{len(x_result.changes)}件を'
        f"保存した</b><ul>{p_items}</ul></div>"
    )


def buildBlocks(x_group, x_file, x_inputs, x_errors, x_notes) -> str:
    """番号ごとのまとまり。"""
    p_ids = dict.fromkeys(field.ruleId for field in x_group.fields)
    p_html = []
    for ruleId in p_ids:
        p_lines = dict(x_notes[ruleId].lines) if ruleId in x_notes else {}
        p_title = BLOCK_TITLES.get(ruleId) or next(
            (p_lines[name] for name in TITLE_HEADERS if name in p_lines), ""
        )
        p_text = next((p_lines[name] for name in TEXT_HEADERS if name in p_lines), "")
        p_head = ruleId if ruleId not in BLOCK_TITLES else ""
        p_fields = "".join(
            buildField(field, x_file, x_inputs, x_errors)
            for field in x_group.fields
            if field.ruleId == ruleId
        )
        p_html.append(
            f'<div class="rule"><h3><b>{escape(p_head)}</b> {escape(p_title)}</h3>'
            f"{f'<p class="rule-text">{escape(p_text)}</p>' if p_text else ''}"
            f"{p_fields}</div>"
        )
    return "".join(p_html)


def buildField(x_field, x_file, x_inputs, x_errors) -> str:
    p_label = escape(x_field.label)
    if x_field.name in x_file.missing:
        return (
            f'<p class="alert">{p_label}：{escape(x_file.missing[x_field.name])}'
            "（ファイルを直す）</p>"
        )
    p_now = x_file.values[x_field.name]
    p_error = x_errors.get(x_field.name)
    p_wide = x_field.unit in (rule_form.LIST, rule_form.DATE)
    p_mode = "" if p_wide or x_field.unit == rule_form.TEXT else ' inputmode="decimal"'
    return (
        f'<label class="field{" wide" if p_wide else ""}"><span>{p_label}</span>'
        f'<span class="entry"><input name="{x_field.name}"{p_mode}'
        f' value="{escape(x_inputs.get(x_field.name, p_now))}"'
        f' data-saved="{escape(p_now)}"'
        f"{' aria-invalid="true"' if p_error else ''}>"
        f"<small>{escape(x_field.unit)}</small></span>"
        f"{f'<em>{escape(p_error)}</em>' if p_error else ''}</label>"
    )


# ログ


def buildLogsPage(x_deps: Deps, x_query: dict[str, list[str]]) -> str:
    p_days = pages.getText(x_query, "days") or DEFAULT_PERIOD
    p_source = pages.getText(x_query, "source")
    p_isOnlyErrors = pages.getText(x_query, "only") == "error"
    if p_days not in PERIODS or p_source not in SOURCES:
        raise pages.BadRequest("ログの期間か種類の指定が違う")
    p_history = oplog.readHistory(
        x_deps.dataDir, x_deps.clock.now().date(), int(p_days)
    )
    p_all = [
        each
        for each in p_history.operations
        if not p_source or each.isScreen == (p_source == "screen")
    ]
    p_failed = [each for each in p_all if each.count(oplog.ERROR)]
    p_shown = p_failed if p_isOnlyErrors else p_all
    p_parts = [
        f"<h1>{LOGS_TITLE}</h1>",
        buildLogForm(p_days, p_source, p_isOnlyErrors),
        (
            f'<p class="meta">{PERIODS[p_days]}の操作 {len(p_all)}件、'
            f"エラーがあった操作 {len(p_failed)}件。行を押すと中身が開く</p>"
        ),
    ]
    p_parts += [
        f'<p class="alert">ログを読めない：{escape(name)}</p>'
        for name in p_history.unreadable
    ]
    if len(p_shown) > MAX_OPERATIONS:
        p_parts.append(f'<p class="alert">新しい{MAX_OPERATIONS}件だけを出している</p>')
    p_parts += [buildOperation(each) for each in p_shown[:MAX_OPERATIONS]]
    if not p_shown:
        p_parts.append("<p>当てはまる記録はない</p>")
    return pages.buildPage(LOGS_TITLE, "".join(p_parts))


def buildLogForm(x_days: str, x_source: str, x_isOnlyErrors: bool) -> str:
    def listOptions(x_choices, x_chosen):
        return "".join(
            f'<option value="{value}"{" selected" if value == x_chosen else ""}>'
            f"{label}</option>"
            for value, label in x_choices.items()
        )

    return (
        '<form class="filters" action="/logs">'
        f'<label>期間<select name="days">{listOptions(PERIODS, x_days)}</select></label>'
        f'<label>種類<select name="source">{listOptions(SOURCES, x_source)}</select>'
        '</label><label class="check"><input type="checkbox" name="only" value="error"'
        f"{' checked' if x_isOnlyErrors else ''}>エラーだけ</label>"
        "<button>絞り込む</button></form>"
    )


def buildOperation(x_operation: oplog.Operation) -> str:
    """1回の操作。エラーがあれば、はじめから開いておく。"""
    p_errors = x_operation.count(oplog.ERROR)
    p_warnings = x_operation.count(oplog.WARNING)
    p_badge = '<span class="good">成功</span>'
    if p_errors:
        p_badge = f'<span class="bad">エラー {p_errors}件</span>'
    elif p_warnings:
        p_badge = f'<span class="wait">注意 {p_warnings}件</span>'
    elif x_operation.ending is None:
        p_badge = '<span class="gap">終わりの記録がない</span>'
    p_lines = "".join(
        f'<li class="level-{"bad" if each.level == oplog.ERROR else "info"}">'
        f"<small>{escape(formatTime(each.time)[-8:])} {escape(each.level)}</small> "
        f"<b>{escape(each.place.removeprefix(oplog.SCREEN).strip())}</b>："
        f"{escape(each.message)}</li>"
        for each in x_operation.lines
    )
    p_ending = (
        x_operation.ending or "終わりの記録がない（動いている途中か、途中で止まった）"
    )
    return (
        f'<details class="card operation"{" open" if p_errors else ""}>'
        f"<summary><small>{escape(formatTime(x_operation.time))}</small> "
        f"<b>{escape(x_operation.name)}</b> {p_badge} "
        f"<small>{escape(x_operation.detail)}</small></summary>"
        f"<ul>{p_lines}</ul><p>結果：{escape(p_ending)}</p></details>"
    )


def formatTime(x_text: str) -> str:
    """2027-01-01T12:50:06+09:00 を 2027-01-01 12:50:06 にする。"""
    return x_text[:19].replace("T", " ")
