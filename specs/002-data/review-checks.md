<!-- ai-dev が機械チェックの結果から自動で作るファイルです。編集しないでください。 -->
# 機械チェック：002-data

確かめた時点のコミット: 8e6ec35497c0d5002dc98008b6a9beb9b3b5f846

## 結果
- テスト全体: 通る
- lint: 通る
- カバレッジ: 99.56% （基準 80%）

## 問題（承認を止めるもの）
なし

## 警告（人が判断するもの）
- 未解決の指摘（blocker 以外）: 002-R-01・002-R-07・002-R-09・002-R-10
- TDD の例外を使ったタスクがあります（002-F-12・002-T-01・002-T-15・002-T-16・002-T-24・002-T-25・002-T-27・002-T-30・002-T-32・002-T-34・002-T-35・002-T-36・002-T-37）。テストが弱められていないかを確かめてください（下の「TDD の例外の記録」）。

## AC とテストの対応

| AC | 確認方法 | テストのファイル |
| --- | --- | --- |
| 002-AC-01-01 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_store.py |
| 002-AC-01-02 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-01-03 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_store.py |
| 002-AC-02-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-02-02 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-02-03 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-03-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-03-02 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-04-01 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_xbrl_extract.py |
| 002-AC-04-02 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_documents.py |
| 002-AC-04-03 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-04-04 | 人が確認 | — |
| 002-AC-04-05 | 自動テスト | tests/test_xbrl_extract.py |
| 002-AC-04-06 | 自動テスト | tests/test_xbrl_extract.py |
| 002-AC-05-01 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_store.py |
| 002-AC-05-02 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_store.py |
| 002-AC-06-01 | 自動テスト | tests/test_derive.py |
| 002-AC-06-02 | 自動テスト | tests/test_derive.py |
| 002-AC-06-03 | 自動テスト | tests/test_derive.py |
| 002-AC-06-04 | 自動テスト | tests/test_derive.py |
| 002-AC-06-05 | 自動テスト | tests/test_derive.py |
| 002-AC-06-06 | 自動テスト | tests/test_derive.py |
| 002-AC-06-07 | 自動テスト | tests/test_derive.py |
| 002-AC-07-04 | 自動テスト | tests/test_derive.py |
| 002-AC-07-05 | 自動テスト | tests/test_derive.py |
| 002-AC-07-01 | 自動テスト | tests/test_derive.py |
| 002-AC-07-02 | 自動テスト | tests/test_derive.py |
| 002-AC-07-03 | 自動テスト | tests/test_derive.py |
| 002-AC-08-01 | 自動テスト | tests/test_store.py |
| 002-AC-08-02 | 自動テスト | tests/test_derive.py<br>tests/test_xbrl_extract.py |
| 002-AC-09-01 | 自動テスト | tests/test_store.py |
| 002-AC-09-02 | 自動テスト | tests/test_store.py |
| 002-AC-09-03 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_derive.py<br>tests/test_documents.py<br>tests/test_store.py |
| 002-AC-09-04 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-10-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-10-02 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-10-03 | 自動テスト | tests/test_store.py |
| 002-AC-10-04 | 自動テスト | tests/test_store.py |
| 002-AC-11-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-11-02 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_documents.py |
| 002-AC-11-03 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-12-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-12-02 | 自動テスト | tests/test_raw_files.py |
| 002-AC-12-03 | 自動テスト | tests/test_raw_files.py |
| 002-AC-13-01 | 自動テスト | tests/test_http.py<br>tests/test_naming.py |
| 002-AC-13-02 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_edinet.py<br>tests/test_http.py |
| 002-AC-13-03 | 自動テスト | tests/test_http.py |
| 002-AC-14-01 | 自動テスト | tests/test_secrets.py |
| 002-AC-14-02 | 自動テスト | tests/test_http.py<br>tests/test_logs.py<br>tests/test_secrets.py |
| 002-AC-14-03 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_secrets.py |
| 002-AC-15-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-15-02 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-15-03 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-16-01 | 人が確認 | — |
| 002-AC-16-02 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_jquants.py |
| 002-AC-17-01 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_store.py |
| 002-AC-17-02 | 自動テスト | tests/test_store.py |
| 002-AC-18-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-18-02 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-19-01 | 自動テスト | tests/test_derive.py<br>tests/test_xbrl_extract.py |
| 002-AC-19-02 | 自動テスト | tests/test_derive.py |
| 002-AC-20-01 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_documents.py |
| 002-AC-20-02 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-19-03 | 自動テスト | tests/test_derive.py<br>tests/test_xbrl_extract.py |
| 002-AC-21-01 | 自動テスト | tests/test_derive.py |
| 002-AC-21-02 | 自動テスト | tests/test_derive.py |
| 002-AC-21-03 | 自動テスト | tests/test_derive.py |
| 002-AC-22-01 | 自動テスト | tests/test_derive.py<br>tests/test_xbrl_extract.py |
| 002-AC-22-02 | 自動テスト | tests/test_derive.py<br>tests/test_xbrl_extract.py |
| 002-AC-22-03 | 自動テスト | tests/test_derive.py<br>tests/test_xbrl_extract.py |
| 002-AC-22-04 | 自動テスト | tests/test_derive.py |
| 002-AC-23-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-23-02 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-24-01 | 自動テスト | tests/test_cli_fetch.py |
| 002-AC-24-02 | 自動テスト | tests/test_cli_fetch.py |

