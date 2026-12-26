# plan：005-judgement

> どう作るかを決めます。constitution.md と違う点と、この機能だけの判断を書きます。
> 書くことがない章は「特になし」と書きます（実装計画の工程は飛ばしません。別の AI が確認し、高リスクのときだけ人が承認します）。

## 1. 方針
<!-- EDIT:approach -->
新しいフォルダ `assethub/judge/` に作り、財務の判定・価格・比較は 004 の関数をそのまま呼びます。`[確定]` は人の回答で決まった点です（§7）。印のない行は AI の設計判断です。

### 1.1 作りの案の比較 [確定]（D-09）

| 案 | 利点 | 欠点 | 扱い |
| --- | --- | --- | --- |
| ア. `assethub/judge/` を新しく作り、004 の計算の関数を呼ぶ | 計算が1か所。`evaluate` の出力を変えずに済む。③④からも使える | 004 のファイル3つに小さな変更が要る（§1.7） | 採用 |
| イ. `assethub/evaluate/` に足す | フォルダが増えない | 通信と確定の処理が、通信しない 004 に混ざる。`evaluate` の出力を壊しやすい | 没案 |
| ウ. `evaluate` の結果のファイル（Markdown）を読む | 004 のコードに触らない | 切り捨てた後の価格しか読めず、005-SPEC-19 の「切り捨てる前の値」と比べられない | 没案 |

### 1.2 実データで確かめたこと（2026-12-26、読み取りだけ、通信なし）

保存済みの9社の直近5年、有価証券報告書42件と訂正17件の59件です。

| 確かめたこと | 結果 |
| --- | --- |
| 読み取り | 59件とも、002 の `xbrl.read_filing` で読めた（合計 11.4秒） |
| 6つの部分の文章 | 要素名で取り出せる。例外は1件（5801 の2022年3月期に「役員の状況」の要素がない。報酬はある） |
| 事業ごとの売上と利益 | 8316 以外の全書類で取れ、売上の合計が書類の合計と合う（差は百万円未満の端数）。8316（銀行）は外部売上の値がなく「データ不足」になる |
| 単一の事業 | 専用の要素で分かる（7202 の2022〜2025年3月期、8035 の2024〜2026年3月期） |
| 訂正報告書 | 9433 は訂正で事業の売上と利益が変わる。置き換えが効く |
| 役員の報酬、持株、大株主 | 有価証券報告書42件とも取れる。持株数の合計が、個人の合計と端数を超えて違うのは2件（5801 の2025年3月期、8316 の2026年3月期の執行役） |
| 004 の計算 | 9社で 1.25秒（書き込みなし）。NFR-01 の1分に余裕がある |

### 1.3 書類からの取り出し方

書類の文章は `Fact.value` の HTML です。タグを外し、段落を行に、表の行を「|」区切りの行にして保存します。文字は変えません。

| 部分 | 要素（`jpcrp_cor:`、文章は末尾 `TextBlock`） |
| --- | --- |
| 事業の内容 | `DescriptionOfBusiness` |
| 事業等のリスク | `BusinessRisks` |
| 経営方針 | `BusinessPolicyBusinessEnvironmentIssuesToAddressEtc` |
| 経営者による分析 | `ManagementAnalysisOfFinancialPositionOperatingResultsAndCashFlows` |
| 役員の状況と報酬 | `InformationAboutOfficers` と `RemunerationForDirectorsAndOtherOfficers`。「役員の状況」と「役員の報酬」の2行に分けて保存し、片方だけのときは、ある方を保存し、ない方の名前と「書類から取り出せない」の理由を出す [確定]（追加-05） |
| 大株主の状況 | `MajorShareholders` |
| 報酬の総額、人数 | `TotalAmountOfRemunerationEtc…`、`NumberOfDirectorsAndOtherOfficersRemunerationEtc…`（どちらも `…ByCategoryOfDirectorsAndOtherOfficers`）。区分の名前は行の名前。「うち社外取締役」の行もそのまま出し、足し算しない |
| 役員の持株数の合計 | `NumberOfSharesHeldOrdinarySharesInformationAboutDirectorsAndCorporateAuditors` の、メンバーのない値。`…Proposal`（総会後の案）は使わない。執行役の表（`…InformationAboutExecutiveDirectors`）は別の行に出し、足さない（兼任者がいるため） |
| 大株主の名前、比率 | `NameMajorShareholders`、`ShareholdingRatio`（No1〜No10 のメンバー） |

役員の持株数は、書類の合計をそのまま出します。個人の合計と大きく違うときは、「個人の合計と合わない」の印と個人の合計を添えます [確定]（追加-06）。「大きく違う」は、差が「1,000株×人数」を超えるときです（千株単位の書類で出る端数の差を除くため。調べた42件では、上の2件だけに印が付く）。個人の値がない書類では比べません。

事業ごとの業績は次の決まりで取ります。

1. 当年の期間で、`OperatingSegmentsAxis` のメンバーだけを持つ値を使う。
2. 売上は `RevenuesFromExternalCustomers`、`SalesToExternalCustomersIFRS`、`RevenueFromExternalCustomersIFRS` のどれか。利益は、行の名前に「セグメント利益」「セグメント損失」「セグメント損益」を含む値で、その行の名前を利益の名前にする。
3. 事業は、会社独自のメンバーで外部売上を持つものと、標準の「報告セグメントに含まれない事業」（名前は「その他」）。合計、調整額、全社のメンバーは除く。
4. 事業の名前は、ZIP の `_lab.xml`（名称リンク）の日本語名。002 の `Filing` はメンバーの名前を持たないので、生ファイルから本機能で読む。
5. 事業の値がなく、単一の事業を示す要素（`DescriptionOfFactThatCompanysBusinessComprisesSingleSegment`、IFRS は末尾 `IFRS`）があれば「単一の事業」。どちらもなければ「データ不足」。

### 1.4 訂正と保存（`judge fetch`）

