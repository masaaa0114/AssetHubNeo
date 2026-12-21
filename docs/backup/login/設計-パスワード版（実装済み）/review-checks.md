<!-- ai-dev が機械チェックの結果から自動で作るファイルです。編集しないでください。 -->
# 機械チェック：001-foundation

確かめた時点のコミット: 858bea0acdf9cca0f542a1cf3c14305303e13a22

## 結果
- テスト全体: 通る
- lint: 通る
- カバレッジ: 87.54% （基準 80%）

## 問題（承認を止めるもの）
なし

## 警告（人が判断するもの）
- 未解決の指摘（blocker 以外）: 001-R-09・001-R-10

## AC とテストの対応

| AC | 確認方法 | テストのファイル |
| --- | --- | --- |
| 001-AC-01-01 | 自動テスト | tests/test_startup.py |
| 001-AC-01-02 | 自動テスト | tests/test_startup.py |
| 001-AC-01-03 | 自動テスト | tests/test_config.py |
| 001-AC-02-01 | 自動テスト | tests/test_pages.py |
| 001-AC-02-02 | 自動テスト | tests/test_design_static.py |
| 001-AC-02-03 | 自動テスト | tests/test_pages.py |
| 001-AC-03-01 | 自動テスト | tests/test_pages.py |
| 001-AC-03-02 | 自動テスト | tests/test_pages.py |
| 001-AC-03-03 | 自動テスト | tests/test_pages.py |
| 001-AC-04-01 | 自動テスト | tests/test_auth_login.py<br>tests/test_pages.py |
| 001-AC-04-02 | 自動テスト | tests/test_auth_middleware.py<br>tests/test_session_purge.py |
| 001-AC-04-03 | 自動テスト | tests/test_auth_login.py<br>tests/test_startup.py |
| 001-AC-04-04 | 自動テスト | tests/test_pwa.py |
| 001-AC-05-01 | 自動テスト | tests/test_auth_lockout.py<br>tests/test_auth_login.py |
| 001-AC-05-02 | 自動テスト | tests/test_auth_lockout.py<br>tests/test_auth_login.py |
| 001-AC-05-03 | 自動テスト | tests/test_auth_lockout.py<br>tests/test_auth_login.py |
| 001-AC-06-01 | 自動テスト | tests/test_auth_login.py<br>tests/test_auth_sessions.py |
| 001-AC-06-02 | 自動テスト | tests/test_auth_login.py |
| 001-AC-07-01 | 人が確認 | tests/test_docs.py |
| 001-AC-07-02 | 人が確認 | tests/test_docs.py |
| 001-AC-07-03 | 人が確認 | tests/test_docs.py |
| 001-AC-07-04 | 自動テスト | tests/test_auth_login.py |
| 001-AC-08-01 | 自動テスト | tests/test_pwa.py |
| 001-AC-08-02 | 自動テスト | tests/test_pwa.py |
| 001-AC-08-03 | 人が確認 | tests/test_docs.py |
| 001-AC-08-04 | 人が確認 | tests/test_docs.py |
| 001-AC-09-01 | 自動テスト | tests/test_db.py<br>tests/test_startup.py |
| 001-AC-09-02 | 自動テスト | tests/test_db.py<br>tests/test_startup.py |
| 001-AC-09-03 | 自動テスト | tests/test_db.py<br>tests/test_startup.py |
| 001-AC-10-01 | 自動テスト | tests/test_config.py |
| 001-AC-10-02 | 自動テスト | tests/test_config.py<br>tests/test_config_repr.py<br>tests/test_startup.py |
| 001-AC-10-03 | 自動テスト | tests/test_scaffold.py |
| 001-AC-11-01 | 自動テスト | tests/test_fx_fetch.py<br>tests/test_fx_service.py |
| 001-AC-11-02 | 自動テスト | tests/test_fx_fetch.py<br>tests/test_fx_service.py |
| 001-AC-11-03 | 自動テスト | tests/test_fx_fetch.py<br>tests/test_fx_service.py |
| 001-AC-11-04 | 自動テスト | tests/test_fx_fetch.py |
| 001-AC-12-01 | 自動テスト | tests/test_fx_component.py |
| 001-AC-12-02 | 自動テスト | tests/test_fx_display.py |
| 001-AC-12-03 | 自動テスト | tests/test_fx_component.py<br>tests/test_fx_display.py |
| 001-AC-12-04 | 自動テスト | tests/test_fx_component.py<br>tests/test_fx_display.py |
| 001-AC-13-01 | 自動テスト | tests/test_fx_component.py |
| 001-AC-13-02 | 自動テスト | tests/test_fx_component.py<br>tests/test_fx_display.py |
| 001-AC-13-03 | 自動テスト | tests/test_fx_component.py |
| 001-AC-14-01 | 自動テスト | tests/test_fx_scheduler.py |
| 001-AC-14-02 | 自動テスト | tests/test_fx_scheduler.py<br>tests/test_fx_service.py |
| 001-AC-14-03 | 自動テスト | tests/test_fx_scheduler.py |
| 001-AC-15-01 | 自動テスト | tests/test_auth_login.py<br>tests/test_pages.py |
| 001-AC-15-02 | 自動テスト | tests/test_pages.py |
