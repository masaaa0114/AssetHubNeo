# tasks：001-foundation

> 1つのタスクは、1回の TDD（red → green → refactor）で終わる大きさにします。
> すべての AC と SPEC が、どれかのタスクの「対象AC」「対象SPEC」に入るようにします。

## 1. タスク
<!-- EDIT:tasks -->
| ID | やること | 対象AC | 対象SPEC | テストのファイル | 先に終わらせるタスク |
| --- | --- | --- | --- | --- | --- |
| 001-T-01 | 足場：`.venv` の作成、`requirements.txt`・`requirements-dev.txt`（版固定）、`pyproject.toml`（pytest・ruff・coverage）、`.gitignore`（.env・data/・.venv/ など）、`.env.example`（6項目、値は空）、`tests/conftest.py`（127.0.0.1・::1 以外への接続を例外にする仕掛け） | 001-AC-10-03 | 001-SPEC-02 | tests/test_scaffold.py | なし |
| 001-T-02 | 設定：`assethub/config.py`（`Settings`・`load_settings`・`StartupError`）。既定値（127.0.0.1・8000・data/assethub.db・3600）、必須2項目の欠け、ポートと取得間隔の不正値を spec の文言で検査 | 001-AC-01-03、001-AC-10-01、001-AC-10-02 | 001-SPEC-01、001-SPEC-02、001-SPEC-17 | tests/test_config.py | 001-T-01 |
| 001-T-03 | DB と時計：`assethub/db.py`（`connect`・`init_db`・4表・`user_version`・ジャーナルは既定）、`assethub/clock.py`（`Clock`・`SystemClock`・`JST`）、`tests/conftest.py` に `FakeClock` | 001-AC-09-01、001-AC-09-02、001-AC-09-03 | 001-SPEC-03 | tests/test_db.py、tests/test_clock.py | 001-T-02 |
| 001-T-04 | パスワードの照合：`assethub/auth/passwords.py`（scrypt の生成と照合、1024 文字超は失敗、平文を保存しない）。`hash-password`・`new-secret` が使う生成関数を含む | なし | 001-SPEC-02、001-SPEC-08 | tests/test_auth_passwords.py | 001-T-01 |
| 001-T-05 | ログイン失敗の制限：`assethub/auth/lockout.py`（`LoginThrottle`。5回で拒否、15分未満は拒否、14分59秒と15分の境界、拒否中は更新しない、成功で 0、再起動後も続く、読み書き不能は拒否側） | 001-AC-05-01、001-AC-05-02、001-AC-05-03 | 001-SPEC-09 | tests/test_auth_lockout.py | 001-T-03 |
| 001-T-06 | セッション：`assethub/auth/sessions.py`（`SessionStore` の作成・検査と延長・削除・期限切れ掃除、14 日の境界、トークンはハッシュだけ保存、Cookie の HMAC 署名と改ざんの検出） | 001-AC-06-01 | 001-SPEC-10、001-SPEC-11 | tests/test_auth_sessions.py | 001-T-02、001-T-03 |
| 001-T-07 | 認証ミドルウェアと `create_app` の骨組み：`assethub/auth/middleware.py`、`assethub/web/app.py`、`deps.py`、静的ファイルの公開。未ログインの移動（GET・HEAD は 302、他は 303、htmx は 200＋`HX-Redirect`）、公開パス、存在しない /static/ は 404、Cookie の属性（HttpOnly・SameSite=Lax・Path・Max-Age）と再発行、`Secure` の判定（127.0.0.1 以外の `X-Forwarded-Proto` は信用しない）。テスト用のログイン済みクライアントの用意 | 001-AC-04-02 | 001-SPEC-07、001-SPEC-11 | tests/test_auth_middleware.py | 001-T-02、001-T-03、001-T-06 |
| 001-T-08 | ログイン・ログアウト：`assethub/web/routes_auth.py`、`templates/login.html`（通常・エラー・拒否中の3状態）、`templates/_disclaimer.html`。成功は 303 /、誤り・空・欄なし・1024 文字超は 200＋エラー文、拒否中は POST 429・GET 200（欄とボタンは disabled）、POST /logout（未ログインでも 303）、GET /logout は 405、免責は1回、Secure 付きの Cookie（X-Forwarded-Proto: https） | 001-AC-04-01、001-AC-04-03、001-AC-05-01、001-AC-05-02、001-AC-05-03、001-AC-06-01、001-AC-06-02、001-AC-07-04、001-AC-15-01 | 001-SPEC-08、001-SPEC-09、001-SPEC-10、001-SPEC-11、001-SPEC-18 | tests/test_auth_login.py | 001-T-04、001-T-05、001-T-07 |
| 001-T-09 | スタイル：`assethub/static/app.css`（mock.html の `<style>` から `mock-*` を除いて写す）。`:root` のトークンが design.md §4 と一致、767px 以下は1列・`@media (min-width: 768px)` で2列とサイドバー、`.num`、`:focus-visible`、font-size・有彩色・タップ最小サイズ・外部読み込みなしの静的検査、コントラスト比 4.5 以上 | 001-AC-02-02 | 001-SPEC-04 | tests/test_design_static.py | 001-T-01 |
| 001-T-10 | 6画面と 404：`web/rendering.py`（`render_page`・`NAV_ITEMS`）、`routes_pages.py`、`templates/base.html`・`_nav.html`・`page.html`・`not_found.html`、htmx の同梱（`static/vendor/htmx.min.js`）。見出し、ナビ6項目の順と `aria-current`、/stocks/ は 404、viewport が1つ、manifest の link が1つ、免責が1回、`HX-Request` は `<main>` の内側だけ、CSS が 404 でも見出しとナビが HTML にある、各画面が 2 秒以内、テンプレートに外部読み込みがない | 001-AC-02-01、001-AC-02-03、001-AC-03-01、001-AC-03-02、001-AC-03-03、001-AC-15-01、001-AC-15-02 | 001-SPEC-04、001-SPEC-05、001-SPEC-06、001-SPEC-18 | tests/test_pages.py、tests/test_design_static.py | 001-T-07、001-T-09 |
| 001-T-11 | PWA：`web/routes_pwa.py`（`/manifest.webmanifest`）、`tools/make_icons.py` と `static/icons/icon-192.png`・`icon-512.png`（#00796b に白い「A」）。未ログインで、マニフェスト・アイコン・CSS・/login が 200、/settings は /login へ移動。アイコン欠けは 404 | 001-AC-04-04、001-AC-08-01、001-AC-08-02 | 001-SPEC-13 | tests/test_pwa.py | 001-T-08、001-T-09 |
| 001-T-12 | レート取得処理：`assethub/integrations/fx_frankfurter.py`（`fetch_usd_jpy`・`FxQuote`・`FxFetchError`）。`httpx.MockTransport` と `tests/fixtures/fx/*.json`（150.25、0.0001、0、-1、"abc"、項目なし）で、日付→16:00 Europe/Berlin→オフセットつき、float を経由しない読み取り、エラー・タイムアウト・不正値の理由の分類。他の連携先と別モジュール | 001-AC-11-01、001-AC-11-02、001-AC-11-04 | 001-SPEC-14 | tests/test_fx_fetch.py | 001-T-01 |
| 001-T-13 | レートの保存と失敗の記録：`fx/repository.py`（`load_fx_snapshot`）、`fx/service.py`（`update_rate`）。有限かつ 0 より大きい値だけ上書き保存（0.0001 は保存、-1 は保存しない）、失敗は `exchange_rate` を変えず `rate_fetch_result` に日本語の理由を記録、例外を外に出さない | 001-AC-11-01、001-AC-11-02、001-AC-11-03 | 001-SPEC-14 | tests/test_fx_service.py | 001-T-03、001-T-12 |
| 001-T-14 | 円換算の計算と状態：`fx/display.py`（`Money`・`build_fx_view`）。Decimal で四捨五入（0.5 は切り上げ。150.50 で ¥151、150.49 で ¥150）、3桁区切り、レートの桁そろえ、日本時間の `YYYY-MM-DD HH:MM`、状態 ok・stale・unavailable・jpy・empty、金額 0 は未取得でない、不正な通貨は `ValueError` | 001-AC-12-02、001-AC-12-03、001-AC-12-04、001-AC-13-02 | 001-SPEC-15、001-SPEC-16 | tests/test_fx_display.py | 001-T-13 |
| 001-T-15 | 円換算の表示部品：`templates/components/fx_amount.html`（マクロ `fx_amount`）。`data-key`（fx-amount・fx-usd・fx-jpy・fx-rate・fx-notice）と `data-state`、5状態の出す・出さない文字列（「¥0」「1ドル＝」「取得」「—」）、数字の要素に `num`、失敗後の成功で通常表示に戻る | 001-AC-12-01、001-AC-12-03、001-AC-12-04、001-AC-13-01、001-AC-13-02、001-AC-13-03 | 001-SPEC-15、001-SPEC-16 | tests/test_fx_component.py | 001-T-10、001-T-14 |
| 001-T-16 | 定期実行：`fx/scheduler.py`（`run_periodic`）と `create_app` の lifespan への組み込み。起動時に1回、`sleep(N)` が返るたびに1回（偽の sleep）、重ねて実行しない、例外が出ても `GET /` は 200 で次回も実行、起動時の取得失敗でもホーム 200 と表示部品が unavailable | 001-AC-14-01、001-AC-14-02、001-AC-14-03 | 001-SPEC-17 | tests/test_fx_scheduler.py | 001-T-07、001-T-10、001-T-13、001-T-15 |
| 001-T-17 | 起動コマンド：`assethub/__main__.py`（起動、`hash-password`、`new-secret`）、`server.py`（bind 済みソケットを `proxy_headers=False` の uvicorn へ）。.env→DB→待ち受けの順の検査、`StartupError` は文言だけを標準エラーに出し終了コード 1。子プロセスで、正常起動（ログイン後 GET / が 200）、ポート使用中、必須項目の欠け、DB が開けない、2回起動しても表とデータが変わらない、取得間隔の不正 | 001-AC-01-01、001-AC-01-02、001-AC-09-01、001-AC-09-02、001-AC-09-03、001-AC-10-02 | 001-SPEC-01、001-SPEC-02、001-SPEC-03、001-SPEC-17 | tests/test_startup.py | 001-T-02、001-T-03、001-T-04、001-T-10、001-T-16 |
| 001-T-18 | 秘密情報を出さない：未処理の例外の 500 応答（スタックトレースも設定値も出さない）、標準エラー・ログ・画面・エラー文に照合値と署名鍵の目印が出ない | なし | 001-SPEC-02 | tests/test_secrets.py | 001-T-17 |
| 001-T-19 | 運用の文書：`README.md`（準備・起動・テスト・`hash-password`・`new-secret`）、`docs/setup.md`（`tailscale serve --bg --https=443 http://127.0.0.1:8000`、ホーム画面に追加、人の確認手順）。外出先の実機の確認（001-AC-07-01〜03、001-AC-08-03・04）の手順を書く | 001-AC-07-01、001-AC-07-02、001-AC-07-03、001-AC-08-03、001-AC-08-04 | 001-SPEC-12 | tests/test_docs.py | 001-T-17 |
<!-- /EDIT:tasks -->

