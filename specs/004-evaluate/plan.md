# plan：004-evaluate

> どう作るかを決めます。constitution.md と違う点と、この機能だけの判断を書きます。
> 書くことがない章は「特になし」と書きます（実装計画の工程は飛ばしません。別の AI が確認し、高リスクのときだけ人が承認します）。

## 1. 方針
<!-- EDIT:approach -->
constitution と違う点はない。新しいフォルダ `assethub/evaluate/` に、読む・計算する・文書にする・書くを分けて作る。印の意味：`[確定]`＝人の回答・承認済みの文書。印のない行は AI の設計判断。

### 1.1 作りの案の比較
| 案 | 利点 | 欠点 |
| --- | --- | --- |
| **ア（推奨・採用）** 計算は文字にする前の値（`Evaluation`）を返し、文書はそれを受け取って作る | 画面（007）が同じ計算を使える。計算だけを固定データで確かめられる | ファイルの数が増える |
| イ 項目ごとに、計算と文書の行を一緒に作る | ファイルが少ない | 画面で使うときに計算を作り直す。丸めた値で判定する誤りが入りやすい |
| ウ 計算を SQL か pandas で行う | 表の計算が短い | 浮動小数点数が入り、004-SPEC-20 に反する。「データ不足」と理由を値と一緒に運べない |

「分析の部分は画面から切り離して作り、④で作り直さずに使えるようにする」（request.md §1 [確定]）に合うのはアだけ。

### 1.2 実行の流れ
1. 証券コードを確かめる。書き方の誤りは、何も作らず終了コード2（004-SPEC-01）。
2. 90日を超えたログと、残った `.tmp-` のフォルダを消す（004-SPEC-37、38）。
3. ルールのファイル3つを読む（004-SPEC-03、04、05）。
4. 保存データを読み取り専用で開き、全社の分を1つの取引の中で読んで閉じる。読む途中で保存データが変わらない（004-SPEC-01、02）。1社を読む途中で予想外のエラーが出たら、その会社だけを失敗にして次の会社を読む。
5. 会社ごとに計算し、同じ業種の中央値（BS-2）と比較を出し、文書の文字を作る。どれかの会社で予想外のエラーが出たら、その会社を失敗にして外し、残りの会社で5を最初からやり直す。失敗した会社の数字が、ほかの会社の中央値に残らない。会社の数だけ繰り返せば必ず終わる。
6. 全部の文字がそろってから一時フォルダに書き、名前を変える（004-SPEC-29、36、37）。

保存データの9社を読む時間は合計0.33秒だった（2026-12-25、読み取りだけで計測）。1分の目標に対し、速くするための仕組みは作らない。

### 1.3 値の持ち方
- 計算に使う値は、数と状態と理由を一緒に持つ `Figure` にそろえる。計算は `combine` を通し、値のない入力があれば「データ不足」、なければ「要確認」、それもなければ「計算できない」を結果に引き継ぐ（この順に強い）。理由は、採った状態の最初の `Figure` のもの。`average` も同じ。だから、5年平均の中に分母が0以下の年度があれば平均は「計算できない」になり、比較では順位から外れ、g1 では0になる。値のない年度もあれば「データ不足」が先になる。
- `combine` は、`gaps`（足りない項目と年度）と `notes`（「棚卸資産の行を使った」など）を重なりを除いて全部つなぐ。`sources`（元の行）はつながず、行から取った値だけが持つ。
- 付記A（004-SPEC-35）は、判定、価格、比較の列の `gaps` を `listImpacts` で項目と年度ごとにまとめて作る。比較の列は、その会社が順位から外れた列だけを数える（「3年の値」で順位が付いた列は入れない）。
- 保存した整数は、読んだときに Decimal にする。Python は整数どうしの割り算でも浮動小数点数になるため。計算の入口（`evaluateCompany`、`peerMedians`、`compareSector`）は、有効桁34の設定の中で動かす。
- 丸めるのは文書を作るファイルだけ。例外は、004-SPEC-20 の小数第6位の四捨五入と、004-SPEC-12 の倍率・株数。
- 「優先株・種類株の有無」と「劣後債の有無」は、保存値の文字「あり」「なし」のまま `Figure` に入れる。0と1に直さず、計算の関数（`combine`、`ratio`、`average`）には渡さない。BS-11 は2つの `Figure` を直接見る。どちらかが「あり」なら、もう片方に値がなくても×。「あり」がなく値のないものがあれば「データ不足」（なければ「要確認」）。
- 文書を作るファイルは計算をしない。文書に出す数字は、全部 `EvaluateRun`（`Evaluation`、`SectorComparison`、`Rules`、失敗の会社を持つ）に入れて渡す。内容ごとの渡し方は §1.7。

### 1.3.1 項目6と項目5の数字
28項目の判定とは別に、spec §3「項目6の数字」を `indicators.py` で計算し、`Evaluation.indicators` に入れる。年度ごとの比率（粗利率、営業利益率、純利益率、ROE、FCF、営業CF÷当期純利益、BS-10 の値）の式もここに1つだけ置き、`judging`、`valuation`、`comparison` が同じ関数を使う。

| 数字 | 決まり |
| --- | --- |
| 粗利率、営業利益率、ROE、FCF、営業CF÷当期純利益の推移 | 直近5年の年度ごと。分母が0以下の年度は「計算できない」 |
| ROE の10年平均と最低 | 直近10年から、値のない年度と分母（自己資本）が0以下の年度を除く。残る年度が10なら印なし、5〜9なら「〇年で計算」、5未満なら「データ不足」。分母が0以下で除いた年度を `notes` に入れる |
| 有利子負債÷営業利益、有利子負債÷FCF | 直近の年だけ。分母が0以下は「計算できない」 |
| 設備投資、自己株式の取得、配当、のれんの推移、オーナー収益の直近の値 | 保存値から。支出の額は絶対値 |
| 1ドル・テスト、オーナー収益の5年平均、PER などの倍率 | 計算し直さず、CF-4 の `Judgement` と `Valuation` の値を使う |
| 項目5の表（各社の直近の年の粗利率、営業利益率、ROE） | `Indicators` の直近の年の値を、同じ業種の各社の `Evaluation` から取る。比較の表の5年平均は使わない |

- 年数のルール（`common`）を読めないとき、その年数を使う推移と、ROE の10年平均・最低は「ルールを読み取れない」とする。直近の年だけの数字は出す。付記B の保存した数字の表は、`long_years` を読めなければ保存がある年度を全部出す（年数を補わない）。
- 対象外の業種の会社にも、この数字は出す。spec が「対象外」とするのは28項目の判定、B-310、3つの価格、区分だけのため。価格の前提である基準オーナー収益、成長率、OE利回りと、CF-4 の値を使う1ドル・テストは「対象外」とする。

### 1.4 数値のファイルの読み方
YAML を読む部品は PyYAML を使う [確定]（§7 D-03）。普通の読み方（`safe_load`）は `0.10` を浮動小数点数にし、引用符の有無も分からなくなる。`yaml.compose` で、書かれた文字と引用符と行番号を持つ形のまま読み、検証してから Decimal か整数にする。spec §3 の書き方（1行のかっこ、空の `value: `、`未定`）で、文字のまま取れることを確かめた（PyYAML 6.0.3）。

検証で spec に書かれていない場合は、次のとおりにする。

| 場合 | 扱い |
| --- | --- |
| 同じ番号か同じ項目が2回書かれている | どちらが正しいか決められないので、その番号を「ルールを読み取れない」にする |
| 知っている番号に、知らない項目がある（例：PL-1 に `max`） | 「PL-1.max は未対応」と出し、必要な項目がそろっていれば判定は続ける |
| `rules` の1つの番号の値のうち1つでも `未定` | その番号の全体を「値が未定」にする |
| `common`、`excluded_sectors`、`B-310`、`B-501`、`bond_yield.value` に `未定` | 数値（業種の並び）でない値として「ルールを読み取れない」にする。spec が `未定` を許すのは `rules` の値だけ |

文章のルール2つは、先頭の `---` で囲まれた範囲の `version:` の行だけを読む。

### 1.5 保存した行から値を取る決まり
保存済みの8社（銀行を除く）の全年度で行を見て決めた（2026-12-25、読み取りだけ）。

