import { useState } from "react";
import type { StockDetail } from "../contracts";
import type { ScreenContext } from "../screen-context";
import { api, mode, stamp } from "../api";
import { Empty, Panel, Btn, Tag, Chart, Link, Notice } from "../components";
export function StockView({
  run,
  refresh,
  stock,
  setStock,
  card,
  watch,
  watched,
}: Pick<ScreenContext, "run" | "refresh" | "stock" | "setStock" | "card" | "watch" | "watched">) {
  const [fetching, setFetching] = useState(false);
  const [priceMessage, setPriceMessage] = useState("");
  const latest = stock?.prices.at(-1);
  const priceBlockReason =
    mode === "demo"
      ? "デモには実際の株価を取得しません。実データモードに切り替えてください。"
      : stock?.status !== "confirmed"
        ? "外部取得には有効なSBI取扱確認が必要です。対象市場で確認元と日時を更新してください。"
        : "";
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
                : stock.status === "unavailable"
                  ? "SBI取扱なし"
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
          <Link to="coverage">銘柄の確認情報・価格を取り込む</Link>
        </div>
      </Panel>
      <Panel title="株価データ">
        <p className="small muted">
          SBI取扱情報は分析対象の確認に使います。以下の外部取得はSBIからの取得ではなく、Yahoo
          Financeをyfinanceで取得する日次終値です。APIキーは不要です。リアルタイム株価ではありません。
        </p>
        <div className="actions spaced">
          <Btn
            disabled={fetching || !!priceBlockReason}
            onClick={() => {
              setFetching(true);
              setPriceMessage("");
              void run(async () => {
                const r = await api("/stocks/" + stock.symbol + "/prices", {});
                setStock(await api<StockDetail>("/stocks/" + stock.symbol));
                setPriceMessage(`${r.count}件を取得しました。${r.note}`);
                await refresh();
              }).finally(() => setFetching(false));
            }}
          >
            {fetching ? "株価を取得中…" : "yfinanceで株価を取得"}
          </Btn>
          <Btn
            disabled={fetching || !!priceBlockReason}
            onClick={() => {
              setFetching(true);
              setPriceMessage("");
              void run(async () => {
                const r = await api("/stocks/" + stock.symbol + "/benchmark/prices", {});
                setPriceMessage(`ベンチマーク ${r.symbol}：${r.count}件。${r.note}`);
                await refresh();
              }).finally(() => setFetching(false));
            }}
          >
            ベンチマークをyfinanceで取得
          </Btn>
          <Link to="docs">取得方法・計算に必要なデータ</Link>
        </div>
        {priceBlockReason && (
          <div className="spaced">
            <Notice>{priceBlockReason}</Notice>
          </div>
        )}
        {priceMessage && (
          <p className="small spaced" role="status">
            {priceMessage}
          </p>
        )}
        <p className="small muted spaced">
          調整済み終値（Adj
          Close）が取得できた場合だけ調整済みとして保存します。未調整は学習対象外です。銘柄とベンチマークを同じ調整方針で揃えてください。過去日の価格も今回の取得時点から利用可能とし、過去の予測へ遡って混ぜません。利用条件・取得制限はYahoo側の規定に従います。
        </p>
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
          <div className="spaced">
            <Empty>
              保存済みの株価はありません。外部取得か、価格ファイルの取り込みから準備できます。
            </Empty>
            <div className="actions spaced">
              <Link to="coverage">CSV/JSONで価格を取り込む</Link>
            </div>
          </div>
        )}
      </Panel>
      <Panel title="関連ニュース">
        {stock.news.length ? (
          stock.news.slice(0, 15).map(card)
        ) : (
          <div>
            <Empty>関連付けられたニュースはありません。</Empty>
            <div className="actions spaced">
              <Link to="global">ニュースを探す・取り込む</Link>
              <Link to="input">ニュースを入力する</Link>
            </div>
          </div>
        )}
      </Panel>
    </div>
  ) : (
    <Empty>銘柄を読み込み中…</Empty>
  );
}
