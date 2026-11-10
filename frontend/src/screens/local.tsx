import type { LocalAnalysis } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, pct, go } from "../api";
import { Empty, Notice, Panel, Btn, Link, Tag, Table } from "../components";
import { Cpu } from "lucide-react";
export function LocalView({
  run,
  refresh,
  confirmed,
  newsId,
  symbol,
  setSymbol,
  analysis,
  setAnalysis,
  choose,
  forecastTable,
}: Pick<
  ScreenContext,
  | "run"
  | "refresh"
  | "confirmed"
  | "newsId"
  | "symbol"
  | "setSymbol"
  | "analysis"
  | "setAnalysis"
  | "choose"
  | "forecastTable"
>) {
  return (
    <div className="flow">
      <Notice>完全ローカル処理 · 推論・類似検索・学習で外部AI APIは呼び出しません。</Notice>
      <Panel title="分析するニュースと銘柄">
        {choose()}
        <div className="actions spaced">
          <Btn
            primary
            disabled={!newsId}
            onClick={() =>
              run(async () => {
                const a = await api<LocalAnalysis>("/local/analyze", {
                  news_id: newsId,
                  symbol,
                });
                setAnalysis(a);
                setSymbol(a.symbol);
              })
            }
          >
            <Cpu size={15} />
            ローカルで分析
          </Btn>
          <Link to="input">新しいニュースを入力</Link>
        </div>
        {!confirmed.length && (
          <p className="small gold spaced">分析にはSBI取扱確認済みの銘柄が必要です。</p>
        )}
      </Panel>
      {analysis && (
        <>
          <Panel
            title="期間ごとの予測"
            right={<Tag tone="accent">CPU · {analysis.model_version || "モデル未採用"}</Tag>}
          >
            {analysis.reason && <Notice>{analysis.reason}</Notice>}
            <div className="tags spaced">
              <Tag>{analysis.category}</Tag>
              <Tag>参照事例 {analysis.reference_count}件</Tag>
              <Tag>確信度：数値化しません</Tag>
            </div>
            {forecastTable(analysis)}
            <p className="small muted spaced">
              {analysis.interval_label ||
                "予測区間の校正条件は記録されていません。保証された被覆率を示しません。"}
            </p>
            <p className="muted small spaced">{analysis.explanation}</p>
            <p className="muted small">{analysis.schedule.condition}</p>
            <p className="small muted">
              学習データ範囲{" "}
              {analysis.data_range
                ?.map((v) =>
                  new Intl.DateTimeFormat("ja-JP", { timeZone: "Asia/Tokyo" }).format(new Date(v)),
                )
                .join(" 〜 ") || "なし"}
            </p>
            <div className="actions spaced">
              <Btn
                primary
                disabled={!analysis.forecasts.some((f) => f.value != null)}
                onClick={() =>
                  run(async () => {
                    await api("/predictions", { news_id: newsId, symbol });
                    await refresh();
                    go("compare");
                  })
                }
              >
                予測を固定して保存
              </Btn>
            </div>
          </Panel>
          {analysis.historical_reference && (
            <Panel title="カテゴリー・市場別の過去反応（参考分布）">
              <Notice>
                {analysis.historical_reference.note ||
                  "過去に観測した反応の分布です。今回の記事の予測値や因果効果ではありません。"}
              </Notice>
              <Table
                headers={[
                  "期間",
                  "イベント / 記事数",
                  "平均異常リターン",
                  "中央値",
                  "10–90%点",
                  "正の割合",
                  "平均の95%参考区間",
                  "状態",
                ]}
                rows={analysis.historical_reference.items.map((item) => [
                  `${item.horizon}営業日`,
                  `${item.event_count ?? item.count} / ${item.article_count ?? item.count}`,
                  pct(item.mean),
                  pct(item.median),
                  `${pct(item.p10)} ～ ${pct(item.p90)}`,
                  item.positive_fraction == null
                    ? "—"
                    : (item.positive_fraction * 100).toFixed(1) + "%",
                  item.mean_ci
                    ? `${pct(item.mean_ci.lower_bound)} ～ ${pct(item.mean_ci.upper_bound)}`
                    : "独立ブロック不足・算出せず",
                  item.status === "reference_only"
                    ? "過去分布・予測ではありません"
                    : item.status || "参考",
                ])}
              />
            </Panel>
          )}
          <Panel title="過去の類似ニュース">
            <p className="small muted">{analysis.similar.method}</p>
            {analysis.similar.items.length ? (
              analysis.similar.items.map((n) => (
                <div key={n.id} className="spaced">
                  <Link to={"news/" + n.id}>{n.title}</Link>
                  <span className="small muted"> 類似度 {n.similarity.toFixed(3)}</span>
                </div>
              ))
            ) : (
              <Empty>比較できる過去のニュースがありません。</Empty>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