| 値 | 行の見分け方 | 確かめたこと |
| --- | --- | --- |
| 借入のまとめた行 | `merged_items` に、借入の4科目と社債のうち2つ以上がある行 | 9433 は2019年3月期から、7202 は2025年3月期から、流動と固定に1行ずつ。5016 は流動だけ。同じ行が2つの区分に出る例はない |
| 固定負債のまとめた行 | 上の行のうち、含む科目に長期借入金があり、短期借入金と1年内返済予定の長期借入金がない行。流動と固定が1行にまとまった年度は、長期の分を分けられないので BS-9 を「データ不足」にする | 9433・7202 は `BondsAndBorrowingsNCLIFRS` |
| リース負債の行 | 対応表（`item_map.toml`）のリース債務の要素名。まとめた行がリース債務も含むときは足さない（2回数えない） | 5016・7202・9433 とも、まとめた行がある年度は流動と固定の両方がある。9433 の2019年3月期だけは行も保存値もなく「データ不足」 |
| 明細表の長期のリース | `debt_schedule.classify` が「1年超」とした行の合計 | 5801 は「リース債務」と「リース負債」の2行に分かれるので、足す |
| 棚卸資産の合計 | `merged_items` に3つの科目を全部含む行。名前では探さない | 5802 の古い年度は「たな卸資産」と書かれている |
| 支払利息（キャッシュ・フロー） | 名前を `normalizeName` で整えて「支払利息」と一致し、区分が営業活動（小計の前の区分を含む）の行 | 9433 は2019年3月期から、5016 は全年度にある。7202 の2025年3月期からと、9433 の2017・2018年3月期にはなく「データ不足」 |

### 1.6 書き込みと中断
- 一時フォルダは `data/evaluate/` の中に作る。同じ場所なので、名前を変えるだけで結果が一度に現れる。変える先がすでにあれば `-2`、`-3` と進める。
- Ctrl+C を含むすべての例外で一時フォルダを消す。中断は「中断しました」と標準エラーに出し、終了コード1。
- 命令は1つずつ動かす（README の決まり [確定]）。2つ同時に動かすと、後の実行が前の実行の一時フォルダを消しうる。
- ログに書けないときも評価を続けるため、`DayLog` を包んで、失敗したら標準エラーに出す（`DayLog` は変えない）。

### 1.7 文書に出す内容と、入れ物の対応
spec §3 の「結果のフォルダ」と 004-SPEC-29〜36（と、出力を決めている 02、04、05、18、19）が「出す」とする内容を並べ、入れ物の欄と突き合わせた。欄の形は §2.5。`run` は `EvaluateRun`、`ev` は1社の `Evaluation`。「決まった文」は、文書のファイルが持つ文字。

`summary.md`（`buildSummary(run)`）

| 番号 | 出す内容 | 入れ物の欄 |
| --- | --- | --- |
| 1 | 実行日時 | `run.startedAt` |
| 2 | 指定した証券コード（会社の表の順もこれ） | `run.codes` |
| 3 | 成功と失敗の件数、「失敗0件」 | `run.evaluations`、`run.failures` |
| 4 | 証券コード、社名、業種 | `ev.saved.company`。失敗の会社は `FailedCompany.code`・`name`・`sector` |
| 5 | 状態と失敗の理由 | `FailedCompany.reasons` |
| 6 | 直近の決算期 | `ev.saved.latestPeriodEnd` |
| 7 | B-310 | `ev.total.status` |
| 8 | BS、PL・CF の合格数/全体 | `ev.total.bsPassed`・`bsJudged`・`plcfPassed`・`plcfJudged` |
| 9 | データ不足の項目数 | `ev.total.missingCount` |
| 10 | 株価、株価の日付 | `ev.saved.latestPrice` |
| 11 | 3つの価格 | `ev.valuation.fair`・`tentative`・`main` |
| 12 | 価格の区分、出せない理由 | `ev.valuation.zone`・`zoneReason` |
| 13 | ルールの版 | `run.rules.versions` |
| 14 | ルールの読み取りの問題（ファイル名、番号） | `run.rules.problems` |
| 15 | 未対応のルール | `run.rules.unsupported` |
| 16 | 長期国債利回りの注記 | `run.rules.isBondYieldMissing` |
| 17 | `rules-params.yaml` の全文 | `run.rules.text` |

`comparison.md`（`buildComparison(run)`。`sc` は `run.comparisons` の1つ、`col` は `sc.columns` の1つ）

| 番号 | 出す内容 | 入れ物の欄 |
| --- | --- | --- |
| 18 | 業種 | `sc.sector` |
| 19 | 項目の名前と値 | `col.label`・`unit`・`values` |
| 20 | 順位 | `col.ranks` |
| 21 | 中央値、中央値との差 | `col.median`・`differences` |
| 22 | 「3年の値」「〇年で計算」 | `col.values` の `notes` |
| 23 | 順位を出さない理由（会社ごと、列の全体） | `col.values` の `status`・`reason`、`col.problem`（「比べる相手がない」、ルールを読み取れない） |
| 24 | 会計基準、決算月が違う印 | `sc.marks` |
| 25 | 「そのまま比べられない」 | `col.marks` |
| 26 | 株価の日付が古い印と日付 | `sc.marks` |
| 27 | 比較に入れた会社 | `sc.included` |
| 28 | 外した会社と理由 | `sc.dropped`。業種の比較が作られない会社（失敗、対象外、同じ業種の指定がない）は `run.failures` と `run.evaluations` から最後の表に出す |
| 29 | 「該当なし（同じ業種の指定がない）」 | `run.comparisons` が空 |

`company-<証券コード>.md`（`buildCompanyReport(run, ev)`）

