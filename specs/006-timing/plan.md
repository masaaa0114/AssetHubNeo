# plan：006-timing

> どう作るかを決めます。constitution.md と違う点と、この機能だけの判断を書きます。
> 書くことがない章は「特になし」と書きます（実装計画の工程は飛ばしません。別の AI が確認し、高リスクのときだけ人が承認します）。

## 1. 方針
<!-- EDIT:approach -->
判定は新しいフォルダ `assethub/timing/` に作り、取得は今の `data fetch` に足します。3つの価格は 004 の計算をそのまま呼びます。`[確定]` は人の回答か、調べて裏付けた点です。印のない行は AI の設計判断です。

### 1.1 作りの案の比較

| 案 | 利点 | 欠点 | 扱い |
| --- | --- | --- | --- |
| ア. `assethub/timing/` を新しく作り、004 の価格の計算を呼ぶ | 通信しない判定が1か所にまとまる。`evaluate` と `judge` の出力を変えずに済む。段階④の画面からも呼べる | 004 の `rules.py` に、知っている番号を足す変更が要る | 採用 |
| イ. `assethub/judge/` に足す | フォルダが増えない | 「別々に示す」2つの判定が同じ場所に混ざる | 没案 |
| ウ. 指標の計算に外の部品（pandas、TA-Lib）を使う | 書く量が減る | 浮動小数点数で計算するので、決まりに合わない。部品が増える | 没案 |

### 1.2 J-Quants の項目 [確定]

公式の Python の部品（`jquants-api-client` 2.8.1、PyPI）の定義と、公式の説明の検索結果で裏付けました（2026-12-30）。同じ日に、人が本物の応答（8035）でも確かめ、項目名はすべて表のとおりでした（§1.3）。

| 取るもの | 口 | 使う項目 |
| --- | --- | --- |
| 株価 | `/equities/bars/daily`（今と同じ） | `O` `H` `L` と `AdjO` `AdjH` `AdjL` を足して読む |
| 決算と予想 | `/fins/summary` | `DiscNo` `DiscDate` `DiscTime` `DocType` `CurPerType` `CurPerSt` `CurPerEn` `CurFYSt` `CurFYEn` `NxtFYEn`、累計 `Sales` `OP` `OdP` `NP`、通期の予想 `FSales` `FOP` `FOdP` `FNP`、来期の予想 `NxFSales` `NxFOP` `NxFOdP` `NxFNp`（最後だけ `p` が小文字）、半期の予想は、それぞれの名前の後ろに `2Q`（`FSales2Q`、`NxFNp2Q` など） |
| 信用残高 | `/markets/margin-interest` | `Date` `PubDate` `LongStdVol`（制度信用の買い残）`ShrtStdVol`（制度信用の売り残） |

- **信用残高は、2026-09-25 の分から日次**で、それより前は週末の時点だけです。仕様の「週末残高」は日次も含むものとして扱い、判定日以前で最も新しい時点を使います。
- 信用残高はスタンダード以上のプランという説明があります。ライトでは「データ不足（契約外）」になる見込みです。
- 貸株注意喚起に当たる項目は、見た範囲の定義にありませんでした。仕様どおり「データ不足（取得元がない）」にします。

### 1.3 実装の前に本物で確かめること [確定]（D-08）

人が手元の PC で確認用のスクリプトを1回実行し、項目名・件数・書類の種類だけを貼ります。値と鍵は出しません。結果が違えば、この計画と仕様を直してから実装を始めます。

| 確かめること | 分かること |
| --- | --- |
| 3つの口の項目名と、値の型（数か文字か） | 1.2 の表のとおりか。`/fins/summary` は数が文字で返る可能性があるので、両方を読めるようにするかを決める |
| `/fins/summary` の `DocType` の一覧 | 期の途中の予想の修正が含まれるか、訂正の見分け方 |
| 信用残高の応答の番号と期間 | 今の契約で取れるか。契約外の応答の形 |

**結果（2026-12-30、人が 8035 で実行）**

