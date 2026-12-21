# plan：001-foundation

> どう作るかを決めます。constitution.md と違う点と、この機能だけの判断を書きます。
> 書くことがない章は「特になし」と書きます（plan の工程は飛ばさず、短くても承認します）。

## 1. 方針
<!-- EDIT:approach -->
constitution（FastAPI＋uvicorn、サーバーで HTML を作り htmx で部分更新、SQLite、.env）に従う。constitution と違う点はない。この機能だけの判断を下に書く。`[確定]（人）` は人の回答で決まった点（2026-11-17）、`[推定]` は AI が決めた細部、`[要確認]` は人の実機確認が済むまで残る点。

### 1.1 全体の形
- Python のパッケージ `assethub/` をリポジトリの直下に置く（src レイアウトにしない）。`python -m assethub` で起動する。[確定]（人、Q4）
- アプリは `create_app(settings, clock, fx_fetcher)` の工場関数で作り、時計・取得元・DB のパスをテストで差し替えられるようにする。
- 画面は Jinja2 のテンプレート。共通の骨格 `base.html` を各画面が継承する。`HX-Request: true` の GET には `<main>` の内側だけを返す（001-SPEC-18）。この切り替えは `render_page()` 1か所で行い、後続機能もこれを使う。
- 認証は、公開パス以外を守るミドルウェア1つで行う。後続機能が足すルートは、何もしなくても認証つきになる。

### 1.2 起動の手順（001-SPEC-01・02・03・17）
`python -m assethub` は、(1) .env を読んで検査（必須2項目、ポート、取得間隔）→ (2) DB を開いて表を作る → (3) 自分で 127.0.0.1:ポート のソケットを bind → (4) uvicorn に bind 済みのソケットを渡して起動、の順に行う。ソケットを先に自分で bind するのは、「ポート {n} で待ち受けできません。…」の文言と終了コード 1 を、uvicorn のログに頼らず確実に出すため。どの段の失敗も `StartupError(message)` にまとめ、`__main__` が標準エラーに文言だけを出して `sys.exit(1)` する（スタックトレースと設定値は出さない）。
- uvicorn は `proxy_headers=False` で起動する。uvicorn の既定（proxy_headers=True）は X-Forwarded-For で接続元を書き換えるため、001-SPEC-11 の「接続元が 127.0.0.1 のときだけ X-Forwarded-Proto を信じる」が判定できなくなる。アプリ側で生の接続元と生のヘッダーを読む。
- 起動の補助として `python -m assethub hash-password`（パスワードを2回入力させ、照合値を表示）と `python -m assethub new-secret`（署名鍵を表示）を用意する。どちらも .env を書き換えず、表示した値を人が .env に貼る。

### 1.3 .env の項目（001-SPEC-01・02・03・17）[確定]（人、Q2・Q4）
| 項目名 | 必須 | 既定値 | 内容 |
| --- | --- | --- | --- |
| `ASSETHUB_PASSWORD_HASH` | 必須 | なし | パスワードの照合値（scrypt。形は §1.4）|
| `ASSETHUB_SESSION_SECRET` | 必須 | なし | セッション Cookie の署名鍵（32 バイト以上の乱数を URL 安全な base64 で）|
| `ASSETHUB_HOST` | 任意 | `127.0.0.1` | 待ち受けアドレス |
| `ASSETHUB_PORT` | 任意 | `8000` | 待ち受けポート（1〜65535 の整数）|
| `ASSETHUB_DB_PATH` | 任意 | `data/assethub.db` | SQLite のファイル（相対パスはリポジトリの直下から）|
| `ASSETHUB_FX_INTERVAL_SECONDS` | 任意 | `3600` | レート取得の間隔 N 秒（1 以上の整数）|
- タイムアウト秒数（10 秒）は .env に出さず、コードの定数にする（変える理由が出てから項目にする）。[確定]（人、Q1：10 秒）
- .env は python-dotenv の `dotenv_values()` で読み、OS の環境変数より .env を優先しない（環境変数があればそちらを使う。テストで差し替えやすい）。`.env.example` には項目名と空の値・説明のコメントだけを置く。

### 1.4 認証（001-SPEC-08〜11、constitution の未決「認証方式の詳細」）[確定]（人、Q2）
- **パスワードの照合値**：標準ライブラリの `hashlib.scrypt`（N=2^17、r=8、p=1、塩 16 バイト、出力 32 バイト）。.env には `scrypt$17$8$1$<塩 base64>$<値 base64>` の1行で置く（パラメータを値に含めるので、テストでは N=2^10 の軽い照合値を使える）。照合は `hmac.compare_digest`。1024 文字を超える入力は計算せずに失敗とする。
- **セッション**：サーバー側の表（SQLite の `session`）。ログイン成功で 32 バイトの乱数のトークンを作り、表には SHA-256 の値だけを保存する。Cookie の値は `トークン.署名`（署名は `ASSETHUB_SESSION_SECRET` による HMAC-SHA256）。要求ごとに、署名 → 表の存在 → 最終操作から 14 日未満、の順に確かめ、通れば `last_seen_at` を更新して Cookie を発行し直す（Max-Age 14 日を延ばす）。ログアウトで表の行を消す（001-SPEC-10 の「同じ Cookie では入れない」を満たす）。
- Cookie 名は `assethub_session`。属性は `HttpOnly; SameSite=Lax; Path=/; Max-Age=1209600`。接続元が 127.0.0.1 で `X-Forwarded-Proto: https` のときだけ `Secure` を足す。
- **失敗の回数制限**：`login_failure` の1行で数える（001-SPEC-09）。拒否の判定は `failed_count >= 5 かつ now - last_failed_at < 15分`。時刻はすべて `Clock` から読む。
- CSRF の専用トークンは置かない。単独利用・`SameSite=Lax`・状態を変える操作が POST /login と POST /logout だけのため。[推定]