- 元の書類と訂正を別々の書類として保存し、読むときに部分ごとに重ねる。提出の新しい訂正で「値あり」の部分を優先し、なければ元の書類を使う。新しい訂正が出たら、その1件だけを読んで足せばよく、保存済みの行を書き換えない。
- 書類の選び方は 002 の `documents.loadCompany` と `correctionsOf`、ダウンロードと生ファイルの再利用は `data.service.readDocument` を使う。
- 1社分を読み終えてから、1つのトランザクションで書く。ダウンロードに失敗した年度だけを除いて書き、会社は失敗に数える。次の `judge fetch` は、ない書類だけを取る。

### 1.5 AI に渡す材料 [確定]（追加-01〜03）

案 C を採用します。文字数は、実データで測った1社分です。

| 案 | 9社の範囲 | 利点 | 欠点 |
| --- | --- | --- | --- |
| A. 5年分の全文 | 10.3万〜38.8万字 | 抜けがない | 同じ文が年ごとに繰り返される。1回で読み切れない恐れが最も大きい |
| B. 5年分。前の新しい年と同じ行は省く | 7.4万〜23.8万字 | 変わった文は全部残る | 5801、7202、8316 はまだ多い |
| C. 最新の年は6部分の全部。前の4年は事業、リスク、経営方針、経営者による分析の、新しい年と違う行だけ（採用） | 5.9万〜12.7万字 | 事業の変化を追え、量は A のおよそ半分（30〜57%） | 前の年の役員と大株主の文章を AI が読まない |
| D. 最新の年だけ | 2.8万〜6.4万字 | 最も速い | 5年分を材料にした意味がなくなる |

- C と D の数は、経営者による分析の数字の行を省いた値です。5016 は書類が2年分だけです。
- 保存する材料（DB）は5年分の全文です。省くのは作業ファイルだけで、省いた部分と年度を作業ファイルの冒頭に書きます。
- `/judge-draft` は、会社ごとに別のサブエージェントに任せ、1社ずつ順に行う。ほかの会社の文章が混ざらず、1社の失敗が次に響かない。

経営者による分析の表は、「数字の欄」が1つでもある行を作業ファイルから省き、「数字の行を省いた」と書きます [確定]（追加-02、追加-08）。constitution の「AI に財務の数字を読み取らせない」に合わせます。「数字の欄」は次の順で決めます（全角と半角をそろえ、空白を除いてから見る）。

1. 欄に「。」があれば文とみなし、数字の欄に数えない。
2. 欄から次を除く：年度・年月日・期（`2026年3月期`、`2025年度`、`第125期`、`2026/3`）、注の番号（`※1`、`注2`）、項目の番号（`①`、`(1)`、`1.`）。
3. 数字が1つでも残れば数字の欄とする。符号（△、▲、+、−）、％、括弧、単位の有無や、単位が別の欄にあることは問わない。

| 例 | 扱い |
| --- | --- |
| 「前期営業利益 \| 320,663 \| 百万円」「価格対応 \| +360」「USD/JPY \| 150.8円（152.5円）」「ベース経費 \| 2022年度実績比▲200億円」 | 省く |
| 「2025年3月期 \| 2026年3月期 \| 比較増減」 | 残す（見出しだけで、金額がない） |
| 「① 資産 \| …前連結会計年度末比2,223億円増加の…となりました。」 | 残す（文） |

有価証券報告書42件で試すと、この章の2,749行を省き、数字を含んで残った表の行は67行で、期の見出し、「2022年度実績比横ばい」のように年度のほかに数字がない行、文だけでした。**表の外の文と、表の中の文にある数字は残ります。** ほかの部分（経営方針の目標、役員の報酬、大株主など）の表も省きません。これらは指示ファイルで書き写しを禁じます。

指示ファイル（`judge-draft.md`）で、AI の文に書くことを禁じる数字は次のとおりです。

- 財務と価格の数字（005-SPEC-10）。
- 役員の報酬の総額と人数、役員の持株数、大株主の持株比率（005-REQ-31、amendments の 005-SPEC-10）。`finance.management` では、数字を使わず言葉で評価し、数字はプログラムが項目6の表に出すと書く。

### 1.6 定性評価ファイル

- 読むときは全部の値を文字のまま読む（`yaml.BaseLoader` を元にし、同じキーの重なりをエラーにする）。`no`、日付、証券コードの先頭の0が別の型に変わらない。
- 書くときは `allow_unicode`、キーの順を保ち、長い文章は `|` の形にする。同じフォルダの一時ファイルに書き終えてから `os.replace` で名前を変える。書いた文字が読み直して一致することは、試して確かめた。
- `confirm` と `save-draft` はファイルを書き直すので、利用者が書いた `#` の注記は残らない。README に書く。
- `save-draft` は、手で直した未確定の下書きも置き換える。README に「直しを残したいときは、先に確定する」と書く [確定]（追加-07）。
- 証券コードは英数字だけの語かを確かめてからパスに使う。違えば、ファイルを見に行かず終了コード1。

### 1.7 004 への小さな変更 [確定]（D-04）

| ファイル | 変更 |
| --- | --- |
| `evaluate/rules.py` | `TOP_KEYS` に7項目を足し、「未対応」に出さない。値の読み取りの失敗は `Rules.problems` に入れない（`evaluate` の終了コードを変えない） |
| `evaluate/company_report.py` | `buildCompetitors` と `buildPricing` に、定性の2列と決算の合図を渡す引数を足す。渡さないときは今と同じ文字 |
| `evaluate/output.py` | `writeRun` が、名前にフォルダを含むファイル（`qualitative/…`）も書けるようにする |

`rules-params.yaml` の版が2になるので、`evaluate` の結果に出る版と付記の全文は変わります。計算は変わりません。

### 1.8 `judge run` の流れ

1. ルールを読む（004 の `readRules` と、7項目の `readJudgeRules`）。
2. `loadCompanies`、`calculateRun` で判定、価格、比較を出す。
3. 会社ごとに、定性評価と材料を読み、買収基準、合図、区分、理由を出す。1社の思わぬ失敗は、その会社だけを失敗にして続ける。
4. 前の実行の `verdicts.json` を新しい順に読み、会社ごとに最初に見つかった区分と比べる。
5. 業種の結論を出す。その業種に失敗の会社が1社でもあれば「投資対象なし」は出さない。
6. 全部の文書を文字で作り終えてから、`writeRun` で書く。

