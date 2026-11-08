# NEWS INTELLIGENCE（フロントエンド・プロトタイプ）

Figmaデザイン（design/*.png）を再現し、クリックで操作できるWebプロトタイプを作る。バックエンド・実データ・AI推論は作らない（モックデータのみ）。

## 読む順番
1. docs/PROGRESS.md（進捗。作業の最初に読み、最後に更新）
2. docs/SPEC.md（トークン・ルート・フロー・フェーズ）
3. design/*.png（見本。画像として開いて確認。開けない場合は作業前に報告）

## 技術
Vite + React + TypeScript(strict) + react-router-dom。スタイルはCSS変数 + CSS Modules。チャートは自前SVG。
実行時依存は react-router-dom と @fontsource/noto-sans-jp のみ。開発依存はViteテンプレ標準 + vitest。ほかを足す前に理由を書いて確認する。
コマンド: npm run dev / build / lint / test

## ルール
- 見た目は design/*.png が正。文言・数値・色・余白をそのまま再現し、独自の装飾や機能を足さない。
- PNGを背景画像や <img> として貼らない（HTML/CSSで作る）。
- 文言は日本語のまま。読み取れない文字・数値は推測せず、TODO(design) を残して報告する。
- 依頼されたフェーズだけを実装する。範囲外のリファクタや全体の書き直しをしない。
- 終える前に npm run build と npm run lint を実行し、結果を報告する。
- 終わったら PROGRESS.md に、完了したこと・デザインとの差分・未対応・判断したことを書く。