# GitHub Actions

通常のpush・Pull Requestで `.github/workflows/ci.yml` が動きます。Actions画面の「Validate application」→「Run workflow」から手動実行もできます。同じブランチやPRに新しい変更を送った場合は、古い実行をキャンセルします。

## 検査内容

| ジョブ | 内容 |
|---|---|
| workflow-lint | チェックサムを検証したactionlintでワークフロー構文・式を検査 |
| backend | `uv sync --locked`、依存関係の整合性、Python回帰テスト |
| frontend | `npm ci`、TypeScript検査、Viteビルド |
| browser | 上のテスト・ビルド成功後、同じ実行のビルド成果物を使いChromiumでデスクトップ／モバイルの操作を検査 |
| test | 全ジョブの成功を集約。既存の必須チェック名 `test` を維持 |

使用するActionsはNode.js 24対応版をフルコミットSHAで固定しています。Dependabotはこの固定参照の更新PRも作成します。

全ジョブのOSは `ubuntu-24.04` に固定しています。Playwright 1.56.1はUbuntu 26.04に対応していないため、`ubuntu-latest` の更新によってブラウザー導入が失敗しました。今後OSを変更する場合は、Playwrightの対応OSとセットで検証してください。ブラウザーは固定済みnpm依存に対応するものを `npx --no-install playwright install --with-deps chromium` で導入します。

テスト用サーバーは隔離DBを使用し、APIキーを渡さずに起動します。起動待ちは最大30秒で、起動失敗はログに記録し、終了時はサーバーの停止も待ちます。ライブRSS、有料APIやモデルのダウンロードはCIでは実行しません。

## 失敗時の確認

Actionsの失敗したジョブを開き、エラーになったステップを確認してください。Artifactsに次を保存します。

- `python-results`：JUnit形式のテスト結果、14日間。
- `browser-results`：スクリーンショット、失敗時のHTML、サーバーログ、結果JSON、14日間。
- `frontend-dist`：ブラウザテストで使うビルド成果物、3日間。

ジョブが失敗・スキップされた場合、集約ジョブ `test` は成功扱いにしません。ブランチ保護を設定する場合は、この集約チェックを利用できます。

## 依存関係の更新

`.github/dependabot.yml` でPython（uv）・npm・GitHub Actionsを週次チェックし、更新PRを作成します。パッチ／マイナー更新はまとめ、各ecosystemで同時に最大3本の更新PRを開きます。自動マージは行わず、PRのCI結果と互換性を確認して取り込みます。

Dependabotの更新確認・セキュリティアラートはそれぞれGitHubの設定とサービスに依存します。PRが作られる設定と、すべての依存関係に既知の脆弱性がないことは同じではありません。
