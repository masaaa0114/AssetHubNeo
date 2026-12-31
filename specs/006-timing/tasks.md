# tasks：006-timing

> 1つのタスクは、1回の TDD（red → green → refactor）で終わる大きさにします。
> すべての AC と SPEC が、どれかのタスクの「対象AC」「対象SPEC」に入るようにします。

## 1. タスク
<!-- EDIT:tasks -->
| ID | やること | 対象AC | 対象SPEC | テストのファイル | 先に終わらせるタスク |
| --- | --- | --- | --- | --- | --- |
| 006-T-01 | 株価の保存（`db.py`、`store.py`）。`price` に足りない列を `connect` だけが1つの取引で足す（版は1のまま。途中で止めても元のまま）。`PriceRow` に始値・高値・安値と調整後の値を足し、`save_prices` で状態と理由と一緒に保存する。値がない項目は「データ不足」、応答にない古い日は変えない。初めて入る値は変更の履歴に残さず、入った後の変化は残す。`load_bars` は列がなければ None。列がない保存データで `evaluate` と `judge run` の結果が今と同じ。財務と材料の値は変わらない | 006-AC-01-02、006-AC-01-03 | 006-SPEC-01 | tests/test_timing_fetch.py、tests/test_store.py | なし |
| 006-T-02 | 株価の応答の読み取りと `data fetch`（`jquants.py`）。`O` `H` `L` `AdjO` `AdjH` `AdjL` を読み、8つの値が取得元と取得日時と一緒に保存される。`tests/builders.py` の架空の株価に項目を足す | 006-AC-01-01、006-AC-01-02、006-AC-01-03 | 006-SPEC-01 | tests/test_timing_fetch.py、tests/test_jquants.py、tests/test_cli_fetch.py、tests/builders.py | 006-T-01 |
| 006-T-03 | 決算と予想の応答の読み取り（`jquants.fetch_statements`、`StatementRow`、`OutOfPlanError`）。plan §1.2 の項目。値がない項目は None、続きのページ、指定した会社の行だけ。契約外の理由の文字は今と同じ。数は文字の10進数で読み、空の文字は None、数にならない文字は応答の形の誤り（株価の読み方は変えない） | 006-AC-02-01 | 006-SPEC-02 | tests/test_jquants.py、tests/builders.py | 006-T-02 |
| 006-T-04 | 信用残高の応答の読み取り（`jquants.fetch_margins`、`MarginRow`）。時点、公表日、制度信用の買い残と売り残。日次と週末の時点が混ざる応答。一般信用を含む値は使わない | 006-AC-03-01 | 006-SPEC-03 | tests/test_jquants.py、tests/builders.py | 006-T-03 |
| 006-T-05 | 決算と予想、信用残高、取得の状態の保存と読み出し（`disclosure_store.py`）。3つの表を、なければ作る。同じ公表は1件、訂正の公表は別の1件。1社の保存は1つの取引。表がなければ空を返す。年次の財務の表に書かない | 006-AC-02-01、006-AC-02-02、006-AC-03-01 | 006-SPEC-02、006-SPEC-03 | tests/test_timing_fetch.py | 006-T-03、006-T-04 |
| 006-T-06 | `data fetch` に決算と予想、信用残高を足す（`data/service.py`）。EDINET、株価、決算と予想、信用残高を独立に進める。契約外は失敗にせず状態を残し、前に取れた残高を消さず、同じ実行の残りの会社ではその口を呼ばない。ほかの失敗は会社の失敗にして次へ進む。生ファイルの保存 | 006-AC-02-01、006-AC-02-02、006-AC-03-01、006-AC-03-02、006-AC-04-01、006-AC-04-02 | 006-SPEC-02、006-SPEC-03、006-SPEC-04 | tests/test_timing_fetch.py、tests/test_cli_fetch.py | 006-T-05 |
| 006-T-07 | `data fetch` の結果ファイル（`data/result.py`）。会社ごとに、業績と予想の件数、信用残高の最新の時点、契約外の有無、「取得元がない」を出す。契約外だけなら終了コード0。偽の鍵が画面・結果・ログに出ない | 006-AC-03-02、006-AC-04-01、006-AC-04-02 | 006-SPEC-03、006-SPEC-04 | tests/test_timing_fetch.py、tests/test_cli_fetch.py | 006-T-06 |
| 006-T-08 | 数値のルールの読み取り（`timing/__init__.py`（空）、`timing/rules.py`、`evaluate/rules.py`）。`context/rules-params.yaml` に spec §3 の7項目を足し、版を3にする（今ある値は変えない）。spec の検証、`未定`、読めない、知らない項目を分ける。共通の項目が読めないときは、それを使うルールの番号で出す。`evaluate` は「未対応」に出さず、結果は版と全文のほか同じ | 006-AC-27-02、006-AC-28-01 | 006-SPEC-22、006-SPEC-23 | tests/test_timing_rules.py、tests/test_evaluate_rules.py | なし |
| 006-T-09 | 文のルールの読み取り（`timing/rules.py` の `text`）。`context/rules-sho.md` の版と、番号ごとの行の文。行がなければ「ルールを読み取れない（ファイル名、番号）」とし、その条件を止める | 006-AC-27-02 | 006-SPEC-19、006-SPEC-22 | tests/test_timing_rules.py | 006-T-08 |
| 006-T-10 | 株価の列（`timing/bars.py`、`tests/timing_builders.py`）。調整前の値と、その日より後の係数の積で判定日の単位にそろえる。分割2回、係数がない日、売買がない日、一部だけ値がない日。終値がある最も新しい日を判定日にし、後の日を除く。「株価が古い」の判定（7日はなし、8日はあり） | 006-AC-07-01、006-AC-07-02、006-AC-07-03、006-AC-08-07 | 006-SPEC-07、006-SPEC-08 | tests/test_timing_indicators.py、tests/timing_builders.py | 006-T-01、006-T-08 |
| 006-T-11 | 指標の前半（`timing/indicators.py`）。平均線、ボリンジャーバンド、RSI、MACD を日と同じ長さの列で出す。手で計算した答えと比べる。日数が足りない日は None と、要る日数とある日数 | 006-AC-08-01 | 006-SPEC-08 | tests/test_timing_indicators.py、tests/timing_builders.py | 006-T-10 |
| 006-T-12 | 指標の後半（`timing/indicators.py`）。一目の雲（25日前の先行スパン）、パラボリック、終値と RSI の山（後の5日がそろうまで山としない）。雲が「データ不足」でも平均線は出る | 006-AC-08-01、006-AC-16-02 | 006-SPEC-08 | tests/test_timing_indicators.py、tests/timing_builders.py | 006-T-11 |
| 006-T-13 | 需給の条件 S-302（`timing/conditions.py`、`Finding`）。倍率（売り残0は「計算できない」、判定日より後の時点を使わない、契約外は「データ不足（契約外）」）、高値から半年（同じ高値は新しい日、月末の扱い、1年分なければ「データ不足」）、貸株（取得元がない） | 006-AC-08-05、006-AC-08-06、006-AC-12-04、006-AC-13-02 | 006-SPEC-09 | tests/test_timing_conditions.py、tests/timing_builders.py | 006-T-05、006-T-10 |
| 006-T-14 | 急落と見送りの条件 S-401、S-402、S-403、S-405（`timing/conditions.py`）。状態、値、日付を返す。境界の日と割合。「データ不足」を「当てはまらない」にしない | 006-AC-08-02、006-AC-08-03、006-AC-08-04 | 006-SPEC-09 | tests/test_timing_conditions.py、tests/timing_builders.py | 006-T-11、006-T-13 |
| 006-T-15 | ダイバージェンス S-404 とトレンド終了のサイン S-503 ①〜③（`timing/conditions.py`）。S-404 は今下回っているか、S-503 ①は初めて下回って5日以内かを見る | 006-AC-17-01、006-AC-17-02、006-AC-17-03 | 006-SPEC-09、006-SPEC-14 | tests/test_timing_conditions.py、tests/timing_builders.py | 006-T-12、006-T-14 |
| 006-T-16 | 買い場の条件 S-406 と S-407（`timing/conditions.py`）。S-406 の①〜④、S-407 の抜けた日の差と直近5日、判定日も続いていること、バンド幅の数字 | 006-AC-08-09、006-AC-08-10、006-AC-08-11、006-AC-28-01 | 006-SPEC-09、006-SPEC-23 | tests/test_timing_conditions.py、tests/timing_builders.py | 006-T-14、006-T-15 |
| 006-T-17 | 区分（`conditions.judgeAll`、`timing/verdict.py`）。spec §3「区分の決め方」の7行の順。理由の番号と値、足りない条件、需給を確かめられない理由 | 006-AC-09-01、006-AC-09-02、006-AC-09-03、006-AC-09-04、006-AC-09-05、006-AC-09-06、006-AC-10-01、006-AC-10-02、006-AC-11-01、006-AC-11-02、006-AC-11-03、006-AC-12-01、006-AC-12-02、006-AC-12-03、006-AC-13-01、006-AC-13-03、006-AC-28-01、006-AC-28-02 | 006-SPEC-10、006-SPEC-11、006-SPEC-23 | tests/test_timing_verdict.py、tests/timing_builders.py | 006-T-16 |
| 006-T-18 | 買い方と利確の目安（`timing/guides.py`）。3つの価格と価格の区分は `evaluate` と同じ値と理由。25日線、雲、+2σ〜+4σ、直近1年の高値を、終値との差と一緒に低い順に並べ、「すでに超えている」を付ける | 006-AC-15-01、006-AC-15-02、006-AC-16-01、006-AC-16-02、006-AC-16-03 | 006-SPEC-12、006-SPEC-13 | tests/test_timing_guides.py、tests/timing_builders.py | 006-T-09、006-T-12 |
| 006-T-19 | 撤退の目安と S-004（`timing/guides.py`、`Position`）。短期の撤退ラインと根拠のライン、長期は価格なし、指定が足りない理由、割合が「未定」か読めないとき。7月1日〜12月31日だけ S-004 の文 | 006-AC-18-01、006-AC-18-02、006-AC-18-03、006-AC-19-01、006-AC-19-02、006-AC-20-01、006-AC-20-02、006-AC-21-01、006-AC-21-02、006-AC-21-03、006-AC-24-01、006-AC-24-02、006-AC-24-03 | 006-SPEC-15、006-SPEC-16、006-SPEC-17、006-SPEC-19 | tests/test_timing_guides.py | 006-T-18 |
| 006-T-20 | 四半期の業績（`timing/earnings.py`）。新しい12個、3か月分と累計、前の年との差、訂正は新しい公表、抜けた四半期と会計基準・連結の違いは「データ不足」、IFRS の経常利益は「該当なし」。`DocType` に `FinancialStatements` を含む公表だけを使い、期間の種類が「FY」の予想の修正を通期の決算と数えない | 006-AC-25-01、006-AC-25-02、006-AC-25-03 | 006-SPEC-20 | tests/test_timing_earnings.py | 006-T-05 |
| 006-T-21 | 会社の予想の履歴（`timing/earnings.py`）。直近3年を決算期ごとに公表日の順。変わった項目の前と後と差、「予想なし」「予想なしに変わった」。業績予想の修正を使い、配当予想の修正は使わない（空の欄を取り下げとしない）。本決算の公表は来期の予想を使う | 006-AC-26-01、006-AC-26-02 | 006-SPEC-21 | tests/test_timing_earnings.py | 006-T-20 |
| 006-T-22 | 命令の入口（`timing/cli.py`、`timing/service.py` の `Deps`、`__main__.py`）。`--buy`、`--term`、`--line` の読み取りと、spec の全部の書き方の誤り。誤りは終了コード2で、フォルダもログも作らない | 006-AC-05-02、006-AC-22-01、006-AC-22-02、006-AC-22-03 | 006-SPEC-05 | tests/test_timing_run.py | 006-T-19 |
| 006-T-23 | 判定の流れ（`service.runTiming`。書き込みはまだしない）。指定の順、同じコードは1回、読み取り専用、通信0回、`.env` を読まない。一覧にない・終値がない・高値と安値がない会社は `data fetch` を案内して次へ。財務がない会社も区分は出す。1社の思わぬ失敗で止まらない | 006-AC-05-01、006-AC-05-03、006-AC-06-01、006-AC-06-02、006-AC-13-02 | 006-SPEC-06 | tests/test_timing_run.py、tests/timing_builders.py | 006-T-17、006-T-19、006-T-21、006-T-22 |
| 006-T-24 | 会社の文書（`timing/company_report.py`）。spec §3 の見出し、章1〜6、付記、表示の桁。質と価格を見ていないという断り。足した点数は出さない。買値の単位の断り | 006-AC-07-01、006-AC-07-02、006-AC-07-03、006-AC-14-01、006-AC-23-01 | 006-SPEC-07、006-SPEC-11、006-SPEC-12、006-SPEC-13、006-SPEC-14、006-SPEC-15、006-SPEC-16、006-SPEC-17、006-SPEC-18、006-SPEC-20、006-SPEC-21 | tests/test_timing_run.py | 006-T-23 |
| 006-T-25 | 一覧の文書（`timing/summary_report.py`）。S-004、会社の表、失敗と理由、ルールの問題と版、使った数値の全部 | 006-AC-07-01、006-AC-07-02、006-AC-24-01 | 006-SPEC-07、006-SPEC-19、006-SPEC-24 | tests/test_timing_run.py | 006-T-24 |
| 006-T-26 | 結果のフォルダと画面（`timing/service.py`、`cli.py`）。`data/timing/` に一時フォルダから書く。前の結果と `judge` のファイルを変えない。標準出力と終了コード0・1。長期線を200日に書き換えると200日で計算する。買値を保存データと次の結果に残さない。判定日より後の株価を足しても同じ結果。`timing/` に `float(` と小数の直書きがない | 006-AC-05-01、006-AC-05-03、006-AC-14-02、006-AC-23-01、006-AC-23-02、006-AC-27-01、006-AC-29-01 | 006-SPEC-06、006-SPEC-18、006-SPEC-22、006-SPEC-24 | tests/test_timing_run.py | 006-T-25 |
| 006-T-27 | ログ、中断、仕上げ（`timing/service.py`、`cli.py`、`README.md`）。始め・終わり・会社の失敗、90日で削除、書けなくても続ける、買値をログに書かない。中断で書きかけを残さず「中断しました」と終了コード1。偽の鍵で全部の命令を実行して出ないこと。README に、先に保存データをコピーすること、命令、区分の意味、契約外、数値の直し方を書く | 006-AC-29-02 | 006-SPEC-24、006-SPEC-25 | tests/test_timing_run.py | 006-T-26 |
| 006-T-28 | 会社の予想の履歴に、半期の予想を足す（`jquants.py`、`disclosure_store.py`、`timing/earnings.py`）。応答の8項目を読み、今ある `statement` の表には列を足す。足す前の保存データも読める。通期とは別の表にし、第2四半期の決算より後の公表は入れない | 006-AC-26-03、006-AC-26-04 | 006-SPEC-02、006-SPEC-21 | tests/test_timing_earnings.py、tests/test_timing_fetch.py、tests/test_timing_run.py、tests/builders.py | 006-T-21、006-T-24 |
<!-- /EDIT:tasks -->

