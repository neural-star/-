import type { StockDetail } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, mode, stamp } from "../api";
import { Empty, Panel, Btn, Tag, Chart } from "../components";
export function StockView({
  run,
  refresh,
  stock,
  setStock,
  setMessage,
  card,
  watch,
  watched,
}: Pick<
  ScreenContext,
  "run" | "refresh" | "stock" | "setStock" | "setMessage" | "card" | "watch" | "watched"
>) {
  const latest = stock?.prices.at(-1);
  return stock ? (
    <div className="flow">
      <Panel
        title={stock.name + " · " + stock.symbol}
        right={
          <Tag>
            {stock.status === "confirmed"
              ? "SBI取扱確認済み"
              : stock.status === "expired"
                ? "SBI確認期限切れ"
                : "取扱未確認"}
          </Tag>
        }
      >
        <p className="muted">
          {stock.country} · {stock.market} · {stock.currency} · {stock.sector}
        </p>
        <p className="small muted spaced">
          確認元 {stock.verification_source || "未登録"} · {stamp(stock.verified_at)}
          {stock.verification_expires_at && <> · 確認期限 {stamp(stock.verification_expires_at)}</>}
        </p>
        <p className="small muted">ベンチマーク {stock.benchmark}</p>
        <div className="actions spaced">
          <Btn onClick={() => watch("stock", stock.symbol)}>
            {watched("stock", stock.symbol) ? "ウォッチ解除" : "ウォッチに保存"}
          </Btn>
          <Btn
            disabled={mode === "demo"}
            onClick={() =>
              run(async () => {
                const r = await api("/stocks/" + stock.symbol + "/prices", {});
                setStock(await api<StockDetail>("/stocks/" + stock.symbol));
                setMessage(r.note);
                await refresh();
              })
            }
          >
            Alpha Vantageから価格を取得
          </Btn>
        </div>
        {latest ? (
          <>
            <div className="stat spaced">
              <small>最終観測終値 · {latest.source}</small>
              <b>
                {latest.close.toFixed(2)} {stock.currency}
              </b>
              <p>
                {latest.session} · {stamp(latest.available_at)}
              </p>
            </div>
            <Chart
              series={[
                {
                  name: "保存済み終値（" + stock.currency + "）",
                  values: stock.prices.map((p) => p.close),
                  color: "#74ded6",
                },
              ]}
            />
            <p className="small muted">
              横軸: {stock.prices[0].session} 〜 {latest.session}
              （取引日順）
            </p>
            <p className="small gold">
              {latest.adjusted ? "調整済み価格" : "未調整価格：学習・異常リターン計算対象外"}
            </p>
          </>
        ) : (
          <Empty>株価はまだ取得されていません。</Empty>
        )}
      </Panel>
      <Panel title="関連ニュース">
        {stock.news.length ? (
          stock.news.slice(0, 15).map(card)
        ) : (
          <Empty>関連付けられたニュースはありません。</Empty>
        )}
      </Panel>
    </div>
  ) : (
    <Empty>銘柄を読み込み中…</Empty>
  );
}