| 番号 | 章 | 出す内容 | 入れ物の欄 |
| --- | --- | --- | --- |
| 30 | 見出し | 社名、証券コード、分析日 | `ev.saved.company`、`run.startedAt` |
| 31 | 見出し | データの年度の範囲 | `ev.usedYears` |
| 32 | 見出し | 取得元 | `ev.saved.years` の `source`、`ev.saved.latestPrice.source` |
| 33 | 見出し | ルールの版、B-310、価格の区分 | 7、12、13 と同じ |
| 34 | 見出し | 未対応、ルールの読み取りの問題 | 14、15 と同じ |
| 35 | 5 | 各社の社名、決算期、粗利率、営業利益率、ROE | `run.evaluations` のうち同じ業種の会社の `saved.latestPeriodEnd` と `indicators.latest…` |
| 36 | 5 | 「未作成（005 で扱う）」「該当なし」 | 決まった文。同じ業種の会社が自社だけなら「該当なし」 |
| 37 | 6 | 粗利率、営業利益率、ROE、FCF、営業CF÷当期純利益の推移 | `ev.indicators` の `Series` |
| 38 | 6 | ROE の10年平均と最低、除いた年度 | `ev.indicators.averageReturnOnEquity`・`lowestReturnOnEquity`（`notes`） |
| 39 | 6 | ROIC の「未定」 | 決まった文 |
| 40 | 6 | 有利子負債÷営業利益、÷FCF | `ev.indicators.debtToOperatingIncome`・`debtToFreeCashFlow` |
| 41 | 6 | 設備投資、自己株式の取得、配当、のれんの推移 | `ev.indicators` の `Series` |
| 42 | 6 | 1ドル・テスト（倍と年数） | CF-4 の `Judgement.result`・`usedYears` |
| 43 | 6 | PER、PBR、FCF利回りと、過去の水準との差 | `ev.valuation.multiples` |
| 44 | 6 | OE利回り、長期国債利回り、2つの比較 | `ev.valuation.multiples`、`rates.bondYield`、`oeYieldSpread` |
| 45 | 6 | オーナー収益（直近、5年平均）、維持のための設備投資の推定方法 | `ev.indicators.ownerEarnings`、`ev.valuation.baseEarnings`、決まった文 |
| 46 | 6 | 28項目の ID、項目、実績値（直近と推移、まとめた値） | `Judgement.rule_id`・`label`・`series`・`result`・`resultLabel`・`resultUnit` |
| 47 | 6 | 判定か状態 | `Judgement.mark`・`status` |
| 48 | 6 | 理由と印 | `Judgement.reasons`・`notes`・`gaps` |
| 49 | 6 | BS の合格数/14、観点ごとの○の数 | `ev.total.bsPassed`・`bsViewPassed` |
| 50 | 6 | PL・CF の合格数/14 | `ev.total.plcfPassed` |
| 51 | 6 | データ不足の項目数、対象外の項目数 | `ev.total.missingCount`・`excludedCount` |
| 52 | 6 | B-310、×の「安全」の項目 | `ev.total.status`・`failedSafety` |
| 53 | 8 | 現在株価と日付、時価総額 | `ev.saved.latestPrice`、`ev.valuation.marketCap` |
| 54 | 8 | 3つの価格、区分、出せない理由 | 11、12 と同じ。値がない理由は `Figure.reason`・`gaps` |
| 55 | 8 | 保守的な価値、標準の価値、安全域 | `ev.valuation.conservative`・`standard`・`safetyMargin` |
| 56 | 8 | 基準オーナー収益、g1 | `ev.valuation.baseEarnings`・`growth` |
| 57 | 8 | 割引率、g2 | `ev.valuation.rates` |
| 58 | 8 | 長期国債利回りと日付、未入力の注記 | `ev.valuation.rates.bondYield`・`bondDate`、16 と同じ |
| 59 | 8 | 前提の注記、決算の合図 | 決まった文 |
| 60 | 付記A | 足りない項目と年度、影響するルール番号と価格 | `listImpacts` の `Impact` |
| 61 | 付記A | 影響する比較の列 | 同上（`run.comparisons` のうち自社の業種の `SectorComparison` を渡す。なければ `None`） |
| 62 | 付記A | 「なし」 | `listImpacts` が空 |
| 63 | 付記B | ルールの番号と版 | `Judgement.rule_id`、`ev.valuation.zoneRule`、`run.rules.versions`。価格の B-501、合格ラインの B-310、比較の C-102 は決まった文 |
| 64 | 付記B | 年度ごとの決算期、会計基準、書類 ID、取得元、取得日時 | `ev.usedYears` の `ev.saved.years`（`store.FinYear`） |
| 65 | 付記B | 直近10年の45項目の値と状態、行の名前、書類 ID | 同じ `FinYear.items`。年度の書類と違う書類 ID の値は、取得元と取得日時を `SavedCompany.origin` から引く |
| 66 | 付記B | 行から取った値：有利子負債、長期の有利子負債、棚卸資産、支払利息の年度ごとの金額と、元の行の名前、金額、書類 ID | `ev.derivedValues`（`Figure.sources`） |
| 67 | 付記B | 最新の株価の取引日、終値、取得元、取得日時 | `ev.saved.latestPrice` |
| 68 | 付記B | 年度末の株価（取引日、取得元、取得日時）、直した後の株数、時価総額 | `ev.yearEnds` |
| 69 | 付記B | 分割の倍率と権利落ち日、価格に使った外の株数 | `ev.splits`、`ev.valuation.shares` |
| 70 | 付記B | 判定ごとの理由と、使った値の名前 | `Judgement.reasons`・`inputs` |
| 71 | 付記B | 「書類 ID なし」 | 64〜66 の書類 ID が空のとき |

標準出力とフォルダ（`cli`、`output`）

| 番号 | 出す内容 | 入れ物の欄 |
| --- | --- | --- |
| 72 | フォルダのパス、成功と失敗の件数、失敗の会社と理由、「失敗0件」 | `run.folder`・`evaluations`・`failures` |
| 73 | 書けない理由 | `run.writeError` |
<!-- /EDIT:approach -->

## 2. 作る・変えるファイル
<!-- EDIT:files -->
画面のファイルはない。`assethub/data/` は変えない。

| ファイル | 何をするか | 対象SPEC |
| --- | --- | --- |
| `context/rules-params.yaml`（新規） | spec §3 の内容をそのまま書く。長期国債利回りは空 | 004-SPEC-03、004-SPEC-18 |
| `requirements.txt` | `PyYAML==6.0.3` を足す [確定]（§7 D-03） | 004-SPEC-03 |
| `assethub/db.py` | 読み取り専用で開く `connectReadOnly` を足す。今の `connect` は変えない | 004-SPEC-01、004-SPEC-02 |
| `assethub/__main__.py` | 最初の語が `evaluate` なら `evaluate.cli` に渡す。書き方の案内に `evaluate` の行を足す。`data` の動きは変えない | 004-SPEC-01 |
| `assethub/evaluate/__init__.py`（新規） | 空のファイル | 004-SPEC-01 |
| `assethub/evaluate/cli.py`（新規） | 書き方の確認、標準出力と標準エラー、終了コード、中断と予想外のエラー | 004-SPEC-01、004-SPEC-02、004-SPEC-29、004-SPEC-37 |
| `assethub/evaluate/service.py`（新規） | §1.2 の流れ、会社ごとの失敗、ログ | 004-SPEC-01、004-SPEC-02、004-SPEC-27、004-SPEC-29、004-SPEC-33、004-SPEC-38 |
| `assethub/evaluate/rules.py`（新規） | 3つのルールのファイルの読み取り、検証、止まる範囲、未対応の番号 | 004-SPEC-03、004-SPEC-04、004-SPEC-05、004-SPEC-13、004-SPEC-18 |
| `assethub/evaluate/figures.py`（新規） | 値と状態と理由の形、有効桁34の計算の設定、割り算、平均、中央値、年平均の伸び | 004-SPEC-07、004-SPEC-08、004-SPEC-10、004-SPEC-20 |
| `assethub/evaluate/saved.py`（新規） | 1社分の保存データを読み、年度を割り当て、項目を `Figure` で返す。§1.5 の行から在庫、支払利息、有利子負債、長期の有利子負債を出す | 004-SPEC-02、004-SPEC-06、004-SPEC-07、004-SPEC-11、004-SPEC-21、004-SPEC-23、004-SPEC-26 |
| `assethub/evaluate/shares.py`（新規） | 分割の倍率、株数、1株あたり利益、年度末の株価と時価総額 | 004-SPEC-12、004-SPEC-22 |
| `assethub/evaluate/indicators.py`（新規） | 年度ごとの比率の式と、項目5・6の数字（§1.3.1） | 004-SPEC-04、004-SPEC-07、004-SPEC-08、004-SPEC-10、004-SPEC-20、004-SPEC-21、004-SPEC-29 |
| `assethub/evaluate/evaluation.py`（新規） | 1社分の結果の形 `Evaluation` と、判定・項目6の数字・価格をまとめて計算する入口 `evaluateCompany` | 004-SPEC-13、004-SPEC-20、004-SPEC-29 |
| `assethub/evaluate/judging.py`（新規） | 28項目の判定、BS-2 の年度ごとの中央値、年ごとの数え方、対象外、B-310 | 004-SPEC-05、004-SPEC-06、004-SPEC-08、004-SPEC-09、004-SPEC-10、004-SPEC-13、004-SPEC-14、004-SPEC-21、004-SPEC-22、004-SPEC-23、004-SPEC-24、004-SPEC-25、004-SPEC-26、004-SPEC-27、004-SPEC-28 |
| `assethub/evaluate/valuation.py`（新規） | 基準オーナー収益、成長率、2つの価値、3つの価格、区分、安全域、バリュエーションの数字と過去の水準との差 | 004-SPEC-12、004-SPEC-15、004-SPEC-16、004-SPEC-17、004-SPEC-18、004-SPEC-19、004-SPEC-20 |
| `assethub/evaluate/comparison.py`（新規） | 業種ごとの値、順位、中央値、差、3年の値、印、外した会社。データ不足の項目と影響する判定・価格・比較の列のまとめ | 004-SPEC-30、004-SPEC-31、004-SPEC-32、004-SPEC-33、004-SPEC-35 |
| `assethub/evaluate/run.py`（新規） | 1回の実行の結果の形 `EvaluateRun` と、失敗の会社の形。`service` と文書のファイルの両方が読み込む | 004-SPEC-02、004-SPEC-29 |
| `assethub/evaluate/markdown.py`（新規） | 表示の丸めと単位、表の1行（今の `result.tableLine` を使い、`\|` と改行の扱いをそろえる） | 004-SPEC-19、004-SPEC-29 |
| `assethub/evaluate/company_report.py`（新規） | 会社ごとの文書（項目5・6・8、付記A・B）。受け取った値を文字にするだけで、計算しない | 004-SPEC-15、004-SPEC-18、004-SPEC-29、004-SPEC-34、004-SPEC-35 |
| `assethub/evaluate/overview_report.py`（新規） | 全体の一覧と比較の文書 | 004-SPEC-02、004-SPEC-04、004-SPEC-05、004-SPEC-29、004-SPEC-30、004-SPEC-33、004-SPEC-36 |
| `assethub/evaluate/output.py`（新規） | 一時フォルダに書いて名前を変える、残った一時フォルダを消す | 004-SPEC-29、004-SPEC-36、004-SPEC-37 |
| `README.md` | `evaluate` の命令、結果のフォルダ、数値のファイルの直し方、長期国債利回りの書き方、1つずつ動かすこと | 004-SPEC-01、004-SPEC-03、004-SPEC-18、004-SPEC-29 |
| `tests/evaluate_builders.py`（新規） | 架空の会社の財務・株価・ルールを一時フォルダに作る。保存は `store` の関数で行い、本物と同じ形にする | 004-SPEC-01 |
| `tests/test_evaluate_rules.py`、`tests/test_evaluate_saved.py`、`tests/test_evaluate_indicators.py`、`tests/test_evaluate_judging.py`、`tests/test_evaluate_valuation.py`、`tests/test_evaluate_comparison.py`、`tests/test_evaluate_command.py`（新規） | §4 のテスト | 004-SPEC-01〜38 |
<!-- /EDIT:files -->