失敗の会社は、004 の `loadCompanies` が返す理由で分けます。

| 会社 | 区分 | `verdicts.json` と比較 |
| --- | --- | --- |
| 保存した財務か株価がない | 「判定できない（データ不足）」。`evaluation` は空で、レポートは作らない | 入れる。前の実行と比べる |
| 一覧にない、思わぬ失敗 | なし。失敗として理由を出す | 入れない。比べず、理由を出す |
| `C-201`、`C-203`、`rules-comparison.md` が読めないときの全社 | なし。「ルールを読み取れない」と出す | 入れない。比べず、理由を出す |

ログ（005-SPEC-31）は、`service.py` が `run`、`save-draft`、`confirm` の分を、`fetching.py` が `judge fetch` の分を書きます。どれも始め、終わり、成功、会社ごとの失敗と理由を書き、始めに90日を超えたログを消します。`qualitative.py` はログを持たず、`service.runSaveDraft` と `runConfirm` が呼びます。書けないときは 004 の `SafeLog` が標準エラーに出して続けます。

`list`、`draft`、`save-draft`、`confirm`、`run` は `config.py` を読み込まず、鍵も通信も持たない `Deps` を使います。鍵と通信を持つのは `judge fetch` だけです。

### 1.9 業種の名前 [確定]（追加-04）

保存した一覧は、情報･通信業、電気･ガス業、石油･石炭製品、ガラス･土石製品、倉庫･運輸関連業、証券･商品先物取引業の6つで半角の「･」を使っています。spec の33個（全角の「・」、「証券、商品先物取引業」）と文字のまま比べると、この6業種は0社になります。半角と全角の「・」、「、」の違いだけをそろえてから、完全に一致するかを見ます。
<!-- /EDIT:approach -->

## 2. 作る・変えるファイル
<!-- EDIT:files -->
| ファイル | 何をするか | 対象SPEC |
| --- | --- | --- |
| `assethub/__main__.py`（変える） | `judge` を足す。案内の行が増える | 005-SPEC-02 |
| `assethub/judge/__init__.py`（新規） | 空のファイル | 005-SPEC-03 |
| `assethub/judge/cli.py`（新規） | 6つの命令の書き方の確認、表示、終了コード | 005-SPEC-01、005-SPEC-02、005-SPEC-03、005-SPEC-04、005-SPEC-09、005-SPEC-11、005-SPEC-14、005-SPEC-29 |
| `assethub/judge/sectors.py`（新規） | 33業種の名前、表記のそろえ方、業種の会社の一覧とその文書 | 005-SPEC-01、005-SPEC-02 |
| `assethub/judge/extraction.py`（新規） | 1つの書類から、6つの文章と4つの数字を取り出す（通信もDBも使わない） | 005-SPEC-05、005-SPEC-06、005-SPEC-07 |
| `assethub/judge/material_store.py`（新規） | 材料の表を作る、書く、訂正を重ねて読む | 005-SPEC-04、005-SPEC-05、005-SPEC-08 |
| `assethub/judge/fetching.py`（新規） | 書類の選択、ダウンロード（002 の EDINET の取得処理を呼ぶ）、1社ずつの保存、結果の文書、`judge fetch` のログ | 005-SPEC-04、005-SPEC-05、005-SPEC-08、005-SPEC-31 |
| `assethub/judge/rules.py`（新規） | 7項目と B-507 の行の読み取り、止まる範囲 | 005-SPEC-18、005-SPEC-24 |
| `assethub/judge/qualitative.py`（新規） | 定性評価の欄の定義、検査、読み書き、下書きの保存、確定 | 005-SPEC-11、005-SPEC-12、005-SPEC-13、005-SPEC-14、005-SPEC-15、005-SPEC-16、005-SPEC-17 |
| `assethub/judge/drafting.py`（新規） | 上限の確認、材料の作業ファイル（数字の行を省く。§1.5）、空の下書き、参考の結果 | 005-SPEC-09 |
| `assethub/judge/criteria.py`（新規） | 買収基準の6つ | 005-SPEC-21 |
| `assethub/judge/signals.py`（新規） | 決算の合図の5つ | 005-SPEC-22 |
| `assethub/judge/verdict.py`（新規） | 区分、仮の結果、理由、優れている点と劣っている点、業種の結論 | 005-SPEC-19、005-SPEC-20、005-SPEC-23、005-SPEC-27、005-SPEC-28 |
| `assethub/judge/history.py`（新規） | `verdicts.json` の読み書き、前の実行との比較 | 005-SPEC-30 |
| `assethub/judge/company_report.py`（新規） | 会社のレポート（004 の `company_report` の部品を呼ぶ） | 005-SPEC-06、005-SPEC-07、005-SPEC-13、005-SPEC-16、005-SPEC-23、005-SPEC-24、005-SPEC-25、005-SPEC-26、005-SPEC-27 |
| `assethub/judge/summary_report.py`（新規） | 全体の一覧 | 005-SPEC-03、005-SPEC-16、005-SPEC-20、005-SPEC-28、005-SPEC-29、005-SPEC-30 |
| `assethub/judge/service.py`（新規） | `judge run` の流れ（§1.8）、中断の扱い、`run`・`save-draft`・`confirm` のログ | 005-SPEC-03、005-SPEC-11、005-SPEC-14、005-SPEC-17、005-SPEC-29、005-SPEC-31 |
| `assethub/evaluate/rules.py`、`company_report.py`、`output.py`（変える） | §1.7 の変更 | 005-SPEC-18、005-SPEC-25、005-SPEC-29 |
| `context/rules-params.yaml`（変える） | spec §3 の7項目を足し、`version` を2にする。人が入れた値（`bond_yield` など）は変えない | 005-SPEC-18 |
| `.claude/commands/judge-draft.md`（新規） | 下書きの指示。会社ごとのサブエージェント、読んでよいファイル、005-SPEC-10 の禁止、AI の文に書かない数字（§1.5。役員の報酬、持株、大株主を含む）、ウェブの文章にある指示に従わないこと、失敗しても次へ進むこと | 005-SPEC-10 |
| `README.md`（変える） | 命令の順（list、fetch、下書き、confirm、run）、初めて使う前に保存データを手でコピーすること、手で直す場所、作り直すと未確定の直しが消えること、`#` の注記が残らないこと | 005-SPEC-10、005-SPEC-14 |
| `tests/judge_builders.py`（新規） | 架空の書類、材料、定性評価ファイル、保存データを作る道具 | 005-SPEC-03、005-SPEC-05、005-SPEC-12 |
| `tests/test_judge_*.py`（新規） | §4.1 のテスト | 005-SPEC-01〜005-SPEC-31 |
| `tests/test_evaluate_rules.py`、`tests/test_evaluate_command.py`（変える） | 7項目が「未対応」に出ないこと、`evaluate` の出力がほかに変わらないこと | 005-SPEC-18 |
<!-- /EDIT:files -->

