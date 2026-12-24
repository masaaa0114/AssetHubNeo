<!-- ai-dev が機械チェックの結果から自動で作るファイルです。編集しないでください。 -->
# 機械チェック：003-debt-zero

確かめた時点のコミット: eac9a78bd505aadc9c8f27a29323538efc7c1cf0

## 結果
- テスト全体: 通る
- lint: 通る
- カバレッジ: 99.66% （基準 80%）

## 問題（承認を止めるもの）
なし

## 警告（人が判断するもの）
- 未解決の指摘（blocker 以外）: 003-R-01・003-R-02
- TDD の例外を使ったタスクがあります（003-T-04・003-T-05・003-T-09・003-T-11・003-T-16）。テストが弱められていないかを確かめてください（下の「TDD の例外の記録」）。

## AC とテストの対応

| AC | 確認方法 | テストのファイル |
| --- | --- | --- |
| 003-AC-01-01 | 自動テスト | tests/test_debt_items.py |
| 003-AC-01-02 | 自動テスト | tests/test_debt_items.py<br>tests/test_debt_schedule.py<br>tests/test_xbrl_extract.py |
| 003-AC-01-03 | 自動テスト | tests/test_debt_items.py<br>tests/test_debt_schedule.py |
| 003-AC-02-01 | 自動テスト | tests/test_debt_items.py |
| 003-AC-02-02 | 自動テスト | tests/test_debt_items.py |
| 003-AC-02-03 | 自動テスト | tests/test_debt_items.py |
| 003-AC-03-01 | 自動テスト | tests/test_debt_items.py |
| 003-AC-03-02 | 自動テスト | tests/test_debt_items.py |
| 003-AC-03-03 | 自動テスト | tests/test_debt_items.py |
| 003-AC-03-04 | 自動テスト | tests/test_debt_items.py<br>tests/test_debt_schedule.py |
| 003-AC-04-01 | 自動テスト | tests/test_debt_items.py |
| 003-AC-03-05 | 自動テスト | tests/test_debt_items.py |
| 003-AC-04-02 | 自動テスト | tests/test_debt_items.py<br>tests/test_derive.py |
| 003-AC-04-03 | 自動テスト | tests/test_debt_items.py |
| 003-AC-05-01 | 自動テスト | tests/test_debt_items.py |
| 003-AC-05-02 | 自動テスト | tests/test_debt_items.py |
| 003-AC-05-03 | 自動テスト | tests/test_debt_items.py |
| 003-AC-06-01 | 自動テスト | tests/test_debt_items.py |
| 003-AC-06-02 | 自動テスト | tests/test_debt_items.py<br>tests/test_xbrl_extract.py |
| 003-AC-06-04 | 自動テスト | tests/test_debt_items.py |
| 003-AC-06-05 | 自動テスト | tests/test_debt_items.py |
| 003-AC-06-03 | 自動テスト | tests/test_debt_items.py<br>tests/test_debt_schedule.py |
| 003-AC-07-01 | 自動テスト | tests/test_cli_fetch.py |
| 003-AC-07-02 | 自動テスト | tests/test_store.py |
| 003-AC-08-01 | 自動テスト | tests/test_debt_items.py<br>tests/test_derive.py<br>tests/test_xbrl_extract.py |
| 003-AC-08-02 | 自動テスト | tests/test_debt_items.py |
| 003-AC-09-01 | 自動テスト | tests/test_cli_fetch.py |
| 003-AC-09-02 | 自動テスト | tests/test_cli_fetch.py |
| 003-AC-09-03 | 自動テスト | tests/test_cli_fetch.py |
| 003-AC-10-01 | 自動テスト | tests/test_zero_guard.py |
| 003-AC-10-02 | 自動テスト | tests/test_zero_guard.py |
| 003-AC-10-03 | 自動テスト | tests/test_zero_guard.py |
| 003-AC-11-01 | 人が確認 | — |
| 003-AC-11-02 | 人が確認 | — |
| 003-AC-12-01 | 自動テスト | tests/test_naming.py |
| 003-AC-12-02 | 自動テスト | tests/test_naming.py |
| 003-AC-13-01 | 人が確認 | — |
| 003-AC-13-02 | 人が確認 | — |
| 003-AC-13-03 | 人が確認 | — |
| 003-AC-13-04 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_store.py |
| 003-AC-14-01 | 自動テスト | tests/test_debt_items.py |
| 003-AC-14-02 | 自動テスト | tests/test_debt_items.py |
| 003-AC-15-01 | 自動テスト | tests/test_debt_items.py |
| 003-AC-15-02 | 自動テスト | tests/test_debt_items.py |
| 003-AC-16-01 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_store.py |
| 003-AC-16-02 | 自動テスト | tests/test_cli_fetch.py<br>tests/test_store.py |
| 003-AC-16-03 | 人が確認 | — |