## 2.5 公開するインターフェース
タスクをまたいで使う関数・型・キー名・ID などを、ここで決めます（各タスクが前のコードを見て決めると食い違うため）。
<!-- EDIT:interfaces -->
名前の付け方は今のコードと同じ（引数は `x_`、関数の中の変数は `p_`。`tests/test_naming.py` が確かめる）。「年度」は spec §1 の西暦年の整数。

| 名前 | 種類 | 形（引数・戻り値・値） | 使うタスク・SPEC |
| --- | --- | --- | --- |
| `db.connectReadOnly(x_path)` | 関数 | `sqlite3.Connection`。`file:...?mode=ro` で開く。ファイルがない、開けない、`user_version` が `SCHEMA_VERSION` と違うときは `sqlite3.Error`。何も作らない | 004-SPEC-01、02 |
| `figures.Gap` | データの形 | `label`（項目の名前）、`year`（年度）、`period_end: date \| None`（年度の保存がなければ `None`）、`status`（「データ不足」か「要確認」）、`reason` | 004-SPEC-07、35 |
| `figures.Figure` | データの形 | `value: Decimal \| str \| None`（`str` は「優先株・種類株の有無」と「劣後債の有無」の「あり」「なし」だけ。§1.3）、`status`、`reason: str \| None`、`gaps: tuple[Gap, ...]`、`notes: tuple[str, ...]`（「8年で計算」「3年の値」「棚卸資産の行を使った」など）、`sources: tuple[RowSource, ...]`（行から取った値だけ。ほかは空）。`value` があるのは `status` が「値あり」のときだけ | 全部の計算 |
| `figures.RowSource` | データの形 | 値の元になった1行。`item`（「社債」「まとめた行」「1年超のリース」など）、`row_name: str \| None`、`amount: Decimal`、`doc_id: str \| None`、`source`、`fetched_at` | 004-SPEC-11、21、23、26、34 |
| `figures.Series` | データの形 | 1つの数字の推移。`label`、`unit`（下の単位）、`points: tuple[tuple[int, Figure], ...]`（年度の古い順。保存がない年度も「データ不足」で入れる）、`problem: str \| None`（年数のルールを読めないときの文。そのとき `points` は空） | 004-SPEC-04、06、24、29 |
| 単位 | 定数 | `figures` に `YEN`（金額）、`PERCENT`、`TIMES`（倍）、`YEARS`（年）、`COUNT`（回数）、`SHARES`、`PRICE`（円。終値、1株あたり利益）、`VALUE_PER_SHARE`（円未満を切り捨てる価格）、`FLAG`（あり・なし） | 004-SPEC-19、29 |
| 状態の文字 | 定数 | `item_result` の `HAS_VALUE`・`MISSING`・`NEEDS_REVIEW` を使う。`figures` に `UNCOMPUTABLE`＝「計算できない」、`EXCLUDED`＝「対象外」、`NOT_JUDGED`＝「判定なし」、`UNDECIDED`＝「値が未定」、`UNREADABLE_RULE`＝「ルールを読み取れない」 | 004-SPEC-04、05、07、13、17、24 |
| `figures.combine(x_function, *x_figures)` | 関数 | 全部「値あり」なら `x_function` に値を渡した結果の `Figure`。なければ「データ不足」「要確認」「計算できない」の順に強い状態を採る。`gaps` と `notes` をつなぎ、`sources` はつながない（§1.3） | 004-SPEC-07 |
| `figures.ratio(x_top, x_bottom, x_year=None)` | 関数 | 両方に値があり、分母が0以下なら `UNCOMPUTABLE`、理由「〈年度〉は分母が0以下」（年度は `x_year` で渡す。年度のない計算では「分母が0以下」）。値がないときは `combine` と同じ | 004-SPEC-10 |
| `figures.exactContext()` | 関数 | `with` で使う。有効桁34、偶数への丸め | 004-SPEC-20 |
| `figures.average(x_figures)`、`figures.median(x_values)` | 関数 | 平均の `Figure`（値のないものが混ざるときは `combine` と同じ）、中央値の `Decimal` | 004-SPEC-08、27、30 |
| `figures.annualGrowth(x_series, x_averageYears)` | 関数 | `x_series` は `{年度: Decimal}`（値のある年度だけ）。3年平均どうしの年平均の伸び。平均が0以下なら `UNCOMPUTABLE`。2つの中央の年度の差が0以下なら `MISSING` | 004-SPEC-08、15、23、30 |
| `rules.RuleProblem` | データの形 | `file`、`rule_id`（「PL-1」「common.judge_years」「全部」など）、`reason` | 004-SPEC-04 |
| `rules.Rules` | データの形 | `versions: dict[ファイル名, str \| None]`、`text`（`rules-params.yaml` の全文か `None`）、`problems: tuple[RuleProblem, ...]`、`unsupported: tuple[str, ...]`、`isBondYieldMissing: bool`（利回りの欄が空） | 004-SPEC-03〜05、18、34、36 |
| `Rules.get(x_ruleId)` | 関数 | 検証を通った `RuleValues`、`RuleProblem`、`UNDECIDED` のどれか（`UNDECIDED` は `rules` の28個だけ）。番号は `rules` の28個、`B-306`、`B-310`、`B-501`、`bond_yield`、`common.<キー>`。使う側は、値を自分で補わない | 004-SPEC-04、05 |
| `rules.RuleValues` | データの形 | `values: dict[str, Decimal \| int]`、`view: tuple[str, ...]`、`names: tuple[str, ...]`（`B-306` の業種）、`date: str \| None`（`bond_yield` の日付。書かれた文字のまま。空なら `None`）。利回りが空なら `values` は空。`B-501` のキーは `conservative.discount_rate` の形につなぐ | 004-SPEC-03 |
| `rules.readRules(x_contextDir)` | 関数 | `Rules`。例外を出さない（読めないことは `problems` に入る） | 004-SPEC-03、04 |
| `saved.SavedCompany` | データの形 | `company: store.Company`、`years: dict[int, store.FinYear]`、`prices: list[store.Price]`（古い順）、`latestYear: int`、`latestPeriodEnd: date`、`latestPrice: store.Price`（終値がある最も新しい日） | 全部の計算 |
| `saved.loadCompany(x_conn, x_companies, x_code)` | 関数 | `SavedCompany`。評価できなければ `CompanyFailure(reasons)` を出す | 004-SPEC-02 |
| `SavedCompany.item(x_year, x_item)` | 関数 | 45項目の名前（`items.ITEMS`）で `Figure`。金額・株数・小数は Decimal、有無の2項目は「あり」「なし」の文字。支出の額（設備投資、配当、自己株式の取得、支払利息）は絶対値で、投資CF は符号つきのまま。年度の保存がなければ「データ不足」 | 004-SPEC-06、07 |
| `saved.inventories`、`saved.interestExpense`、`saved.totalDebt`、`saved.longTermDebt` | 関数 | どれも `(x_saved, x_year) -> Figure`。§1.5 の決まり。`sources` に、足した項目と行を全部入れる（まとめた行がない年度は、足した45項目の値と行の名前） | 004-SPEC-11、21、23、26、34 |
| `SavedCompany.origin(x_year, x_docId)` | 関数 | その書類の `(取得元, 取得日時)`。行がなければ年度（`FinYear`）のもの | 004-SPEC-34 |
| `shares.Split`、`shares.listSplits(x_saved)` | データの形、関数 | `Split(ex_date, factor: Decimal)`（権利落ち日、四捨五入した倍率）を古い順に全部返す。株数、1株あたり利益、株価を直す計算は、全部この結果を使う | 004-SPEC-12、34 |
| `shares.YearEnd`、`shares.listYearEnds(x_saved, x_years)` | データの形、関数 | 年度ごとの `year`、`price: Figure`（保存した終値）、`trade_date`、`source`、`fetched_at`、`shares: Figure`（直した後の外の株数）、`marketCap: Figure` | 004-SPEC-12、22、34 |
| `shares.adjustedYearEndPrice(x_saved, x_year)` | 関数 | 年度末の株価を、その日より後の権利落ちの倍率で割り、最新の株価と同じ基準にした `Figure`（CF-5 の推移用） | 004-SPEC-12、24 |
| `shares.sharesOutstanding(x_saved, x_year, x_date)` | 関数 | 外の株数の `Figure`。`shares.sharesIssued` は同じ引数で発行済株式数だけ（BS-13 用） | 004-SPEC-12、22 |
| `shares.yearEndPrice(x_saved, x_year)`、`shares.yearEndMarketCap(x_saved, x_year)`、`shares.adjustedEps(x_saved, x_year)` | 関数 | `Figure` | 004-SPEC-12、22 |
| `judging.Judgement` | データの形 | `rule_id`、`label`、`mark: str \| None`（「○」「△」「×」）、`status`、`result: Figure \| None`（年度ごとでなく1つにまとめて比べる値。BS-3 の伸びの差、CF-2、CF-4、CF-6 など）と、その `resultLabel`・`resultUnit`、`usedYears: tuple[int, ...]`（計算に使った年度。CF-4 の年数と CF-6 の年度を出す）、`inputs: tuple[str, ...]`（使った項目と、行から取った値の名前。例：BS-1 は「現金及び預金」「有価証券」「有利子負債」）、`series: tuple[Series, ...]`（直近5年の推移。最初が主な値。BS-5 の有形固定資産、PL-7 の1株あたり利益、BS-14 の2つの値、CF-5 の3つの値も入る。BS-11 は有無の2項目で、直近の年だけ）、`reasons: tuple[str, ...]`、`notes`、`gaps`、`view` | 004-SPEC-06〜10、21〜28 |
| `indicators` の年度ごとの関数 | 関数 | `grossMargin`、`operatingMargin`、`netMargin`、`returnOnEquity`、`freeCashFlow`、`cashConversion`（営業CF÷当期純利益）、`adjustedDebtRatio`（BS-10 の値）。どれも `(x_saved, x_year) -> Figure` | 004-SPEC-06、10、21、29、30 |
| `indicators.Indicators` | データの形 | `Series`：`grossMargins`、`operatingMargins`、`returnsOnEquity`、`freeCashFlows`、`cashConversions`、`capex`、`shareBuybacks`、`dividendsPaid`、`goodwill`。`Figure`：`averageReturnOnEquity`、`lowestReturnOnEquity`、`debtToOperatingIncome`、`debtToFreeCashFlow`、`ownerEarnings`（直近の年）、`latestGrossMargin`、`latestOperatingMargin`、`latestReturnOnEquity`（項目5の表用） | 004-SPEC-08、10、21、29 |
| `indicators.buildIndicators(x_saved, x_rules)` | 関数 | `Indicators`。§1.3.1 の決まり | 004-SPEC-04、08、10、29 |
| `judging.PeerMedian` | データの形 | `median: Decimal`、`codes: frozenset[str]`（その年度に値がある会社。自社だけかを見分ける） | 004-SPEC-27 |
| `judging.peerMedians(x_companies, x_rules)` | 関数 | `x_companies` は、同じ業種で評価できた会社の `SavedCompany` の並び（自社を含み、対象外を除く）。戻り値は `{年度: PeerMedian}`。2社未満なら `None` | 004-SPEC-27 |
| `judging.judgeCompany(x_saved, x_rules, x_peerMedians)` | 関数 | 28個の `Judgement`（BS、PL、CF の番号順）。`x_peerMedians` は `peerMedians` の戻り値 | 004-SPEC-06、27 |
| `judging.judgeTotal(x_judgements, x_rules)` | 関数 | `TotalResult(status, bsPassed, bsJudged, plcfPassed, plcfJudged, failedSafety, bsViewPassed, missingCount, excludedCount)`。`status` は「満たす」「満たさない」「判定できない」か、上の状態の文字。`bsViewPassed` は `{観点: ○の数}`、後の2つは28項目のうち「データ不足」と「対象外」の数。数は、B-310 を読めないときも入れる | 004-SPEC-13、14、29 |
| `valuation.Valuation` | データの形 | `Figure` の組：`baseEarnings`、`growth`、`conservative`、`standard`、`fair`、`tentative`、`main`、`marketCap`、`safetyMargin`、`shares`（価格に使った外の株数）、`oeYieldSpread`（OE利回り−長期国債利回り。利回りが未入力なら「データ不足」、理由「利回りが未入力」）。ほかに `rates`（`conservativeDiscount`、`standardDiscount`、`conservativeTerminal`、`standardTerminal`、`bondYield` の `Figure` と、`bondDate: str \| None`）、`zone`（区分の文字か `None`）、`zoneReason: str \| None`（区分を出せない理由）、`zoneRule`（B-502 など）、`multiples`（PER、PBR、FCF利回り、OE利回りごとの `current: Figure` と `difference: Figure \| None`。`difference` は過去の水準との差で、OE利回りにはない） | 004-SPEC-15〜19 |
| `valuation.valueCompany(x_saved, x_rules)` | 関数 | `Valuation` | 004-SPEC-15〜20 |
| `evaluation.Evaluation` | データの形 | 1社分：`saved`、`judgements`、`total`、`indicators`、`valuation`、`isExcluded`、`usedYears: tuple[int, ...]`（保存がある年度のうち直近10年。`long_years` を読めなければ全部）、`derivedValues: tuple[Series, ...]`（有利子負債、長期の有利子負債、棚卸資産、支払利息。`usedYears` の各年度）、`yearEnds: tuple[YearEnd, ...]`、`splits: tuple[Split, ...]` | 004-SPEC-29、34 |
| `evaluation.evaluateCompany(x_saved, x_rules, x_peerMedians)` | 関数 | `Evaluation`。`judgeCompany`、`judgeTotal`、`buildIndicators`、`valueCompany` を、`exactContext` の中で呼ぶ | 004-SPEC-13、20、29 |
| `comparison.SectorComparison` | データの形 | `sector`、`columns: tuple[ComparisonColumn, ...]`、`marks: dict[code, tuple[str, ...]]`（会計基準、決算月、株価の日付）、`included: tuple[code, ...]`、`dropped: dict[code, reason]` | 004-SPEC-30〜33 |
| `comparison.ComparisonColumn` | データの形 | `label`、`unit`、`values: dict[code, Figure]`、`ranks: dict[code, int]`（順位のない会社は入れない）、`median: Figure`、`differences: dict[code, Figure]`、`marks: dict[code, tuple[str, ...]]`（「そのまま比べられない」）、`problem: str \| None`（列の全体で順位を出さない理由） | 004-SPEC-30〜32 |
| `comparison.Impact`、`comparison.listImpacts(x_evaluation, x_comparison)` | データの形、関数 | `Impact(label, year, period_end, reason, affected: tuple[str, ...])` を項目と年度の順に返す。`affected` は、ルール番号、「価格」、「比較：〈列の名前〉」。状態が「データ不足」になった判定・価格・列の、「データ不足」の `Gap` だけを数える（「8年で計算」のように判定できたものは入れない）。`x_comparison` は自社の業種の `SectorComparison` か `None` | 004-SPEC-35 |
| `comparison.compareSector(x_evaluations, x_dropped, x_rules)` | 関数 | `SectorComparison`。1社だけの業種では呼ばない | 004-SPEC-30〜33 |
| `service.Deps` | データの形 | `dataDir`、`contextDir`、`clock`。鍵を持たず、`config.load_settings` を呼ばない（`.env` を読まない） | 004-SPEC-01 |
| `service.runEvaluate(x_deps, x_codes)` | 関数 | `EvaluateRun`。文書を作る前に `folder` を `None` で作り、書いた後に `folder` か `writeError` を入れたものを返す | 004-SPEC-01、02、29 |
| `run.EvaluateRun` | データの形 | `startedAt`、`codes`、`evaluations: tuple[Evaluation, ...]`（指定順）、`comparisons: tuple[SectorComparison, ...]`、`failures: tuple[FailedCompany, ...]`、`rules`、`folder: Path \| None`、`writeError: str \| None`。`run` は `service` を読み込まない。`service` と文書のファイルが `run` を読み込むので、輪にならない | 004-SPEC-02、29 |
| `run.FailedCompany` | データの形 | `code`、`name: str \| None`、`sector: str \| None`（一覧になければ `None`）、`reasons: tuple[str, ...]` | 004-SPEC-02、33 |
| `markdown.formatFigure(x_figure, x_unit)`、`markdown.formatDifference(x_figure, x_unit)` | 関数 | spec §3「表示の丸め」の文字。値がなければ状態の文字。差は符号つきで、`PERCENT` は「ポイント」 | 004-SPEC-19、29 |
| `markdown.buildTable(x_header, x_rows)` | 関数 | 表の行の `list[str]` | 004-SPEC-29 |
| `company_report.buildCompanyReport(x_run, x_evaluation)` | 関数 | 会社ごとの文書の文字。同じ業種の会社、比較の結果、ルール、分析日は `x_run` から取る（§1.7） | 004-SPEC-29、34、35 |
| `overview_report.buildSummary(x_run)`、`overview_report.buildComparison(x_run)` | 関数 | 全体の一覧と比較の文書の文字。`x_run` は書く前の `EvaluateRun`（`folder` は `None`）。§1.7 の番号1〜29 | 004-SPEC-29、30、33、36 |
| `output.writeRun(x_evaluateDir, x_startedAt, x_files)` | 関数 | `x_files` は `{ファイル名: 文字}`。作ったフォルダの `Path`。書けなければ `OSError`（一時フォルダは消してから） | 004-SPEC-29、36、37 |
| `output.removeLeftovers(x_evaluateDir)` | 関数 | `.tmp-` で始まるフォルダだけを消す | 004-SPEC-37 |
| 依存先 002-data から使うもの | 関数・型 | `store.load_companies`・`load_years`・`load_prices`・`Company`・`FinYear`・`Price`、`items.ITEMS`・`normalizeName`・`load_item_map`、`result.tableLine`、`logs.DayLog`、`clock`。`FinYear.submitted_at` は有価証券報告書の提出日時。値の取得元と取得日時は、同じ `doc_id` の行（`Row`）から引く。どれも今のコードにある | 004-SPEC-01、02、12、34、38 |
| 依存先 003-debt-zero から使うもの | 関数・定数 | `debt_schedule.classify`、`extract.DEBT_SECTION`、`item_result.DEBT_ITEMS`・`HAS_VALUE`・`MISSING`・`NEEDS_REVIEW`。どれも今のコードにある | 004-SPEC-07、11、26 |
<!-- /EDIT:interfaces -->