### 1.5 Tailscale の HTTPS の終端（001-SPEC-12）[確定]（人、Q3）
`tailscale serve --bg --https=443 http://127.0.0.1:8000` を使う（Tailscale の管理画面で MagicDNS と HTTPS 証明書を有効にしておく）。証明書の取得・更新は Tailscale が行い、tailnet の中の端末だけが `https://<PC名>.<tailnet名>.ts.net/` で開ける。アプリは 127.0.0.1 だけで待ち受け、TLS を扱わない。手順は `docs/setup.md` に書く。
- `tailscale serve` が `X-Forwarded-Proto: https` を付けるかは、AI の知識では断定できない。付かない場合は Cookie に `Secure` が付かない（001-NFR-05 を満たさない）。人の実機確認の項目（§4.4）に残し、付かないと分かったら plan を差し戻す。[要確認]（人の実機確認）

### 1.6 為替レートの取得（001-SPEC-14・17）[確定]（人、Q1）
- 取得元は **Frankfurter**（`https://api.frankfurter.dev/v1/latest?base=USD&symbols=JPY`。欧州中央銀行の参照レート。鍵なし）とする。[確定]（人、Q1）。利用規約・robots.txt・取得間隔の上限は、人が確かめる項目として §4.4 に残す。[要確認]（人の確認）
- Frankfurter は日付だけを返す（時刻を返さない）。取得日時は「その日付の 16:00（Europe/Berlin。ECB が参照レートを公表する時刻）」として、オフセットつきで保存する。表示は日本時間（例：2026-11-16 のレートは「取得 2026-11-17 00:00」）。土日・祝日にレートが更新されなくても、古い日付のまま表示され、新しく見せかけない。[確定]（人、Q1）
- 取得処理は `assethub/integrations/fx_frankfurter.py` に置く（連携先ごとに1ファイル。001-AC-11-04）。httpx の同期クライアントで、タイムアウト 10 秒。JSON は `parse_float=Decimal` で読み、float を経由しない。User-Agent は `AssetHub/0.1`（個人を特定する情報は入れない）。
- 失敗の理由への対応：HTTP の 2xx 以外・接続できない・JSON が壊れている・項目がない →「取得元がエラーを返した」、httpx のタイムアウト →「タイムアウト」、値が 0 以下 →「値が0以下」、数値として読めない・NaN・無限大 →「値が数値でない」。[推定]
- 再試行はしない。失敗したら次の N 秒後の定期実行が再試行を兼ねる。N の既定は 3600 秒。[確定]（人、Q1）
- 定期実行は、アプリの lifespan で始める asyncio のタスク1つ（取得 → `sleep(N)` → 取得 …）。取得を待ってから眠るので、重ねて実行されない。`sleep` を差し替えられるようにし、テストでは時計を進める代わりに偽の sleep を使う。同期の取得処理は `asyncio.to_thread` で動かす。
- 秘密情報は不要（鍵なし）。将来鍵の要る取得元に替えるときは `ASSETHUB_FX_API_KEY` を足す。

### 1.7 画面（design.md・design/mock.html）
- `design/mock.html` の `<style>` のうち、`mock-` で始まるクラスと `--mock-*` 変数を除いた部分を `assethub/static/app.css` に写す。`:root` のトークンは design.md §4 と同じ名前・値にする。モックで「実装では position: sticky」と注記された箇所は実装の形にする。
- アイコンの SVG（`<symbol>`）は mock.html の6つを `base.html` にそのまま埋め込む（外部読み込みなし）。
- htmx は CDN から読まず、`assethub/static/vendor/htmx.min.js` に固定の版を同梱し、`base.html` で読む。[確定]（人、Q5）
- PWA のアイコン（#00796b に白い「A」、192px・512px）は、標準ライブラリだけで PNG を書く `tools/make_icons.py` で作り、できた PNG をリポジトリに入れる（001-SPEC-13、spec の Q-03）。

### 1.8 SQLite
- 要求ごとに接続を開いて閉じる（単独利用で十分速い）。定期実行は自分の接続を使う。
- ジャーナルは既定の `DELETE` のままにし、WAL にしない。WAL では DB ファイルを1つコピーしただけでは最新の書き込みが欠けることがあり、001-NFR-03（ファイルのコピーから全件読める）に合わないため。
- `PRAGMA user_version = 1` を付け、後続機能の表の追加はこの番号で管理する。
<!-- /EDIT:approach -->

