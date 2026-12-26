# tasks：004-evaluate

> 1つのタスクは、1回の TDD（red → green → refactor）で終わる大きさにします。
> すべての AC と SPEC が、どれかのタスクの「対象AC」「対象SPEC」に入るようにします。

## 1. タスク
<!-- EDIT:tasks -->
| ID | やること | 対象AC | 対象SPEC | テストのファイル | 先に終わらせるタスク |
| --- | --- | --- | --- | --- | --- |
| 004-T-01 | ルールの読み取り（正しいとき）。`context/rules-params.yaml` を spec §3 の内容で新しく作る（長期国債利回りは空）。`requirements.txt` に `PyYAML==6.0.3` を足して環境に入れる。`assethub/evaluate/__init__.py`（空）と `rules.py` を作る。`readRules`、`Rules`、`RuleValues`、`RuleProblem`（形だけ）。3つのファイルの版と全文、`yaml.compose` で書かれた文字から Decimal か整数にする読み方（浮動小数点数を通さない）、`B-501` のキーのつなぎ方、`B-306` の業種、`bond_yield` の空欄と日付。呼ぶたびにファイルを読み直す | 004-AC-04-04、004-AC-19-02 | 004-SPEC-03 | tests/test_evaluate_rules.py | なし |
| 004-T-02 | ルールの検証と止まる範囲（`rules.py`）。spec §3 の検証の決まり、plan §1.4 の表（同じ番号が2回、知らない項目、一部だけ `未定`、`rules` 以外の `未定`）、引用符つき、指数表記、割引率が g2 以下、`border_years` が `pass_years` 以上。`Rules.get` が番号ごとに `RuleValues`、`RuleProblem`、`UNDECIDED` を返す。ファイルがない、YAML でない（番号は「全部」）、版が読めない文章のルール、未対応の番号（PL-99、PL-1.max）、利回りの欄が数値でない（B-501）、`isBondYieldMissing` | 004-AC-04-01、004-AC-04-02、004-AC-04-03、004-AC-05-01、004-AC-05-02、004-AC-29-04 | 004-SPEC-04、004-SPEC-05、004-SPEC-13、004-SPEC-18 | tests/test_evaluate_rules.py | 004-T-01 |
| 004-T-03 | `figures.py` を作る。`Gap`、`Figure`、`RowSource`、`Series`、単位と状態の定数、`combine`（状態の強さは データ不足、要確認、計算できない の順。理由は採った状態の最初のもの。`gaps` と `notes` は重なりを除いてつなぎ、`sources` はつながない）、`ratio`（分母が0以下の理由）、`exactContext`（有効桁34、偶数への丸め）、`average`、`median`、`annualGrowth`（3年平均どうし。平均が0以下は計算できない、中央の年度の差が0以下はデータ不足） | 004-AC-07-01 | 004-SPEC-07、004-SPEC-08、004-SPEC-10、004-SPEC-20 | tests/test_evaluate_saved.py | 004-T-01 |
| 004-T-04 | 保存データを読む。`db.connectReadOnly`（ファイルがない、SQLite でない、表の版が違うときは `sqlite3.Error`。何も作らない）。`saved.py` を作り、`SavedCompany`、`loadCompany`（`CompanyFailure` の理由は「一覧にない」「保存した財務がない」「保存した株価がない」）、年度の割り当て（同じ年度は終了日が新しい方）、直近の年度と最新の終値、`item`（状態と理由の引き継ぎ、保存がない年度はデータ不足、支出の額は絶対値で投資CF は符号つき、有無の2項目は文字、整数は Decimal）、`origin`。架空の会社を `store` の関数で保存する `tests/evaluate_builders.py` を作る | 004-AC-07-02 | 004-SPEC-01、004-SPEC-02、004-SPEC-06、004-SPEC-07 | tests/test_evaluate_saved.py、tests/evaluate_builders.py | 004-T-03 |
| 004-T-05 | 有利子負債（`saved.totalDebt`、`saved.longTermDebt`）。plan §1.5 と spec §3「有利子負債の出し方」。まとめた行がある年度とない年度、固定負債のまとめた行、リース負債の行、明細表の「1年超」の行の合計（2行あれば足す）、まとめた行がリース債務も含むときは足さない、流動と固定が1行にまとまった年度は長期の分がデータ不足。`sources` に足した項目と行を全部入れる | 004-AC-25-01、004-AC-34-03 | 004-SPEC-11、004-SPEC-26 | tests/test_evaluate_saved.py、tests/evaluate_builders.py | 004-T-04 |
| 004-T-06 | 行から取る残りの2つ（`saved.inventories`、`saved.interestExpense`）。3科目がそろわない年度は3つを全部含む合計の行を使い `notes` に残す（名前では探さない）。支払利息は損益計算書の値、なければ営業活動の区分の「支払利息」の行。財務活動の区分の行、「金融費用」「利息の支払額」は使わない。`sources` を付ける | 004-AC-28-02 | 004-SPEC-21、004-SPEC-23 | tests/test_evaluate_saved.py、tests/evaluate_builders.py | 004-T-05 |
| 004-T-07 | `shares.py` を作る（分割と株数）。`Split`、`listSplits`、`sharesIssued`、`sharesOutstanding`、`adjustedEps`。倍率は1÷調整係数を小数第6位で四捨五入。年度末の株数は、権利落ち日が決算期末以前の取引日の後ろから2番目以後の倍率だけ掛けて1株未満を切り捨てる。1株あたり利益は提出日より後の倍率で割る。**plan の確認の B-10**：掛ける倍率の対象の期間（株数は上の取引日から D まで、1株あたり利益は提出日の後から D まで）に調整係数が「データ不足」の取引日があれば、株数と1株あたり利益を「データ不足」（理由「株価の調整係数がない」）にする。`listSplits` の結果は欠けを含まないので、各関数が `x_saved` の株価から確かめる。このテストを必ず入れる（期間の外の欠けは影響しないことも確かめる） | 004-AC-11-01、004-AC-11-02、004-AC-11-03 | 004-SPEC-12 | tests/test_evaluate_saved.py、tests/evaluate_builders.py | 004-T-04 |
| 004-T-08 | 年度末の株価と時価総額（`shares.py`）。`yearEndPrice`（決算期末日以前で同じ月の最後の取引日の終値。なければ出さない）、`yearEndMarketCap`、`adjustedYearEndPrice`（最新の株価と同じ基準）、`YearEnd`、`listYearEnds`。自己株式数がない年度は時価総額を出さない。B-10：調整係数の欠けが期間内にあれば、時価総額と直した後の株価も「データ不足」（理由「株価の調整係数がない」）にするテストを入れる | 004-AC-11-01 | 004-SPEC-12、004-SPEC-22 | tests/test_evaluate_saved.py、tests/evaluate_builders.py | 004-T-07 |
| 004-T-09 | `indicators.py` を作る（年度ごとの比率）。`grossMargin`、`operatingMargin`、`netMargin`、`returnOnEquity`（年度末の自己資本）、`freeCashFlow`（営業CF＋投資CF。投資CF は符号つき）、`cashConversion`、`adjustedDebtRatio`。分母が0以下は「計算できない」 | 004-AC-28-01 | 004-SPEC-10、004-SPEC-20、004-SPEC-21 | tests/test_evaluate_indicators.py | 004-T-04 |
| 004-T-10 | 項目5・6の数字（`indicators.Indicators`、`buildIndicators`、plan §1.3.1）。直近5年の推移（保存がない年度はデータ不足）、ROE の10年平均と最低（10／9／5／4年度、自己資本が0以下の年度を除いて `notes` に書く）、有利子負債÷営業利益と÷FCF（直近の年）、支出の額とのれんの推移、オーナー収益、項目5用の直近の年の値。年数のルールを読めないときは「ルールを読み取れない」とし、直近の年だけの数字は出す | 004-AC-06-02 | 004-SPEC-04、004-SPEC-08、004-SPEC-10、004-SPEC-29 | tests/test_evaluate_indicators.py、tests/evaluate_builders.py | 004-T-02、004-T-05、004-T-09 |
| 004-T-11 | `judging.py` を作る。`Judgement` と `judgeCompany`（この時点では、作った番号だけを番号順に返し、後のタスクで足す）、直近5年の年度ごとの数え方（4年以上○、3年△、2年以下×）、値がない年度と「要確認」、分母が0以下の年度、ルールの「読み取れない」「値が未定」の扱いを作り、比率の6項目 PL-1、PL-2、PL-4、PL-5、PL-6、CF-3 を判定する | 004-AC-07-02、004-AC-21-01、004-AC-21-02、004-AC-21-03、004-AC-22-16、004-AC-22-17、004-AC-24-01、004-AC-27-01、004-AC-27-03、004-AC-28-01、004-AC-28-02 | 004-SPEC-07、004-SPEC-09、004-SPEC-10、004-SPEC-21 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-02、004-T-06、004-T-09 |
| 004-T-12 | 年度ごとの残り（BS-2 を除く）。BS-1（借金がない）、BS-5（営業CFが0以下は満たさない。有形固定資産の推移）、BS-9、BS-10、BS-14（2つの値の推移） | 004-AC-03-02、004-AC-22-01、004-AC-22-09、004-AC-22-10、004-AC-27-04、004-AC-27-05、004-AC-34-01、004-AC-34-02、004-AC-34-03 | 004-SPEC-09、004-SPEC-10、004-SPEC-26 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-05、004-T-11 |
| 004-T-13 | BS-2 と `peerMedians`、`PeerMedian`。年度ごとの中央値以下を数える。同じ業種の指定がなければ「判定なし（同じ業種の指定がない）」、直近5年のどれかで値のある会社が自社だけならデータ不足 | 004-AC-06-04 | 004-SPEC-27 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-12 |
| 004-T-14 | 10年で見る数え方（直近10年だけを使う。10は印なし、5〜9は「〇年で計算」、5未満はデータ不足）と、BS-3（合計の行を使った `notes` が残る）、BS-12、PL-7（直した後の1株あたり利益の推移） | 004-AC-06-03、004-AC-11-03、004-AC-22-02、004-AC-22-03、004-AC-22-08、004-AC-22-11、004-AC-22-12、004-AC-22-24、004-AC-33-01、004-AC-33-02、004-AC-33-04 | 004-SPEC-08、004-SPEC-23 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-06、004-T-07、004-T-13 |
| 004-T-15 | BS-6、BS-11（有無の2項目を直接見る。どちらかが「あり」なら×、「あり」がなく値のないものがあればデータ不足）、PL-8（分母が0以下の年度は10%を超えた年）、CF-1 | 004-AC-07-03、004-AC-22-04、004-AC-22-05、004-AC-22-06、004-AC-22-07、004-AC-22-13、004-AC-22-14、004-AC-22-15 | 004-SPEC-10、004-SPEC-28 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-14 |
| 004-T-16 | CF-2 と CF-4（合計と時価総額の増加。内部留保の欠けはデータ不足、合計が0以下は×。`usedYears` と年数の印） | 004-AC-22-18、004-AC-22-19、004-AC-22-23、004-AC-33-03 | 004-SPEC-08、004-SPEC-10 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-08、004-T-15 |
| 004-T-17 | BS-13。10年のうち1年でも0.5%以上なら○、自己株式数がない年度は発行済株式数で見る、分からない年があればデータ不足と年度、「要確認」だけが残る場合は「要確認」 | 004-AC-22-20、004-AC-22-22、004-AC-22-25、004-AC-22-26、004-AC-22-27、004-AC-22-28、004-AC-22-29、004-AC-22-30 | 004-SPEC-22 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-16 |
| 004-T-18 | 判定しない6項目 BS-4、BS-7、BS-8、PL-3、CF-5、CF-6（○△×なしの「判定なし」、直近と推移。CF-6 は使った年度、5年未満や間の欠けはデータ不足、分母が0以下は計算できない） | 004-AC-07-01、004-AC-23-01、004-AC-23-02 | 004-SPEC-24、004-SPEC-25 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-08、004-T-17 |
| 004-T-19 | 28項目のまとめと B-310（`judgeTotal`、`TotalResult`）。対象外の業種（銀行業、保険業。「その他金融業」は対象外でない）は28項目と B-310 を「対象外」、値が未定と判定なしは全体に数えない、合格率と「安全」の×、6未満は「判定できない」、観点ごとの○の数、データ不足と対象外の数。`excluded_sectors` か `buffett-analysis.md` を読めなければ財務の判定を止める。`common`・`B-310`・番号ごとの読めないときは、その範囲だけを止める | 004-AC-04-01、004-AC-05-01、004-AC-06-01、004-AC-06-02、004-AC-07-04、004-AC-08-01、004-AC-08-02、004-AC-08-03、004-AC-09-01、004-AC-09-02、004-AC-09-03、004-AC-09-04、004-AC-23-02、004-AC-24-02、004-AC-24-03 | 004-SPEC-05、004-SPEC-06、004-SPEC-13、004-SPEC-14 | tests/test_evaluate_judging.py、tests/evaluate_builders.py | 004-T-18 |
| 004-T-20 | `valuation.py` を作る（価格の式）。`Valuation`、`valueCompany` で、基準オーナー収益、g1（低い方、上限、負か計算できないときは0、伸びの年度が5未満はデータ不足）、2つの価値（1年目から成長）、3つの価格（小数第6位で四捨五入）、外の株数。表の割引率を使う。B-10：調整係数の欠けが期間内にあれば、価格も「データ不足」（理由「株価の調整係数がない」）になるテストを入れる | 004-AC-10-01、004-AC-10-03、004-AC-19-01、004-AC-25-01、004-AC-25-03、004-AC-26-01、004-AC-26-02、004-AC-26-03 | 004-SPEC-15、004-SPEC-16、004-SPEC-20 | tests/test_evaluate_valuation.py、tests/evaluate_builders.py | 004-T-02、004-T-05、004-T-07、004-T-09 |
| 004-T-21 | 割引率、出せない理由、区分（`valuation.py`）。長期国債利回り＋上乗せと表の値の大きい方、利回りが未入力、区分（B-502、B-504〜506。切り捨てる前の値で比べる）、データ不足と要確認（足りない項目と年度）、計算できない、対象外、ルールを読み取れない（`B-501`、`bond_yield`、`common`、`excluded_sectors`、`buffett-analysis.md`）の `zoneReason` | 004-AC-04-02、004-AC-10-02、004-AC-20-01、004-AC-20-02、004-AC-20-03、004-AC-25-02、004-AC-27-02、004-AC-29-01、004-AC-29-02、004-AC-29-03、004-AC-29-04、004-AC-29-05、004-AC-31-03 | 004-SPEC-13、004-SPEC-17、004-SPEC-18、004-SPEC-19 | tests/test_evaluate_valuation.py、tests/evaluate_builders.py | 004-T-20 |
| 004-T-22 | バリュエーションの数字（`valuation.py`）。時価総額（最新の終値×直近の年の外の株数）、安全域、PER、PBR、FCF利回り、OE利回り、過去10年の年度末の値の中央値との差（5〜9は「〇年で計算」、5未満はデータ不足）、`oeYieldSpread`。分母が0以下は計算できない。対象外の会社の OE利回りは「対象外」 | 004-AC-29-03 | 004-SPEC-12、004-SPEC-15、004-SPEC-18 | tests/test_evaluate_valuation.py、tests/evaluate_builders.py | 004-T-08、004-T-21 |
| 004-T-23 | `evaluation.py` を作る。`Evaluation`、`evaluateCompany`（`exactContext` の中で、判定、B-310、項目6の数字、価格を呼ぶ）、`isExcluded`、`usedYears`、`derivedValues`、`yearEnds`、`splits`。対象外の会社にも項目6の数字を出し、基準オーナー収益、成長率、1ドル・テストは「対象外」にする。中の値に浮動小数点数が0個であることを全部たどって確かめる | 004-AC-08-01、004-AC-19-01 | 004-SPEC-13、004-SPEC-20、004-SPEC-29 | tests/test_evaluate_valuation.py、tests/evaluate_builders.py | 004-T-10、004-T-19、004-T-22 |
| 004-T-24 | `comparison.py` を作る。`SectorComparison`、`ComparisonColumn`、`compareSector`（有効桁34の中で動かす）。spec §3 の比較の項目の値、順位（同じ値は同じ順位で次は飛ぶ）、中央値、差、値のない会社を外して理由を出す、2社未満の列は「比べる相手がない」、分母が0以下の年度がある列と伸びを出せない会社は外す | 004-AC-13-01、004-AC-13-03、004-AC-30-01、004-AC-30-02 | 004-SPEC-30 | tests/test_evaluate_comparison.py、tests/evaluate_builders.py | 004-T-23 |
| 004-T-25 | 比較の3年の値、印、外した会社、止め方（`comparison.py`）。3年の平均と「3年の値」、会計基準と決算月の印と「そのまま比べられない」、株価の日付が古い印、`included` と `dropped`。ルールを読めないとき（`common`、`excluded_sectors`、`B-501`）は spec §3 の範囲の順位を止める。**plan の確認の B-11**：`rules.versions` の `rules-comparison.md` の版が読めない（`None`）ときは、比較の全部の列で順位と中央値を出さず、`problem` にファイル名と「版を読み取れない」を入れる。財務の判定と価格は止めない。このテストを入れる | 004-AC-14-01、004-AC-14-02、004-AC-14-03、004-AC-15-01、004-AC-15-02、004-AC-15-03、004-AC-30-03、004-AC-30-04、004-AC-30-05 | 004-SPEC-31、004-SPEC-32、004-SPEC-33 | tests/test_evaluate_comparison.py、tests/evaluate_builders.py | 004-T-24 |
| 004-T-26 | データ不足と影響のまとめ（`comparison.Impact`、`listImpacts`）。項目と年度ごとに、影響するルール番号、「価格」、「比較：〈列の名前〉」を返す。「データ不足」の `Gap` だけを数え、「3年の値」で順位が付いた列は入れない。`x_comparison` が `None` なら比較の列を出さない。**plan の確認の B-12**：このタスクは関数だけを作る。呼ぶのは会社ごとの文書（`company_report.py`）で、自社の業種の `SectorComparison` か `None` を渡す | 004-AC-32-01、004-AC-32-02 | 004-SPEC-35 | tests/test_evaluate_comparison.py、tests/evaluate_builders.py | 004-T-25 |
| 004-T-27 | `run.py`（`EvaluateRun`、`FailedCompany`。形だけで `service` を読み込まない）と `markdown.py` を作る。`formatFigure`、`formatDifference`（spec §3「表示の丸め」、状態の文字、ポイント、価格は1円未満を切り捨て）、`buildTable`（`result.tableLine` を使い、社名の縦線と改行で表が崩れない） | 004-AC-31-03 | 004-SPEC-19、004-SPEC-29 | tests/test_evaluate_command.py、tests/evaluate_builders.py | 004-T-26 |
| 004-T-28 | `company_report.py` を作る（見出し、項目5、項目6）。`buildCompanyReport`。同じ業種の指定がないときの「該当なし（同じ業種の指定がない）」、「未作成（005 で扱う）」、ROIC の「未定」、28項目の表、合格数と観点ごとの○の数、項目6の数字。plan §1.7 の番号30〜52。計算はしない | 004-AC-12-01 | 004-SPEC-29 | tests/test_evaluate_command.py、tests/evaluate_builders.py | 004-T-27 |
| 004-T-29 | 会社ごとの文書の項目8、付記A、付記B（`company_report.py`）。前提の注記、決算の合図の「005 で扱う」、利回りの日付か「日付：未入力」、付記A は `listImpacts` を呼んで作り（B-12）、なければ「なし」。付記B は年度ごとの出どころ、45項目の値と状態、行から取った値の行、株価、年度末の株価、分割、判定の理由、「書類 ID なし」、訂正報告書の取得元（plan §1.7 の番号53〜71） | 004-AC-16-01、004-AC-16-02、004-AC-32-01、004-AC-32-02 | 004-SPEC-15、004-SPEC-18、004-SPEC-34、004-SPEC-35 | tests/test_evaluate_command.py、tests/evaluate_builders.py | 004-T-28 |
| 004-T-30 | `overview_report.py` を作る。`buildSummary` と `buildComparison`（plan §1.7 の番号1〜29）。失敗の会社の行と「失敗0件」、ルールの読み取りの問題、未対応、利回りの注記、`rules-params.yaml` の全文、2社以上の業種がなければ「該当なし（同じ業種の指定がない）」 | 004-AC-02-03、004-AC-04-03、004-AC-04-04、004-AC-05-02 | 004-SPEC-02、004-SPEC-04、004-SPEC-05、004-SPEC-29、004-SPEC-30、004-SPEC-33、004-SPEC-36 | tests/test_evaluate_command.py、tests/evaluate_builders.py | 004-T-29 |
| 004-T-31 | `output.py` を作る。`writeRun`（`.tmp-` に全部書いてから実行日時の名前に変える。同じ名前は `-2`、`-3`。前のフォルダは変えない。書けないときと中断では一時フォルダを消す）、`removeLeftovers`（`.tmp-` のフォルダだけを消す） | 004-AC-17-02 | 004-SPEC-29、004-SPEC-36、004-SPEC-37 | tests/test_evaluate_command.py | 004-T-27 |
| 004-T-32 | 命令を通す（成功の場合）。`service.py`（`Deps`、`runEvaluate`。読み取り専用で全社を1つの取引で読む、同じコードは1回、業種ごとの中央値と比較、残った一時フォルダの削除）と `cli.py`（書き方の確認、標準出力、終了コード0、1、2）を作り、`__main__.py` に `evaluate` の振り分けと案内の行を足す。同じテストで、数値のファイルの書き換えが反映されること、通信0回、`.env` を読まない、保存データのバイトが同じ、2回の実行が一致、9社×10年度が60秒以内も確かめる。004-AC-12-03 は人の確認（plan §4.2 の H-1） | 004-AC-01-01、004-AC-01-02、004-AC-01-03、004-AC-03-01、004-AC-03-03、004-AC-12-01、004-AC-12-03、004-AC-13-02、004-AC-22-21、004-AC-31-01、004-AC-31-02 | 004-SPEC-01、004-SPEC-27、004-SPEC-29、004-SPEC-33 | tests/test_evaluate_command.py、tests/evaluate_builders.py | 004-T-30、004-T-31 |
| 004-T-33 | 会社ごとの失敗（`service.py`、`cli.py`）。一覧にない、財務がない、株価がない会社の理由、保存データを開けないときの全社の失敗（ファイルを作らない）、読む途中の予想外のエラーはその会社だけ、計算と文書の途中の予想外のエラーはその会社を外して最初からやり直す（残る会社の中央値に入らない） | 004-AC-02-01、004-AC-02-02、004-AC-02-03、004-AC-15-03 | 004-SPEC-02 | tests/test_evaluate_command.py、tests/evaluate_builders.py | 004-T-32 |
| 004-T-34 | 書けないとき、中断、ログ（`service.py`、`cli.py`）。「結果を書けない: 〈理由〉」と終了コード1、Ctrl+C は「中断しました」と終了コード1で結果が残らない、前の結果は変わらず90日より古い結果も消さない、日ごとのログに始め、終わり、会社の失敗を残して90日で消す、ログを書けなければ標準エラーに出して続ける。`README.md` に `evaluate` の命令、結果のフォルダ、数値のファイルの直し方、長期国債利回りの書き方、1つずつ動かすことを書く | 004-AC-12-02、004-AC-17-01、004-AC-17-02、004-AC-17-03、004-AC-18-01、004-AC-18-02 | 004-SPEC-36、004-SPEC-37、004-SPEC-38 | tests/test_evaluate_command.py、tests/evaluate_builders.py | 004-T-33 |
<!-- /EDIT:tasks -->

