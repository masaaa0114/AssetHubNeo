<!-- ai-dev が機械チェックの結果から自動で作るファイルです。編集しないでください。 -->
# 機械チェック：004-evaluate

確かめた時点のコミット: 38733c4229209198a92bba39e35baadabaa22a0a

## 結果
- テスト全体: 通る
- lint: 通る
- カバレッジ: 99.67% （基準 80%）

## 問題（承認を止めるもの）
- 未解決の blocker: 004-R-01 固定負債のまとめた行が社債を含み、流動負債の社債が別の行（1年内償還予定の社債）の年度は、流動の社債が有利子負債に足されない。`uncoveredParts` は社債を「まとめた行に含まれる」として飛ばし、`noncurrentBondParts` は固定の側しか足さないため。再現：流動「借入金」100（短期借入金と1年内返済分）、流動「社債」50、固定「社債及び借入金」300、リース0 の行で `totalDebt` は 400（正しくは 450）。BS-1、返済年数、3つの価格が、借金を少なく（価格を高く）出す。004-REQ-25「別の行がある借入の科目は足す」に合わない。spec §3 の「まとめた行に含まれない科目」は科目の単位で書かれていて、この形を区別していない。保存データの9社には該当がない。防ぐ仕組み：`tests/test_evaluate_saved.py` に、社債とリースについて「流動だけ別の行」「固定だけ別の行」「両方まとめた行」の組合せを並べた表のテストを足し、合計が貸借対照表の行の合計と一致することを確かめる

## 警告（人が判断するもの）
- 未解決の指摘（blocker 以外）: 004-R-02・004-R-03・004-R-04・004-R-05
- TDD の例外を使ったタスクがあります（004-F-02・004-T-14・004-T-17・004-T-18・004-T-28・004-T-29・004-T-32）。テストが弱められていないかを確かめてください（下の「TDD の例外の記録」）。

## AC とテストの対応

| AC | 確認方法 | テストのファイル |
| --- | --- | --- |
| 004-AC-01-01 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-01-02 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-01-03 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-02-01 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-02-02 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-02-03 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-03-01 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-03-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-03-03 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-04-01 | 自動テスト | tests/test_evaluate_judging.py<br>tests/test_evaluate_rules.py |
| 004-AC-04-02 | 自動テスト | tests/test_evaluate_rules.py<br>tests/test_evaluate_valuation.py |
| 004-AC-04-03 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_rules.py |
| 004-AC-04-04 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_rules.py |
| 004-AC-05-01 | 自動テスト | tests/test_evaluate_judging.py<br>tests/test_evaluate_rules.py |
| 004-AC-05-02 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_rules.py |
| 004-AC-06-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-06-02 | 自動テスト | tests/test_evaluate_indicators.py<br>tests/test_evaluate_judging.py |
| 004-AC-06-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-07-01 | 自動テスト | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py |
| 004-AC-07-02 | 自動テスト | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py |
| 004-AC-07-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-07-04 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-08-01 | 自動テスト | tests/test_evaluate_judging.py<br>tests/test_evaluate_valuation.py |
| 004-AC-08-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-08-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-09-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-09-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-09-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-10-01 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-10-02 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-10-03 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-11-01 | 自動テスト | tests/test_evaluate_saved.py |
| 004-AC-11-02 | 自動テスト | tests/test_evaluate_saved.py |
| 004-AC-11-03 | 自動テスト | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py |
| 004-AC-12-01 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-12-02 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-12-03 | 人が確認 | — |
| 004-AC-13-01 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-13-02 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-13-03 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-14-01 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-14-02 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-14-03 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-15-01 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-15-02 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-15-03 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_comparison.py |
| 004-AC-16-01 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-16-02 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-17-01 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-17-02 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-17-03 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-18-01 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-18-02 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-19-01 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-19-02 | 自動テスト | tests/test_evaluate_rules.py |
| 004-AC-06-04 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-20-01 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-20-02 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-20-03 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-21-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-21-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-21-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-04 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-05 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-06 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-07 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-08 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-09 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-10 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-11 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-12 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-13 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-14 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-15 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-16 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-17 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-18 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-19 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-20 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-21 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-23-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-23-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-24-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-24-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-24-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-25-01 | 自動テスト | tests/test_evaluate_saved.py<br>tests/test_evaluate_valuation.py |
| 004-AC-25-02 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-25-03 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-26-01 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_valuation.py |
| 004-AC-26-02 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-26-03 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-27-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-27-02 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-27-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-28-01 | 自動テスト | tests/test_evaluate_indicators.py<br>tests/test_evaluate_judging.py |
| 004-AC-28-02 | 自動テスト | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py |
| 004-AC-29-01 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-29-02 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-29-03 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-29-04 | 自動テスト | tests/test_evaluate_rules.py<br>tests/test_evaluate_valuation.py |
| 004-AC-29-05 | 自動テスト | tests/test_evaluate_valuation.py |
| 004-AC-30-01 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-30-02 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-31-01 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-31-02 | 自動テスト | tests/test_evaluate_command.py |
| 004-AC-31-03 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_valuation.py |
| 004-AC-32-01 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_comparison.py |
| 004-AC-32-02 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_comparison.py |
| 004-AC-09-04 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-22 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-23 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-25 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-26 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-27 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-28 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-29 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-30 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-22-24 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-27-04 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-27-05 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-30-03 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-30-04 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-30-05 | 自動テスト | tests/test_evaluate_comparison.py |
| 004-AC-33-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-33-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-33-03 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-33-04 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-34-01 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-34-02 | 自動テスト | tests/test_evaluate_judging.py |
| 004-AC-34-03 | 自動テスト | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py |