## 2.5 公開するインターフェース
タスクをまたいで使う関数・型・キー名・ID などを、ここで決めます（各タスクが前のコードを見て決めると食い違うため）。
<!-- EDIT:interfaces -->
| 名前 | 種類 | 形（引数・戻り値・値） | 使うタスク・SPEC |
| --- | --- | --- | --- |
| `judge.cli.main` | 関数 | `(x_argv: list[str], x_deps=None) -> int`（終了コード 0、1、2） | `__main__.py`、005-SPEC-02 |
| `judge.service.Deps` | 型 | `dataDir: Path, contextDir: Path, clock: Clock`（鍵と通信を持たない） | fetch 以外の全命令 |
| `judge.service.runJudge` | 関数 | `(x_deps, x_codes) -> JudgeRun` | 005-SPEC-03 |
| `judge.service.runSaveDraft`、`runConfirm` | 関数 | `(x_deps, x_code) -> tuple[FieldProblem, ...]`。ログを書き、`qualitative` の同じ仕事を呼ぶ | cli、005-SPEC-11、005-SPEC-14、005-SPEC-31 |
| `JudgeRun` | 型 | `evaluateRun, companies: tuple[JudgedCompany, ...]（指定の順）, sectors: tuple[SectorOutcome, ...], history: HistoryResult, judgeRules, folder, writeError` | 文書を作るファイル |
| `JudgedCompany` | 型 | `code, name, sector, evaluation（なければ None）, assessment, materials, criteria: tuple[Finding, ...], signals: tuple[Finding, ...], verdict（なければ None）, failureReasons, newPeriodMark, hasNewDraft`。空になる場合は §1.8 の表 | 005-SPEC-03、005-SPEC-19〜005-SPEC-27 |
| `SectorOutcome` | 型 | `sector, targets: tuple[str, ...]（「投資対象」の証券コード。割安度の大きい順）, hasNoTargets: bool（「投資対象なし」を出すか）` | 005-SPEC-28 |
| `HistoryResult` | 型 | `changes: tuple[VerdictChange, ...], newCodes（前の結果がない会社）, skipped（{証券コード: 比べない理由}）, unreadable（{フォルダ名: 理由}）` | 005-SPEC-30 |
| `VerdictChange` | 型 | `code, before, after, beforeStartedAt, afterStartedAt, beforeRules, afterRules` | 005-SPEC-30 |
| `criteria.judgeCriteria`、`signals.judgeSignals` | 関数 | `(x_evaluation, x_assessment, x_rules, x_judgeRules) -> tuple[Finding, ...]`（番号の順。基準6つ、合図5つ） | 005-SPEC-21、005-SPEC-22 |
| `verdict.concludeSectors` | 関数 | `(x_companies) -> tuple[SectorOutcome, ...]` | 005-SPEC-28 |
| `history.compareWithPrevious` | 関数 | `(x_runsDir, x_startedAt, x_versions, x_companies) -> HistoryResult` | 005-SPEC-30 |
| `history.buildVerdictsFile` | 関数 | `(x_startedAt, x_versions, x_companies) -> str` | 005-SPEC-29、005-SPEC-30 |
| `extraction.PARTS` | 定数 | 文章の7つ：`事業の内容`、`事業等のリスク`、`経営方針`、`経営者による分析`、`役員の状況`、`役員の報酬`、`大株主の状況`。数字の4つ：`事業ごとの業績`、`役員報酬の数字`、`役員の持株数`、`大株主の数字`。`役員の状況` と `役員の報酬` は、レポートと作業ファイルでは1つの部分として見せる | 005-SPEC-05〜005-SPEC-07 |
| `事業ごとの業績` の content | キー名 | `{"single": bool, "segments": [{"name", "sales", "profit", "profit_name"}]}` | 005-SPEC-06 |
| `役員報酬の数字` の content | キー名 | `{"rows": [{"category", "amount", "people"}]}` | 005-SPEC-07 |
| `役員の持株数` の content | キー名 | `{"rows": [{"group"（役員、執行役）, "total", "people_total", "people_count"}]}` | 005-SPEC-07 |
| `大株主の数字` の content | キー名 | `{"rows": [{"name", "ratio"}]}` | 005-SPEC-07 |
| `drafting.isNumberCell` | 関数 | `(x_text: str) -> bool`（§1.5 の決まり） | 005-SPEC-09 |
| `extraction.extractParts` | 関数 | `(x_filing: xbrl.Filing, x_zip: bytes) -> dict[str, PartResult]` | fetching |
| `PartResult` | 型 | `status（値あり／取り出せない）, reason, content`（文章は str。数字は下の4つの形の dict。金額、株数、人数、比率は文字の10進数で、値がなければ `null`） | 005-SPEC-05 |
| `material_store.saveCompany` | 関数 | `(x_conn, x_code, x_documents) -> None`（1トランザクション） | 005-SPEC-08 |
| `material_store.loadMaterials` | 関数 | `(x_conn, x_code) -> tuple[YearMaterial, ...]`（訂正を重ねた後。新しい順に最大5年。表がなければ空） | drafting、service |
| `YearMaterial` | 型 | `periodEnd: date, docId: str, parts: dict[str, tuple[PartResult, 出どころの書類ID]]` | 005-SPEC-05〜005-SPEC-07 |
| `qualitative.FIELDS` | 定数 | 欄の名前から、種類（文章、選択肢、一覧）、選択肢、件数。検査、空の下書き、レポートが同じ定義を使う | 005-SPEC-12 |
| `qualitative.checkAssessment` | 関数 | `(x_data) -> tuple[FieldProblem, ...]`（`name, reason`。全部の問題を返す） | 005-SPEC-12、005-SPEC-13 |
| `qualitative.readFile` | 関数 | `(x_path) -> Assessment \| None`。読めなければ `UnreadableAssessment(reason)` | 005-SPEC-16、005-SPEC-17 |
| `qualitative.saveDraft`、`confirm` | 関数 | `(x_deps, x_code) -> tuple[FieldProblem, ...]`（空なら成功） | 005-SPEC-11、005-SPEC-14 |
| `judge.rules.readJudgeRules` | 関数 | `(x_contextDir) -> JudgeRules`。`get(id)` は 004 と同じ `RuleValues \| RuleProblem` | 005-SPEC-18 |
| `Finding` | 型 | `ruleId, label, status（該当／該当しない／判定なし／確定待ち／データ不足／要確認／計算できない／対象外／ルールを読み取れない）, basis, isDraft` | criteria、signals |
| `verdict.decideVerdict` | 関数 | `(x_evaluation, x_assessment, x_judgeRules) -> Verdict`（`kind, rating, treatedAs, targetPrice, provisional, reason`） | 005-SPEC-19、005-SPEC-20 |
| `Verdict.kind` | 値 | `投資対象`、`価格待ち`、`見送り`、`判定できない` | 005-SPEC-19、005-SPEC-28、005-SPEC-30 |
| `verdicts.json` | ファイルの形 | `{"started_at": ISO日時, "rules": {ファイル名: 版}, "verdicts": {証券コード: 区分}}`。区分を出していない会社は入れない | 005-SPEC-30 |
| 作業ファイル | ファイル名 | `<コード>-material.md`、`<コード>-draft.yaml`、`<コード>-reference.md` | 005-SPEC-09、005-SPEC-10 |
| 使う（002-data）：`documents.loadCompany`、`correctionsOf`、`firstDay` | 関数 | 書類の索引の読み取り。今の形のまま | 005-SPEC-04 |
| 使う（002-data）：`data.service.Deps`、`createClient`、`readDocument`、`DocumentError`、`RawFiles`、`DayLog`、`masking.mask` | 関数・型 | ダウンロード、生ファイル、ログ。今の形のまま | 005-SPEC-04、005-SPEC-31 |
| 使う（002-data）：`db.connect`、`connectReadOnly`、`transaction`、`store.load_companies` | 関数 | 今の形のまま | 005-SPEC-01、005-SPEC-03、005-SPEC-04 |
| 使う（004-evaluate）：`service.loadCompanies`、`calculateRun`、`SafeLog`、`rules.readRules` | 関数・型 | 今の形のまま。`calculateRun` が返す `comparison.md` も使う | 005-SPEC-03、005-SPEC-09、005-SPEC-29 |
| 使う（004-evaluate）：`company_report.buildCompetitors`、`buildPricing` | 関数 | 省略できる引数を足す（`x_qualitative`、`x_signals`）。省けば今と同じ | 005-SPEC-23、005-SPEC-25 |
| 使う（004-evaluate）：`company_report.buildStrength`、`buildImpacts`、`buildSources`、`output.writeRun`、`output.removeLeftovers` | 関数 | 引数は今の形のまま | 005-SPEC-25、005-SPEC-29 |
| 使う（004-evaluate）：`saved.longTermDebt`、`indicators.adjustedDebtRatio`、`figures.exactContext`、`comparison.COLUMN_RULES` | 関数・定数 | 今の形のまま。合図の計算と、上位側の向き（負債の重さと利益の安定は小さい方が上位） | 005-SPEC-22、005-SPEC-27 |
<!-- /EDIT:interfaces -->

