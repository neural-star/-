import { useCallback, useEffect, useState } from "react";
import { api, pct, stamp } from "./api";
import type { MarketIndex, IndexMetadata } from "./contracts";
import type { Run } from "./components";
import { Empty, Notice, Panel, Table, Tag } from "./components";
const empty: IndexMetadata = {
  symbol: "",
  name: "",
  market: "XTKS",
  currency: "JPY",
  source: "",
  kind: "index",
};
export function MarketIndices({ run, editable = false }: { run: Run; editable?: boolean }) {
  const [items, setItems] = useState<MarketIndex[]>([]);
  const [form, setForm] = useState(empty);
  const load = useCallback(async () => {
    setItems((await api<{ items: MarketIndex[] }>("/indices")).items);
  }, []);
  useEffect(() => {
    void run(load);
  }, [load, run]);
  return (
    <Panel title="主要指数・市場指標">
      <p className="small muted">
        登録した系列の保存済み終値です。指数とETFは区別し、出典・観測日を表示します。リアルタイムの指数値ではありません。
      </p>
      {items.length ? (
        <Table
          headers={["系列 / 種別", "終値", "前回観測比", "観測日 / 入手日時", "出典 / 状態"]}
          rows={items.map((index) => [
            <>
              {index.name} <code>{index.symbol}</code>
              <br />
              <Tag>{index.kind === "etf" ? "ETF（指数そのものではありません）" : "指数"}</Tag>
            </>,
            index.latest_price
              ? `${index.latest_price.close.toFixed(2)} ${index.currency}`
              : "未取得",
            <span
              className={
                (index.change_percent ?? 0) > 0
                  ? "up"
                  : (index.change_percent ?? 0) < 0
                    ? "down"
                    : ""
              }
            >
              {pct(index.change_percent)}
            </span>,
            index.latest_price ? (
              <>
                {index.latest_price.session}
                <br />
                {stamp(index.latest_price.available_at)}
              </>
            ) : (
              "価格を取り込んでください"
            ),
            <>
              {index.latest_price?.source || index.source}
              <br />
              {index.market_status || "状態未確認"}
            </>,
          ])}
        />
      ) : (
        <Empty>
          指数データは登録されていません。「対象市場」で出典と系列を登録し、正当に利用できる終値を取り込んでください。
        </Empty>
      )}
      {editable && (
        <details className="spaced">
          <summary>指数・市場指標の系列を登録</summary>
          <Notice>
            この登録はSBI取扱確認とは別です。企業銘柄の購入可能性を示しません。入力例を実在する価格として保存しません。
          </Notice>
          <form
            className="fields spaced"
            onSubmit={(e) => {
              e.preventDefault();
              void run(async () => {
                await api("/indices", form);
                await load();
                setForm(empty);
              });
            }}
          >
            {(
              [
                ["symbol", "系列識別子"],
                ["name", "名称"],
                ["currency", "通貨"],
                ["source", "確認元・データ出典"],
              ] as const
            ).map(([key, label]) => (
              <label key={key}>
                {label}
                <input
                  required
                  value={form[key]}
                  onChange={(e) => setForm({ ...form, [key]: e.target.value })}
                />
              </label>
            ))}
            <label>
              市場
              <select
                value={form.market}
                onChange={(e) => setForm({ ...form, market: e.target.value })}
              >
                {["XTKS", "XNYS", "XHKG", "XLON", "XPAR", "XSES"].map((m) => (
                  <option key={m}>{m}</option>
                ))}
              </select>
            </label>
            <label>
              系列の種類
              <select
                value={form.kind}
                onChange={(e) =>
                  setForm({ ...form, kind: e.target.value as IndexMetadata["kind"] })
                }
              >
                <option value="index">指数</option>
                <option value="etf">ETF（指数代替）</option>
              </select>
            </label>
            <div className="wide actions">
              <button type="submit" className="btn primary">
                系列を登録
              </button>
            </div>
          </form>
        </details>
      )}
    </Panel>
  );
}