| 口 | 分かったこと | 作り方への影響 |
| --- | --- | --- |
| 株価 | 2016-12-30〜2026-12-30 の2,442日。値は数。四本値がない日が1日（調整の係数はある） | 今の読み方のまま。値がない日は「売買がない日」として扱う |
| 決算と予想 | 2017-01-31〜2026-10-30 の50件。**数は文字で返り、値がないときは空の文字** | この口だけ、文字の10進数を読み、空の文字を「値なし」にする。数にならない文字は、応答の形の誤りにする |
| 決算と予想の種類 | 決算が40件、`EarnForecastRevision`（業績予想の修正）が5件、`DividendForecastRevision`（配当予想の修正）が5件。**修正の10件も `CurPerType` は「FY」** | 期の途中の予想の修正は取れる。種類は `DocType` で見分け、四半期の業績には `FinancialStatements` を含む書類だけを使う |
| 予想の欄が空の公表 | 通期の予想がある公表は50件のうち32件 | 配当予想の修正は、保存するが、業績予想の履歴には使わない（空の欄を「予想なしに変わった」としない）。本決算は、今期の予想の欄でなく来期の予想を使う |
| 信用残高 | 2016-12-30〜2026-12-29 の559件。制度信用の買い残と売り残は全件にある | 今の契約で取れる。日次の時点も入っている |

契約外の応答は、今の契約で3つとも取れたため確かめられていません。今の見分け方（鍵の無効でない403）を使い、架空の応答で確かめます。IFRS の会社、訂正の公表、値がない予想の形も、この1社では分かりません。

### 1.4 取得と保存

- 株価の表には列を足し（`ALTER TABLE ADD COLUMN`）、保存データの版は1のままにします。版を上げると、`data fetch` をするまで `evaluate` と `judge` が開けなくなるためです。列を足すのは書き込みで開く `db.connect` だけで、1つの取引の中で行います。
- `store.PRICE_ITEMS` は変えず、足す6項目は別の定数にします。`load_prices` は今の列だけを読むので、列がない保存データでも `evaluate` と `judge` は動きます。
- 前になかった高値・安値を初めて入れるときは、変更の履歴に残しません（1社で約1.5万件になるため）。一度入った値が変わったときは残します。
- 決算と予想、信用残高、取得の状態は、新しい3つの表に置きます。005 の材料の表と同じく、なければ作ります。
- `updateCompanySides` は、EDINET、株価、決算と予想、信用残高を1つずつ独立に進めます。
- 契約外の応答は、今の作りでは再試行の待ち（合計65秒）があります。1回の実行で契約外と分かった口は、残りの会社で呼ばずに「契約外」を残します。

### 1.5 株価のそろえ方と計算

- `bars.py` が、調整前の値と調整の係数から、判定日の株の単位の4つの値を作ります。掛ける係数は、その日より後の `adj_factor` の積です。係数がない日が途中にあれば、それより前の日を使う指標は「データ不足」です。
- 指標は全部 `Decimal`（28桁）で、全部の日の分を先に計算して列にします。「N日前に交差した」を、列を見るだけで判定できるためです。
- 条件は、状態・値・日付・理由を持つ `Finding` にして返します。区分は `Finding` だけを見て決め、株価を直接見ません。
- 山は、後の5日がそろって初めて決まります。判定日より後の株価は、読むときに除きます。

### 1.6 ルール

- `evaluate/rules.py` の `TOP_KEYS` に、`timing`、`S-302`、`S-401`、`S-406`、`S-407`、`S-501`、`S-505` を足します。値は読まず、「未対応」に出さないだけです。
- `timing/rules.py` は、004 の読み取りの部品（`readMap`、`takeChild`、`readNumber`）を使い、番号ごとに値・読めない・未定を返します。
- `context/rules-sho.md` の表の行から、番号ごとの文を読みます。
- `rules-params.yaml` の版が3になるので、`evaluate` と `judge` の結果に出る版と全文は変わります。数字と区分は変わりません。

### 1.7 `timing` の流れ

