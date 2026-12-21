"""画面の描画（001-SPEC-04・05・18）。

全体表示と、htmx の部分更新（HX-Request: true）の切り替えは render_page() 1か所で行う。
"""

from dataclasses import dataclass
from pathlib import Path

from fastapi import Request
from fastapi.responses import HTMLResponse
from fastapi.templating import Jinja2Templates

TEMPLATES_DIR = Path(__file__).resolve().parent.parent / "templates"
templates = Jinja2Templates(directory=TEMPLATES_DIR)


@dataclass(frozen=True)
class NavItem:
    key: str
    label: str
    href: str
    icon: str
    # 下部タブで2行に折る位置（文字数。0 は折らない）。文字は正式名のまま。
    break_at: int = 0
    # スマホの所属。tab＝下部タブに直接置く、more＝「その他」の一覧に入れる
    group: str = "tab"


NAV_ITEMS: tuple[NavItem, ...] = (
    NavItem("home", "ホーム", "/", "i-home"),
    NavItem("watchlist", "ウォッチリスト", "/watchlist", "i-list", 4),
    NavItem("portfolio", "保有", "/portfolio", "i-pie"),
    NavItem("assets", "資産", "/assets", "i-wallet"),
    NavItem("stock", "銘柄詳細", "/stocks/7203", "i-chart", group="more"),
    NavItem("context", "コンテキスト", "/context", "i-doc", 3, group="more"),
    NavItem("patterns", "必勝パターン", "/patterns", "i-target", 2, group="more"),
    NavItem("settings", "設定", "/settings", "i-gear", group="more"),
)


def render_page(
    request: Request,
    template: str,
    *,
    title: str,
    nav_key: str | None,
    status_code: int = 200,
    **context,
) -> HTMLResponse:
    """全体表示を返す。HX-Request: true のときは {% block content %} だけを返す。"""
    ctx = {"title": title, "nav_key": nav_key, "nav_items": NAV_ITEMS, **context}
    if request.headers.get("hx-request") == "true":
        tmpl = templates.get_template(template)
        body = "".join(tmpl.blocks["content"](tmpl.new_context({**ctx})))
        return HTMLResponse(body, status_code=status_code)
    return templates.TemplateResponse(request, template, ctx, status_code=status_code)
