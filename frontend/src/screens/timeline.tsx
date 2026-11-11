import { BeginnerGuide, ExperienceDetails, ProfessionalNote } from "../experience-guide";
import { useExperience } from "../experience";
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
  const { experience } = useExperience();
  return (
    <div className="flow">
      <BeginnerGuide topic="timeline" />
      <ProfessionalNote>
        <strong>集計条件の確認</strong>
        <p>
          対象 {symbol || "未選択"} · カテゴリー {category || "全カテゴリー"} · ニュース語句の方向{" "}
          {reaction === "all" ? "指定なし" : reaction === "positive" ? "ポジティブ" : "ネガティブ"}
          。同一銘柄・反応初営業日の記事を集約し、期間ごとのイベント数と時系列ブロック数を確認します。
        </p>
      </ProfessionalNote>
      <Panel
        title={
          experience === "beginner" ? "どんなニュースの後を比べますか？" : "カテゴリー別の反応期間"
        }
      >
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
        <Panel
          title={
            experience === "beginner" ? "市場全体と比べた過去の値動き" : "期間別の異常リターン"
          }
        >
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
          {experience === "beginner" && (
            <>
              <p className="small muted spaced">
                以下は過去の平均です。今回の予測ではありません。データ不足や参考扱いの表示も確認してください。
              </p>
              <Table
                headers={["何営業日後", "比べた出来事", "市場平均との差", "状態"]}
                rows={timeline.items.map((r) => [
                  r.horizon + "営業日",
                  r.event_count ?? r.count,
                  pct(r.mean),
                  r.status || "参考・条件未記録",
                ])}
              />
            </>
          )}
          <ExperienceDetails title="ばらつき・件数・計算の詳しい内訳">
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
          </ExperienceDetails>
        </Panel>
      )}
    </div>
  );
}