## 2. 並べ方の理由
<!-- EDIT:order -->
番号の順（T-01 から T-28）に1つずつ実装できる。**始める前に、人が H-0（本物の応答の確認）を行い、違いがあれば plan と spec を直す。**

| まとまり | タスク | 終わるとできること |
| --- | --- | --- |
| 取得 | T-01〜T-07 | `data fetch` が、四本値、決算と予想、信用残高を取る |
| ルール | T-08、T-09 | 数値と文を読める |
| 指標と条件 | T-10〜T-16 | S-302、S-401〜S-407、S-503 を判定できる |
| 区分と目安 | T-17〜T-21 | 区分、買い方・利確・撤退の目安、業績と予想の表の中身ができる |
| 命令と仕上げ | T-22〜T-27 | `timing` が動き、結果、ログ、README がそろう |

- 取得を先にするのは、本物の応答との違いを早く見つけるため。T-07 が終わった時点で、人が H-1（保存データのコピー）と H-2（8035 の四本値の見比べ）を行える。
- 同じファイルを変えるタスクは、番号の順に進める。
- テストのファイルは plan のものだけを使う。`bars.py` のテストは `test_timing_indicators.py` に置く。
- plan §4.1 の「受け入れ条件のほかに確かめること」と NFR は、その振る舞いを作るタスクに入れた。
- テストの名前には対象の AC の ID を入れる。AC に出ない境目は `test_006_SPEC_…` とする。
- 同じ AC を複数のタスクに書いたものは、前のタスクが計算や読み取り、後のタスクが文書や命令を確かめる。
- 人の確認（006-AC-01-04、006-AC-08-08、006-AC-14-03）は自動テストを作らず、受け入れで行う（plan §4.2 の H-2〜H-4）。
- 画面はないので、見た目のタスクはない。
<!-- /EDIT:order -->