## 2. 作る・変えるファイル
<!-- EDIT:files -->
| ファイル | 何をするか | 対象SPEC |
| --- | --- | --- |
| `pyproject.toml` | 新規。pytest（`testpaths`、`addopts`）・ruff・coverage の設定だけを置く（パッケージの配布はしない） | 001-SPEC-01 |
| `requirements.txt` / `requirements-dev.txt` | 新規。実行用と開発用の依存を版を固定して書く（§4.1 の一覧、Q5 で人が決定） | 001-SPEC-01 |
| `.gitignore` | 変更。`.env`、`data/`、`.venv/`、`__pycache__/`、`.coverage`、`htmlcov/` を足す | 001-SPEC-02、001-SPEC-03 |
| `.env.example` | 新規。§1.3 の6項目を空の値と説明のコメントで置く（値はダミーも書かない） | 001-SPEC-02 |
| `README.md` | 新規。準備（venv・依存・.env の作り方・`hash-password`・`new-secret`）と起動・テストのコマンド | 001-SPEC-01、001-SPEC-02 |
| `docs/setup.md` | 新規。Tailscale の HTTPS（`tailscale serve`）の手順、スマホでホーム画面に追加する手順、人による確認の手順 | 001-SPEC-12、001-SPEC-13 |
| `assethub/__init__.py` | 新規。空 | — |
| `assethub/__main__.py` | 新規。サブコマンドの振り分け（なし＝起動、`hash-password`、`new-secret`）。起動の4段（§1.2）を順に呼び、`StartupError` を標準エラーと終了コード 1 にする | 001-SPEC-01、001-SPEC-02、001-SPEC-03、001-SPEC-17 |
| `assethub/config.py` | 新規。`Settings` の読み込みと検査（必須項目の欠け、ポート、取得間隔）。エラー文は spec の文言どおり | 001-SPEC-01、001-SPEC-02、001-SPEC-17 |
| `assethub/server.py` | 新規。127.0.0.1:ポート のソケットの bind と、uvicorn（`proxy_headers=False`）への受け渡し | 001-SPEC-01 |
| `assethub/clock.py` | 新規。`Clock`（`now()` は日本時間のオフセットつき日時）、`SystemClock`。テスト用の `FakeClock` は tests 側に置く | 001-SPEC-09、001-SPEC-11、001-SPEC-14 |
| `assethub/db.py` | 新規。接続、表の作成（`CREATE TABLE IF NOT EXISTS`）、`user_version`、開けないときの `StartupError` | 001-SPEC-03 |
| `assethub/auth/__init__.py` | 新規。空 | — |
| `assethub/auth/passwords.py` | 新規。scrypt の照合値の生成と照合 | 001-SPEC-02、001-SPEC-08 |
| `assethub/auth/sessions.py` | 新規。`SessionStore`（作成・検査と延長・削除・期限切れ行の掃除）と Cookie の署名 | 001-SPEC-10、001-SPEC-11 |
| `assethub/auth/lockout.py` | 新規。`LoginThrottle`（拒否中か・失敗の記録・0 に戻す） | 001-SPEC-09 |
| `assethub/auth/middleware.py` | 新規。公開パスの判定、未ログインの移動（GET・HEAD は 302、他は 303、htmx は 200＋`HX-Redirect`）、Cookie の再発行と `Secure` の判定 | 001-SPEC-07、001-SPEC-11 |
| `assethub/web/__init__.py` | 新規。空 | — |
| `assethub/web/app.py` | 新規。`create_app()`。ルートの登録、静的ファイル、lifespan での定期実行の開始と停止、404・500 の処理（500 はスタックトレースも設定値も出さない） | 001-SPEC-02、001-SPEC-06、001-SPEC-17 |
| `assethub/web/deps.py` | 新規。FastAPI の依存 `get_conn`・`get_clock` | 001-SPEC-03、001-SPEC-09 |
| `assethub/web/rendering.py` | 新規。`render_page()`（全体表示と `HX-Request` の断片の切り替え）、`NAV_ITEMS` | 001-SPEC-04、001-SPEC-05、001-SPEC-18 |
| `assethub/web/routes_auth.py` | 新規。GET・POST /login、POST /logout（GET /logout は 405） | 001-SPEC-08、001-SPEC-09、001-SPEC-10 |
| `assethub/web/routes_pages.py` | 新規。6画面のルート（本文は空） | 001-SPEC-05 |
| `assethub/web/routes_pwa.py` | 新規。GET /manifest.webmanifest | 001-SPEC-13 |
| `assethub/integrations/__init__.py` | 新規。空。外部の取得処理は連携先ごとにこの下へ1ファイルずつ置く | 001-SPEC-14 |
| `assethub/integrations/fx_frankfurter.py` | 新規。Frankfurter から USD/JPY を取り、`FxQuote(rate, fetched_at, source)` を返す。失敗は `FxFetchError(reason)` | 001-SPEC-14 |
| `assethub/fx/__init__.py` | 新規。空 | — |
| `assethub/fx/repository.py` | 新規。`exchange_rate` と `rate_fetch_result` の読み書き、`load_fx_snapshot()` | 001-SPEC-14、001-SPEC-16 |
| `assethub/fx/service.py` | 新規。`update_rate()`：取得 → 値の検査（有限・0 より大きい）→ 保存または失敗の記録。例外を外に出さない | 001-SPEC-14 |
| `assethub/fx/scheduler.py` | 新規。`run_periodic(job, interval_seconds, sleep)` | 001-SPEC-17 |
| `assethub/fx/display.py` | 新規。`Money`、`build_fx_view()`：状態（ok・stale・unavailable・jpy・empty）の決定と、Decimal での丸め（四捨五入）と書式 | 001-SPEC-15、001-SPEC-16 |
| `assethub/templates/base.html` | 新規。骨格（001-DSG-01）、ヘッダー（001-DSG-02）、ナビ（001-DSG-03）、ログアウト2つ（001-DSG-04）、免責の帯（001-DSG-05）、viewport・manifest・CSS・htmx の読み込み、SVG のアイコン。mock.html の「1. ホーム」の `.app` 全体と、ページ先頭の `<symbol>` を写す | 001-SPEC-04、001-SPEC-05、001-SPEC-13、001-SPEC-18 |
| `assethub/templates/_nav.html` | 新規。ナビの部分テンプレート（`NAV_ITEMS` を回し、現在地に `aria-current="page"`）。mock.html の `.nav`（ホームと「現在地の例（設定）」）を写す | 001-SPEC-05、001-SPEC-06 |
| `assethub/templates/page.html` | 新規。6画面の共通の空の本文（`<main id="main">` の中は空）。mock.html の「他の画面（枠のみ）」を写す | 001-SPEC-05 |
| `assethub/templates/not_found.html` | 新規。404（001-DSG-11）。mock.html の「404」を写す | 001-SPEC-06 |
| `assethub/templates/login.html` | 新規。ログイン画面の3状態（001-DSG-07・08・09）。骨格を使わず、免責の帯だけを共通の部分テンプレートから入れる。mock.html の「ログイン」の3枠を1つのテンプレートと状態の変数に写す | 001-SPEC-08、001-SPEC-09、001-SPEC-18 |
| `assethub/templates/_disclaimer.html` | 新規。免責の帯（001-DSG-05）。mock.html の「免責」を写す | 001-SPEC-18 |
| `assethub/templates/components/fx_amount.html` | 新規。円換算の表示部品のマクロ `fx_amount(view)`（001-DSG-10）。mock.html の「3. 円換算の表示部品」の5枠を、`data-state` ごとの分岐に写す | 001-SPEC-15、001-SPEC-16 |
| `assethub/static/app.css` | 新規。mock.html の `<style>` から `mock-*` を除いて写す。`:root` のトークンは design.md §4 と一致。767px 以下が既定、`@media (min-width: 768px)` で PC | 001-SPEC-04 |
| `assethub/static/vendor/htmx.min.js` | 新規。htmx 2 系の固定の版を同梱（Q5） | 001-SPEC-18 |
| `assethub/static/icons/icon-192.png` / `icon-512.png` | 新規。`tools/make_icons.py` で作った PNG | 001-SPEC-13 |
| `tools/make_icons.py` | 新規。標準ライブラリ（zlib・struct）だけで単色＋「A」の PNG を書く | 001-SPEC-13 |
| `tests/conftest.py` | 新規。一時 DB・`FakeClock`・偽の取得元・軽い照合値の `Settings`・`TestClient` の用意。外部へのソケット接続を禁止する自動の仕掛け（127.0.0.1 だけ許す） | 001-SPEC-14 |
| `tests/fixtures/fx/*.json` | 新規。Frankfurter の応答の固定データ（150.25、0.0001、0、-1、"abc"、項目なし） | 001-SPEC-14 |
| `tests/test_config.py`・`tests/test_startup.py` | 新規。.env の検査と、`python -m assethub` を子プロセスで動かす起動の検査（終了コード・標準エラー・順番・ポート使用中） | 001-SPEC-01、001-SPEC-02、001-SPEC-03、001-SPEC-17 |
| `tests/test_db.py` | 新規。表の作成、2回の起動で変わらない、コピーから読める | 001-SPEC-03 |
| `tests/test_auth_*.py` | 新規。照合値、ログイン・失敗・拒否・ログアウト・Cookie の属性・期限・未ログインの移動 | 001-SPEC-07、001-SPEC-08、001-SPEC-09、001-SPEC-10、001-SPEC-11 |
| `tests/test_pages.py` | 新規。6画面・404・ナビ・`aria-current`・断片・免責・viewport | 001-SPEC-04、001-SPEC-05、001-SPEC-06、001-SPEC-18 |
| `tests/test_pwa.py` | 新規。マニフェストとアイコン | 001-SPEC-13 |
| `tests/test_fx_*.py` | 新規。取得処理（固定データ）、保存と失敗の記録、表示部品の全状態、定期実行 | 001-SPEC-14、001-SPEC-15、001-SPEC-16、001-SPEC-17 |
| `tests/test_design_static.py` | 新規。app.css とテンプレートの静的な検査（§4.3） | 001-SPEC-04 |
| `tests/test_secrets.py` | 新規。秘密の値が標準エラー・ログ・画面に出ないこと | 001-SPEC-02 |
<!-- /EDIT:files -->