## 2.8 図
この機能に必要な図だけを Mermaid で描きます（データ構造・データの流れ・処理の流れ・状態の移り方）。
<!-- EDIT:diagrams -->
実行の流れ（§1.2）。

```mermaid
flowchart TD
  A[証券コード] --> B{書き方は正しいか}
  B -- いいえ --> X[使い方を出す。終了コード2]
  B -- はい --> C[古いログと残った一時フォルダを消す]
  C --> D[ルールのファイルを読む]
  D --> E[保存データを読み取り専用で読む]
  E --> F[会社ごとの計算、業種の中央値、比較、文書の文字]
  F --> G{予想外のエラーが出た会社があるか}
  G -- ある --> H[その会社を失敗にして外す]
  H --> F
  G -- ない --> I[一時フォルダに全部書く]
  I --> J[実行日時の名前に変える]
  I -- 書けない・中断 --> K[一時フォルダを消す。終了コード1]
```

データの流れ。計算のファイル（`indicators`、`judging`、`valuation`、`evaluation`、`comparison`）は、文書のファイルを知らない。

```mermaid
flowchart LR
  P[rules-params.yaml ほか2つ] --> R[rules]
  DB[(assethub.db)] --> S[saved / shares]
  R --> I[indicators]
  S --> I
  R --> J[judging]
  S --> J
  R --> V[valuation]
  S --> V
  I --> J
  I --> V
  I --> E[evaluation]
  J --> E
  V --> E
  E --> C[comparison]
  E --> U[run]
  C --> U
  R --> U
  U --> M[company_report / overview_report]
  M --> O[output]
  O --> F[data/evaluate/実行日時/]
```
<!-- /EDIT:diagrams -->

