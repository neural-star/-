# NEWS INTELLIGENCE

ニュース、過去の市場反応、ローカル分析、その後の実績を結び付ける、**1人用・PC上で動く研究用Webアプリ**です。React / TypeScript、FastAPI、SQLite、CPU対応のscikit-learnを使用します。

まずニュースの内容・関連銘柄・過去の反応を調べられます。採用モデルによる数値予測は、データと評価条件が揃った場合だけ表示します。参考分布や合成データの成績を、実市場で有効な予測とは扱いません。

## 最初の起動

必要なものはGit、[uv](https://docs.astral.sh/uv/getting-started/installation/)、Node.js **24推奨（または22.13以降の22系）**、npm、初回導入時のインターネット接続です。Python **3.12** はuvが必要に応じて導入します。GPUは不要です。

リポジトリを保存したフォルダーで実行します。`/path/to/checkout` は実際の保存先に置き換える説明用のパスで、そのまま入力するパスではありません。README.md、pyproject.toml、frontendが見えることを確認してください。

### Windows（PowerShell）

uvとNode.jsが未導入なら、以下を実行してPowerShellを開き直します。

```powershell
winget install --id astral-sh.uv -e
winget install --id OpenJS.NodeJS.LTS -e
```

各行が成功したことを確認して次へ進みます。PowerShellではbashスクリプトを使いません。

```powershell
uv sync --locked
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
uv run --locked --no-sync python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
```

### macOS / Linux / WSL2

```bash
bash scripts/setup.sh
bash scripts/dev.sh
```

**http://127.0.0.1:8000** を開きます。停止はCtrl+Cです。WindowsとWSLで同じ仮想環境を共有せず、別のチェックアウトを使用してください。

## 更新した機能が画面に出ないとき

GitHubへの反映だけでは、起動中のPCやCodespaceは更新されません。アプリをCtrl+Cで停止し、**そのアプリを起動している環境のリポジトリ内**で更新します。未コミット変更は保持してください。エラーが出たら次へ進まず、強制リセットで解決しないでください。

```powershell
git fetch origin refs/heads/main:refs/remotes/origin/main
git merge --ff-only origin/main
uv sync --locked
npm.cmd --prefix frontend ci
npm.cmd --prefix frontend run build
uv run --locked --no-sync python -m uvicorn backend.app.main:app --host 127.0.0.1 --port 8000 --no-proxy-headers --no-access-log
```

上記はWindowsのPowerShell用です。macOS/Linux/WSLではGit更新後に `bash scripts/setup.sh` と `bash scripts/dev.sh` を実行します。起動後はCtrl+Shift+Rで再読み込みします。Codespacesでは利用中のHTTPS Originだけを明示設定し、転送ポートは非公開にします。[更新・同一オリジンエラーの手順](docs/UPDATING.md)を参照してください。

## 最初に試す流れ

1. 画面の「Docs・使い方」を開きます。表示モードは「かんたん／標準／プロ」から変更できます。
2. 操作だけを試すなら、右上で「デモ（架空）」を選びます。実データとは別のDBに合成ニュース・価格を保存します。
3. 実データでは「世界のニュース」でRSSを取得するか「ニュース入力」から登録し、原文・公開日時・入手時刻を確認します。
4. 「対象市場」で銘柄とSBI取扱確認元・日時を登録し、銘柄詳細から株価とベンチマークを取得します。
5. 「過去の類似事例」「影響期間」「ニュースを分析」で、保存済みの反応・参考分布・データ不足の理由を確認します。
6. 採用条件を満たしたモデルがある場合だけ予測を固定保存し、期間経過後の「予測と実績」で答え合わせします。

**モデル採用は長期のデータ蓄積と評価が必要です。** 記事や株価を1件取り込むだけで、予測や学習が完了するわけではありません。現在のデータで到達できない条件を隠すための数値は表示しません。

「学習とモデル」では、銘柄別の準備状況と不足理由を確認し、レビュー候補をまとめて抽出できます。品質を確認してから登録してください。件数の到達推定はモデル採用予定日ではありません。[準備状況の見方](docs/TRAINING_READINESS.md)

## オフライン版で損益を試す

[単体で動作するオフライン版](index.html)を保存してブラウザで開くと、架空の株価で損益の試算と判断の記録を試せます。ローカルサーバーを使う場合は `index.html` だけを別のフォルダーにコピーし、そのフォルダーで `python -m http.server 3000 --bind 127.0.0.1` を実行して `http://127.0.0.1:3000` を開きます。

1. 「マーケット・ブリーフ」で注目ニュースを開きます。「入門」は起きたこと、企業への影響、見方が変わる条件を表示します。画面上部の「詳細」に切り替えると、同じ記事の銘柄別の分析を読めます。
2. 「損益と判断ノート」で仮の株数、価格、値動き、売買それぞれの手数料を入力します。判断理由を保存し、後から記録を開いて振り返りを追記できます。金額は現地通貨建てで、税・配当・為替変動は計算に含みません。
3. 「予測と実績」で保存時の予測と、別に用意した株価・市場指数の記録を比べます。価格記録があるのは2件の架空の予測です。対応する記録がない新規予測は結果待ちになります。
4. 「分析ツール」の「学習とモデル」で、古い事例を使って影響の大きさを調整し、後の事例で誤差を比べられます。初期状態の比較には学習用5件と評価用2件を使います。

ニュース、企業、株価は架空です。モデルの数値はこのデータに対する計算結果で、実際の市場での収益性は未検証です。記録と表示設定は使用したブラウザの同じアドレスに保存されます。

オフライン版の動作確認は、Python の Playwright と Chromium を利用できる環境で、リポジトリ直下から `python tests/test_app.py` を実行します。Chromium の実行ファイルは環境変数 `CHROMIUM_BIN` で指定できます。

## APIキーと設定

- **ニュース**：BBC Business / NHK経済の公開RSS、手入力、CSV/JSONに対応します。原文やデータの利用条件を確認してください。
- **株価**：yfinanceでYahoo Financeの日次価格を取得します。APIキーは不要です。Adj Closeがある場合だけ調整済みとして保存します。SBIの価格サービスへの接続ではありません。
- **SBI取扱状況**：公式情報で確認した利用者が、対象市場のフォームまたはCSV/JSONで登録します。未確認・期限切れは分析対象外です。
- **Groq**：外部AI分析にだけキーが必要です。「設定」でキーとモデルを起動中だけ設定でき、接続確認はモデル一覧のみを取得します。記事は分析操作時に送信します。
- **ローカルAI**：分類・検索・学習・予測に外部AI APIを使いません。標準は文字TF-IDF＋Ridgeです。任意の多言語モデルの導入は[詳細ガイド](docs/USER_GUIDE.md#ローカルaiと意味検索モデル)にあります。

キーはGitやチャットへ貼らず、共有したキーは失効・再発行してください。再起動すると画面で入力した一時キー・モデル指定は消えます。継続設定は環境変数で行います。[設定・取り込み・計算条件の詳細](docs/USER_GUIDE.md)を参照してください。

## 文書と検証

| 知りたいこと | 文書 |
|---|---|
| 設定、データソース、取り込み形式、計算条件 | [詳細ガイド](docs/USER_GUIDE.md) |
| SBI銘柄フォームとyfinanceの使い方 | [yfinance・銘柄設定](docs/YFINANCE_2026_11.md) |
| 1市場・少数銘柄での実データ運用 | [実データ運用手順](docs/REAL_DATA_RUNBOOK.md) |
| 更新・Codespaces・古い画面の切り分け | [更新手順](docs/UPDATING.md) |
| CI、テスト、Windowsの検証 | [GitHub Actions](docs/CI.md) |
| 学習候補の発見・確認・除外 | [学習候補レビュー](docs/LEARNING_REVIEW.md) |
| 類似検索の測定と限界 | [性能改善記録](docs/SIMILARITY_PERFORMANCE_2026_11.md) |
| 現在の仕様対応と残課題 | [仕様別の実装状況](docs/SPEC_STATUS.md) |
| 文書全体・過去の評価記録 | [文書一覧](docs/README.md) / [履歴索引](docs/archive/README.md) |

ローカルの基本確認は `uv run --locked --no-sync pytest -q`、`npm.cmd --prefix frontend run build` です。lint・型・ブラウザテストの実行方法は[詳細ガイド](docs/USER_GUIDE.md#テスト)にあります。外部APIの実取得試験は通常のCIから分離しています。

## 保存とバックアップ

データは既定で `.data/real.sqlite` と `.data/demo.sqlite` に保存します。「設定」のSQLiteバックアップまたは[管理CLI](docs/USER_GUIDE.md#バックアップと復元)を使用してください。**JSON出力には記事・価格の版履歴や完全復元に必要な情報をすべて含みません。完全移行・監査には検証済みDBバックアップを使います。**

復元はアプリと他のSQLiteクライアントを停止して行います。ロックファイルを削除して起動制限を回避しないでください。既存の予測・価格版・記事版は、更新時にも保持します。

## ライセンス

ソフトウェアは[MIT License](LICENSE)です。ニュース、価格、埋め込みモデル、依存パッケージの権利・利用条件は別です。実市場の予測精度や投資成果は未確認です。