1. 書き方を確かめる（誤りならここで終了コード2）。ルールを読む。
2. 保存データを読み取り専用で開き、全社の分を1つの取引で読む。
3. 会社ごとに、指標、条件、区分、目安、業績の順に作る。1社の思わぬ失敗は、その会社だけを失敗にする。
4. 3つの価格は、004 の `saved.loadCompany` と `evaluation.evaluateCompany` で出す。財務がない会社は理由だけを受け取り、買い時の判定は続ける。
5. 全部の文書を作り終えてから、004 の `output.writeRun` で `data/timing/` に書く。
<!-- /EDIT:approach -->

## 2. 作る・変えるファイル
<!-- EDIT:files -->
| ファイル | 何をするか | 対象SPEC |
| --- | --- | --- |
| `assethub/__main__.py`（変える） | `timing` を足す | 006-SPEC-05、006-SPEC-06 |
| `assethub/integrations/jquants.py`（変える） | 四本値、`fetch_statements`、`fetch_margins`、契約外の例外 | 006-SPEC-01、006-SPEC-02、006-SPEC-03 |
| `assethub/db.py`（変える） | `connect` で、株価の表に足りない列を足す | 006-SPEC-01 |
| `assethub/data/store.py`（変える） | 高値・安値・始値の保存、履歴、`load_bars` | 006-SPEC-01 |
| `assethub/data/disclosure_store.py`（新規） | 決算と予想、信用残高、取得の状態の表を作る、書く、読む | 006-SPEC-02、006-SPEC-03 |
| `assethub/data/service.py`（変える） | `updateStatements`、`updateMargins` を足し、独立に進める。契約外の口を覚える | 006-SPEC-02、006-SPEC-03、006-SPEC-04 |
| `assethub/data/result.py`（変える） | 会社ごとの表に、業績と予想の件数、信用残高の時点、契約外を足す | 006-SPEC-04 |
| `assethub/evaluate/rules.py`（変える） | 知っている番号を7つ足す | 006-SPEC-22 |
| `assethub/timing/cli.py`（新規） | 書き方の確認、表示、終了コード | 006-SPEC-05、006-SPEC-06、006-SPEC-24 |
| `assethub/timing/rules.py`（新規） | 数値と `rules-sho.md` の読み取り、検証 | 006-SPEC-19、006-SPEC-22、006-SPEC-23 |
| `assethub/timing/bars.py`（新規） | 判定日、株の単位のそろえ方、売買がない日の除き方 | 006-SPEC-07、006-SPEC-08 |
| `assethub/timing/indicators.py`（新規） | 平均線、バンド、RSI、MACD、一目、パラボリック、山 | 006-SPEC-08 |
| `assethub/timing/conditions.py`（新規） | S-302、S-401〜S-407、S-503 | 006-SPEC-09、006-SPEC-14、006-SPEC-23 |
| `assethub/timing/verdict.py`（新規） | 区分と理由 | 006-SPEC-10、006-SPEC-11 |
| `assethub/timing/guides.py`（新規） | 分割買い、利確、撤退、S-004 の期間 | 006-SPEC-12、006-SPEC-13、006-SPEC-14、006-SPEC-15、006-SPEC-16、006-SPEC-17、006-SPEC-18、006-SPEC-19 |
| `assethub/timing/earnings.py`（新規） | 四半期の3か月分と累計、前の年との差、予想の履歴 | 006-SPEC-20、006-SPEC-21 |
| `assethub/timing/company_report.py`、`summary_report.py`（新規） | 会社の文書と一覧 | 006-SPEC-06、006-SPEC-07、006-SPEC-11、006-SPEC-12、006-SPEC-13、006-SPEC-14、006-SPEC-15、006-SPEC-16、006-SPEC-17、006-SPEC-18、006-SPEC-19、006-SPEC-20、006-SPEC-21、006-SPEC-24 |
| `assethub/timing/service.py`、`__init__.py`（新規） | §1.7 の流れ、ログ、中断 | 006-SPEC-06、006-SPEC-24、006-SPEC-25 |
| `context/rules-params.yaml`（変える） | spec §3 の7項目を足し、版を3にする。今ある値は変えない | 006-SPEC-22 |
| `README.md`（変える） | 命令、区分の意味、先に保存データをコピーすること、契約外の表示、数値の直し方 | 006-SPEC-01、006-SPEC-03、006-SPEC-05、006-SPEC-06、006-SPEC-22 |
| `tests/builders.py`（変える） | 架空の株価に始値・高値・安値を足す。決算と信用残高の応答を作る | 006-SPEC-01、006-SPEC-02、006-SPEC-03 |
| `tests/timing_builders.py`（新規） | 狙った条件になる架空の株価を作る道具 | 006-SPEC-08、006-SPEC-09 |
| `tests/test_cli_fetch.py`、`test_jquants.py`、`test_store.py`、`test_evaluate_rules.py`（変える） | `data fetch` の呼び出しが1社につき2つ増える分と、新しい列 | 006-SPEC-01、006-SPEC-02、006-SPEC-03、006-SPEC-04、006-SPEC-22 |
| `tests/test_timing_*.py`（新規） | §4.1 | 006-SPEC-05、006-SPEC-06、006-SPEC-07、006-SPEC-08、006-SPEC-09、006-SPEC-10、006-SPEC-11、006-SPEC-12、006-SPEC-13、006-SPEC-14、006-SPEC-15、006-SPEC-16、006-SPEC-17、006-SPEC-18、006-SPEC-19、006-SPEC-20、006-SPEC-21、006-SPEC-22、006-SPEC-23、006-SPEC-24、006-SPEC-25 |
<!-- /EDIT:files -->