## TDD の例外の記録（レビューで確かめる）

back・reset-base・red の免除を使ったタスクです。テストが弱められていないか（何でも通る形になっていないか）を、差分で確かめてください。

| タスク | したこと | 理由 | ファイル | 日時 |
| --- | --- | --- | --- | --- |
| 002-F-12 | red を免除した（--waive） | 002-R-02 の違反は 002-F-07 で修正済みで、今の assethub/ に違反がないため、再発防止のテストは最初から通る。検出できることは、わざと違反を入れた16通りの入力のテストと、F-07 前の http.py（200d2df）で引数 rate_limited が検出されることで確かめた | tests/test_naming.py | 2026-12-23T00:16 |
| 002-T-01 | red に戻した（back） | red で lint を通すための ruff の noqa が、assethub を作った後は不要になり RUF100 で lint が落ちる。コメント2行と noqa を外すだけで、テストの中身は変えない | — | 2026-12-22T04:14 |
| 002-T-01 | back のあと、最初から通るテストで red を記録した | — | tests/test_secrets.py | 2026-12-22T04:14 |
| 002-T-15 | red に戻した（back） | テストの期待値の誤り。失敗の前に引いた12月20日は翌々日に引いたので見終わった日であり、次の実行は失敗した12月21日から始まる | — | 2026-12-22T05:02 |
| 002-T-15 | back のあと、最初から通るテストで red を記録した | — | tests/test_documents.py | 2026-12-22T05:02 |
| 002-T-16 | red に戻した（back） | 保存済みの年度の出どころが、いま選ぶ EDINET コードと違う提出者の書類のときに KeyError になる場合のテストを足す | — | 2026-12-22T05:04 |
| 002-T-16 | red に戻した（back） | 足したテストの訂正が提出の最も新しい書類になり、EDINET コードが前の提出者になってしまうので、訂正の証券コードを空にする | — | 2026-12-22T05:05 |
| 002-T-24 | red に戻した（back） | 社債の行を固定負債の内訳に入れたのに合計に含めていない固定データの誤り | — | 2026-12-22T12:18 |
| 002-T-24 | back のあと、最初から通るテストで red を記録した | — | tests/test_derive.py | 2026-12-22T12:18 |
| 002-T-25 | red に戻した（back） | 足す行のテストは区分の合計が合わないため、実装なしで通っていた。まとめた行を内訳にして合計が合う形に直す | — | 2026-12-22T13:39 |
| 002-T-27 | red に戻した（back） | 劣後債の期中償還のテストで、社債の残高が0になる前提が誤り（足す行2本だけでは残高を確かめられない）。区分の合計で0を確かめる行にする | — | 2026-12-22T13:58 |
| 002-T-27 | back のあと、最初から通るテストで red を記録した | — | tests/test_derive.py | 2026-12-22T13:58 |
| 002-T-30 | red に戻した（back） | テストの期待値の誤り。置き換えた net_sales の取得日時は、訂正を読んだ2回目の 12-23 が正しい（12-22 は1回目の日時） | — | 2026-12-22T14:08 |
| 002-T-30 | back のあと、最初から通るテストで red を記録した | — | tests/test_store.py | 2026-12-22T14:08 |
| 002-T-32 | red に戻した（back） | 002-AC-03-01 と 002-AC-17-01 のテストが、財務を取らなくても通る弱い書き方だった。保存された年度があることを確かめる | — | 2026-12-22T14:14 |
| 002-T-34 | red に戻した（back） | AC-24-01 のテストが EDINET の鍵のない部品を使っていた。鍵がないと足りない設定が画面に出る（SPEC-27）ので、鍵ありの部品にする | — | 2026-12-22T14:23 |
| 002-T-34 | back のあと、最初から通るテストで red を記録した | — | tests/test_cli_fetch.py<br>tests/test_secrets.py | 2026-12-22T14:24 |
| 002-T-35 | red を免除した（--waive） | このタスクの振る舞い（取得済みは取らない、生ファイルを読む、使う年度がすべて保存できた書類だけ取得済み、当日分の引き直し、90日の削除）は先のタスクで実装済みのため、追加した通しのテストは最初から通る。作業用コピーで製品コードを壊すと、該当のテストが失敗することは確認した（002-AC-11-01 を除く） | tests/test_cli_fetch.py | 2026-12-22T23:08 |
| 002-T-36 | red に戻した（back） | 10年度より古くなった保存済みの年度に新しい訂正が出る場合（plan §1.4 の後でもつながる訂正）のテストが抜けていた | — | 2026-12-22T23:16 |
| 002-T-37 | red に戻した（back） | 10年超のテストで、比較元を提出日の書き換え前に読んでいた（行の submitted_at は書類の索引から引くので一致しない）。書き換え後に読むよう直す | — | 2026-12-22T23:29 |
| 002-T-37 | back のあと、最初から通るテストで red を記録した | — | tests/test_cli_fetch.py | 2026-12-22T23:29 |