## TDD の例外の記録（レビューで確かめる）

back・reset-base・red の免除を使ったタスクです。テストが弱められていないか（何でも通る形になっていないか）を、差分で確かめてください。

| タスク | したこと | 理由 | ファイル | 日時 |
| --- | --- | --- | --- | --- |
| 003-T-04 | red に戻した（back） | test_derive の T-03 のテストが、明細表の金額を使わない結果と全項目一致を求めていて、003-SPEC-04 の新しい決まりと食い違う | — | 2026-12-24T02:32 |
| 003-T-04 | back のあと、最初から通るテストで red を記録した | — | tests/test_debt_items.py<br>tests/test_derive.py | 2026-12-24T02:33 |
| 003-T-05 | red に戻した（back） | T-03 のテスト(test_003_SPEC_01_does_not_take_a_balance_item_from_a_debt_schedule_line)が、明細表にない1年内返済予定の長期借入金とリース債務を002の結果のままと期待している。003-SPEC-07 では合計が合わないのでデータ不足になる。plan 2 のとおり期待値を直す | — | 2026-12-24T02:37 |
| 003-T-05 | back のあと、最初から通るテストで red を記録した | — | tests/test_debt_items.py<br>tests/test_derive.py | 2026-12-24T02:38 |
| 003-T-09 | red に戻した（back） | 下の階層のテストの固定データに、中間の小計 OtherCL の金額がなかった（実際の書類には小計の値がある） | — | 2026-12-24T05:58 |
| 003-T-09 | back のあと、最初から通るテストで red を記録した | — | tests/test_debt_items.py | 2026-12-24T05:58 |
| 003-T-11 | red に戻した（back） | テストの誤り。コマーシャル・ペーパー（IFRS）の A の語は plan §1.5 の表で借入・社債・コマーシャルで、リースを含まないのに、リースの行に当たる期待にしていた | — | 2026-12-24T06:07 |
| 003-T-11 | red に戻した（back） | テストの誤り。合計が合わない区分を作るはずが、金額が表示の単位（百万円）より小さく、端数の範囲で合ってしまう固定データだった。合計を億円の単位にする | — | 2026-12-24T06:09 |
| 003-T-11 | 製品コードの基準を取り直した（reset-base） | red に戻る前に残った lint の誤り（不要な noqa）を直した | assethub/data/derive.py | 2026-12-24T22:49 |
| 003-T-11 | back のあと、最初から通るテストで red を記録した | — | tests/test_zero_guard.py | 2026-12-24T22:51 |
| 003-T-16 | red に戻した（back） | このタスクは製品コードの変更がなく、直すのは命名規則のテスト4つの名前（番号の誤り。002-R-07）だけ。green ではテストを書き換えられないため red に戻って名前を直す。足したテストが名前を直す前に失敗することは直前の red で確認済み | — | 2026-12-24T23:13 |
| 003-T-16 | red に戻した（back） | 足した test_003_AC_12_02 の判定の誤り。名前に naming を含むかで命名規則のテストを選んでいたため、無関係なファイルの名前付けのテスト（002-SPEC-24）まで対象にしていた。naming_rule と naming_check に絞る | — | 2026-12-24T23:14 |
| 003-T-16 | back のあと、最初から通るテストで red を記録した | — | tests/test_naming.py | 2026-12-24T23:16 |