## 2.8 図
この機能に必要な図だけを Mermaid で描きます（データ構造・データの流れ・処理の流れ・状態の移り方）。
<!-- EDIT:diagrams -->
データの流れ。通信するのは `judge fetch` と、Claude Code のウェブ検索だけです。

```mermaid
flowchart TD
    EDINET[EDINET] --> fetch[judge fetch]
    fetch --> material[(材料)]
    saved[(財務・株価)] --> draft[judge draft]
    material --> draft
    draft --> work[作業ファイルと参考の結果]
    work --> ai[AI が下書きを記入]
    web[公開ページ] --> ai
    ai --> save[judge save-draft]
    save --> yaml[定性評価ファイル]
    yaml --> confirm[利用者が直して judge confirm]
    confirm --> yaml
    yaml --> run[judge run]
    material --> run
    saved --> run
    run --> result[実行の結果のフォルダ]
```

定性評価ファイルの `status` の移り方。`confirmed` の中身は、確定の命令だけが変えます。

```mermaid
stateDiagram-v2
    [*] --> draft: save-draft
    draft --> draft: save-draft
    draft --> confirmed: confirm（検査に通る）
    confirmed --> draft: save-draft（前の確定は残る）
    confirmed --> confirmed: draft を直して confirm
```
<!-- /EDIT:diagrams -->

## 3. データ構造の変更
<!-- EDIT:data -->
`data/assethub.db` に表を2つ足します。今ある表の形と中身は変えません [確定]（D-02）。本物の保存データで初めて `judge fetch` を使う前に、人が `data/assethub.db` を手でコピーします（§4.2 H-0。README にも書く）。

| 表 | 列 | キー |
| --- | --- | --- |
| `judge_document` | `doc_id`、`code`、`period_end`、`base_doc_id`（訂正のときだけ、元の書類）、`submitted_at`、`fetched_at` | `doc_id` |
| `judge_material` | `doc_id`、`part`（部分の名前）、`status`、`reason`、`content`（文章、または数字の JSON。形は §2.5） | `doc_id`、`part` |

