## 何のためか
（`要望書-企業分析アプリ.md` の段階①に関係する文を、言い換えずに写したもの。元の節と印を添える）

**段階①で作るもの（§5）**
- ① 動かすだけ（画面なし）：企業を指定して実行すると、財務と価格を評価し、レポートの数字の部分（5・6・8）と比較の結果をファイルに出す。できたと言える状態：下の9社で結果が出て、非鉄金属の4社で比較表が出る
- 段階①〜③は、**Claude Code から命令で呼び出し、結果をファイルで受け取る形**にする。【依頼】
- 分析の部分は画面から切り離して作り、④で作り直さずに使えるようにする。【案】

**評価すること（§4.2）**
| 評価 | 見ること | 決め方 |
| --- | --- | --- |
| 財務 | 貸借対照表（BS-1〜14）、損益計算書（PL-1〜8）、キャッシュフロー（CF-1〜6）のチェック。最大10年分の推移で見る | アプリが計算 |
| 価格 | オーナー収益（純利益＋減価償却費など−維持のための設備投資）から本質的価値を計算し、「適正価格」「打診買い価格」「本命価格」の3段階で出す。計算の前提も示す | アプリが計算 |

- 数字が足りないときは「データ不足」と出し、推測で判定しない。銀行・保険の財務は「対象外」とする。【既存】
- 分析の観点、計算式、基準の番号と数値は、実行のたびに context/ の投資ルールから読み取る（§4.5）。上の表は概要で、食い違うときは `context/` を正とする。【既存・依頼】
- **数値出力の責務分離**：レポートの数値・表（項目5の比較表、項目6の指標、項目8の3価格）はプログラムがテンプレートへ直接出力し、AI は定性コメント部分のみを生成する。【案】
- **期間**：チェックと計算は最大10年分、レポートに載せる推移は直近5年分とする。【案】

**比べ方（§4.3）**
- 選んだ企業の評価を1つの表に並べる。【依頼】
- 項目ごとに、セクター内での順位と、中央値との差を示す。比べる項目と、そのまま比べられない企業の扱いは、context/rules-comparison.md の1章に従う。【案】

**投資ルール（§4.5）**
- 分析のルールと判定のルールは、`context/` 配下のファイル（コンテキスト）から読み取る。プログラムや AI への指示文の中に、ルールの写しや数値を埋め込まない。【依頼・既存】
- 実行のたびに読み直す。ファイルの数値や条件を書き換えれば、プログラムを直さなくても次の実行から反映される。【案】
- ファイルがない、必要なルールが見つからない、スキーマ検証に失敗して値を読み取れないときは、別の値で補わない。どのファイルのどのルールかを示し、そのルールを使う判定を止める。【案】
- 新しい計算方法が要るルールを足したときは、プログラムの追加が必要になる。対応していないルールは無視せず、「未対応」と結果に示す。【案】
- 結果には、使ったルールの番号と版を残す。【既存】 値が決まっていない基準は、判定に使わない。【既存】

**分析データを残す（§4.6）**
- 実行スナップショット（日時別）：分析に使った数字、計算の結果と前提、判定と理由、企業ごとのレポート、セクター比較の結果を、実行日時を付けて別の結果として残す。同じ企業やセクターをもう一度実行しても、前の結果を上書きしない。
- アプリは、残した結果を自動で消さない。

**最初に試す企業（§5）**
- 東京エレクトロン 8035、フジクラ 5803、住友電気工業 5802、古河電気工業 5801、JX金属 5016、三井住友FG 8316、KDDI 9433、サンリオ 8136、いすゞ自動車 7202
- セクター内の比較は、**非鉄金属の4社**（フジクラ・住友電気工業・古河電気工業・JX金属）で確かめる。残りの5社は業種が1社ずつなので、1社ごとの評価と区分だけを出し、順位は付けない。