## 2.5 公開するインターフェース
タスクをまたいで使う関数・型・キー名・ID などを、ここで決めます（各タスクが前のコードを見て決めると食い違うため）。
<!-- EDIT:interfaces -->
| 名前 | 種類 | 形（引数・戻り値・値） | 使うタスク・SPEC |
| --- | --- | --- | --- |
| `assethub.config.Settings` | dataclass（frozen） | `host: str`、`port: int`、`db_path: Path`、`fx_interval_seconds: int`、`password_hash: str`、`session_secret: str`。`load_settings(env: Mapping[str,str] \| None = None) -> Settings`（検査に失敗すると `StartupError`） | 001-SPEC-01・02・03・17、後続機能 |
| `assethub.config.StartupError` | 例外 | `StartupError(message: str)`。message は標準エラーにそのまま出す文言（spec の文言） | 001-SPEC-01・02・03・17 |
| `assethub.clock.Clock` | Protocol | `now() -> datetime`（Asia/Tokyo のオフセットつき）。`SystemClock()`。`JST = ZoneInfo("Asia/Tokyo")` | 001-SPEC-09・11・14、後続機能 |
| `assethub.db.connect` | 関数 | `connect(db_path: Path) -> sqlite3.Connection`（`row_factory=sqlite3.Row`、外部キー有効）。`init_db(db_path) -> None`（表を作る。開けないと `StartupError`） | 001-SPEC-03、後続機能 |
| `assethub.web.app.create_app` | 関数 | `create_app(settings: Settings, *, clock: Clock = SystemClock(), fx_fetcher: FxFetcher = fetch_usd_jpy, sleep = asyncio.sleep, start_scheduler: bool = True) -> FastAPI`。`app.state` に `settings`・`clock` を置く | 全 SPEC、テスト |
| `assethub.web.deps.get_conn` | FastAPI の依存 | `def get_conn(request) -> Iterator[sqlite3.Connection]`（要求ごとに開いて閉じる）。`get_clock(request) -> Clock` も同じファイルに置く | 後続機能 |
| `assethub.web.rendering.render_page` | 関数 | `render_page(request, template: str, *, title: str, nav_key: str \| None, status_code: int = 200, **context) -> HTMLResponse`。`HX-Request: true` のときは `{% block content %}` だけを返す | 001-SPEC-05・06・18、後続機能 |
| `base.html` のブロック | テンプレート | `{% extends "base.html" %}` で継承し、`{% block content %}` に本文を書く。変数 `title`（h1 の文言）、`nav_key` | 001-SPEC-05、後続機能 |
| ナビのキー `nav_key` | 値 | `"home"`、`"watchlist"`、`"stock"`、`"context"`、`"patterns"`、`"settings"`、404 は `None`。`data-key` は `nav-<キー>`（spec §3.3） | 001-SPEC-05・06、後続機能 |
| `assethub.web.rendering.NAV_ITEMS` | 定数 | `tuple[NavItem, ...]`。`NavItem(key, label, href, icon)`。銘柄詳細の `href` は `/stocks/7203`（後続機能が差し替える） | 001-SPEC-05、後続機能（銘柄の登録） |
| `assethub.auth.middleware.PUBLIC_PATHS` | 定数 | 完全一致 `{"/login", "/manifest.webmanifest"}` と、前方一致 `"/static/"`。POST /logout だけは未ログインでも通す | 001-SPEC-07・10 |
| `assethub.fx.display.Money` | dataclass（frozen） | `Money(amount: Decimal \| None, currency: str)`。currency は `"USD"` か `"JPY"` | 001-SPEC-15、後続機能 |
| `assethub.fx.display.build_fx_view` | 関数 | `build_fx_view(money: Money, snapshot: FxSnapshot) -> FxView`。通貨が USD・JPY 以外は `ValueError`。`FxView(state, usd_text, jpy_text, rate_text, notice_text)`、state は `"ok"`・`"stale"`・`"unavailable"`・`"jpy"`・`"empty"` | 001-SPEC-15・16、後続機能 |
| `assethub.fx.repository.load_fx_snapshot` | 関数 | `load_fx_snapshot(conn) -> FxSnapshot`。`FxSnapshot(rate: Decimal \| None, fetched_at: datetime \| None, last_status: "success" \| "failure" \| None)` | 001-SPEC-16、後続機能 |
| `fx_amount` マクロ | テンプレートのマクロ | `{% from "components/fx_amount.html" import fx_amount %}{{ fx_amount(view) }}`。view は `FxView` | 001-SPEC-15・16、後続機能 |
| `assethub.integrations.fx_frankfurter.fetch_usd_jpy` | 関数 | `fetch_usd_jpy(client: httpx.Client \| None = None, timeout: float = 10.0) -> FxQuote`。`FxQuote(rate: Decimal, fetched_at: datetime, source: str)`。失敗は `FxFetchError(reason)`。`FxFetcher = Callable[[], FxQuote]` | 001-SPEC-14 |
| `FxFetchError.reason` | 値 | `"http_error"`（取得元がエラーを返した）、`"timeout"`（タイムアウト）、`"non_positive"`（値が0以下）、`"not_a_number"`（値が数値でない）。保存する reason は日本語の文言 | 001-SPEC-14 |
| `assethub.fx.service.update_rate` | 関数 | `update_rate(conn, fetcher: FxFetcher, clock: Clock) -> bool`（成功で True）。例外を外に出さない | 001-SPEC-14・17 |
| `assethub.fx.scheduler.run_periodic` | 関数（async） | `run_periodic(job: Callable[[], Awaitable[None]], interval_seconds: int, sleep=asyncio.sleep) -> None`。job の例外は記録して続ける。後続機能の定期取得もこれを使う | 001-SPEC-17、後続機能 |
| CSS の共通クラス | CSS | `.card`・`.cards`（1列→768px 以上で2列）・`.num`（等幅数字）・`.up`・`.down`・`.flat`・`.fx`。トークンは design.md §4 の名前 | 001-SPEC-04、後続機能 |
| 表の名前 | DB | `exchange_rate`、`rate_fetch_result`、`login_failure`、`session`（§3） | 001-SPEC-03・09・11・14 |