## TDD の例外の記録（レビューで確かめる）

back・reset-base・red の免除を使ったタスクです。テストが弱められていないか（何でも通る形になっていないか）を、差分で確かめてください。

| タスク | したこと | 理由 | ファイル | 日時 |
| --- | --- | --- | --- | --- |
| 004-F-02 | red に戻した（back） | 日本基準の場合のテストで、リース負債の行に IFRS の要素名を使っていた（テストの誤り） | — | 2026-12-25T05:16 |
| 004-F-02 | back のあと、最初から通るテストで red を記録した | — | tests/test_evaluate_saved.py | 2026-12-25T05:17 |
| 004-T-14 | red に戻した（back） | テストのデータの誤り: eps を文字列で渡していて、保存で TypeError になる | — | 2026-12-25T05:49 |
| 004-T-17 | red に戻した（back） | テストの整形（ruff format の差分1か所）を直す | — | 2026-12-25T06:11 |
| 004-T-17 | red に戻した（back） | 既存の判定テスト3件（一覧の順、直近の推移、保存がない年度）が BS-13 の追加を見込んでいないので、期待値に BS-13 を入れる | — | 2026-12-25T06:13 |
| 004-T-17 | back のあと、最初から通るテストで red を記録した | — | tests/test_evaluate_judging.py | 2026-12-25T06:15 |
| 004-T-18 | red に戻した（back） | 既存テスト test_004_SPEC_07_years_that_are_not_saved_are_missing が、新しく足した CF-5・CF-6 を除外していないため（CF-5 は VALUES にない配当・自己株式の取得が保存年度でも欠け、CF-6 は10年で見る項目）。テストの修正漏れ | — | 2026-12-25T06:21 |
| 004-T-18 | back のあと、最初から通るテストで red を記録した | — | tests/test_evaluate_judging.py | 2026-12-25T06:22 |
| 004-T-28 | red に戻した（back） | テストの1行に整形の乱れ（= の後の空白）があるため直す | — | 2026-12-25T07:27 |
| 004-T-28 | red に戻した（back） | 同じ行の整形の乱れ（, の後の空白）が残ったため直す | — | 2026-12-25T07:27 |
| 004-T-29 | red に戻した（back） | テストの期待値の誤り: 直近の年の当期純利益がないと利益の伸びは9年で計算になり、価格の理由の欄に「9年で計算」の印も付く | — | 2026-12-25T07:37 |
| 004-T-29 | back のあと、最初から通るテストで red を記録した | — | tests/test_evaluate_command.py | 2026-12-25T07:38 |
| 004-T-32 | red に戻した（back） | SPEC-30 のテストの固定データでは比較の列にデータ不足が出ないので、付記Aに比較の列が現れない。投資CF を欠けさせる | — | 2026-12-25T07:59 |