**できたと言える条件（§9 段階①）**
- §5 の9社を指定して実行すると、企業ごとの結果と全体の一覧がファイルに出る
- 非鉄金属の4社で、順位と中央値との差が出る。違う業種の企業とは順位を付けない
- 1社の適正価格・打診買い価格・本命価格が、手計算と一致する
- 1社の取得に失敗しても残りの企業は最後まで処理され、失敗した企業と理由が結果に出る
- どの判定からも、使ったルールと、元の数字・書類までたどれる
- `context/` のルールの数値（例：割引率、ROE の目安）を書き換えて実行し直すと、プログラムを直さずに結果へ反映される
- 必要なルールをファイルから読み取れないとき、別の値で補わず、ファイル名とルールの番号が結果に出る
- 同じ企業をもう一度実行しても前の結果（スナップショット）が残り、両方を開いて読める（§4.6）
- 数字が足りない項目は「データ不足」、銀行・保険の財務は「対象外」、検証で引っかかった数字は「要確認」と出る

仕様: specs/004-evaluate/requirements.md・specs/004-evaluate/spec.md

## 変えた画面と項目
画面の部品: なし（UI設計を使っていない）
変えたファイル:
- README.md
- assethub/__main__.py
- assethub/db.py
- assethub/evaluate/__init__.py
- assethub/evaluate/cli.py
- assethub/evaluate/company_report.py
- assethub/evaluate/comparison.py
- assethub/evaluate/evaluation.py
- assethub/evaluate/figures.py
- assethub/evaluate/indicators.py
- assethub/evaluate/judging.py
- assethub/evaluate/markdown.py
- assethub/evaluate/output.py
- assethub/evaluate/overview_report.py
- assethub/evaluate/rules.py
- assethub/evaluate/run.py
- assethub/evaluate/saved.py
- assethub/evaluate/service.py
- assethub/evaluate/shares.py
- assethub/evaluate/valuation.py
- context/rules-params.yaml
- requirements.txt
- tests/evaluate_builders.py
- tests/test_evaluate_command.py
- tests/test_evaluate_comparison.py
- tests/test_evaluate_indicators.py
- tests/test_evaluate_judging.py
- tests/test_evaluate_rules.py
- tests/test_evaluate_saved.py
- tests/test_evaluate_valuation.py

## 画面の写真
なし（画面のない変更）

## リスク: 高
- 動かす環境・自動の確認の設定（context/rules-params.yaml）
- 新しい部品の追加・大きな版上げ（requirements.txt）
- お金の計算（内容に「価格」）
- 個人情報・秘密情報（内容に「secret」）
- DB の形の変更・データの移し替え（内容に「DELETE FROM」）
- 多くのファイルにまたがる変更（30件）

## 人に見てほしいところ（3つまで）
- 有利子負債の残る限界（`assethub/evaluate/saved.py`）：会社独自の要素の社債・長期借入金・リースの単独の行は拾わないため、借金が少なく出る可能性がある（今の9社にはない）。銘柄を足すときは、借金の額を決算書と見比べる。
- `context/rules-params.yaml` の `bond_yield`（0.0272、2026-12-25）は人が入力した値。市場の利回りと合うかはレビューで確かめていない。`2.720` のような書き間違いや、`date:` のうしろの空白忘れには警告が出ない。
- AI（進行役）の判断で決めた2点（`specs/004-evaluate/amendments.md`）：PL-7 の3年と、文書の見出しの年数は `rules-params.yaml` の値を使う。

## テストと確認の結果
<!-- ai-dev が成果物とテストから自動で作るファイルです。編集しないでください。 -->
# 受け入れ：004-evaluate

機械チェックのコミット: e4164e3e3fe835886a37c847726bb73e00853b22（2026-12-26T07:07:28.775Z）／結果: 問題なし

## 自動テストで確かめた AC