- 依存する他の機能はない（requirements §6.2.1 は「該当なし」）。上の名前は後続機能に公開するもの。[確定]（人、Q4）
<!-- /EDIT:interfaces -->

## 3. データ構造の変更
<!-- EDIT:data -->
spec §4 の論理名をそのまま表の名前にする。日時はすべて ISO 8601 のオフセットつき文字列（例 `2026-11-16T09:00:00+09:00`）、Decimal は文字列で保存する。

```sql
CREATE TABLE IF NOT EXISTS exchange_rate (
  pair        TEXT PRIMARY KEY CHECK (pair = 'USD/JPY'),
  rate        TEXT NOT NULL,          -- Decimal の文字列。0 より大きい（アプリで検査）
  fetched_at  TEXT NOT NULL,          -- 取得元の日時（Frankfurter は日付の 16:00 Europe/Berlin）
  source      TEXT NOT NULL           -- 'frankfurter'
);
CREATE TABLE IF NOT EXISTS rate_fetch_result (
  id            INTEGER PRIMARY KEY CHECK (id = 1),
  status        TEXT NOT NULL CHECK (status IN ('success', 'failure')),
  attempted_at  TEXT NOT NULL,
  reason        TEXT,                 -- failure のときだけ。日本語の4種類のどれか
  CHECK ((status = 'failure') = (reason IS NOT NULL))
);
CREATE TABLE IF NOT EXISTS login_failure (
  id              INTEGER PRIMARY KEY CHECK (id = 1),
  failed_count    INTEGER NOT NULL DEFAULT 0 CHECK (failed_count >= 0),
  last_failed_at  TEXT
);
CREATE TABLE IF NOT EXISTS session (
  token_hash    TEXT PRIMARY KEY,     -- トークンの SHA-256（16進）。トークンそのものは保存しない
  created_at    TEXT NOT NULL,
  last_seen_at  TEXT NOT NULL
);
PRAGMA user_version = 1;
```