- `period_end`、`submitted_at`、`base_doc_id` は、002 の索引（`edinet_document`）にもある情報を、取得した時点の写しとして持つ。訂正の決算期は索引では空で、元の書類とのつながりも 002 の決まりで求めるため、文章を取り出したときに決めた結果を残す。以後は書き換えない。
- 表は、`judge fetch` が最初に `CREATE TABLE IF NOT EXISTS` で作る。DB の版（`user_version`）は1のままにする。版を2にすると、`db.connectReadOnly` が版の違う DB を開かないので、移行が済むまで `evaluate` が動かない。
- `data/assethub.db` がなければ、`judge fetch` はファイルを作らず、`data fetch` の命令を出す。
- 表がまだないとき、`judge run` と `judge draft` は「材料を取得していない」として扱う。
- `context/rules-params.yaml` は版1から版2にする。
- `data/judge/` の下のファイルは spec §4 のとおり。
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

外部につながず、架空の書類（`tests/builders.py` の `buildXbrlZip`）と一時フォルダのデータだけを使います。鍵は偽の値です。テストの名前に受け入れ条件の ID を入れます。

| ファイル | 種類 | 受け入れ条件 |
| --- | --- | --- |
| `test_judge_sectors.py` | 単体、命令 | 005-AC-01-01〜03、005-AC-03-02 |
| `test_judge_extraction.py` | 単体 | 005-AC-04-02、005-AC-05-01〜04、005-AC-31-01、005-AC-31-02 |
| `test_judge_fetching.py` | 結合（偽の通信） | 005-AC-04-01、005-AC-04-03〜05、005-AC-11-01、005-AC-11-02 |
| `test_judge_qualitative.py` | 単体、命令 | 005-AC-07-01〜03、005-AC-08-02、005-AC-11-03、005-AC-12-01、005-AC-13-01、005-AC-14-01、005-AC-14-02、005-AC-15-02 |
| `test_judge_drafting.py` | 命令、指示ファイルの静的な検査 | 005-AC-06-02、005-AC-06-03、005-AC-10-01、005-AC-10-02、005-AC-27-01、005-AC-27-02 |
| `test_judge_criteria.py` | 単体 | 005-AC-32-01〜08 |
| `test_judge_signals.py` | 単体 | 005-AC-33-01〜11 |
| `test_judge_verdict.py` | 単体 | 005-AC-20-01〜04、005-AC-21-02、005-AC-22-01〜03、005-AC-23-01〜04、005-AC-30-01〜04 |
| `test_judge_history.py` | 結合 | 005-AC-25-01〜04 |
| `test_judge_run.py` | 命令を通した結合 | 005-AC-02-01、005-AC-02-02、005-AC-03-01、005-AC-03-03、005-AC-08-01、005-AC-09-01、005-AC-09-02、005-AC-12-02、005-AC-13-02、005-AC-15-01、005-AC-15-03、005-AC-15-04、005-AC-16-01、005-AC-16-02、005-AC-17-01、005-AC-17-02、005-AC-18-01〜03、005-AC-18-05、005-AC-18-06、005-AC-19-01〜03、005-AC-21-01、005-AC-24-01、005-AC-24-02、005-AC-26-01、005-AC-26-02、005-AC-28-01、005-AC-28-02、005-AC-29-01、005-AC-29-02、005-AC-31-03 |

受け入れ条件のほかに、実データの癖と安全のため、次を確かめます。

| 確かめること | 理由 |
| --- | --- |
| 訂正で事業の売上が変わる書類、訂正の側に部分がない書類、後から足された2つ目の訂正 | 9433、8316 の形 |
| 単一の事業の要素がある、事業の値も要素もない、外部売上がない | 7202、8035、8316 の形 |
| 役員の片方の要素だけない（ある方が残り、ない方の理由が出る）、「うち」の行 | 5801 の形 |
| 持株数の合計と個人の合計の差が、「1,000株×人数」とちょうど同じ（印なし）と、1株多い（印あり） | 5801、8316 の形 |
| 材料の作業ファイルに、最新の年は全部、前の4年は4つの部分の違う行だけが入る | §1.5 |
| 経営者による分析の表で、数字の欄が1つの行（「320,663 \| 百万円」「+360」「▲200億円」「12.5％」）と2つの行が作業ファイルに入らない。期の見出しだけの行、「。」のある文、表の外の文は残る。保存した材料には全部残る | §1.5 |
| 指示ファイルに、財務と価格の数字、役員の報酬、役員の持株数、大株主の持株比率を文に書かない指示が、それぞれある（静的な検査。`test_judge_drafting.py`） | 005-REQ-31、amendments の 005-SPEC-10 |
| 財務か株価がない会社は `verdicts.json` に入り、一覧にない会社は入らない | §1.8 |
| 半角の「･」の業種と「証券、商品先物取引業」 | §1.9 |
| 参考の結果に、金額と実績値が1つも入らない | 005-SPEC-09 |
| 証券コードに `../` を入れても、`data/judge/` の外を読み書きしない | パスに使うため |
| 材料の表がない DB で、`evaluate` と `judge run` が動く | §3 |
| 7項目を足した前後で、`evaluate` の結果が、版と付記の全文を除いて同じ | §1.7 |

| 非機能 | 確かめ方 |
| --- | --- |
| NFR-01 | 架空の9社、10年分で `judge run` が60秒以内 |
| NFR-02 | 2回実行し、日時と区分の変化の欄を除いて一致 |
| NFR-03 | 偽の鍵を入れて全命令を実行し、結果、材料、ログ、定性評価ファイル、画面に出ない |
| NFR-04 | `assethub/judge/` に `float(` と小数の直書きがないことを、構文を読んで調べる |
| NFR-05 | `save-draft`、`confirm`（`test_judge_qualitative.py`）、`fetch`（`test_judge_fetching.py`）、`run`（`test_judge_run.py`）のそれぞれで、始め、終わり、成功がログに残り、失敗では会社と理由が残る。89日と91日のログで、91日だけが消える。定性評価ファイル、材料、結果は残る。ログを書けないときも、確定と保存は終わる |
| NFR-06 | 保存、確定、結果の書き込みの途中で例外と中断を起こし、前のファイルと DB が変わらない |

