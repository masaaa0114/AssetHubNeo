# review：001-foundation

> 実装を、承認済みの AC・SPEC・plan・constitution と突き合わせた結果です。
> 機械で確かめられること（テスト・lint・カバレッジ・AC とテストの対応）は `review-checks.md` に自動で出ます。ここには人の目（AI の目）で見る指摘を書きます。

## 1. 要約
<!-- EDIT:summary -->
- 全体評価（3回目）：F-07（ヘッダーの見出しを1行で「…」省略、ログアウトは折り返さない）の差分は app.css 11行だけで、`.app-header`・`.app-header h1`・`.app-header .btn-text`・`.btn-text` の指定が design/mock.html と一字違わず一致し、gap は `--space-3`（12px、design §4 と一致）。ヘッダー 56px・見出し 22px・ボタン 48px は変更なし。blocker・major なし。
- 新規は minor 1件（R-11：F-07 の 2 テストが修正前でも通る回帰ガードで、実画面の不具合を再現するのは CSS の静的検査のみ）。R-09 は再発（F-07 の red・green・refactor の3コミットが `_tmp_cwd_test_*/app.db` を取り込んだ。別コミット 858bea0 で削除済みだが履歴には残る。恒久対策は未実施）。R-10 は未解決のまま記録のみ。
- 機械チェック：問題 0・警告 1（未解決の指摘 R-09・R-10）。テスト全体通る、lint 通る、カバレッジ 87.54%。レビューでテストを流したため `_tmp_cwd_test_12196`・`_tmp_cwd_test_34188` が残った（進行役が削除する）。
- 画面確認の項目（design §7、確認方法が「スクリーンショット」または「人が確認」のもの。レビューは見た目の合否を判定しない。受け入れで人が確かめる）：001-VC-01〜VC-22。一覧：001-VC-01、VC-02、VC-03、VC-04、VC-05、VC-06、VC-07、VC-08、VC-09、VC-10、VC-11、VC-12、VC-13、VC-14、VC-15、VC-16、VC-17、VC-18、VC-19、VC-20、VC-21、VC-22。このうち VC-04・VC-10〜13・VC-21 は amendments.md のとおり design/mock.html で確認する。VC-22（360px の /unknown：高さ 56px、見出し 1 行で「…」、ログアウト 1 行・12px 以上の間隔）の合否は実画面で人が確かめる。CSS 上の確認は tests/test_design_static.py が行う。
<!-- /EDIT:summary -->

## 2. 指摘
- 重大度: `blocker`（直さないと承認できない）／`major`／`minor`
- 原因: `コード`（タスクは正しい）／`タスク`（切り方・抜け・順序の誤り）／`仕様`（spec の誤り）／`要件`（requirements の誤り）／`デザイン`（design.md の誤り・不足）。AI の推奨で、戻り先は人が決めます。
- 状態: `未解決`／`解決済み`／`却下`（却下は決定ログに理由を書く）
- 指摘がなければ、表は空のままにして、要約に「指摘なし」と書きます。