## 3. 未決事項
<!-- EDIT:open-questions -->
| ID | 論点 | 選択肢 | AIの推奨案と理由 | 決める人 | 状態 |
| --- | --- | --- | --- | --- | --- |
| なし | | | | | |
<!-- /EDIT:open-questions -->

## 4. 決定ログ
<!-- EDIT:decision-log -->
| 日付 | 決定 | 理由・却下した案 | 決定者 |
| --- | --- | --- | --- |
| 2026-12-30 | 取得、ルール、指標と条件、区分と目安、命令の順に並べる | 本物の応答との違いを早く見つける。却下：判定から先に作る | AI |
| 2026-12-30 | `rules-sho.md` に条件の行がないときも、その条件を止める | 006-AC-27-02 は「S-402 の行を消す」とだけ書いている。根拠の文を出せない区分を作らない。却下：文だけを空にして判定を続ける | AI |
| 2026-12-30 | 共通の項目（`band_walk` など）が読めないときは、使うルールの番号を並べて出す | YAML に S-402 という項目はなく、項目の名前だけではどの条件が止まったか分からない | AI |
| 2026-12-30 | タスク分けを承認 | 会話で「タスク分けを承認する」と回答。上の「条件を止める」「番号を並べて出す」を含む | 人 |
<!-- /EDIT:decision-log -->