- 書き込みは `INSERT ... ON CONFLICT DO UPDATE`（1行の表の上書き）。`login_failure` の加算は1つのトランザクションで `failed_count = failed_count + 1`。
- `session` の期限切れの行（`last_seen_at` から 14 日以上）は、ログイン成功時にまとめて消す。
- 秘密情報（照合値・署名鍵）は DB に入れない。
- 金額は 001 では保存しない。後続機能は金額と通貨コードの列を対で持つ（spec §4）。
<!-- /EDIT:data -->

## 4. テストの方針
どの種類のテストで、どのコマンドで動かすかを書きます（config.json の test_command）。
<!-- EDIT:testing -->
### 4.1 コマンド [確定]（人、Q4）
| 用途 | コマンド |
| --- | --- |
| 準備 | `python -m venv .venv` → `.venv/Scripts/python -m pip install -r requirements-dev.txt` |
| test_command | `.venv/Scripts/python -m pytest -q` |
| lint_command | `.venv/Scripts/python -m ruff check . && .venv/Scripts/python -m ruff format --check .` |
| coverage_command | `.venv/Scripts/python -m pytest -q --cov=assethub --cov-report=term-missing --cov-fail-under=80`（config.json の coverage_min 80） |
| 起動 | `.venv/Scripts/python -m assethub` |
- `.venv/Scripts/python` と書くのは、ai-dev がコマンドを動かすときに venv が有効になっている保証がないため（Windows の venv の場所）。config.json の test_command・lint_command・coverage_command への反映は進行役が行う。
- 依存（Q5、[確定]（人））：実行用 fastapi・uvicorn（constitution）・jinja2・python-multipart・httpx・python-dotenv、開発用 pytest・pytest-cov・ruff。htmx 2 系を同梱。版は requirements*.txt で固定する。

### 4.2 テストの種類
| 種類 | 対象 | やり方 |
| --- | --- | --- |
| 単体 | config、passwords、sessions、lockout、fx の display・service・repository、取得処理の変換 | pytest。時計は `FakeClock`、取得元は偽の関数、HTTP は `httpx.MockTransport` に固定データ（`tests/fixtures/fx/*.json`）を返させる。タイムアウトは MockTransport から `httpx.ReadTimeout` を投げる |
| 結合（画面） | ルート・ミドルウェア・テンプレート | FastAPI の `TestClient`（`create_app(start_scheduler=False)`）。HTML は標準ライブラリの `html.parser` か正規表現で `data-key`・`aria-current`・文言の数を数える |
| 定期実行 | lifespan と `run_periodic` | 偽の `sleep`（呼ばれた回数を記録し、指定回数で止める）を渡す。「時計を N 秒進める」（001-AC-14-01・02）は「sleep(N) が1回返る」に置き換える |
| 起動（子プロセス） | `python -m assethub` | 一時ディレクトリの .env と DB で子プロセスを起動し、終了コードと標準エラーを見る。ポート使用中は、テストが先に 127.0.0.1 の空きポートを bind しておく。正常起動は「待ち受けが始まったら GET / が 302 か 200」を確かめてから終了させる |
| 秘密情報の漏れ | 標準エラー・ログ（`caplog`）・500 の画面 | 照合値・署名鍵に目印の文字列を入れ、どの出力にも含まれないことを確かめる（001-NFR-07） |
| 性能 | 6画面・ログイン・404 | `TestClient` で各画面を取り、それぞれ 2 秒以内（001-NFR-01） |
| 外部接続なし | 全テスト | `conftest.py` で `socket.socket.connect` を差し替え、127.0.0.1・::1 以外への接続を例外にする（001-NFR-09） |

- AC との対応：001-AC-11-01 は偽の取得元が（150.25, 2026-11-16T09:00:00+09:00）を返す形で確かめ、Frankfurter の日付の変換は取得処理の単体テストで別に確かめる。001-AC-14-03 は `amendments.md` の読み替えに従い、「起動時の取得が失敗してもホーム 200」と「表示部品が unavailable になる」に分ける。
- 照合値はテストでは N=2^10 の軽いもの（テスト内で作る）を使い、本物の値は使わない。署名鍵も偽の値。