## 3. データ構造の変更
<!-- EDIT:data -->
保存データ（`data/assethub.db`）の表、列、行は変えない。移行は要らない。増えるのは次のファイルだけ。

| 置くもの | 形 |
| --- | --- |
| `context/rules-params.yaml` | spec §3 の内容。Git で管理する |
| `data/evaluate/YYYY-MM-DD_HHMMSS/` | `summary.md`、`comparison.md`、`company-<証券コード>.md`。Git に入らない（`.gitignore` の `/data/`） |

元に戻すときは、結果のフォルダを手で消し、プログラムを前の版にする。保存データは変わらないので、コピーから戻す必要はない。
<!-- /EDIT:data -->

## 4. テストの方針
どの種類のテストで、どのコマンドで動かすかを書きます（config.json の test_command）。
<!-- EDIT:testing -->
テストは `python -m pytest`、書き方の確認は `python -m ruff check . --extend-exclude docs/backup`、網羅率は config の `coverage_command`（80%以上）。どれもネットワークにつながない（`tests/conftest.py` が外への接続を止める）。固定データは架空の会社の値で、一時フォルダの保存データに `store` の関数で入れる。本物の `data/` と `.env` は使わない。ルールは、`context/` の3つのファイルを一時フォルダに写して書き換える。テストの名前には受け入れ条件の番号（`test_004_AC_…`）を付ける。

### 4.1 自動テスト
| ファイル | 確かめること | 受け入れ条件 |
| --- | --- | --- |
| `test_evaluate_rules.py` | 読み取り、検証、止まる範囲、未対応 | 004-AC-04-01〜04-04、05-01、05-02、19-02、29-04 |
| `test_evaluate_saved.py` | 年度の割り当て、状態の引き継ぎ、§1.5 の行、分割 | 004-AC-06-03、07-02、11-01〜11-03、25-01、28-01、28-02、34-03 |
| `test_evaluate_indicators.py` | 項目5・6の数字（§1.3.1）。年数の不足、分母が0以下、ルールを読めないとき、対象外の会社 | 直接の番号はない。テストの名前は `test_004_SPEC_08_…`、`test_004_SPEC_10_…`、`test_004_SPEC_29_…` とする |
| `test_evaluate_judging.py` | 28項目の境目、数え方、年数の不足、分母が0以下、対象外、B-310 | 004-AC-03-02、06-01、06-02、06-04、07-01、07-03、07-04、08-01〜08-03、09-01〜09-04、21-01〜21-03、22-01〜22-20、22-22〜22-30、23-01、23-02、24-01〜24-03、27-01、27-03〜27-05、33-01〜33-04、34-01、34-02 |
| `test_evaluate_valuation.py` | 価格の式、成長率、割引率、区分、出せない理由 | 004-AC-10-01〜10-03、19-01、20-01〜20-03、25-02、25-03、26-01〜26-03、27-02、29-01〜29-03、29-05、31-03 |
| `test_evaluate_comparison.py` | 順位、同じ順位、中央値、差、印、3年の値、外した会社 | 004-AC-13-01〜13-03、14-01〜14-03、15-01〜15-03、30-01〜30-05 |
| `test_evaluate_command.py` | 命令を最後まで動かし、文書、終了コード、残るファイルを見る | 004-AC-01-01〜01-03、02-01〜02-03、03-01、03-03、12-01、12-02、16-01、16-02、17-01〜17-03、18-01、18-02、22-21、31-01、31-02、32-01、32-02 |