## 2. 並べ方の理由
<!-- EDIT:order -->
番号の順（T-01 から T-34）に1つずつ実装できる。

| まとまり | タスク | 終わるとできること |
| --- | --- | --- |
| ルールと値の形 | T-01〜T-03 | ルールを読み、状態を持つ値で計算できる |
| 保存データと株数 | T-04〜T-08 | 保存した値、行から取る値、分割をそろえた株数と時価総額が出る |
| 比率と項目6の数字 | T-09、T-10 | 項目5・6の数字が出る |
| 28項目と B-310 | T-11〜T-19 | 財務の判定が出る |
| 価格 | T-20〜T-22 | 3つの価格、区分、倍率の数字が出る |
| まとめと比較 | T-23〜T-26 | 1社分の結果、業種の比較、影響の一覧が出る |
| 文書と書き込み | T-27〜T-31 | 3種類の文書の文字ができ、安全に書ける |
| 命令 | T-32〜T-34 | 命令で実行でき、失敗と中断に耐える |

- ファイルの変更をするタスク：`context/rules-params.yaml`（新規）と `requirements.txt`（`PyYAML==6.0.3`）は T-01。`db.py` は T-04、`__main__.py` は T-32、`README.md` は T-34。`assethub/data/` は変えない。
- 新しいファイルは、それぞれ1つのタスクだけが作り、後のタスクは足すだけにする。`__init__.py` と `rules.py` は T-01、`figures.py` は T-03、`saved.py` と `tests/evaluate_builders.py` は T-04、`shares.py` は T-07、`indicators.py` は T-09、`judging.py` は T-11、`valuation.py` は T-20、`evaluation.py` は T-23、`comparison.py` は T-24、`run.py` と `markdown.py` は T-27、`company_report.py` は T-28、`overview_report.py` は T-30、`output.py` は T-31、`service.py` と `cli.py` は T-32。
- red の段階で lint が通るように、テストはまだない関数をモジュールの読み込み（`from assethub.evaluate import 〈モジュール〉`）を通して使い、定義のない名前を直接書かない。
- テストのファイルは plan §2 のものだけを使う。plan §4.1 に専用のファイルがない分は、次に置く。`figures.py` は `test_evaluate_saved.py`（状態の引き継ぎ）、`evaluation.py` は `test_evaluate_valuation.py`、`markdown.py`・文書・`output.py` は `test_evaluate_command.py`。
- plan §4.1 の「受け入れ条件に出ない境目」の表の各行は、その振る舞いを作るタスクのテストに入れる。
- 同じファイルを続けて変えるタスク（`judging.py` の T-11〜T-19 など）は直列にした。`evaluate_builders.py` を足すタスクが多いので、並べて進める場合は合わせ方に注意し、基本は番号の順に進める。
- 関数の形は plan §2.5 に合わせ、使う関数を作るタスクを「先に終わらせるタスク」にした。`judgeCompany` は T-11 で作り、T-18 までに28個をそろえる。
- テストの名前には、対象の AC の ID を入れる。AC に出ない境目のテストは、`test_004_SPEC_…` のように SPEC の ID を入れる。
- 次の AC は、途中のタスクと後のタスクの両方に書いた。前のタスクは計算の関数で、後のタスクはまとめや文書、命令で確かめる（04-01〜04-04、05-01、06-02、08-01、12-01、25-01、29-04、32-01、32-02 など）。今の仕組みで通りうる見張りの検査は、同じタスクの新しい振る舞いのテスト（red）と合わせて書く。
- テストを書かないタスクはない。非機能要件の確認は、T-32 と T-34 のテストに含めた。
- 人の確認（plan §4.2 の H-1〜H-4）は自動テストを作らず、受け入れで行う。H-2 の計算の表は、このプログラムを使わずに別に作る。
- この機能に画面はないので、見た目のタスクはない。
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
| 2026-12-25 | ルール、値の形、保存データ、比率、判定、価格、比較、文書、命令の順に並べる | plan §2.5 の関数の依存の順。却下: 命令から先に作って中身を足す（1回の TDD に収まらない） | AI |
| 2026-12-25 | 判定は数え方ごとに9つのタスクに分け、`judgeCompany` は番号を足していく | 1回の TDD の大きさにするため。却下: 表（BS、PL、CF）ごとの3つ | AI |
| 2026-12-25 | テストのファイルは plan §2 のものだけを使う | plan の「作る・変えるファイル」と食い違わないため。却下: `figures`、`markdown` 用のファイルを足す | AI |
| 2026-12-25 | plan の確認の B-10 は T-07、T-08、T-20、B-11 は T-25、B-12 は T-26 と T-29 に入れる | plan-verdict.md の参考。B-11 は `rules.versions` を見る。B-12 の呼ぶ側は `company_report.py` | AI |
<!-- /EDIT:decision-log -->