| AC | 内容 | テストのファイル | 結果 |
| --- | --- | --- | --- |
| 004-AC-01-01 | 9社の固定データが保存されている / 8035、5803、5802、5801、5016、8316、9433、8136、7202 を指定して実行する / 9社の結果と全体の一覧のファイルが出る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-01-02 | 通信を失敗させる設定で、API の鍵がない / 保存済みの1社を指定して実行する / 通信は0回で、結果が出る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-01-03 | 1社の固定データが保存されている / 1社だけを指定して実行する / その会社の結果と、1行の全体の一覧が出る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-02-01 | 2社は保存済みで、9999 は一覧にない / 3社を指定して実行する / 2社の結果が出て、一覧の 9999 の行に失敗と理由が出る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-02-02 | 一覧にはあるが、財務がない会社と、株価がない会社がある / 実行する / それぞれの会社が失敗になり、財務がないのか株価がないのかが理由に出る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-02-03 | 指定した全社が保存済み / 実行する / 失敗の会社は0件と出る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-03-01 | 1回目の実行の後 / `rules-params.yaml` の標準の割引率を 8% から 9% に書き換えて実行する / プログラムを変えずに、適正価格と打診買い価格が 9% の値になる | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-03-02 | ROE がちょうど目安の値（15%）の会社 / 目安を 15% のままと 16% にした状態で実行する / 直近5年の ROE がすべて 15%、BS-10 がすべて 0.5 の会社で、BS-14 は 15% のとき○、16% のとき× | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-03-03 | 文章の 8-1 の割引率だけを書き換え、`rules-params.yaml` は変えない / 実行する / `rules-params.yaml` の値で計算される | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-04-01 | `rules-params.yaml` に PL-1 の値がない / 実行する / PL-1 は判定せず、ファイル名と PL-1 が出る。ほかの項目は判定される | tests/test_evaluate_judging.py<br>tests/test_evaluate_rules.py | ✓ 通る |
| 004-AC-04-02 | 割引率に文字列が書かれている / 実行する / 3つの価格は出ず、ファイル名と B-501 が出る。別の割引率は使われない | tests/test_evaluate_rules.py<br>tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-04-03 | `rules-params.yaml` がない / 実行する / 数値を使うすべての判定が止まり、ファイル名が出る。保存済みの数字は出る | tests/test_evaluate_command.py<br>tests/test_evaluate_rules.py | ✓ 通る |
| 004-AC-04-04 | ルールのファイルがそろい、値が検証を通る / 実行する / 「読み取れない」の表示は0件 | tests/test_evaluate_command.py<br>tests/test_evaluate_rules.py | ✓ 通る |
| 004-AC-05-01 | 値が書かれていない基準がある / 実行する / その基準は合格・不合格のどちらにも数えない | tests/test_evaluate_judging.py<br>tests/test_evaluate_rules.py | ✓ 通る |
| 004-AC-05-02 | プログラムにない計算方法のルール PL-99 を足した / 実行する / PL-99 が「未対応」と出て、実行は最後まで終わる | tests/test_evaluate_command.py<br>tests/test_evaluate_rules.py | ✓ 通る |
| 004-AC-06-01 | 10年度の財務がそろう会社 / 実行する / 28項目すべてに値か状態が出て、推移は直近5年分が載る | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-06-02 | 3年度だけの会社 / 実行する / 推移は3年分で、ない年を0や前の年の値で埋めず、5年分が要る項目と10年で見る項目は「データ不足」になる（比較の表は 004-REQ-30） | tests/test_evaluate_indicators.py<br>tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-06-03 | 11年度の財務が保存されている / 実行する / 古い1年度は計算に使われない | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-07-01 | 研究開発費が「データ不足」の会社 / 実行する / PL-3 は「データ不足」で、足りない項目が研究開発費と出る | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py | ✓ 通る |
| 004-AC-07-02 | 売上高が「要確認」の年度がある / その年度の値を使う判定をする / その判定は「要確認」で、合格・不合格にしない | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py | ✓ 通る |
| 004-AC-07-03 | のれんが「値あり」の0 / BS-6 を計算する / 0 として扱い、「データ不足」にしない | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-07-04 | 使う数字がすべて「値あり」 / 実行する / 「データ不足」「要確認」の表示がない | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-08-01 | 8316（銀行業） / 実行する / 財務の判定と3つの価格が「対象外」と出る。失敗の会社には数えない | tests/test_evaluate_command.py<br>tests/test_evaluate_judging.py<br>tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-08-02 | 業種が保険業の固定データ / 実行する / 「対象外」と出る | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-08-03 | 業種が「その他金融業」の固定データ / 実行する / 「対象外」にせず、ほかの会社と同じに評価する | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-09-01 | BS と PL・CF の合格率が 80% で、「安全」に × がない / 実行する / B-310 を満たすと出る | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-09-02 | 合格率が 80% で、「安全」の項目が1つ × / 実行する / B-310 を満たさないと出て、その項目が出る | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-09-03 | 合格率がちょうど 70% で、「安全」に × がない / 実行する / B-310 を満たすと出る | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-10-01 | 純利益と配当が毎年 100億円で10年同じ（基準オーナー収益 100億円、成長率 0%）。現金及び預金＋有価証券 200億円、有利子負債 100億円、発行済 1億株、自己株式 0、長期国債利回り 2%、表の割引率と g2 / 実行する / 保守的な価値は1株 1,100円、標準の価値は1株 1,558.437…円。適正価格 1,558円、打診買い価格 1,168円、本命価格 737円と表示される（途中の計算の誤差で736円にならない） | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-10-02 | 有利子負債の一部が「データ不足」で、まとめた行もない / 実行する / 3つの価格は「データ不足」で、足りない項目が出る | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-10-03 | 10年の利益の伸びと、ROE×内部留保率がどちらも 10% を超える / 実行する / 成長率は 10% で止まる | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-11-01 | 期末の株数 295,863,421株、期末の後の株価に 1株→6株の分割が反映されている（権利落ち日 2026-03-30、決算期末 2026-03-31） / 1株あたりの価値を出す / 発行済株式数を 1,775,180,526株 に直して計算する（自己株式を引くかは OQ-10） | tests/test_evaluate_saved.py | ✓ 通る |
| 004-AC-11-02 | 分割が株数にすでに反映されている年度（権利落ち日が決算期末より1年前） / 1株あたりの価値を出す / 分割の倍率を重ねて掛けない | tests/test_evaluate_saved.py | ✓ 通る |
| 004-AC-11-03 | 有価証券報告書の提出後に分割した会社の EPS の10年推移 / PL-7 を出す / 全年度の EPS が、分割後の同じ基準の値になる | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py | ✓ 通る |
| 004-AC-12-01 | 非鉄金属の4社を含む9社 / 実行する / 会社ごとの文書に項目5・6・8の数値と表があり、全体の一覧に9社が載る。項目5の競合がない会社は「該当なし（同じ業種の指定がない）」と出る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-12-02 | 出力先に書けない / 実行する / 失敗の理由が命令の出力に出て、書きかけのファイルが残らない | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-13-01 | 非鉄金属の4社の ROE が 10%、20%、30%、40% / 実行する / 中央値は 25%、40% の会社が1位で差は +15ポイント | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-13-02 | 非鉄金属の1社と電気機器の1社 / 実行する / どちらにも順位と中央値が出ない | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-13-03 | 同じ業種の2社 / 実行する / 2社に順位が付き、中央値は2つの値の平均になる | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-14-01 | 4社のうち 5016 だけが IFRS / 実行する / 5016 に会計基準の違いの印が付き、粗利率・営業利益率・ROE に「そのまま比べられない」の注意が付く | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-14-02 | 4社の会計基準と決算月がすべて同じ / 実行する / 印は付かない | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-14-03 | 会計基準は同じで決算月が違う1社がある / 実行する / その会社に決算月の違いの印が付く | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-15-01 | 4社の最新の取引日が同じ / 実行する / 全社が同じ日の株価で比べられ、比較に入れた会社の一覧が出る | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-15-02 | 1社の最新の株価が、ほかより3日古い / 実行する / その会社に印が付き、株価の日付が出る | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-15-03 | 同じ業種の3社のうち1社が失敗 / 実行する / 2社で比べ、外した会社と理由が出る | tests/test_evaluate_command.py<br>tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-16-01 | 実行した結果 / 任意の1つの判定をたどる / ルールの番号と版、元の数字、取得元、取得日時、書類 ID、決算期、株価の日付が文書にある | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-16-02 | 「データ不足」の判定 / 文書を読む / 足りない項目と決算期が出る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-17-01 | 1回実行した / 同じ会社をもう一度実行する / 結果が2つあり、1回目のファイルの中身は変わらない | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-17-02 | 同じ秒に2回実行した / 結果を見る / 2つが別々に残る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-17-03 | 90日より前の日時の結果がある / 実行する / 古い結果は消えない | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-18-01 | 9社の実行で、1社目の処理が終わった / 実行を中断する / その実行の結果はどこにも残らず、前の実行の結果は残る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-18-02 | 中断しない / 実行が終わる / 結果がそろって残る | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-19-01 | AC-10-01 の固定データ / 本質的価値を計算する / 途中の値と結果が Decimal か整数で、手計算と一致する | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-19-02 | `rules-params.yaml` の割引率を小数で書く / 読み込む / 浮動小数点数を経由せず、書いた10進の値のまま使う | tests/test_evaluate_rules.py | ✓ 通る |
| 004-AC-06-04 | 同じ業種の指定がある / 実行する / BS-2 は、直近5年の各年度で、指定した同じ業種の会社（自社を含む）の値の中央値以下かを数える | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-20-01 | AC-10-01 の会社（本命 737円、打診買い 1,168.828…円、適正 1,558.437…円） / 株価 1,000円で実行する / 「買い」と出る | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-20-02 | 同じ会社 / 株価 737円、738円、1,168円、1,169円、1,558円、1,559円で実行する / 順に「強い買い」「買い」「買い」「ウォッチ」「ウォッチ」「見送り」 | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-20-03 | 価格が「データ不足」の会社 / 実行する / 価格の区分は出ず、理由が出る | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-21-01 | PL-1 の粗利率が直近5年のうち4年で 40% 以上 / 実行する / PL-1 は○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-21-02 | 満たす年が3年の会社と、ちょうど 40% の年だけの会社 / 実行する / 3年は△。5年すべて 40% ちょうどは○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-21-03 | 満たす年が2年。6年より前はすべて満たす / 実行する / PL-1 は×（古い年は数えない） | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-01 | BS-5：直近5年の設備投資が営業CFと同額の会社と、1円多い会社 / 実行する / 同額は○、1円多い方は× | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-02 | BS-3：10年分で、棚卸資産の年平均の伸びが純利益の伸びより 4.9 ポイント高い / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-03 | BS-3：差が 5.1 ポイント / 実行する / × | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-04 | BS-6：10年のうち1年だけ、のれんが前の年の 1.6 倍で、増加額が総資産の 5% ちょうど / 実行する / × | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-05 | BS-6：のれんが 1.5 倍ちょうどで増加が総資産の 5% 以上の年と、2倍で増加が総資産の 4.9% の年だけ / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-06 | BS-11：直近の年に優先株・種類株も劣後債もない / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-07 | BS-11：直近の年にどちらか一方がある / 実行する / × | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-08 | BS-12：10年で利益剰余金が前の年より減った年が1回の会社と2回の会社 / 実行する / 1回は○、2回は× | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-09 | BS-14：直近5年のうち4年で ROE 15% 以上かつ BS-10 が 0.80 未満 / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-10 | BS-14：ROE は 20% で、BS-10 が5年すべて 0.80 ちょうど / 実行する / × | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-11 | PL-7：10年に赤字がなく、直近3年の平均が最初の3年の平均より大きい / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-12 | PL-7：赤字の年が1回ある会社と、2つの平均が同額の会社 / 実行する / どちらも× | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-13 | PL-8：特別損失が税引前利益の 10% を超えた年が直近5年で2回の会社と3回の会社。ちょうど 10% の年は数えない / 実行する / 2回は○、3回は× | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-14 | CF-1：直近5年のオーナー収益がすべてプラス / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-15 | CF-1：1年だけ 0 の会社 / 実行する / × | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-16 | CF-3：営業CF÷純利益が、直近5年のうち4年でちょうど 0.9 / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-17 | CF-3：5年のうち3年で 0.89、2年で 0.9 / 実行する / × | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-18 | CF-4：自己株式 0 で、時価総額の増加÷内部留保の合計がちょうど 1.0 の会社と 0.99 の会社（期間5年以上） / 実行する / 1.0 は○、0.99 は× | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-19 | CF-4：時価総額が取れる期間が5年未満 / 実行する / 「データ不足」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-20 | BS-13：自己株式 0 で株価が一定の、10年すべての値がある会社。10年で最大の取得が時価総額の 0.5% ちょうどの会社と、0.49% の会社 / 実行する / 0.5% は○、0.49% は× | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-21 | 1回目の実行の後 / `rules-params.yaml` の CF-3 の 0.9 を 1.0 に書き換えて実行する / プログラムを変えずに、CF-3 が 1.0 で判定される | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-23-01 | 値のそろう会社 / 実行する / BS-4、BS-7、BS-8、PL-3、CF-5、CF-6 に数字が出て、○△×が付かない | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-23-02 | これらの項目の値が非常に悪い会社 / 実行する / ×は付かず、B-310 の全体にも数えない | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-24-01 | 直近5年のうち1年の営業CFがなく、残る4年はすべて目安を満たす / 実行する / CF-3 は○にせず「データ不足」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-24-02 | 財務がちょうど5年分 / 実行する / 5年分が要る項目は判定され、10年で見る項目は「5年で計算」の印つきで判定される | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-24-03 | 5016 の形（3年分）の固定データ / 実行する / 1社ごとの結果では、5年分が要る項目、10年で見る項目、3つの価格が「データ不足」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-25-01 | まとめた行が流動 200億円・固定 300億円、リース負債が 10億円・20億円で、個別の借入の項目は「データ不足」 / 実行する / 有利子負債 530億円で価格が出る | tests/test_evaluate_saved.py<br>tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-25-02 | 有価証券が「データ不足」 / 実行する / 3つの価格は「データ不足」（現金だけで計算しない） | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-25-03 | 有価証券が「値あり」の0 / 実行する / 0 を足して価格が出る | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-26-01 | 10年の純利益の最初の3年平均が 100億円、最後の3年平均が 140億円。直近5年の ROE×内部留保率は 8% / 実行する / g1 は 1.4 の7分の1乗−1（4.92…%）。基準オーナー収益は直近5年の純利益の平均で、推定方法が結果に出る | tests/test_evaluate_command.py<br>tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-26-02 | 最初の3年平均が0以下の会社 / 実行する / g1 は 0% | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-26-03 | 発行済 1億株、自己株式 1千万株 / 1株の価値を出す / 9千万株で割る | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-27-01 | 直近5年の営業利益がすべて赤字 / 実行する / PL-5 は×で、理由に分母が0以下と出る | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-27-02 | 基準オーナー収益がちょうど 0 / 実行する / 価格は「計算できない」と理由が出る | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-27-03 | 分母がすべて正 / 実行する / 「分母が0以下」の表示は0件 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-28-01 | 損益計算書に支払利息がなく、キャッシュ・フロー計算書に「支払利息」がある。期首と期末の自己資本が違う / 実行する / PL-5 はその行の金額で計算し、ROE は年度末の自己資本で割る。ROIC は「未定」 | tests/test_evaluate_indicators.py<br>tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-28-02 | どちらにも「支払利息」の行がなく、「金融費用」だけがある / 実行する / PL-5 は「データ不足」 | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py | ✓ 通る |
| 004-AC-29-01 | 利回り 2% と日付が書かれている / 実行する / 割引率は 10% と 8% で、利回りと日付が結果に出る | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-29-02 | 利回り 6% の場合と 7% の場合 / 実行する / 6% は 10% と 8% のまま、7% は 11% と 9% | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-29-03 | 利回りが未入力（AC-10-01 の会社） / 実行する / 適正価格 1,558円、打診買い価格 1,168円、本命価格 737円が出て、「利回りが未入力で、引き上げの条件を確かめていない」と出る。利回りとの比較は「データ不足」 | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-29-04 | 利回りに数値でない文字が書かれている / 実行する / 価格は出ず、ファイル名と B-501 が出る。財務の判定は出る | tests/test_evaluate_rules.py<br>tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-29-05 | 利回りが書かれている / 実行する / 「利回りが未入力」の表示がない | tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-30-01 | 4社の適正価格がすべて 1,000円、株価が 500円、800円、1,000円、1,200円 / 実行する / 割安度は 50%、20%、0%、−20% で、この順に1〜4位 | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-30-02 | 1社の割安度が「データ不足」 / 実行する / その会社は割安度の順位と中央値の計算に入れず、理由が出る | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-31-01 | 同じコードを2回指定 / 実行する / 結果は1社分 | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-31-02 | コードの指定がない / 実行する / 理由が出力され、結果のフォルダもファイルも増えない | tests/test_evaluate_command.py | ✓ 通る |
| 004-AC-31-03 | 打診買い価格が 1,168.828…円 / 表示と区分を出す / 表示は 1,168円、区分は 1,168.828…円との比較で決まる | tests/test_evaluate_command.py<br>tests/test_evaluate_valuation.py | ✓ 通る |
| 004-AC-32-01 | 研究開発費が「データ不足」の会社 / 実行する / 一覧に「研究開発費」と「PL-3」が対で出る | tests/test_evaluate_command.py<br>tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-32-02 | 「データ不足」がない会社 / 実行する / 一覧に「なし」と出る | tests/test_evaluate_command.py<br>tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-09-04 | BS の表で○△×が付いた項目が6の場合と5の場合。PL・CF は11項目すべて付く / 実行する / 6は合格率で判定し、5は「判定できない」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-22 | BS-13：発行済 1億1千万株、自己株式 1千万株、年度末の株価 1,000円（時価総額 1,000億円）、取得 5億円 / 実行する / ○（自己株式を引かない時価総額では○にならない） | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-23 | 2年度の自己株式数がない10年分 / CF-4 を出す / その2年度を使わず、「8年で計算」と出る | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-25 | BS-13：直近3年の取得額が「データ不足」で、残る年のうち1年の取得が時価総額の 1% / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-26 | BS-13：直近3年の取得額が「データ不足」で、残る年はすべて 0.5% 未満 / 実行する / 「データ不足」で、値の分からない年度が出る。×にしない | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-27 | BS-13：値のある年度が3つだけで、そのうち1年が 0.5% 以上の会社と、どれも 0.5% 未満の会社 / 実行する / 前者は○、後者は「データ不足」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-28 | BS-13：自己株式数がない年度の取得額が0で、ほかの9年は 0.5% 未満 / 実行する / × | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-29 | BS-13：自己株式数がない年度の取得額が「年度末の株価×発行済株式数」の 0.5% ちょうどで、ほかの年は満たさない / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-30 | BS-13：自己株式数がない年度の取得額が「年度末の株価×発行済株式数」の 0.49% で、ほかの年は満たさない / 実行する / その年度は分からない年とし、「データ不足」（×にしない） | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-22-24 | BS-3：最初と最後の年だけが特殊な値で、3年平均どうしでは差が 5 ポイント以内、最初と最後の年どうしでは 5 ポイントを超える / 実行する / ○ | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-27-04 | 直近5年の有利子負債がすべて0 / 実行する / BS-1 は○で、理由「借金がない」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-27-05 | 有利子負債の項目が「データ不足」 / 実行する / BS-1 は「データ不足」で、「借金がない」にしない | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-30-03 | 非鉄金属の4社のうち1社が3年分 / 実行する / その会社は ROE、粗利率、営業利益率、純利益率、FCF÷売上高に3年平均で順位が付き、「3年の値」と出る | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-30-04 | 同じ会社 / 1社ごとの結果を読む / 5年分が要る判定と3つの価格は「データ不足」のまま。利益の伸びと赤字の年数、割安度には順位が付かない | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-30-05 | 2年分の会社 / 実行する / 5年平均の項目の順位から外れ、理由が出る | tests/test_evaluate_comparison.py | ✓ 通る |
| 004-AC-33-01 | 利益剰余金が8年度分で、減った年が1回 / BS-12 を出す / ○で「8年で計算」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-33-02 | 値のある年度が5の場合と4の場合 / BS-12 を出す / 5は「5年で計算」で判定し、4は「データ不足」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-33-03 | 設備投資が直近2年度だけの会社（7202 の形） / CF-2 を出す / 「データ不足」 | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-33-04 | 10年度すべてに値がある / 実行する / 「〇年で計算」の印がない | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-34-01 | 直近5年の長期借入金 200億円、社債 100億円、長期のリース 100億円、当期純利益 100億円 / BS-9 を出す / 4年ちょうどで○ | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py | ✓ 通る |
| 004-AC-34-02 | 同じ会社で長期のリースが 101億円 / BS-9 を出す / ×（リースを含めて数える） | tests/test_evaluate_judging.py | ✓ 通る |
| 004-AC-34-03 | リースの流動の分が大きく、長期の分を足しても4年以下の会社。固定負債のリースの行がなく、明細表にある / BS-9 を出す / 流動の分を足さず、明細表の1年超の行を使って○ | tests/test_evaluate_judging.py<br>tests/test_evaluate_saved.py | ✓ 通る |

## 人が確認する AC

- [x] 004-AC-12-03: 出力した文書 / 利用者が開いて読む / 項目名と単位が読み取れ、データ不足・対象外・要確認が数値の0と区別できる（要件定義で「人が確認」と決めた） — ✓ 合格（2026-12-26）

## 画面確認の項目（ui）

なし（UI設計の流れを使っていない、または項目がない）

## 未解決の指摘

なし


## 元に戻す方法
このPRを取り消すコミットを足す（revert）。

## 使った AI
Claude Code（ai-dev プラグイン）。工程ごとのモデルは .ai-dev/config.json の profiles のとおり。
