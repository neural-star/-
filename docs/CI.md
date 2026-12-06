# GitHub Actions

通常のpush・Pull Requestで `.github/workflows/ci.yml` が動きます。Actions画面の「Validate application」→「Run workflow」から手動実行もできます。同じブランチやPRに新しい変更を送った場合は、古い実行をキャンセルします。毎週月曜10:30 JSTの定期実行でも、更新された脆弱性情報に対して検査します。

## 検査内容

| ジョブ | 内容 |
|---|---|
| workflow-lint | チェックサムを検証したactionlintでワークフロー構文・式を検査 |
| backend | `uv sync --locked`、依存関係の整合性、Python回帰テスト |
| frontend | `npm ci`、TypeScript検査、Viteビルド |
| quality | Ruffのlint/format、API境界のB/UP/SIM追加検査、pyright、ESLint、Prettier、strict TypeScript、Vitest単体テスト、API型の同期確認 |
| dependency-audit | ロックされたPythonの本番・開発・semantic、npmの本番・全依存を分けて既知の脆弱性を監査 |
| browser | 上のテスト・ビルド成功後、同じ実行のビルド成果物を使いChromiumでデスクトップ／モバイルの操作を検査 |
| windows-runtime | PowerShellで導入・ビルド、Windows起動・ロック・ログ・バックアップ・株価・API境界を検査 |
| test | 全ジョブの成功を集約。既存の必須チェック名 `test` を維持 |

使用するActionsはNode.js 24対応版をフルコミットSHAで固定しています。Dependabotはこの固定参照の更新PRも作成します。

LinuxジョブのOSは `ubuntu-24.04` に固定し、ネイティブWindows検証は `windows-latest` を使います。Playwright 1.56.1はUbuntu 26.04に対応していないため、`ubuntu-latest` の更新によってブラウザー導入が失敗しました。今後OSを変更する場合は、Playwrightの対応OSとセットで検証してください。ブラウザーは固定済みnpm依存に対応するものを `npx --no-install playwright install --with-deps chromium` で導入します。

テスト用サーバーは隔離DBを使用し、APIキーを渡さずに起動します。起動待ちは最大30秒で、起動失敗はログに記録し、終了時はサーバーの停止も待ちます。ライブRSS、有料API呼び出しやモデル重みのダウンロードはCIでは実行しません。依存関係の導入と監査データベース照会には外部通信が必要です。

semanticの監査は任意依存のパッケージも対象にしますが、多言語モデルの重みやモデルとしての性能を検査するものではありません。開発専用のVite/pytest等の検出と、通常起動に含む依存の検出は別の成果物として確認してください。

## 失敗時の確認

Actionsの失敗したジョブを開き、エラーになったステップを確認してください。Artifactsに次を保存します。

- `python-results`：JUnit形式のテスト結果、14日間。
- `browser-results`：スクリーンショット、失敗時のHTML、サーバーログ、結果JSON、14日間。
- `frontend-dist`：ブラウザテストで使うビルド成果物、3日間。
- `audit-<scope>`：監査対象の固定要件と監査JSON、14日間。scopeはPython本番・開発・semantic、npm本番・全依存です。

ジョブが失敗・スキップされた場合、集約ジョブ `test` は成功扱いにしません。ブランチ保護を設定する場合は、この集約チェックを利用できます。

## 依存関係の更新

`.github/dependabot.yml` でPython（uv）・npm・GitHub Actionsを週次チェックし、更新PRを作成します。パッチ／マイナー更新はまとめ、各ecosystemで同時に最大3本の更新PRを開きます。自動マージは行わず、PRのCI結果と互換性を確認して取り込みます。

Dependabotの更新確認・セキュリティアラートはそれぞれGitHubの設定とサービスに依存します。PRが作られる設定と、すべての依存関係に既知の脆弱性がないことは同じではありません。

## ローカルでの再現

依存関係を `bash scripts/setup.sh` で準備した後、次を実行します。lintやformatterの確認コマンドはソースを書き換えません。

```bash
uv run --locked --no-sync ruff check backend scripts
uv run --locked --no-sync ruff check --select B,UP,SIM backend/app/api_dependencies.py backend/app/news_api.py backend/app/stock_api.py backend/tests/test_api_boundaries.py
uv run --locked --no-sync ruff format --check backend scripts
uv run --locked --no-sync pyright
uv run --locked --no-sync pytest -q
cd frontend
npm run lint
npm run format:check
npm run typecheck
npm run test:unit
npm run build
npm audit --omit=dev
npm audit
```

Python本番依存の監査例です。開発依存込みは `--no-dev` を外し、semanticは `--no-dev --extra semantic` にします。エクスポートした要件にはロックのハッシュを含め、監査時に要求します。

```bash
uv export --locked --no-dev --no-emit-project --output-file /tmp/ni-production.txt
uv run --locked --no-sync pip-audit --requirement /tmp/ni-production.txt --require-hashes --disable-pip
```

結果0件は照会時点の既知の脆弱性データベースに対する結果であり、未知の脆弱性や設定不備の不存在を保証しません。監査サービスへの接続失敗を検出0件として扱わず、失敗理由を記録して再実行してください。

TestClientは開発依存の `httpx2` を利用します。従来の `httpx` は外部取得の本番依存として維持します。Starletteの非推奨警告をpytestでエラーにし、旧TestClient経路への逆戻りを検出します。

## Windowsネイティブ実行

`windows-runtime` はWindows runnerのPowerShellでuv固定依存の導入、npm.cmdによる画面ビルドを行います。アプリのlifespan（ログ、SQLite、scheduler）の起動・終了、別Pythonプロセスとの排他、ロックの解放、ログ回転、バックアップ/復元をテストし、集約チェックの必須条件に含めます。POSIXのパーミッション検査だけはWindowsでは適用せず、Windows ACLを設定したとは主張しません。
