/* Build before serving: an existing dist directory is not evidence of freshness. */
const fs = require('node:fs');
const path = require('node:path');
const crypto = require('node:crypto');
const { spawnSync } = require('node:child_process');

const root = path.resolve(__dirname, '..');
const frontend = path.join(root, 'frontend');
const dependencies = crypto.createHash('sha256')
  .update(fs.readFileSync(path.join(frontend, 'package.json')))
  .update(fs.readFileSync(path.join(frontend, 'package-lock.json')))
  .digest('hex');
const marker = path.join(frontend, 'node_modules', '.ni-dependencies.sha256');
const installed = fs.existsSync(path.join(frontend, 'node_modules', '.bin', 'vite'));
const recorded = fs.existsSync(marker) ? fs.readFileSync(marker, 'utf8').trim() : '';
const npm = process.platform === 'win32' ? 'npm.cmd' : 'npm';
function run(args) {
  const result = spawnSync(npm, args, { cwd: frontend, stdio: 'inherit' });
  if (result.error || result.status !== 0) {
    process.stderr.write('画面の準備に失敗しました。サーバーは起動しません。上のエラーを確認してください。\n');
    process.exit(result.status || 1);
  }
}
if (!installed || recorded !== dependencies) {
  process.stdout.write('画面の固定依存関係を準備しています…\n');
  run(['ci', '--no-audit', '--no-fund', '--cache', path.join(root, '.data', 'npm-cache')]);
  fs.mkdirSync(path.dirname(marker), { recursive: true });
  fs.writeFileSync(marker, dependencies + '\n');
}
process.stdout.write('現在のソースから画面をビルドしています…\n');
run(['run', 'build']);
if (!fs.existsSync(path.join(frontend, 'dist', 'index.html'))) {
  process.stderr.write('ビルド後の index.html がありません。サーバーは起動しません。\n');
  process.exit(1);
}