## 2.5 公開するインターフェース
タスクをまたいで使う関数・型・キー名・ID などを、ここで決めます（各タスクが前のコードを見て決めると食い違うため）。
<!-- EDIT:interfaces -->
| 名前 | 種類 | 形（引数・戻り値・値） | 使うタスク・SPEC |
| --- | --- | --- | --- |
| `timing.cli.main` | 関数 | `(x_argv: list[str], x_deps=None) -> int` | 006-SPEC-05 |
| `timing.service.Deps` | 型 | `dataDir: Path, contextDir: Path, clock: Clock`（鍵と通信を持たない） | 006-SPEC-06 |
| `timing.service.runTiming` | 関数 | `(x_deps, x_codes, x_positions: dict[str, Position]) -> TimingRun` | 006-SPEC-06、006-SPEC-24 |
| `Position` | 型 | `buyPrice: Decimal \| None, term（短期／長期／None）, linePrice: Decimal \| None` | 006-SPEC-15、006-SPEC-16、006-SPEC-17、006-SPEC-18 |
| `jquants.OutOfPlanError` | 例外 | `FetchError` を継ぐ。今の理由の文字は変えない | 006-SPEC-02、006-SPEC-03 |
| `jquants.fetch_statements`、`fetch_margins` | 関数 | `(x_client, x_key, x_code) -> tuple[list[StatementRow \| MarginRow], list[bytes]]` | 006-SPEC-02、006-SPEC-03 |
| `store.load_bars` | 関数 | `(x_conn, x_code) -> list[Bar] \| None`（列がない保存データは None） | 006-SPEC-01、006-SPEC-06 |
| `Bar` | 型 | `tradeDate, open, high, low, close, adjFactor`（値がなければ None） | 006-SPEC-07、006-SPEC-08 |
| `disclosure_store.loadStatements`、`loadMargins`、`loadFetchStates` | 関数 | `(x_conn, x_code)`。表がなければ空 | 006-SPEC-02、006-SPEC-03、006-SPEC-20、006-SPEC-21 |
| `bars.buildSeries` | 関数 | `(x_bars) -> PriceSeries`（`days: tuple[Day, ...]`、`judgeDate`、`close`）。値は判定日の単位 | 006-SPEC-07、006-SPEC-08 |
| `indicators.calculate` | 関数 | `(x_series, x_rules) -> Indicators`。各指標は日と同じ長さの列で、出せない日は None | 006-SPEC-08 |
| `Finding` | 型 | `ruleId, label, status, values: tuple[Value, ...], reason`。`Value` は `name, value, unit`（単位は表示の桁を決める） | 006-SPEC-09 |
| `Finding.status` | 値 | `当てはまる`、`当てはまらない`、`データ不足`、`計算できない`、`未定`、`ルールを読み取れない` | 006-SPEC-09、006-SPEC-10、006-SPEC-23 |
| `conditions.judgeAll` | 関数 | `(x_series, x_indicators, x_margin, x_rules) -> Conditions`（`supply` 3つ、`crash`、`avoid` 4つ、`entry` 2つ、`exit` 3つ） | 006-SPEC-09、006-SPEC-14 |
| `verdict.decide` | 関数 | `(x_conditions) -> Verdict`（`kind, reasons: tuple[Finding, ...], note`） | 006-SPEC-10、006-SPEC-11 |
| `Verdict.kind` | 値 | `買い時`、`待つ`、`見送り`、`判定できない` | 006-SPEC-10 |
| `timing.rules.readTimingRules` | 関数 | `(x_contextDir) -> TimingRules`。`get(id)` は 004 と同じ形、`text(id)` は `rules-sho.md` の文か None | 006-SPEC-22、006-SPEC-23 |
| `price` に足す列 | キー名 | `open`、`high`、`low`、`adj_open`、`adj_high`、`adj_low` と、それぞれの `_status`、`_reason` | 006-SPEC-01 |
| `statement`、`margin_balance`、`jquants_fetch_state` | 表の名前 | §3 | 006-SPEC-02、006-SPEC-03 |
<!-- /EDIT:interfaces -->

