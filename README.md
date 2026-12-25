# AssetHubNeo

日本株の企業の一覧、財務、株価を自分の PC に取り込む道具です。今使える命令は、上場企業の一覧の取り直し（`data list`）と、指定した企業の財務と株価の取り込み（`data fetch`）です。

## 環境の作り方

Python 3.12 を使います。リポジトリの直下で、次を実行します（PowerShell）。

```powershell
python -m venv .venv
.venv\Scripts\Activate.ps1
python -m pip install -r requirements.txt
```

テストと書き方の検査もする場合は、`requirements.txt` の代わりに `requirements-dev.txt` を使います。

```powershell
python -m pip install -r requirements-dev.txt
python -m pytest
python -m ruff check . --extend-exclude docs/backup
```

## `.env` の作り方

`.env.example` を `.env` という名前でコピーして、`=` の後ろに API キーを書きます。

| 項目の名前 | 中身 | `data list`・`data fetch` で要るか |
| --- | --- | --- |
| `ASSETHUB_EDINET_API_KEY` | EDINET API の API キー | `data fetch` で財務を取るときに要る（ないと株価だけを取る） |
| `ASSETHUB_JQUANTS_API_KEY` | J-Quants API V2 の API キー | 要る |

`.env` は Git に入れません。鍵は他の場所に書かず、人に見せないでください。

## 命令

リポジトリの直下で実行します。

```powershell
python -m assethub data list
python -m assethub data fetch 1301 8035
python -m assethub data fetch --refetch 1301
```

| 命令 | すること |
| --- | --- |
| `data list` | 上場企業の一覧を J-Quants から取り直して保存します |
| `data fetch <証券コード>...` | 一覧を取り直してから、指定した企業の財務（有価証券報告書）と株価を指定の順に取り込みます。証券コードは空白で区切ります。同じコードは1社として扱います。一覧にないコードは失敗になります |
| `data fetch --refetch <証券コード>...` | `data fetch` に加えて、指定した企業の書類を、取得済みでもダウンロードして読み直します。変わった値は履歴に残ります。失敗した年度の値は変わりません。提出から10年を過ぎた書類は取り直しません |

画面には、成功と失敗の件数と、結果ファイルのパスが出ます。`data fetch` の件数は企業ごとです。

`--refetch` を指定する前には、`data/assethub.db` を1回コピーしてください（[保存データを手でコピーして残す・戻す](#保存データを手でコピーして残す戻す)）。自動ではコピーしません。

`--refetch` の結果ファイルには、章「取り直しで変わった項目」が加わります。今回の取り直しで値か状態が変わった財務の項目を、1項目1行で出します。

| 列 | 中身 |
| --- | --- |
| 証券コード、決算期、項目 | 変わった項目。決算期は終了日です |
| 変更前、変更後 | 値（円の整数など、変更の履歴と同じ書き方）。値がない場合は状態の名前 |
| 書類 ID | 変更の履歴に残した書類 ID |
| 対象 | 短期借入金、1年内返済予定の長期借入金、長期借入金、コマーシャル・ペーパー、リース債務は「対象」。ほかの項目は、含むかもしれないと疑う行（行の名前や別の表の金額から）があって「データ不足」にしたものが「対象」（足す行の一部がない項目も含む）で、それ以外は「対象外」。区分の合計が合わないなどの理由だけで0と確かめられない項目は「対象外」 |

理由だけが変わった項目と、今回初めて保存した年度は出ません。取り直しか保存に失敗した年度は出ず、章「失敗」に出ます。変化が0件なら「なし」と出ます。

最初の `data fetch` は、EDINET の書類一覧を10年分（1日ずつ）引くため、約3時間かかります。途中の表示はありません。裏で動かすか、自分のターミナルで動かしてください。途中で止まったら、同じ命令をもう一度実行すると続きから引きます。

前の実行から約180日を超えて間が空くと、2回目以降の実行でも10分を超えます。

| 終了コード | 意味 |
| --- | --- |
| 0 | 失敗が0件 |
| 1 | 失敗が1件以上（取得や保存の失敗、足りない設定、結果ファイルを書けない、予想外のエラー） |
| 2 | 命令の書き方の誤り。何も実行しません |

取り込んだものは `data/` に置きます（Git に入れません）。

| 置くもの | 場所 |
| --- | --- |
| 保存データ | `data/assethub.db` |
| 生ファイル（受け取った応答） | `data/raw/`（90日で削除） |
| 結果ファイル | `data/results/`（実行ごとに新しく作る） |
| ログ | `data/logs/`（90日で削除） |

## 1つずつ動かす

命令は1つずつ動かしてください。同時に2つ動かすことは想定しておらず、止める仕組みもありません。

## 保存データを手でコピーして残す・戻す

自動のバックアップはありません。次の作業の前には、必ず `data/assethub.db` をコピーしてください。

- 書類の取り直し
- 多くの企業を足す取り込み
- このプログラムの版の更新

残すとき（命令が動いていないときに行います）

```powershell
Copy-Item data\assethub.db data\assethub-backup.db
```

`data\assethub.db-journal` というファイルがある場合は、前の命令が保存の途中で止まっています。先に命令をもう一度実行して、このファイルがなくなってからコピーしてください。

戻すとき（命令が動いていないときに行います。今の保存データは上書きされます）

```powershell
Remove-Item data\assethub.db-journal -ErrorAction SilentlyContinue
Copy-Item data\assethub-backup.db data\assethub.db -Force
```

3か月に1回、コピーから保存データを戻せるかを試してください。戻すと今の保存データが上書きされるので、先に今の保存データを別の名前でコピーします。

## 使う外部サービス

| サービス | 使うもの | 使う命令 |
| --- | --- | --- |
| J-Quants API V2（`https://api.jquants.com/v2`） | 上場企業の一覧 | `data list`、`data fetch` |
| J-Quants API V2（同上） | 日次の株価 | `data fetch` |
| EDINET API v2（`https://api.edinet-fsa.go.jp/api/v2`） | 書類一覧と有価証券報告書 | `data fetch` |

呼び出しの間隔と再試行の秒数は `config/data.toml` にあります。