## 2. 並べ方の理由
<!-- EDIT:order -->
- 足場（T-01）を最初に置く。依存の版固定と pytest・ruff の設定がないと、以降の red が動かない。T-01 は、.gitignore と .env.example の検査（AC-10-03）と、外部接続を禁じる仕掛けの検査（NFR-09）を red にする。
- 土台の順：設定（T-02）→ DB・時計（T-03）→ 認証の部品（T-04 パスワード、T-05 失敗の制限、T-06 セッション）→ ミドルウェア（T-07）→ ログイン（T-08）。T-04・T-05・T-06 は互いに依存せず並べて進められる。
- 画面：T-09（CSS）は T-07 と並べて進められる。T-10（6画面・404）は、認証つきで確かめるため T-07 の後。T-11（PWA）は、未ログインで /login と静的ファイルが 200 になることを含めるため T-08・T-09 の後。
- 円換算：T-12（取得）→ T-13（保存）→ T-14（計算）→ T-15（表示部品）。T-12 は認証の系統と独立で、T-04〜T-11 と並べて進められる。
- T-16（定期実行）は create_app の lifespan を変えるため、T-07・T-10 の後。ホーム 200 と表示部品の unavailable の両方を確かめるので T-15 の後（amendments.md の読み替え）。
- T-17（起動コマンド）は全体がそろってから。子プロセスのテストは、実サイトに接続しないよう、子プロセスにも外部接続を禁じる仕掛け（tests 側の sitecustomize を PYTHONPATH で渡す）を入れる。起動時の取得は接続を拒否されて「失敗」になるが、アプリは起動を続ける（001-SPEC-17）。
- T-04 と T-18 の対象ACは「なし」。どちらも要件の AC に直接対応せず、SPEC の振る舞い（平文を保存しない、秘密を出さない＝001-NFR-07）を確かめる。T-04 は T-08 の下地で、T-18 は 500 応答を新しく作るため、red で失敗するテストを書ける。
- T-19 は文書のタスク。テストは、setup.md に `tailscale serve` のコマンドと 127.0.0.1 の記述がある、README に起動・テストのコマンドがある、という存在の検査。AC-07-01〜03・08-03・08-04 は人が実機で確認する項目で、自動テストでは確かめない。
- 見た目の合否は design.md §7 を人が確認する。テストで確かめられるもの（トークン、最小サイズ、状態のクラス、外部読み込みなし）は T-09・T-10・T-15 に含めた。
- htmx の同梱ファイルの取得（T-10）は、人または実装者がネットワークから1回だけ取り、リポジトリに入れる。自動テストでは取りに行かない。
<!-- /EDIT:order -->

## 3. 未決事項
<!-- EDIT:open-questions -->
| ID | 論点 | 選択肢 | AIの推奨案と理由 | 決める人 | 状態 |
| --- | --- | --- | --- | --- | --- |
<!-- /EDIT:open-questions -->

## 4. 決定ログ
<!-- EDIT:decision-log -->
| 日付 | 決定 | 理由・却下した案 | 決定者 |
| --- | --- | --- | --- |
<!-- /EDIT:decision-log -->