## 2.8 図
この機能に必要な図だけを Mermaid で描きます（データ構造・データの流れ・処理の流れ・状態の移り方）。
<!-- EDIT:diagrams -->
データの流れ

```mermaid
flowchart LR
  JQ[J-Quants] -->|四本値・決算と予想・信用残高| F[data fetch]
  ED[EDINET] -->|年次の財務| F
  F --> DB[(assethub.db)]
  DB -->|読み取りだけ| T[timing]
  R[context/] --> T
  T --> O[data/timing/実行日時/]
```

区分の決め方

```mermaid
flowchart TD
  A{S-402〜405 の\nどれかが当てはまる} -->|はい| M[見送り]
  A -->|いいえ| B{S-402〜405 を\n全部確かめられた}
  B -->|いいえ| N[判定できない]
  B -->|はい| C{S-401 急落から3日以内}
  C -->|確かめられない| N
  C -->|はい| W[待つ]
  C -->|いいえ| D{需給1つ以上 かつ\nS-406 か S-407}
  D -->|はい| K[買い時]
  D -->|いいえ・需給を確かめられない| W
```
<!-- /EDIT:diagrams -->

## 3. データ構造の変更
<!-- EDIT:data -->
保存データの版は1のままです。足す前に人が `data/assethub.db` をコピーします。

| 表 | 変更 |
| --- | --- |
| `price` | 列を18足す（§2.5）。今ある行は空で、次の `data fetch` で、応答にある日だけ入る |
| `statement`（新規） | `disc_no` を主キーにする。`code`、`disc_date`、`disc_time`、`doc_type`、`period_type`、`period_start`、`period_end`、`fy_end`、`next_fy_end`、累計・通期の予想・来期の通期の予想・半期の予想・来期の半期の予想の各4項目（文字で持つ10進の数）。半期の8列がない表には、保存のときに足す、`source`、`fetched_at` |
| `margin_balance`（新規） | `code` と `balance_date` を主キーにする。`published_date`、`long_std`、`short_std`、`source`、`fetched_at` |
| `jquants_fetch_state`（新規） | `code` と `kind`（`statement`、`margin`）を主キーにする。`state`（取得済み、契約外）、`fetched_at` |

生ファイルの種類に `statements` と `margins` を足します（90日で削除）。
<!-- /EDIT:data -->

## 4. テストの方針
どの種類のテストで、どのコマンドで動かすかを書きます（config.json の test_command）。
<!-- EDIT:testing -->
| すること | コマンド |
| --- | --- |
| テスト | `python -m pytest` |
| 書き方の検査 | `python -m ruff check . --extend-exclude docs/backup` |
| 網羅率（80%以上） | `python -m pytest --cov=assethub --cov-report=term-missing --cov-fail-under=80` |

### 4.1 自動テスト