### 4.3 design.md §7 のうち機械で確かめるもの（`tests/test_design_static.py`）
| 検査 | 対応する VC・UX |
| --- | --- |
| app.css の `:root` に design.md §4 のトークン（`--mock-*` を除く）がすべて同じ値で定義されている（design.md の表を読んで比べる） | 001-VC-01〜21 の土台 |
| app.css とテンプレートに `http://`・`https://`・`//` で始まる読み込み（`<script src>`・`<link href>`・`@import`・`url()`）がない。Web フォントを読まない | 外部の読み込みなし（design.md §4 `--font-family`） |
| app.css の `font-size` の値はすべて `var(--font-size-*)` か 12px 以上 | 001-UX-02、001-VC-16 |
| app.css に書かれた色のうち有彩色（R・G・B が同じでない）は #00796b・#c62828・#1565c0 だけ | 001-UX-03、001-VC-17 |
| ボタン・入力欄・ナビのリンク・「ホームへ戻る」の規則に `min-height: var(--tap-min)` か `height: var(--tap-min)`（またはタブの `--tab-h`）がある | 001-UX-01、001-VC-15 |
| `@media (min-width: 768px)` が1つ以上あり、その中で `.cards` が2列、`.nav` がサイドバーになる | 001-SPEC-04、001-VC-03・04 |
| `.num` に `font-variant-numeric: tabular-nums`。表示部品の数字の要素に `num` クラス | 001-UX-10、001-VC-10 |
| `:focus-visible` の規則がある | 001-UX-11 |
| 全体表示の HTML に viewport の meta が1つ、manifest の link が1つ、免責が1回、ナビの項目が6つで順番どおり、`aria-current` が0か1個 | 001-VC-01・02・06・14 |
| 表示部品の各状態の HTML に、出す・出さない文字列（「¥0」「1ドル＝」「取得」「—」）が spec どおり | 001-VC-10〜13 |
| design.md 001-UX-04 の8組の色のコントラスト比を計算し、すべて 4.5 以上 | 001-UX-04、001-VC-18 |

### 4.4 人による確認（自動テストでは確かめない）
- design.md §7 の 001-VC-01〜21 のうち、見た目と計測の項目：開発者ツールで幅 360px・767px・768px・1024px にし、スクリーンショットと計測で確かめる（位置・サイズ・線の太さ・横スクロール・下部タブと免責の重なり・フォーカスの枠）。
- 001-AC-07-01〜03：外出先のスマホから Tailscale の https の URL を開く、切断・PC 停止時に表示されない。
- `tailscale serve` 経由の要求で、Cookie に `Secure` が付くこと（開発者ツールの Application → Cookies）。付かなければ §1.5 のとおり差し戻す。
- Android の Chrome でホーム画面に追加し、セッション切れのときログイン画面→ホームと進むこと（001-SPEC-13）。PC の Chrome・Edge で表示が崩れないこと（001-NFR-08）。
- 実際の取得元への接続：`.venv/Scripts/python -m assethub` で起動し、`data/assethub.db` の `exchange_rate` に値が入ることを1回だけ確かめる（自動テストでは実サイトにつながない）。
- 取得元の利用規約・robots.txt・取得間隔の上限の確認（Q1）。
<!-- /EDIT:testing -->

## 5. 検討して採用しなかった案
<!-- EDIT:rejected -->
| 論点 | 採用しなかった案 | 理由 |
| --- | --- | --- |
| 取得元 | ExchangeRate-API の鍵なし版（open.er-api.com） | 日次更新で、更新時刻（UNIX 時刻）を返すので「取得日時」には最も合う。ただし AI の知る限り、鍵なし版は画面に提供元へのリンク（帰属表示）を求めており、design にない表示を足すことになる。規約を人が確かめて帰属表示が不要なら、次点として採用できる |
| 取得元 | Alpha Vantage など鍵の要る API | 日中のレートが取れるが、鍵の管理（.env）と1日の回数上限（無料枠は少ない）が増える。円換算の参考表示には日次で足りる |
| 取得元 | Yahoo!ファイナンスなどの非公式な取得・画面の読み取り | 公式の API ではなく、規約で自動取得を禁じていることが多い。形が予告なく変わる |
| 取得日時（Frankfurter）| 取得を実行した時刻を保存する | 土日・祝日にも毎時「新しい時刻」になり、古いレートを新しく見せる |
| 再試行 | 失敗の直後に数回やり直す | N 秒後の定期実行が再試行を兼ね、取得元への負荷と実装を増やさない。レートは日次で、1回の失敗の影響が小さい |
| パスワード | argon2-cffi（Argon2id）| 最も推奨される方式だが、新しい依存が増える。標準ライブラリの scrypt も OWASP の推奨に入っており、単独利用には十分 |
| パスワード | bcrypt | 新しい依存が増え、72 バイトを超える入力を切り捨てる（spec は 1024 文字まで受け付ける） |
| パスワード | SHA-256 などの速いハッシュ、平文との比較 | 総当たりに弱い。001-NFR-04 に反する |
| セッション | Starlette の SessionMiddleware（署名つき Cookie だけ）や JWT | サーバー側に状態がないため、ログアウト後も古い Cookie が期限まで使える（001-SPEC-10 に反する）。JWT は依存も増える |
| Tailscale | `tailscale cert` で証明書を取り、uvicorn に TLS を持たせる | アプリが TLS を扱い、tailnet のアドレスで待ち受けることになり、001-SPEC-12（127.0.0.1 だけ・TLS は扱わない）に反する。証明書の更新も手作業 |
| Tailscale | Caddy・nginx を前に置く | 動かすものが1つ増える。`tailscale serve` だけで足りる |
| Tailscale | `tailscale funnel` | インターネットに公開される。constitution（一般公開しない）に反する |
| 起動 | `uvicorn assethub.web.app:app` を直接打つ | .env のポートの反映、spec の文言と終了コード 1、検査の順番（.env→DB→待ち受け）を守れない |
| 定期実行 | APScheduler、OS のタスクスケジューラ | 依存や外部の設定が増える。1つの間隔の繰り返しなら asyncio のタスクで足りる |
| 構成 | src レイアウト（`src/assethub/`） | インストール（`pip install -e .`）か pytest のパス設定が要る。個人用で配布しないため利点が小さい |
| 依存の管理 | uv・Poetry | この PC に入っていない。pip と requirements で足りる |
| 画面の確認 | Playwright で 001-VC の計測を自動化 | ブラウザの取得を含む大きな依存が増える。001 は静的な検査と人の確認で足りる。後続機能で画面が増えたら再検討 |
| SQLite | WAL モード | ファイル1つのコピーで最新の書き込みが欠けうる（001-NFR-03） |
| htmx | CDN から読む | 外部の読み込みになり、外出先・回線の状態で動きが変わる |
<!-- /EDIT:rejected -->

