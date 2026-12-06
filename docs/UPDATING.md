# 更新した画面が表示されない場合

GitHubへのpushは、起動済みCodespacesのコードやサーバーを自動更新する操作ではありません。画面は「Codespacesのチェックアウト」「ビルド済み画面」「起動中のPythonサーバー」「ブラウザー」の4か所で古くなる可能性があります。

たとえば設定画面に「最低完了事例数40」「キーは画面に入力・表示せず、起動時の環境変数で渡します」と表示され、表示モードの設定とGroqキー入力欄がない場合、今回の新しい画面と一致しません。モバイル用のラベル表示だけが原因ではありません。

## Codespacesでの更新手順

1. **Codespacesのターミナル**で、8000番のアプリを起動したターミナルを開き、Ctrl+Cで停止します。Windows側のPowerShellではなく、そのCodespace内で操作してください。
2. リポジトリのフォルダーで、現在の状態を確認します。

   ```bash
   pwd
   git status --short --branch
   git log -1 --oneline
   git remote -v
   ```

   作業途中の変更がある場合は、その内容を確認して保持してください。以下の更新が競合したら停止し、`git reset --hard` や変更の削除で解決しないでください。

3. 最新のmainを取り込み、依存と画面を準備し、起動します。

   ```bash
   git pull --ff-only origin main &&
   bash scripts/setup.sh &&
   bash scripts/dev.sh
   ```

   `git pull` が失敗した場合は、後続コマンドに進まずメッセージを確認してください。別のブランチやローカルコミットがある場合、自動的に破棄・切替は行いません。

4. 起動ログの `NEWS INTELLIGENCE: ソース ...` を確認します。Codespacesの「ポート」一覧から、そのCodespaceの8000番を開きます。元の古いタブとは別のCodespaceを開いていないことも確認してください。
5. ブラウザーでCtrl+Shift+Rを押して再読み込みします。「設定」の先頭に「表示モード（かんたん・標準・プロ）」、API設定内に「Groqのキーを設定」が表示されることを確認します。

接続を広げる目的でHost検証を解除したり、サーバーを無条件に外部公開したりしないでください。Codespacesの転送経路でローカルアクセス制限のエラーになる場合は、そのエラーを別途確認する必要があります。ポートをpublicへ変更する必要はありません。

## 起動スクリプトによる画面の更新

`scripts/dev.sh` は、起動時に現在のソースから必ず画面をビルドします。古い `frontend/dist` が存在するだけでは、その画面をそのまま配信しません。`package.json` または `package-lock.json` が変わった場合や、依存確認用マーカーがない場合は、先に `npm ci` で固定依存を準備します。変更のない次回起動では再インストールを省略します。

依存確認マーカーはGit管理外の `frontend/node_modules/.ni-dependencies.sha256` に保存します。記事DB、予測、APIキーを保存するものではありません。ビルドに失敗した場合、新しいサーバーは起動しません。失敗前に起動していた別サーバーを自動停止する機能はないため、更新前のCtrl+Cが必要です。

Gitから新しいコードを取る処理は自動実行しません。利用者の未コミット変更を上書きする更新・強制リセット・自動stashも行いません。

## まだ古い場合に確認するもの

Codespaces内での `git status --short --branch`、`git log -1 --oneline`、セットアップと起動の最後のエラーメッセージを確認します。起動したターミナルと、ブラウザーのURLが指すCodespaceが一致するかも確認してください。APIキーや環境変数の値を出力・共有する必要はありません。

## Codespacesで同一オリジンのエラーになる場合

認証付きの転送URLのHTTPS Originと、転送先localhostのHTTP Originは異なります。利用する転送URLのオリジンだけを `NI_TRUSTED_ORIGIN` に明示指定して起動できます（末尾スラッシュ、パス、ワイルドカードは禁止）。例:

```bash
NI_TRUSTED_ORIGIN="https://YOUR-CODESPACE-8000.app.github.dev" bash scripts/dev.sh
```

実際のアドレスバーにあるオリジンへ置き換えてください。この指定でも接続元・Host・cross-site検査は維持されます。ポートはprivateのまま使用し、外部公開しないでください。