外部につながず、架空の応答と一時フォルダだけを使います。テストの名前に受け入れ条件の ID を入れます。

| ファイル | 種類 | 受け入れ条件 |
| --- | --- | --- |
| `test_timing_fetch.py` | 結合（偽の通信） | 006-AC-01-01〜03、006-AC-02-01〜02、006-AC-03-01〜02、006-AC-04-01〜02 |
| `test_timing_indicators.py` | 単体 | 006-AC-08-01、006-AC-08-07、006-AC-16-02 |
| `test_timing_conditions.py` | 単体 | 006-AC-08-02〜06、006-AC-08-09〜11、006-AC-12-04、006-AC-17-01〜03 |
| `test_timing_verdict.py` | 単体 | 006-AC-09-01〜06、006-AC-10-01〜02、006-AC-11-01〜03、006-AC-12-01〜03、006-AC-13-01〜03、006-AC-28-01〜02 |
| `test_timing_guides.py` | 単体 | 006-AC-15-01〜02、006-AC-16-01、006-AC-16-03、006-AC-18-01〜03、006-AC-19-01〜02、006-AC-20-01〜02、006-AC-21-01〜03、006-AC-24-01〜03 |
| `test_timing_earnings.py` | 単体 | 006-AC-25-01〜03、006-AC-26-01〜02 |
| `test_timing_rules.py` | 単体 | 006-AC-27-01〜02 |
| `test_timing_run.py` | 命令を通した結合 | 006-AC-05-01〜03、006-AC-06-01〜02、006-AC-07-01〜03、006-AC-14-01〜02、006-AC-22-01〜03、006-AC-23-01〜02、006-AC-29-01〜02 |

受け入れ条件のほかに、次を確かめます。

| 確かめること | 理由 |
| --- | --- |
| 指標の答えは、プログラムとは別の計算（テストの中の単純な式と、手で計算した短い列）と比べる | 同じ誤りを両方に入れないため |
| 列がない前の形の保存データで、`evaluate` と `judge run` の結果が今と同じ。`timing` は `data fetch` を案内する | §1.4 |
| 列を足す途中で止めても、保存データが元のまま | NFR-05 |
| 契約外が分かった後、残りの会社で同じ口を呼ばない | §1.4 |
| 株式分割が2回ある株価、係数がない日、売買がない日 | §1.5 |
| 判定日より後の株価を足しても、結果が変わらない | NFR-02 |
| 7項目を足す前と後で、`evaluate` の結果が版と全文を除いて同じ | NFR-06 |
| `assethub/timing/` に `float(` と小数の直書きがない | NFR-01、ルールの値を埋め込まない |
| 偽の鍵で全部の命令を実行し、結果とログに出ない | NFR-04 |

### 4.2 人による確認

| 番号 | すること | 対象 |
| --- | --- | --- |
| H-0 | 実装の前に、確認用のスクリプトを手元の PC で1回実行し、出力を貼る（§1.3） [確定]（D-08） | 006-SPEC-01〜006-SPEC-03 |
| H-1 | 新しい `data fetch` を使う前に、`data/assethub.db` を手でコピーする | 006-SPEC-01 |
| H-2 | 8035 で `data fetch` を実行し、直近5日の四本値を、証券会社か取引所の値と見比べる | 006-AC-01-04 |
| H-3 | 8035 で `timing` を実行し、25日線、RSI、MACD を手持ちのチャートと見比べる | 006-AC-08-08 |
| H-4 | 結果を読み、区分と理由の意味が分かり、`judge` の区分と混同しないかを見る | 006-AC-14-03 |
<!-- /EDIT:testing -->

## 5. 検討して採用しなかった案
<!-- EDIT:rejected -->
作りの案イ、ウは §1.1 にあります。