<!-- EDIT:findings -->
| ID | 重大度 | 指摘 | 場所 | 関係AC/SPEC | 原因 | 状態 |
| --- | --- | --- | --- | --- | --- | --- |
| 001-R-01 | major | `docs/decisions.md` の人の決定（2026-11-17）「設定の相対パス（data/assethub.db）は起動側（`__main__.py`、001-T-17）でリポジトリ直下からの絶対パスにして渡す」が未実装。`_start()` は `settings.db_path`（相対のまま）を `init_db` に渡し、`.env` も `dotenv_values(".env")` でカレントディレクトリ基準。リポジトリ直下以外から `python -m assethub` を実行すると、別の場所に DB が作られ、保存データが「消えた」ように見える（001-NFR-03 の趣旨に反する）。テストは `cwd=tmp_path` で相対パスの挙動を見ておらず、決定を確かめるテストもない | assethub/__main__.py:_start、assethub/config.py:load_settings | 001-SPEC-03、001-AC-09-01 | コード | 解決済み |
| 001-R-02 | major | design §7 の画面確認のうち、VC-10〜13（円換算の表示部品の全状態）は部品を置いた画面がなく、VC-04（カード2枚以上の画面）・VC-21（ホームの市場概況のダミー）は、本文が空（001-SPEC-05、ホームにレートを置かない決定）の実装では確認できない。実機・ブラウザで見られる確認用の画面（またはモックの流用）がないと、受け入れで人が合否を判定できない | assethub/templates/page.html、assethub/templates/components/fx_amount.html、design.md §7 | 001-SPEC-05、001-SPEC-15・16、001-VC-04・10〜13・21 | デザイン | 解決済み |
| 001-R-03 | minor | `hash-password` の不一致文言「パスワードが空か、2回の入力が一致しません。」と、不明サブコマンドの「不明なコマンドです: {値}」は spec に文言の定めがない（plan は「2回入力」までで、不明サブコマンドは未記載）。不明サブコマンドを確かめるテストもない。また 1024 文字を超えるパスワードでも照合値を作ってしまい、`verify_password` が常に失敗するのでログインできない照合値が .env に入る | assethub/__main__.py:_hash_password_command・main | 001-SPEC-02、001-SPEC-08 | 仕様 | 解決済み |
| 001-R-04 | minor | `Settings` は frozen dataclass の自動 `__repr__` に `password_hash` と `session_secret` を含む。今は出力に使っていないが、将来 `logger`・例外メッセージ・デバッグ出力に `settings` を渡すと署名鍵が漏れる（001-SPEC-02 の「どこにも出さない」を構造で守れていない）。`field(repr=False)` にするとよい | assethub/config.py:Settings | 001-SPEC-02 | コード | 解決済み |
| 001-R-05 | minor | `SessionStore.purge_expired`（期限切れ掃除）はテスト以外から呼ばれていない。期限切れのセッション行は `touch` が False を返すだけで削除されず、`session` 表に溜まり続ける（挙動は SPEC-11 を満たすが、タスク T-06 の「期限切れ掃除」が組み込まれていない） | assethub/auth/sessions.py:purge_expired | 001-SPEC-11 | タスク | 解決済み |
| 001-R-06 | minor | plan の `NavItem(key, label, href, icon)` に、実装は `break_at` を足している（DSG-03 の2行ラベルのため）。ラベルは `<span>ウォッチ<span class="lbl-br">リスト</span></span>` と2つの文字列に分かれ、HTML の生の文字列検索では正式名「ウォッチリスト」「コンテキスト」「必勝パターン」が連続しない（SPEC-05「HTML 上は省略しない」の趣旨は満たすが、plan の公開インターフェース（§ rendering の表）と食い違う）。plan は凍結のため、amendments.md への記録が望ましい | assethub/web/rendering.py:NavItem、assethub/templates/_nav.html:5 | 001-SPEC-05、001-DSG-03 | タスク | 解決済み |
| 001-R-07 | minor | (a) `update_rate` は `save_success`・`save_failure` の `sqlite3.Error` を捕まえず外へ出す（SPEC-14「取得処理の例外はここで捕まえ、呼び出し元へ出さない」の取得処理の範囲外だが、スケジューラの `except` に頼っている）。(b) `LoginThrottle.record_failure` は読んで書く2段で、同時の POST が重なると5回を超えて数えない・数え落とすことがある。(c) 認証ミドルウェアは `async` の中で同期の SQLite を呼ぶ。1人利用のため実害は小さい | assethub/fx/service.py、assethub/auth/lockout.py、assethub/auth/middleware.py:_valid_token | 001-SPEC-09、001-SPEC-14 | コード | 解決済み |
| 001-R-08 | minor | red 免除の経緯。T-08（テストの期待を直して通した）・T-09（テストのパスだけ直した）・T-17（`rate_fetch_result` の件数の競合を直し、AC-09-02 の書き込み不可 DB の検査を新規に足したが、最初から通るため red なし）は、実装を書いた後にテストを変えており、そのテストが「実装の前に失敗した」証拠がない。T-04・05・06 の免除は「back で red に戻したときの整形だけ」で、元の red は失敗済みと記録があり妥当。AC-09-02 の2テスト（読めない DB・読み取り専用 DB）は中身（終了コード 1・パスの文言）を確認しており、判定は妥当。TDD の記録の質の指摘にとどめる | git log（red 免除のコミット：3dedec8、71493ce、59b0e81） | 001-AC-09-02 | タスク | 解決済み |
| 001-R-09 | minor | （再発）`tests/test_startup.py:368` の後始末が `server.stop()` の直後に `rmtree(..., ignore_errors=True)` を呼ぶため、Windows では子プロセス終了前の DB を消せず、リポジトリ直下に `_tmp_cwd_test_*` が残る。さらに `tdd.js` の `git add -A` がそれをコミットに取り込み、F-07 の red（6fdad05）・green（37d5cf3）・refactor（a668af5）が `_tmp_cwd_test_*/app.db` を含んだ（以前は F-01 〜 F-06 でも同様）。別コミット 858bea0 で作業ツリーからは消したが、git の履歴には app.db（バイナリ 約28KB、テスト用のセッション・レート行）が残り、clone が膨らみ、履歴の diff にノイズが出る。内容は test 用の使い捨てで秘密情報は含まない見込み（未確認）。恒久対策（`stop()` で wait してから消す、`.gitignore` に `_tmp_cwd_test_*/`、一時フォルダを tmp_path 配下にする）は未実施。レビューのテスト実行でも 2 フォルダが残った | tests/test_startup.py:353-370、tdd.js の `git add -A`、`.gitignore` | 001-AC-09-01 | コード | 未解決 |
| 001-R-10 | minor | `_update_once` は `purge_expired()` を `update_rate` より先に呼ぶ。purge が sqlite3.Error（ロック等）を出すと `update_rate` が実行されず、その周期のレート取得が丸ごと飛ぶ（スケジューラが例外を記録して続けるので落ちはしない）。掃除の失敗は取得に影響させないのが望ましい（SPEC-14 の趣旨）。順序を逆にするか purge を try で囲む | assethub/web/app.py:48-56 | 001-SPEC-14、001-SPEC-11 | コード | 未解決 |
| 001-R-11 | minor | F-07 のテストのうち `test_ac_02_02_404_h1_text_is_full_not_truncated`（test_pages.py）と `test_ac_02_02_header_size_unchanged` は、修正前の app.css・テンプレートでも通る回帰ガードで、「2 行に折れる」不具合そのものは再現しない（h1 の DOM 文字列は元から全文）。不具合を再現するのは `header_title_is_one_line_with_ellipsis`・`logout_never_wraps_or_shrinks`・`gap_is_space_3` の CSS 静的検査で、修正前は宣言がないので red になる（red コミット 6fdad05 の対象）。折り返しの実測は VC-22 の人の確認に依存する。ガードとしては妥当。なお静的検査は mock の宣言と同じ文字列が app.css にあることを確かめるだけで、`.app-header .btn-text` が `@media (min-width: 768px)` 側で `display: none` になる点（PC）との整合は見ていない | tests/test_pages.py:247-249、tests/test_design_static.py:226-261 | 001-UX-12、001-VC-22 | コード | 解決済み |
<!-- /EDIT:findings -->

