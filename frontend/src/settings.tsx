import { GroqKeySettings } from "./groq-key-settings";
import { ExperienceSettings } from "./experience";
import { useState } from "react";
import type { Settings, WorkspaceState } from "./contracts";
import { api, mode } from "./api";
import { Panel, Table, Btn, Link, Run } from "./components";
import { OperationsView } from "./operations";

export function SettingsView({
  state,
  run,
  refresh,
}: {
  state: WorkspaceState;
  run: Run;
  refresh: () => Promise<unknown>;
}) {
  const [cfg, setCfg] = useState<Settings>(state.settings);
  const [saved, setSaved] = useState(false);
  return (
    <div className="flow">
      <div className="actions">
        <Link to="docs">Docs：設定方法と各機能の使い方</Link>
      </div>
      <Panel title="表示モード（かんたん・標準・プロ）">
        <ExperienceSettings />
      </Panel>
      <Panel title="API・ローカルモデルの設定">
        <Table
          headers={["機能", "状態", "サーバー側の設定"]}
          rows={[
            [
              "Groq",
              state.providers.groq ? "キー設定済み（接続は分析時に確認）" : "未設定",
              "GROQ_API_KEY / GROQ_MODEL",
            ],
            [
              "Alpha Vantage",
              state.providers.prices ? "キー設定済み（接続は取得時に確認）" : "未設定",
              "ALPHAVANTAGE_API_KEY",
            ],
            [
              "意味検索",
              state.providers.semantic_configured
                ? "ローカルパス設定済み（ロードは検索時）"
                : "未導入・文字TF-IDFで検索",
              "NI_EMBEDDING_MODEL（ローカルディレクトリ）",
            ],
            ["価格データ", state.price_count + "件", "対象市場からCSV/JSONで取り込み可能"],
          ]}
        />
        <p className="small muted spaced">
          Groqキーは下の欄からこの起動中だけ設定できます。起動時の環境変数でも設定できます。ローカルモデルの導入方法と各データソースの利用条件はREADMEを参照してください。
        </p>
        <GroqKeySettings run={run} refresh={refresh} />
      </Panel>
      <Panel title="再学習の条件">
        <form
          className="fields"
          onSubmit={(e) => {
            e.preventDefault();
            run(async () => {
              await api("/settings", cfg);
              await refresh();
              setSaved(true);
            });
          }}
        >
          {[
            ["minimum", "銘柄ごとの最低完了事例数", 200, 10000, 1],
            ["category_minimum", "カテゴリーごとの最低学習件数", 3, 1000, 1],
            ["quality", "最低品質（0.8〜1）", 0.8, 1, 0.01],
            ["improvement", "採用に必要なMAE改善率（0.02 = 2%）", 0, 0.5, 0.01],
            ["interval_days", "モデルの更新間隔（日）", 1, 365, 1],
          ].map(([key, label, min, max, step]) => (
            <label key={key}>
              {label}
              <input
                type="number"
                min={min}
                max={max}
                step={step}
                value={cfg[key as keyof Settings]}
                onChange={(e) => {
                  setCfg({ ...cfg, [key]: Number(e.target.value) });
                  setSaved(false);
                }}
              />
            </label>
          ))}
          <p className="small muted wide">
            単一ニュースで更新しません。条件を満たした後に手動で学習・評価し、改善を確認して採用します。評価に使った期間は再利用できず、新しいデータの蓄積が必要です。
          </p>
          <div className="wide">
            <button className="btn primary" type="submit">
              条件を保存
            </button>
            {saved && (
              <span className="small up" role="status">
                {" "}
                保存しました
              </span>
            )}
          </div>
        </form>
      </Panel>
      <OperationsView run={run} stocks={state.stocks} />
      <Panel title="データソースと取り込み">
        <p className="muted">
          BBC Business RSS / NHK経済RSS（キー不要、原文全文の再配信なし）、Alpha Vantage
          日次終値（キー必要）、出典付きCSV/JSONに対応しています。取得ボタン、または有効化した定期取得で外部に接続します。
        </p>
        <p className="small muted spaced">
          学習用の調整済み終値と同一市場のベンチマークは、ご自身で利用権のあるデータを取り込んでください。SBI取扱リストも確認元と期限を記録して管理します。
        </p>
        <div className="actions spaced">
          <Link to="coverage">銘柄・株価を取り込む</Link>
          <Link to="global">ニュースを取り込む</Link>
        </div>
      </Panel>
      <Panel title="ワークスペースをエクスポート">
        <p className="small muted">
          予測・ニュース・価格・モデル評価・監査履歴をJSONで保存します。DB全体の保全には上のバックアップ機能を使用してください。JSON出力は完全復元用のDBバックアップとは異なります。
        </p>
        <div className="spaced">
          <Btn
            onClick={() =>
              run(async () => {
                const data = await api("/export");
                const url = URL.createObjectURL(
                  new Blob([JSON.stringify(data, null, 2)], {
                    type: "application/json",
                  }),
                );
                const link = document.createElement("a");
                link.href = url;
                link.download = "news-intelligence-" + mode + ".json";
                link.click();
                setTimeout(() => URL.revokeObjectURL(url), 1000);
              })
            }
          >
            JSONを保存
          </Btn>
        </div>
      </Panel>
    </div>
  );
}