| 案 | 採用しなかった理由 |
| --- | --- |
| 高値・安値を別の表に置く | 同じ日の株価が2か所に分かれ、取得日時がずれる。承認済みの仕様は「今の表に足す」 |
| 保存データの版を2にする | `data fetch` をするまで `evaluate` と `judge` が開けなくなる |
| 保存した調整後の値を使う | 契約で取れる期間より古い行は、後の分割に合わせて変わらず、基準がずれる |
| 取得を別の命令（`timing fetch`）にする | 取得の命令は人がスキップした。いちばん単純な形は今の命令に足すこと |
| 信用残高に、日々公表の残高（`/markets/margin-alert`）を使う | 対象が一部の銘柄だけ |
| 一般信用を含む残高で倍率を出す | ルールは制度信用の倍率 |
<!-- /EDIT:rejected -->

## 6. 決定ログ
<!-- EDIT:decision-log -->
| 日付 | 決定 | 理由・却下した案 | 決定者 |
| --- | --- | --- | --- |
| 2026-12-30 | J-Quants の本物の応答は、実装の前に確かめる | 違っていても計画を直すだけで済む。却下：実装の後に確かめる | 人 |
| 2026-12-30 | 新しいフォルダ `assethub/timing/` に作り、004 の価格の計算を呼ぶ | §1.1 | AI |
| 2026-12-30 | 株価の表に列を足し、保存データの版は変えない | §1.4 | AI |
| 2026-12-30 | 高値・安値を初めて入れるときは、変更の履歴に残さない | 1社で約1.5万件になる。値の書き換えではない | AI |
| 2026-12-30 | 信用残高は日次と週末の両方の時点を扱う | 2026-09-25 から日次になった。仕様は「時点ごとに保存」なので振る舞いは変わらない | AI |
| 2026-12-30 | 計画を承認 | 会話で「承認してタスク分けに進む」と回答 | 人 |
| 2026-12-30 | 書類の種類は `DocType` で見分け、配当予想の修正を業績予想の履歴に使わない | 本物の応答で、修正の公表も期間の種類が「FY」、業績の欄が空だった。却下：`CurPerType` と空の欄だけで判断する（通期の決算の抜けや、予想の取り下げと誤る） | AI |
| 2026-12-31 | 半期の予想の表には、第2四半期の決算より後の公表を入れない | 半期が終わると応答の欄が空になり、取り下げと区別できない。却下：空の欄を「予想なしに変わった」と出す | AI |
<!-- /EDIT:decision-log -->

## 7. 質問の記録
人に聞いたことと答えです。質問の一覧は質問集（config.json の question_context が指すファイル）にあります。状態は「回答」「スキップ」「対象外」「未回答」のどれかです。「スキップ」は人が決めないと選んだところで、後の工程でも細かく決めません。
<!-- EDIT:questions -->
| 番号 | 聞いたこと | 状態 | 答え（人の言葉のまま）・対象外の理由 |
| --- | --- | --- | --- |
| D-01 | データをどこに置くか | 回答 | 「データは SQLite の1ファイルに残す」「自分の PC で動かす」（constitution） |
| D-02 | 今あるデータの形を変えてよいか | 回答 | 承認済みの spec §4 のとおり、今の表に列を足し、足す前に人がコピーする |
| D-03 | 新しい部品や有料のサービスを使ってよいか | 対象外 | 新しい部品も、有料のサービスも足さない |
| D-04 | 今ある機能の動きが変わるところ | 回答 | 承認済みの spec のとおり。`data fetch` は取るものが増え、`evaluate` と `judge` の数字と区分は変えない |
| D-05 | 同時に2か所で使うことがあるか | 回答 | 「1つずつ動かす」（002-data の plan.md §7 D-05） |
| D-06 | 失敗したときに、どこまで元に戻せるようにするか | 回答 | 「1社の取得に失敗しても残りの企業は最後まで処理され」（request.md R-10）。自動バックアップは作らない（constitution） |
| D-07 | 将来増やしたいこと・増えそうな量 | 回答 | 「会社は上限なし、履歴は直近3年」（request.md R-07）。段階④の画面から使う（機能台帳） |
| D-08 | 本物のデータで人が確かめるところと、その時期 | 回答 | 「実装の前に確かめる」（2026-12-30） |
| D-09 | 作り方の案が複数あるとき、どれにするか | 対象外 | §1.1 の案は、手間・費用・使い心地に違いが出ない |
<!-- /EDIT:questions -->
