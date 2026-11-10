import type { HistoryResult } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, stamp, pct } from "../api";
import { Empty, Panel, Btn, Link, Table, Chart } from "../components";
export function HistoryView({
  run,
  refresh,
  newsId,
  symbol,
  history,
  setHistory,
  setMessage,
  choose,
}: Pick<
  ScreenContext,
  "run" | "refresh" | "newsId" | "symbol" | "history" | "setHistory" | "setMessage" | "choose"
>) {
  return (
    <div className="flow">
      <Panel title="過去事例と実際の株価反応">
        {choose()}
        <div className="actions spaced">
          <Btn
            primary
            disabled={!newsId || !symbol}
            onClick={() =>
              run(async () =>
                setHistory(await api<HistoryResult>("/history/" + newsId + "/" + symbol)),
              )
            }
          >
            類似事例・実績を検索
          </Btn>
        </div>
      </Panel>
      {history && (
        <>
          <Panel title="選択ニュースの実際の反応">
            <p className="small muted">{history.current.schedule.condition}</p>
            <Table
              headers={["期間", "実際のリターン", "市場リターン", "異常リターン", "状態"]}
              rows={history.current.outcomes.map((o) => [
                o.horizon + "営業日",
                pct(o.raw_return),
                pct(o.benchmark_return),
                pct(o.abnormal_return),
                o.status,
              ])}
            />
            <div className="actions spaced">
              <Btn
                onClick={() =>
                  run(async () => {
                    if (
                      !confirm(
                        "ニュースと銘柄の関連、調整済み価格の出典、イベント時刻の品質を確認済みですか？",
                      )
                    )
                      return;
                    await api("/learning", {
                      news_id: newsId,
                      symbol,
                      quality: 1,
                    });
                    setMessage("品質確認済み学習候補に登録しました");
                    await refresh();
                  })
                }
              >
                品質を確認して学習候補に登録
              </Btn>
            </div>
          </Panel>
          <Panel title="類似する過去ニュース">
            <p className="muted small">
              {history.method} · 過去事例は因果関係や将来の再現を保証しません。
            </p>
            {history.items.length ? (
              history.items.map((n) => (
                <div className="spaced" key={n.id}>
                  <Link to={"news/" + n.id}>{n.title}</Link>
                  <p className="small muted">
                    {stamp(n.published_at)} · {n.source} · 類似度 {n.similarity.toFixed(3)}
                  </p>
                  <Chart
                    series={[
                      {
                        name: "実際のリターン",
                        values: n.event.outcomes.map((o) => o.raw_return),
                        color: "#bbaeff",
                      },
                      {
                        name: "異常リターン",
                        values: n.event.outcomes.map((o) => o.abnormal_return),
                        color: "#74ded6",
                      },
                    ]}
                  />
                </div>
              ))
            ) : (
              <Empty>同じ銘柄の過去事例がありません。</Empty>
            )}
          </Panel>
        </>
      )}
    </div>
  );
}