### 4.2 人による確認

| 番号 | すること | 対象 |
| --- | --- | --- |
| H-0 | 本物の保存データで初めて `judge fetch` を使う前に、`data/assethub.db` を手でコピーする [確定]（D-02） | 005-SPEC-04 |
| H-1 | 5803、9433（訂正あり）、8035（単一の事業）の3社で `judge fetch` と `judge run` を実行し、事業の表、役員の報酬と持株、大株主を、EDINET の書類と見比べる [確定]（D-08） | 005-SPEC-05〜005-SPEC-07 |
| H-2 | フジクラ（5803）で `/judge-draft` を実行し [確定]（D-08）、全部の欄に下書きが入り、状態が `draft` になるかを見る。許可の確認やフックで止まらないかも見る | 005-AC-06-01 |
| H-3 | 下書きを読み、財務と価格の数字の書き写しと計算がないか、役員の報酬、持株、大株主の数字が文に入っていないか、出典のページが開けるかを見る | 005-AC-09-03、005-SPEC-10（amendments） |
| H-4 | 直して確定し、`judge run` のレポートを読む。文章の意味と、確定と下書きの区別が分かるかを見る | 005-AC-18-04 |
| H-5 | 生ファイルがない書類で `judge fetch` を実行し、実際の EDINET からダウンロードできるかを見る | 005-SPEC-04 |
| H-6 | 自動バックアップを作っていないことを見る | NFR-07 |
<!-- /EDIT:testing -->

## 5. 検討して採用しなかった案
<!-- EDIT:rejected -->
作りの案イ、ウは §1.1、AI に渡す量の案 A、B、D は §1.5 にあります。ほかの没案です。

| 案 | 採用しなかった理由 |
| --- | --- |
| 数字の行も AI に渡し、指示だけで禁じる | 人が「省く」を選んだ |
| 数字の欄が2つ以上ある行だけを省く | 「前期営業利益 320,663百万円」のような行が AI に渡る。人が「1つでもあれば省く」を選んだ |
| 数字の欄を、単位の一覧に合うものだけにする | 試すと、「2022年度実績比▲200億円」や「150.8円（152.5円）」が残った |
| 1つの会話で全社の下書きをする | 人が会社ごとに分ける方を選んだ。前の会社の文章が混ざる恐れがある |
| 業種の名前を文字のまま比べる | 6業種が0社になる |
| 役員の片方がなければ、部分の全体を「取り出せない」にする | 取れた文章まで捨てることになる |
| 持株数の合計が合わない書類で、合計だけを出す、または数字を出さない | 書類の誤りに気づけない、または書類の値が見られない |
| 作り直す前の下書きを別のファイルに残す | 仕様の変更が要る。前の確定は残る |
| DB の版を2にして移行する | 移行が済むまで `evaluate` が保存データを開けない。表を足すだけなら版を変えずに済む |
| 材料を別の SQLite ファイルか、文章のファイルに残す | spec §4 と constitution の「SQLite の1ファイル」に合わない |
| 訂正の内容で、元の書類の行を上書きする | 元の内容が消え、訂正が取り下げられたときに戻せない |
| 数字の材料を、事業、役員、大株主の3つの表に分ける | 検索や集計をしないので、表が増えるだけになる |
| 事業の名前を本文の表から読む | 表の形が会社ごとに違う。名称リンクなら、調べた書類の全部で取れた |
| 銀行の「連結粗利益」を売上の代わりに使う | 外部の顧客への売上高ではない（005-SPEC-06）。「データ不足」にする |
| 役員の持株数を、個人の数の合計で出す | 書類の合計と違う数字を作ることになる。兼任者を二重に数える恐れもある |
| 定性評価の読み書きに、注記を残せる部品（ruamel.yaml）を足す | 新しい依存が増える。残らないのは `#` の注記だけ |
| 複数の会社の下書きを同時に行う | 失敗した会社の区別と、書きかけの扱いが難しくなる。spec は「1社ずつ順に」 |
<!-- /EDIT:rejected -->

