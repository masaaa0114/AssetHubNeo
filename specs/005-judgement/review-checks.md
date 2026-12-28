<!-- ai-dev が機械チェックの結果から自動で作るファイルです。編集しないでください。 -->
# 機械チェック：005-judgement

確かめた時点のコミット: 24d4acb83d72a27db301f417d7f24a5a5206328c

## 結果
- テスト全体: 通る
- lint: 通る
- カバレッジ: 99.71% （基準 80%）

## 問題（承認を止めるもの）
なし

## 警告（人が判断するもの）
- 未解決の指摘（blocker 以外）: 005-R-01・005-R-02・005-R-03
- TDD の例外を使ったタスクがあります（005-F-06・005-T-06・005-T-14・005-T-20・005-T-22・005-T-24・005-T-29・005-T-31・005-T-32・005-T-33）。テストが弱められていないかを確かめてください（下の「TDD の例外の記録」）。

## AC とテストの対応

| AC | 確認方法 | テストのファイル |
| --- | --- | --- |
| 005-AC-01-01 | 自動テスト | tests/test_judge_sectors.py |
| 005-AC-01-02 | 自動テスト | tests/test_judge_sectors.py |
| 005-AC-01-03 | 自動テスト | tests/test_judge_sectors.py |
| 005-AC-02-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-02-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-03-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-03-02 | 自動テスト | tests/test_judge_sectors.py |
| 005-AC-03-03 | 自動テスト | tests/test_judge_run.py |
| 005-AC-04-01 | 自動テスト | tests/test_judge_fetching.py |
| 005-AC-04-02 | 自動テスト | tests/test_judge_extraction.py |
| 005-AC-04-03 | 自動テスト | tests/test_judge_fetching.py |
| 005-AC-04-04 | 自動テスト | tests/test_judge_fetching.py |
| 005-AC-04-05 | 自動テスト | tests/test_judge_fetching.py |
| 005-AC-05-04 | 自動テスト | tests/test_judge_extraction.py<br>tests/test_judge_run.py |
| 005-AC-05-01 | 自動テスト | tests/test_judge_extraction.py<br>tests/test_judge_run.py |
| 005-AC-05-02 | 自動テスト | tests/test_judge_extraction.py<br>tests/test_judge_run.py |
| 005-AC-05-03 | 自動テスト | tests/test_judge_extraction.py<br>tests/test_judge_run.py |
| 005-AC-06-01 | 人が確認 | tests/test_judge_drafting.py |
| 005-AC-06-02 | 自動テスト | tests/test_judge_drafting.py |
| 005-AC-06-03 | 自動テスト | tests/test_judge_drafting.py |
| 005-AC-07-01 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-07-02 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-07-03 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-08-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-08-02 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-09-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-09-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-09-03 | 人が確認 | tests/test_judge_drafting.py |
| 005-AC-10-01 | 自動テスト | tests/test_judge_drafting.py |
| 005-AC-10-02 | 自動テスト | tests/test_judge_drafting.py |
| 005-AC-11-01 | 自動テスト | tests/test_judge_fetching.py |
| 005-AC-11-02 | 自動テスト | tests/test_judge_fetching.py |
| 005-AC-11-03 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-12-01 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-12-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-13-01 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-13-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-14-01 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-14-02 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-15-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-15-02 | 自動テスト | tests/test_judge_qualitative.py |
| 005-AC-15-03 | 自動テスト | tests/test_judge_run.py |
| 005-AC-15-04 | 自動テスト | tests/test_judge_run.py |
| 005-AC-16-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-16-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-17-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-17-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-18-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-18-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-18-03 | 自動テスト | tests/test_judge_run.py |
| 005-AC-18-04 | 人が確認 | tests/test_judge_run.py |
| 005-AC-18-05 | 自動テスト | tests/test_judge_run.py |
| 005-AC-18-06 | 自動テスト | tests/test_judge_run.py |
| 005-AC-19-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-19-02 | 自動テスト | tests/test_judge_run.py<br>tests/test_judge_signals.py |
| 005-AC-19-03 | 自動テスト | tests/test_judge_run.py<br>tests/test_judge_verdict.py |
| 005-AC-20-01 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-20-02 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-20-03 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-20-04 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-21-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-21-02 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-22-01 | 自動テスト | tests/test_judge_run.py<br>tests/test_judge_verdict.py |
| 005-AC-22-03 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-22-02 | 自動テスト | tests/test_judge_run.py<br>tests/test_judge_verdict.py |
| 005-AC-23-01 | 自動テスト | tests/test_judge_run.py<br>tests/test_judge_verdict.py |
| 005-AC-23-02 | 自動テスト | tests/test_judge_run.py<br>tests/test_judge_verdict.py |
| 005-AC-23-03 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-23-04 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-24-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-24-02 | 自動テスト | tests/test_judge_qualitative.py<br>tests/test_judge_run.py |
| 005-AC-25-01 | 自動テスト | tests/test_judge_history.py<br>tests/test_judge_run.py |
| 005-AC-25-02 | 自動テスト | tests/test_judge_history.py<br>tests/test_judge_run.py |
| 005-AC-25-03 | 自動テスト | tests/test_judge_history.py<br>tests/test_judge_run.py |
| 005-AC-25-04 | 自動テスト | tests/test_judge_history.py<br>tests/test_judge_run.py |
| 005-AC-26-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-26-02 | 自動テスト | tests/test_evaluate_command.py<br>tests/test_evaluate_rules.py<br>tests/test_judge_criteria.py<br>tests/test_judge_run.py |
| 005-AC-27-01 | 自動テスト | tests/test_judge_drafting.py |
| 005-AC-27-02 | 自動テスト | tests/test_judge_drafting.py |
| 005-AC-28-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-28-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-29-01 | 自動テスト | tests/test_judge_run.py |
| 005-AC-29-02 | 自動テスト | tests/test_judge_run.py |
| 005-AC-30-01 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-30-04 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-30-02 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-30-03 | 自動テスト | tests/test_judge_verdict.py |
| 005-AC-31-01 | 自動テスト | tests/test_judge_extraction.py<br>tests/test_judge_run.py |
| 005-AC-31-02 | 自動テスト | tests/test_judge_extraction.py<br>tests/test_judge_run.py |
| 005-AC-31-03 | 自動テスト | tests/test_judge_run.py |
| 005-AC-32-06 | 自動テスト | tests/test_judge_criteria.py |
| 005-AC-32-07 | 自動テスト | tests/test_judge_criteria.py |
| 005-AC-32-01 | 自動テスト | tests/test_judge_criteria.py |
| 005-AC-32-02 | 自動テスト | tests/test_judge_criteria.py |
| 005-AC-32-03 | 自動テスト | tests/test_judge_criteria.py |
| 005-AC-32-04 | 自動テスト | tests/test_judge_criteria.py |
| 005-AC-32-05 | 自動テスト | tests/test_judge_criteria.py |
| 005-AC-32-08 | 自動テスト | tests/test_judge_criteria.py |
| 005-AC-33-09 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-10 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-11 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-01 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-02 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-03 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-04 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-05 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-06 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-07 | 自動テスト | tests/test_judge_signals.py |
| 005-AC-33-08 | 自動テスト | tests/test_judge_signals.py |