## 6. 決定ログ
<!-- EDIT:decision-log -->
| 日付 | 決定 | 理由・却下した案 | 決定者 |
| --- | --- | --- | --- |
| 2026-11-17 | 取得元は Frankfurter を推奨。取得日時は日付の 16:00（Europe/Berlin）。N の既定 3600 秒、タイムアウト 10 秒、再試行なし（Q1 で人が決める）| 鍵・帰属表示が要らず、日次のレートで円換算の参考に足りる。却下：open.er-api（帰属表示）、鍵の要る API、非公式な取得 | AI（推奨。人の回答待ち）|
| 2026-11-17 | 認証は scrypt の照合値（.env）＋サーバー側のセッション表＋HMAC 署名つき Cookie を推奨（Q2）| 新しい依存なしで、ログアウトの無効化と 14 日の延長を満たす。却下：argon2-cffi、bcrypt、署名つき Cookie だけ、JWT | AI（推奨。人の回答待ち）|
| 2026-11-17 | HTTPS の終端は `tailscale serve --bg --https=443 http://127.0.0.1:8000` を推奨（Q3）。X-Forwarded-Proto が付くかは人が確かめる | アプリが TLS を扱わず、証明書の更新も Tailscale が行う。却下：tailscale cert＋uvicorn、Caddy、funnel | AI（推奨。人の回答待ち）|
| 2026-11-17 | 起動は `python -m assethub`、直下の `assethub/` パッケージ、pytest・ruff・pytest-cov のコマンド、§2.5 の公開名を推奨（Q4）| spec の文言・終了コード・検査の順番を守れる。却下：uvicorn の直接起動、src レイアウト | AI（推奨。人の回答待ち）|
| 2026-11-17 | uvicorn は `proxy_headers=False`。アプリが生の接続元とヘッダーで Secure を判定する | uvicorn の既定は接続元を X-Forwarded-For で書き換え、001-SPEC-11 の判定ができない | AI |
| 2026-11-17 | SQLite はジャーナルを既定（DELETE）のまま、`user_version = 1` を付ける | 001-NFR-03。却下：WAL | AI |
| 2026-11-17 | 未ログインの GET /logout は 302 で /login（001-SPEC-07 の公開パスに /logout がないため）。ログイン済みの GET /logout は 405 | spec §3.2 は POST /logout だけを認証不要としている | AI |
| 2026-11-17 | 接続できない・JSON が壊れている・項目がないは「取得元がエラーを返した」に含める | spec の理由は4種類で、最も近いもの | AI |
| 2026-11-17 | Q1：取得元は Frankfurter（取得日時は日付の 16:00 Europe/Berlin）、N の既定 3600 秒、タイムアウト 10 秒、再試行なし。規約・robots.txt の確認は人の確認の項目（§4.4）に残す | 鍵・帰属表示が不要で、日次で足りる。却下：open.er-api、鍵の要る API | 人 |
| 2026-11-17 | Q2：認証は scrypt の照合値（.env）＋SQLite のセッション表＋HMAC 署名つき Cookie。.env は §1.3 の6項目 | 依存なしでログアウトの無効化と 14 日の延長を満たす。却下：argon2-cffi、署名つき Cookie だけ | 人 |
| 2026-11-17 | Q3：HTTPS の終端は `tailscale serve --bg --https=443 http://127.0.0.1:8000`。X-Forwarded-Proto が付くかは人の実機確認（§4.4）に残す | アプリが TLS を扱わない。却下：tailscale cert＋Caddy、uvicorn の TLS | 人 |
| 2026-11-17 | Q4：`assethub/` を直下に置き、`python -m assethub` で起動。test・lint・coverage は §4.1 の `.venv/Scripts/python -m pytest`／`ruff` のコマンド。公開名は §2.5 | spec の文言・終了コード・順番を守れる。却下：`python -m` だけのコマンド、src レイアウト | 人 |
| 2026-11-17 | Q5：依存は jinja2・python-multipart・httpx・python-dotenv（実行用）、pytest・pytest-cov・ruff（開発用）。htmx 2 系を static/vendor に同梱 | 却下：自前の .env 読み込み、Playwright | 人 |
<!-- /EDIT:decision-log -->
