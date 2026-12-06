import type { PredictionReport } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, stamp, pct } from "../api";
import { Empty, Notice, Panel, Btn, Link, Tag, Table, Chart } from "../components";
import { RefreshCw } from "lucide-react";
export function CompareView({
  run,
  refresh,
  compare,
  setCompare,
  setMessage,
}: Pick<ScreenContext, "run" | "refresh" | "compare" | "setCompare" | "setMessage">) {
  return (
    <div className="flow">
      <div className="actions">
        <Btn
          onClick={() =>
            run(async () => {
              await api("/predictions/reconcile", {});
              setCompare(await api<PredictionReport>("/predictions"));
              await refresh();
            })
          }
        >
          <RefreshCw size={14} />
          保存済み価格で実績を照合
        </Btn>
        <Link to="local">新しい予測</Link>
      </div>
      <Notice>
        予測日時・モデル・入力ニュース・学習範囲は保存後に変更できません。実績は調整済み価格が揃った時点で固定します。
      </Notice>
      {compare?.metrics && (
        <Panel title="予測性能">
          <div className="quad">
            {[
              ["評価件数", compare.metrics.count],
              ["MAE", compare.metrics.mae.toFixed(3) + " pp"],
              ["RMSE", compare.metrics.rmse.toFixed(3) + " pp"],
              ["方向一致率", (compare.metrics.direction_accuracy * 100).toFixed(1) + "%"],
              ["MSE", compare.metrics.mse.toFixed(3) + " pp²"],
              [
                "区間カバレッジ",
                compare.metrics.coverage == null
                  ? "—"
                  : (compare.metrics.coverage * 100).toFixed(1) + "%",
              ],
            ].map(([l, v]) => (
              <div className="stat" key={l}>
                <small>{l}</small>
                <b>{v}</b>
              </div>
            ))}
          </div>
          <p className="small muted spaced">{compare.unit}</p>
        </Panel>
      )}
      {compare?.items.length ? (
        compare.items.map((p) => (
          <Panel key={p.id} title={p.news.title} right={<Tag>{p.stock.symbol}</Tag>}>
            <p className="muted small">
              予測 {stamp(p.created_at)} · モデル {p.model_version} · 記録 {p.id.slice(0, 8)}
            </p>
            <Chart
              series={[
                {
                  name: "予測異常リターン",
                  values: p.comparison.map((o) => o.value),
                  color: "#74ded6",
                },
                {
                  name: "実際の異常リターン",
                  values: p.comparison.map((o) => o.abnormal_return),
                  color: "#bbaeff",
                },
              ]}
            />
            <Table
              headers={[
                "期間",
                "予測",
                "実際",
                "異常リターン実績",
                "誤差 pp",
                "方向一致",
                "区間内",
                "状態",
              ]}
              rows={p.comparison.map((o) => [
                o.horizon + "日",
                pct(o.value),
                pct(o.raw_return),
                pct(o.abnormal_return),
                o.error?.toFixed(3) ?? "—",
                o.direction_match == null ? "—" : o.direction_match ? "一致" : "不一致",
                o.in_interval == null ? "—" : o.in_interval ? "内" : "外",
                o.status,
              ])}
            />
            <div className="actions spaced">
              <Btn
                onClick={() =>
                  run(async () => {
                    if (!confirm("関連銘柄・出典・価格・イベント日時の品質を確認済みですか？"))
                      return;
                    await api("/learning", {
                      news_id: p.news.id,
                      prediction_id: p.id,
                      symbol: p.stock.symbol,
                      quality: 1,
                    });
                    setMessage("学習候補に登録しました");
                    await refresh();
                  })
                }
              >
                品質を確認して学習候補へ
              </Btn>
            </div>
          </Panel>
        ))
      ) : (
        <Empty>
          予測はまだ保存されていません。データ不足の場合は数値を作らず、学習と採用を待ちます。
        </Empty>
      )}
    </div>
  );
}