非機能要件は `test_evaluate_command.py` で確かめる。

| 要件 | 確かめ方 |
| --- | --- |
| NFR-01 | 9社×10年度×2,442取引日の固定データで、命令が60秒以内に終わる |
| NFR-02 | 時計を止めて2回実行し、フォルダ名のほかは全部の文書が一致する |
| NFR-03 | 偽の `.env` を置き、設定を読む関数を呼ぶと失敗するようにして実行する。偽の値が文書とログにない |
| NFR-04 | 実行の前後で、保存データのファイルのバイトが同じ。通信は `conftest.py` が止める |
| NFR-05 | 91日前のログは消え、91日前の結果のフォルダは残る。ログに始め、終わり、会社の失敗がある |
| NFR-06 | 書く途中で `OSError` と `KeyboardInterrupt` を起こし、前の結果のバイトが同じで、`.tmp-` が残らない |

受け入れ条件に出ない境目も、次の場合を1つずつテストにする。

| 場合 | 期待する結果 |
| --- | --- |
| `Evaluation` と `SectorComparison` の中の値を全部たどる | 浮動小数点数が0個（004-SPEC-20） |
| `rules-params.yaml` に同じ番号が2回／引用符つきの数値／`1e-1`／割引率が g2 と同じ／`border_years` が `pass_years` と同じ | どれもその番号だけ「ルールを読み取れない」 |
| PL-1 に `max` を足す／PL-1 の `min` を `未定` にする | 「PL-1.max は未対応」で判定は続く／「値が未定」で B-310 の全体に入らない |
| `common.average_years` だけがない／`excluded_sectors` がない | BS-3、価格、比較の利益の伸びだけが止まる／財務の判定、価格、比較の順位が止まる |
| `buffett-analysis.md` がない／`rules-comparison.md` に `version` がない | 財務の判定と価格が止まる／比較の順位だけが止まる。どちらも終了コード1 |
| 保存データのファイルがない／SQLite でないファイル／表の版が違う | 全社が失敗で理由「保存データを開けない」。保存データのファイルは作られない |
| 3社のうち1社で、中央値を出した後の計算に予想外のエラーを起こす | その会社だけが失敗で、残る2社の中央値と順位に、失敗した会社の値が入らない（§1.2） |
| 3社のうち1社で、保存データを読む途中に予想外のエラーを起こす | その会社だけが失敗で、残る2社の結果が出る |
| ROE の値がある年度が10／9／5／4 | 平均と最低が印なし／「9年で計算」／「5年で計算」／「データ不足」 |
| 10年度のうち自己資本が0以下の年度が1つ／6つ | その年度を除いた平均と最低に「9年で計算」と除いた年度が付く／「データ不足」 |
| 直近の年の営業利益が0／FCF が負／有利子負債が「データ不足」 | 有利子負債÷営業利益が「計算できない」／有利子負債÷FCF が「計算できない」／どちらも「データ不足」 |
| 営業CF 100億円、投資CF −30億円 | FCF は70億円（投資CF を絶対値にしない） |
| 財務が3年度だけの会社の推移 | 直近5年のうち保存がない2年度は「データ不足」で、0や前の年の値が入らない |
| `common.long_years` だけがない | ROE の10年平均と最低が「ルールを読み取れない」。5年の推移は出て、付記B は保存がある年度を全部出す |
| 銀行業の会社 | 項目6の推移と比率は値か状態が出る。基準オーナー収益、成長率、OE利回り、1ドル・テストは「対象外」 |
| 項目5の表で、直近の年と5年平均の ROE が違う会社 | 直近の年の値が載る |
| 値のそろう3社（2社は同じ業種）、対象外の1社、失敗の1社を命令で実行する | §1.7 の番号1〜72 の内容が、対応する文書か標準出力に全部ある。「該当なし」「なし」などの条件つきの内容は、その条件の固定データで見る |
| 同じ業種の2社のうち1社で、投資CF が直近の年だけ「データ不足」 | 付記A に「投資CF」とその年度が、「比較：現金を生む力」と対で出る（004-SPEC-35） |
| 3年度だけの会社で、比較の ROE に「3年の値」で順位が付く | 付記A の影響に、比較の利益の伸びは出て、比較の ROE は出ない |
| 同じ業種の指定がない会社で、投資CF が「データ不足」 | 付記A に比較の列が出ない |
| 借入の個別の項目が「データ不足」で、まとめた行が流動 200億円・固定 300億円、リース負債が 10億円・20億円（9433 の形） | 付記B に、有利子負債 530億円と、4つの行の名前、金額、書類 ID が出る。長期の有利子負債は 320億円と2つの行 |
| まとめた行がない年度／棚卸資産の合計の行を使う年度／支払利息をキャッシュ・フローから取る年度 | 付記B に、足した項目ごとの名前と金額／「棚卸資産」の行の名前と金額／「支払利息」の行の名前と金額が、書類 ID と一緒に出る |
| 1株→6株の分割（権利落ち日 2026-03-30）がある会社／分割がない会社 | 付記B に倍率6と 2026-03-30、直した後の株数が出る／「なし」と出る |
| 年度末の株価を使う会社 | 付記B に、年度ごとの取引日、終値、取得元、取得日時、時価総額が出る |
| 訂正報告書から取った値がある年度／書類 ID のない「データ不足」の値 | その値の書類 ID と取得日時は訂正報告書のもの／「書類 ID なし」 |
| 5年平均の中に、分母が0以下の年度がある／値のない年度もある | 平均は「計算できない」で、比較では順位から外れて理由が出る。g1 は0／「データ不足」 |
| 棚卸資産の行を使った年度がある BS-3 | 理由の欄に、使ったことが出る（`notes` が計算の後も残る） |
| OE利回り 5% で利回り 2%／利回りが未入力 | 比較は +3.0ポイント／「データ不足」 |
| 利回りの日付が `2026-12-25`／空 | そのまま出る／「日付：未入力」 |
| 一覧にあるが株価がない会社／一覧にない会社 | 全体の一覧に社名と業種が出る／社名と業種は「-」 |
| CF-4 と1ドル・テストを10年度と8年度で出す | 倍の値と、使った年数が出る |
| 1株→2株の分割の前後をまたぐ CF-5 | 分割の前の年度末の株価が半分になって出る |
| BS-11：片方が「あり」でもう片方に値がない／片方が「なし」でもう片方に値がない | ×／「データ不足」 |
| `common.judge_years`、`B-310` の値、`B-501` の値、`bond_yield.value` を `未定` にする | どれも「ルールを読み取れない」 |
| 権利落ち日が、決算期末以前の取引日の後ろから2番目の日／3番目の日 | 倍率を掛ける／掛けない（004-SPEC-12） |
| 調整係数が `0.3333333333333333`／1株→1.1株の分割／2株→1株の併合 | 倍率は3／1.1／0.5。株数の1株未満は切り捨て |
| 同じ年度に決算期が2件ある（決算期の変更） | 終了日が新しい方を使う |
| 決算期末の月に取引日がない | 年度末の時価総額を出さない |
| まとめた行がリース債務も含む | リース負債の行を足さない（2回数えない） |
| まとめた行が流動と固定で1行 | 有利子負債は出る。BS-9 は「データ不足」 |
| 長期のリースの行が明細表に2行ある（5801 の形） | 2行を足す |
| 財務活動の区分だけに「支払利息」の行がある | PL-5 は「データ不足」 |
| 比較で2社が同じ値 | 同じ順位で、次の順位は飛ぶ |
| 社名に `\|` がある | 表の列が崩れない |
| ログのフォルダに書けない | 標準エラーに理由が出て、結果は残る |
| 前の実行の `.tmp-` のフォルダがある | 次の実行の始めに消える |
| `data` の命令 | 今のテストを直さずに通る |