## 3. 人が確認する項目への切り替え
requirements.md で「自動テスト」になっている AC のうち、テストでは確かめられないと分かったものを、ここに書くと受け入れで人が確認する項目になります（requirements.md は凍結されているため、ここで切り替えます）。
<!-- EDIT:manual -->
| AC | 理由 |
| --- | --- |
<!-- /EDIT:manual -->

## 4. 決定ログ
<!-- EDIT:decision-log -->
| 日付 | 決定 | 理由・却下した案 | 決定者 |
| --- | --- | --- | --- |
| 2026-11-17 | 初回レビュー。blocker なし、major 2件・minor 6件。機械チェックは問題 0・警告 0 | 機械チェックは通り、AC・SPEC の主要な振る舞いは満たされているため。戻り先は人が決める | AI（レビュー） |
| 2026-11-17 | R-01: decisions.md の決定どおり、DB パス・.env の基準をリポジトリ直下にする（実装で直す） | 取り下げて README に書くだけの案は、起動場所で DB が分かれる事故を防げないため却下 | 人 |
| 2026-11-17 | R-02: design §7 の VC-04・VC-10〜13・VC-21 は mock.html での確認に読み替える（実装の確認から外す。amend で記録） | 確認用の画面を足す案は 001 の範囲を超えるため、後続機能で画面ができる前提で却下 | 人 |
| 2026-11-17 | R-03: spec にない2つの文言を追認（amend で記録）し、1024 文字超は hash-password で拒否するよう直す | 文言を簡素化する案は、利用者への説明が減るため却下 | 人 |
| 2026-11-17 | R-04・05・07 は修正タスクで直す。R-06・08 は記録のみ | R-06 は break_at が互換性のある追加、R-08 は元の red が失敗済みのため | 人 |
| 2026-11-17 | 2回目レビュー。R-01・03・04・05・07(a)(b) をコード・テストで確認し解決済み。R-02・06・08・07(c) は記録のみとして解決済み扱い。新規 minor 2件（R-09、R-10）。blocker・major なし | 修正タスク F-01〜F-06 の差分とテストを実物で確認したため | AI（レビュー） |
| 2026-11-17 | 3回目レビュー（F-07）。app.css は mock.html の .app-header 関連と一致、gap は --space-3(12px)、56px/22px/48px 不変を確認。R-11（minor・記録のみ）を追加。R-09 は再発として未解決のまま履歴への影響を追記。R-10 は未解決・記録のみ。blocker・major なし。VC-22 の実画面は判定せず人の確認に回す | テストと CSS を実物で確認したため | AI（レビュー） |
<!-- /EDIT:decision-log -->