## 6. 決定ログ
<!-- EDIT:decision-log -->
| 日付 | 決定 | 理由・却下した案 | 決定者 |
| --- | --- | --- | --- |
| 2026-12-26 | 材料は書類ごとに保存し、訂正は読むときに重ねる | 訂正が後から出ても1件足すだけで済む。却下：上書き | AI |
| 2026-12-26 | 数字の材料は JSON の文字で1つの表に入れる | 部分ごとに形が違い、検索しない。却下：表を3つに分ける | AI |
| 2026-12-26 | 7項目の読み取りは `judge/rules.py` に分け、失敗を `evaluate` の問題に数えない | 005-SPEC-18 のほかに `evaluate` を変えないため | AI |
| 2026-12-26 | 定性評価の YAML は、全部の値を文字として読む | 自動の型の変換で、書いた文字が変わるのを防ぐ | AI |
| 2026-12-26 | 定性評価の欄の定義は `qualitative.FIELDS` の1か所に置く | 検査、空の下書き、レポートで欄が食い違わない | AI |
| 2026-12-26 | 思わぬ失敗の会社がある業種では「投資対象なし」を出さない | その会社が見送りとは言えない（005-SPEC-28） | AI |
| 2026-12-26 | 指示ファイルに、ウェブの文章にある指示に従わないことを書く | 公開ページの文に、命令の形の文が混ざることがある | AI |
| 2026-12-26 | 新しい部品は足さない | 標準ライブラリと、004 で足した PyYAML で足りる | AI |
| 2026-12-27 | 新しいフォルダ `assethub/judge/` に作り、004 の計算を呼ぶ（D-09） | 却下：`evaluate` に足す、結果の文書を読む | 人 |
| 2026-12-27 | AI に渡す材料は、最新の年は全部、前の4年は4つの部分の変わった行だけ（追加-01） | 却下：全文、同じ行だけ省く、最新の年だけ | 人 |
| 2026-12-27 | 経営者による分析の表の数字の行は、作業ファイルから省く（追加-02） | 却下：渡して指示だけで禁じる | 人 |
| 2026-12-27 | 下書きは会社ごとに別の AI に、1社ずつ任せる（追加-03） | 却下：1つの会話で行う | 人 |
| 2026-12-27 | 保存データに表を2つ足す。初めて使う前に人が手でコピーする（D-02） | 却下：コピーしない、表を足さない | 人 |
| 2026-12-27 | 004 を §1.7 の範囲で変える（D-04） | 却下：変えない | 人 |
| 2026-12-27 | 業種の名前は、「･」「・」「、」の違いをそろえて比べる（追加-04） | 却下：文字のまま比べる | 人 |
| 2026-12-27 | 役員の状況と報酬は、ある方を保存し、ない方は理由を出す（追加-05） | 却下：全体を「取り出せない」にする | 人 |
| 2026-12-27 | 持株数は書類の合計を出し、個人の合計と大きく違えば印と個人の合計を添える（追加-06） | 却下：合計だけ、数字を出さない | 人 |
| 2026-12-27 | 「大きく違う」の線は、差が「1,000株×人数」を超えるとき | 千株単位の端数の差を除く。42件で、違いの大きい2件だけに印が付くことを確かめた | AI |
| 2026-12-27 | 本物のデータの確認は、数字が 5803、9433、8035、下書きが 5803（D-08） | 却下：5803 だけ | 人 |
| 2026-12-27 | 手で直した未確定の下書きも仕様どおり置き換え、README で注意する（追加-07） | 却下：別のファイルに残す | 人 |
| 2026-12-27 | 経営者による分析の表は、数字の欄が1つでもあれば行を省く（追加-08） | 却下：2つ以上ある行だけ省く | 人 |
| 2026-12-27 | 「数字の欄」は、年月・期と、注や項目の番号を除いても数字が残る欄。「。」のある欄は文とみなして残す（§1.5） | 有価証券報告書42件で試し、表の欄に金額や比率が残らない（文を除く）ことを確かめた。却下：単位の一覧で決める | AI |
| 2026-12-27 | 指示ファイルで、役員の報酬、持株、大株主の数字を文に書くことも禁じ、静的な検査と H-3 で確かめる | 005-REQ-31。計画の確認の指摘（amendments の 005-SPEC-10） | AI |
| 2026-12-27 | `save-draft` と `confirm` のログは `service.py` が書く | `qualitative.py` を検査と読み書きだけにする。計画の確認の指摘 | AI |
| 2026-12-27 | 財務か株価がない会社の「判定できない」も `verdicts.json` に入れて比べる | 「判定できない」は4つの区分の1つ（005-SPEC-03、005-SPEC-30） | AI |
<!-- /EDIT:decision-log -->

## 7. 質問の記録
人に聞いたことと答えです。質問の一覧は質問集（config.json の question_context が指すファイル）にあります。状態は「回答」「スキップ」「対象外」「未回答」のどれかです。「スキップ」は人が決めないと選んだところで、後の工程でも細かく決めません。
<!-- EDIT:questions -->
| 番号 | 聞いたこと | 状態 | 答え（人の言葉のまま）・対象外の理由 |
| --- | --- | --- | --- |
| D-01 | データをどこに置くか | 回答 | 「自分の PC。Claude Code から命令で呼び出し、結果をファイルで読む」（承認済みの requirements.md U-01） |
| D-02 | 今ある保存データのファイルに、材料の表を2つ足してよいか | 回答 | 「足してよい。使う前に手でコピー」（2026-12-27） |
| D-03 | 新しい部品や有料のサービスを使ってよいか | 対象外 | 新しい部品も有料のサービスも足さない。下書きは「Claude Code で作る」（request.md 追加-02） |
| D-04 | `evaluate` の動きと部品の変更を、§1.7 の範囲でしてよいか | 回答 | 「よい」（2026-12-27） |
| D-05 | 同時に2か所で使うことがあるか | 回答 | 「1つずつ動かす」（002-data の plan.md §7 D-05） |
| D-06 | 壊れたとき・失敗したときに、どこまで元に戻せるようにするか | 回答 | 「残りを続け、できた分は残す」「前の確定を残す」（request.md R-10、R-11）。「自動バックアップは作らない」（constitution） |
| D-07 | 将来増やしたいこと・増えそうな量 | 回答 | 「下書きは1回10社まで」（request.md R-07） |
| D-08 | 本物のデータで人が確かめる会社を、どれにするか | 回答 | 「数字は3社、下書きはフジクラ1社」（2026-12-27）。3社は 5803、9433、8035 |
| D-09 | 作り方の案が複数あるとき、どれにするか（§1.1 の案ア〜ウ） | 回答 | 「新しいフォルダで作り、評価の計算を呼ぶ」（2026-12-27） |
| 追加-01 | AI に渡す材料の量（§1.5 の案 A〜D） | 回答 | 「最新年は全部＋前の4年は変わった行」（2026-12-27） |
| 追加-02 | 経営者による分析の表の、数字の行を AI に渡すか | 回答 | 「省く」（2026-12-27） |
| 追加-03 | 会社ごとに別の AI に任せるか | 回答 | 「会社ごとに別の AI に1社ずつ」（2026-12-27） |
| 追加-04 | 業種の名前の表記の違いをそろえてよいか（§1.9） | 回答 | 「そろえる」（2026-12-27） |
| 追加-05 | 役員の状況と報酬の、片方だけ取り出せないとき | 回答 | 「ある方を保存し、ない方は理由を出す」（2026-12-27） |
| 追加-06 | 役員の持株数の合計が、個人の合計と大きく違うとき | 回答 | 「書類の合計＋印＋個人の合計」（2026-12-27） |
| 追加-07 | 手で直した未確定の下書きを、作り直しで置き換えてよいか | 回答 | 「仕様どおり置き換え、説明書で注意」（2026-12-27） |
| 追加-08 | 数字の表を省く線（数字の欄が1つの行も省くか） | 回答 | 「数字の欄が1つでもあれば表の行を省く」（2026-12-27） |
<!-- /EDIT:questions -->
