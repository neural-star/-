import type { TimelineResult } from "../contracts";
import { CATEGORIES as cats } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, pct } from "../api";
import { Notice, Panel, Btn, Table, Chart } from "../components";
export function TimelineView({
  run,
  confirmed,
  symbol,
  setSymbol,
  timeline,
  setTimeline,
  category,
  setCategory,
  reaction,
  setReaction,
}: Pick<
  ScreenContext,
  | "run"
  | "confirmed"
  | "symbol"
  | "setSymbol"
  | "timeline"
  | "setTimeline"
  | "category"
  | "setCategory"
  | "reaction"
  | "setReaction"
>) {
  return (
    <div className="flow">
      <Panel title="カテゴリー別の反応期間">
        <div className="fields">
          <label>
            対象銘柄
            <select
              value={symbol}
              onChange={(e) => {
                setSymbol(e.target.value);
                setTimeline(null);
              }}
            >
              <option value="">銘柄を選択</option>
              {confirmed.map((s) => (
                <option key={s.symbol}>{s.symbol}</option>
              ))}
            </select>
          </label>
          <label>
            カテゴリー
            <select
              value={category}
              onChange={(e) => {
                setCategory(e.target.value);
                setTimeline(null);
              }}
            >
              <option value="">すべて</option>
              {cats.map((c) => (
                <option key={c}>{c}</option>
              ))}
            </select>
          </label>
          <label>
            ニュースの方向（語句による仮分類）
            <select
              value={reaction}
              onChange={(e) => {
                setReaction(e.target.value);
                setTimeline(null);
              }}
            >
              <option value="all">すべて</option>
              <option value="positive">ポジティブ語句</option>
              <option value="negative">ネガティブ語句</option>
            </select>
          </label>
        </div>
        <div className="spaced">
          <Btn
            primary
            disabled={!symbol}
            onClick={() =>
              run(async () =>
                setTimeline(
                  await api<TimelineResult>(
                    "/timeline?symbol=" +
                      encodeURIComponent(symbol) +
                      "&category=" +
                      encodeURIComponent(category) +
                      "&direction=" +
                      reaction,
                  ),
                ),
              )
            }
          >
            期間を比較
          </Btn>
        </div>
      </Panel>
      {timeline && (
        <Panel title="期間別の異常リターン">
          <Notice>{timeline.note}</Notice>
          <Chart
            series={[
              {
                name: "平均異常リターン",
                values: timeline.items.map((r) => r.mean ?? null),
                color: "#74ded6",
              },
              {
                name: "下位10%",
                values: timeline.items.map((r) => r.p10 ?? null),
                color: "#ffa1a6",
              },
              {
                name: "上位10%",
                values: timeline.items.map((r) => r.p90 ?? null),
                color: "#bbaeff",
              },
            ]}
          />
          <Table
            headers={[
              "期間",
              "イベント / 記事数",
              "平均",
              "中央値",
              "標準偏差",
              "平均の95%参考区間",
              "ブロック数",
              "状態",
            ]}
            rows={timeline.items.map((r) => [
              r.horizon + "営業日",
              `${r.event_count ?? r.count} / ${r.article_count ?? r.count}`,
              pct(r.mean),
              pct(r.median),
              pct(r.std),
              r.mean_ci
                ? `${pct(r.mean_ci.lower_bound)} ～ ${pct(r.mean_ci.upper_bound)}`
                : "算出せず",
              r.block_count ?? "—",
              r.status || "参考・条件未記録",
            ])}
          />
        </Panel>
      )}
    </div>
  );
}