## TDD の例外の記録（レビューで確かめる）

back・reset-base・red の免除を使ったタスクです。テストが弱められていないか（何でも通る形になっていないか）を、差分で確かめてください。

| タスク | したこと | 理由 | ファイル | 日時 |
| --- | --- | --- | --- | --- |
| 005-F-06 | red に戻した（back） | 既存テスト test_005_AC_11_03 が、cli.main から KeyboardInterrupt が外へ出る古い振る舞いを期待していて、005-SPEC-31 の補足（全部の judge の命令で終了コード1）と合わないため、期待だけを直す | — | 2026-12-28T01:14 |
| 005-F-06 | back のあと、最初から通るテストで red を記録した | — | tests/test_judge_qualitative.py | 2026-12-28T01:17 |
| 005-T-06 | red に戻した（back） | テストの内包表記のループ変数に接頭字 x_ p_ を付けていて、命名規則に反するため名前だけ直す（確かめる内容は変えない） | — | 2026-12-27T00:28 |
| 005-T-06 | back のあと、最初から通るテストで red を記録した | — | tests/test_judge_fetching.py | 2026-12-27T00:30 |
| 005-T-14 | red に戻した（back） | 保存の全文を確かめるテストが、経営者による分析の1部分だけの書類を保存していた。実際に保存する書類は全部の部分を持つ（extractParts の形）ので、テストの保存データを合わせる | — | 2026-12-27T03:31 |
| 005-T-14 | back のあと、最初から通るテストで red を記録した | — | tests/test_judge_drafting.py | 2026-12-27T03:32 |
| 005-T-20 | red に戻した（back） | テストの架空データに価格と判定に要る項目が足りない | — | 2026-12-27T04:22 |
| 005-T-20 | back のあと、最初から通るテストで red を記録した | — | tests/test_judge_criteria.py | 2026-12-27T04:25 |
| 005-T-22 | red に戻した（back） | 005-AC-33-06 のテストの誤り。金額は百万円で表示するので、根拠の期待値を百万円単位の値にする | — | 2026-12-27T04:53 |
| 005-T-22 | back のあと、最初から通るテストで red を記録した | — | tests/test_judge_signals.py | 2026-12-27T04:55 |
| 005-T-24 | red に戻した（back） | 005-AC-19-03 のテストの期待する根拠の文に、既存の criteria が付ける「5年で計算、」が抜けていた | — | 2026-12-27T05:20 |
| 005-T-24 | back のあと、最初から通るテストで red を記録した | — | tests/test_judge_verdict.py | 2026-12-27T05:22 |
| 005-T-29 | red に戻した（back） | ルールの版の行は buffett-analysis.md の版から並ぶので、テストの期待（rules-params.yaml 2 が行の先頭）が誤り | — | 2026-12-27T14:51 |
| 005-T-29 | back のあと、最初から通るテストで red を記録した | — | tests/test_judge_run.py | 2026-12-27T14:54 |
| 005-T-31 | red に戻した（back） | AC-19-03 と AC-22-01 のテストの架空データに営業利益などがなく、#2 がデータ不足・比較の項目が空になり、確かめたい状況を作れていなかった（テストの前提の誤り） | — | 2026-12-27T23:06 |
| 005-T-31 | back のあと、最初から通るテストで red を記録した | — | tests/judge_builders.py<br>tests/test_judge_run.py | 2026-12-27T23:10 |
| 005-T-32 | red に戻した（back） | テストの期待値の誤り。割安度には004と同じ印（5年で計算）が付く。テストの buffett-analysis.md に B-507 の行がないので、読み取りの問題が1件出る | — | 2026-12-27T23:43 |
| 005-T-33 | red に戻した（back） | 005-AC-25-01 のテストの期待値で、ルールの版の並び順を誤っていた（実際の一覧は buffett-analysis.md が先） | — | 2026-12-28T00:01 |
| 005-T-33 | back のあと、最初から通るテストで red を記録した | — | tests/test_judge_run.py | 2026-12-28T00:03 |