### 4.2 人による確認
| 番号 | すること | 対象 |
| --- | --- | --- |
| H-1 | 本物の保存データで9社を実行し、文書を読む。項目名と単位が読み取れ、「データ不足」などが0と区別できるかを見る | 004-AC-12-03 |
| H-2 | フジクラ（5803）の3つの価格を、AI がこのプログラムを使わずに別に作った計算の表と見比べる（計算の途中の値も出す） [確定]（§7 D-08） | G-03 |
| H-3 | 長期国債利回りと日付を `rules-params.yaml` に書き、もう一度実行して、値が文書に出るかを見る | 004-SPEC-18 |
| H-4 | 自動バックアップを作っていないことを見る | NFR-07 |

3つの価格に使う値は、8035、5803、5802、5801、8136、7202 の6社で直近の年までそろっている。9433 は有価証券がなく、5016 は年数が足りないので「データ不足」になる見込み（2026-12-25、保存データの読み取りで確認）。
<!-- /EDIT:testing -->

## 5. 検討して採用しなかった案
<!-- EDIT:rejected -->
作りの案イ・ウは §1.1。

| 案 | 利点 | 採らなかった理由 |
| --- | --- | --- |
| YAML を読む部分を自分で作る | 新しい部品が要らない | 人が PyYAML を足すと決めた。自分で作ると、決まった書き方しか読めず、人が書き足したときに正しい YAML でも読めないことがある。その分のテストも要る |
| 数値のファイルを TOML にする | Python に入っている機能で読める | ファイルは `context/rules-params.yaml` と人が決めた（constitution） |
| `yaml.safe_load` で読んでから Decimal にする | 短い | 浮動小数点数を通る（004-SPEC-03 に反する）。引用符つきの数値を見分けられず、同じ番号が2回あっても気づかない |
| 計算の結果を、文書のほかにデータの形でも残す | 画面（007）で過去の実行を表にできる | 人が「読む文書だけ」と決めた。過去の実行は、画面でも文書のまま見せることになる |
| 今の `db.connect` で開く | 足す関数がない | ファイルがないと作ってしまう（004-SPEC-02 に反する） |
| 予想外のエラーの会社を、中央値に入れたまま進める | やり直しが要らない | 失敗した会社の値が、ほかの会社の BS-2 に残る。やり直しても1分の目標に影響しない |
| 項目6の数字を `company_report.py` で計算する | ファイルが1つ減る | 画面で使い直せず（§1.1）、有効桁34の設定の外で計算することになる |
| 「あり」「なし」を1と0に直して持つ | `Figure` の値が Decimal だけになる | 数として計算に入ってしまい、文書で「あり」「なし」に戻す決まりも要る |
| 会社ごとの文書を、できた順に実行のフォルダへ書く | 途中の結果が見える | 中断したときに半端な結果が残る（004-SPEC-37 に反する） |
| `assethub/data/` に、まとめた行を読む関数を足す | 行の読み方が1か所に集まる | 動いている取得の部分を変えることになる。評価だけの決まりなので、評価の側に置く |
<!-- /EDIT:rejected -->

## 6. 決定ログ
<!-- EDIT:decision-log -->
| 日付 | 決定 | 理由・却下した案 | 決定者 |
| --- | --- | --- | --- |
| 2026-12-25 | 計算と文書を分ける（§1.1 の案ア） | 画面で作り直さずに使うため。却下: 項目ごとに一緒に作る、SQL か pandas | AI |
| 2026-12-25 | 保存データは読み取り専用で開き、1つの取引で全社を読む | 保存データを変えず、途中で値が変わらないため。却下: 今の `db.connect` | AI |
| 2026-12-25 | 会社の計算で予想外のエラーが出たら、その会社を外して計算をやり直す | 失敗した会社の値を中央値に残さないため。却下: 入れたまま進める | AI |
| 2026-12-25 | 同じ番号が2回あれば「ルールを読み取れない」、知らない項目は「未対応」、一部だけ `未定` なら番号の全体を「値が未定」とする | spec に書かれていない場合を、別の値で補わない・無視しない決まり（004-REQ-04、05）に合わせた | AI |
| 2026-12-25 | 流動と固定が1行にまとまった年度は、BS-9 を「データ不足」とする。まとめた行がリース債務も含むときは、リース負債の行を足さない | 長期の分を推測しない。2回数えない。今の9社に当たる年度はない | AI |
| 2026-12-25 | Ctrl+C は終了コード1とする | spec の終了コードは0、1、2だけのため | AI |
| 2026-12-25 | 項目5・6の数字は `indicators.py` で計算し、`Evaluation` に入れる。1社分の結果の形は `evaluation.py` に置く | plan の確認の A-01、B-02、B-05。却下: `company_report.py` で計算する | AI |
| 2026-12-25 | 文書に出す内容73件と入れ物の欄の対応を §1.7 に決める。1回の実行の結果の形は `run.py` に置き、文書を作る関数はそれだけを受け取る | plan の確認の A-03、A-04、B-06。渡し忘れをなくすため。却下: 文書ごとに要る値だけを引数で渡す | AI |
| 2026-12-25 | 値がないときの状態は「データ不足」「要確認」「計算できない」の順に強い | plan の確認の B-07。004-SPEC-07 の順に、「計算できない」を最後に足した | AI |
| 2026-12-25 | 有無の2項目は「あり」「なし」の文字のまま `Figure` に入れる | plan の確認の A-02。却下: 1と0に直す | AI |
| 2026-12-25 | 対象外の業種の会社にも項目6の数字を出す。価格の前提（基準オーナー収益、成長率、OE利回り）と1ドル・テストは「対象外」とする | 004-SPEC-13 が「対象外」とする範囲に合わせた。却下: 項目6を全部「対象外」にする | AI |
| 2026-12-25 | D-03：数値のファイルを読むために PyYAML を足す | 却下: 読む部分を自分で作る（正しい書き方でも読めないことがある） | 人 |
| 2026-12-25 | D-08：本物のデータで3つの価格を手計算と見比べる会社は、フジクラ（5803）。計算の表は AI が別に作る | 決算日の直前に株の分割があり、赤字の年もあるので、間違いが出やすい。却下: 東京エレクトロン、両方 | 人 |
<!-- /EDIT:decision-log -->

## 7. 質問の記録
人に聞いたことと答えです。質問の一覧は質問集（config.json の question_context が指すファイル）にあります。状態は「回答」「スキップ」「対象外」「未回答」のどれかです。「スキップ」は人が決めないと選んだところで、後の工程でも細かく決めません。
<!-- EDIT:questions -->
| 番号 | 聞いたこと | 状態 | 答え（人の言葉のまま）・対象外の理由 |
| --- | --- | --- | --- |
| D-01 | データをどこに置くか | 回答 | 「自分の PC で、Claude Code から命令で呼び出し、結果をファイルで受け取る」（request.md §7 R-16） |
| D-02 | 今あるデータの形を変える・消すことがあるか | 対象外 | 保存データは読むだけで、形も中身も変えない（承認済みの 004-SPEC-01） |
| D-03 | 数値のファイル（YAML）を読むための無料の部品（PyYAML）を1つ足してよいか | 回答 | 「足す」（2026-12-25） |
| D-04 | 今ある機能の動きが変わるところがあるか | 対象外 | `data` の命令の動きは変えない。命令の書き方を間違えたときの案内に、`evaluate` の行が増えるだけ |
| D-05 | 同時に2か所で使うことがあるか | 回答 | 「1つずつ動かす」（002 の plan.md §7 D-05） |
| D-06 | 壊れたとき・失敗したときに、どこまで元に戻せるようにするか | 回答 | 「残さない（途中で閉じた実行の結果は残さない。評価の実行では通信しない）」（request.md §7 R-10）。「自動バックアップは作らない」（constitution） |
| D-07 | 将来増やしたいこと・増えそうな量 | 回答 | 「一度に比べる企業の数の上限は、取得にかかる時間を段階①で測ってから決める」（request.md §7 R-07）。「先に分析が動くことを確かめ、画面はその後に作る。」（同 R-18） |
| D-08 | 本物のデータで3つの価格を手計算と見比べる会社を、どれにするか | 回答 | 「フジクラ 5803」（2026-12-25） |
| D-09 | 作り方の案が複数あるとき、どれにするか（§1.1 の案ア〜ウ） | 回答 | 「分析の部分は画面から切り離して作り、④で作り直さずに使えるようにする。」（request.md §1）。合うのは案アだけ |
<!-- /EDIT:questions -->
