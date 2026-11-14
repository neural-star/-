import { useState } from "react";
import type { components } from "./generated-api";
import type { Stock } from "./contracts";
import { api } from "./api";
import { Btn, type Run } from "./components";

type StockIn = components["schemas"]["StockIn"];
const empty: StockIn = {
  symbol: "",
  name: "",
  market: "XTKS",
  country: "日本",
  currency: "JPY",
  sector: "未分類",
  benchmark: "",
  status: "unverified",
  verification_source: "",
  verified_at: null,
  verification_expires_at: null,
  price_provider_symbol: null,
};
const markets = {
  XTKS: ["日本", "JPY"],
  XNYS: ["米国", "USD"],
  XHKG: ["香港", "HKD"],
  XLON: ["英国", "GBP"],
  XPAR: ["フランス", "EUR"],
  XSES: ["シンガポール", "SGD"],
} as const;
function localDate(iso?: string | null) {
  if (!iso) return "";
  const date = new Date(iso);
  return new Date(date.getTime() - date.getTimezoneOffset() * 60000).toISOString().slice(0, 16);
}
export function StockSettings({
  stocks,
  run,
  refresh,
}: {
  stocks: Stock[];
  run: Run;
  refresh: () => Promise<unknown>;
}) {
  const [form, setForm] = useState<StockIn>(empty);
  const [editing, setEditing] = useState("");
  const [date, setDate] = useState("");
  const [expiry, setExpiry] = useState("");
  const [pending, setPending] = useState(false);
  const [message, setMessage] = useState("");
  function update<K extends keyof StockIn>(key: K, value: StockIn[K]) {
    setForm({ ...form, [key]: value });
    setMessage("");
  }
  return (
    <div>
      <p className="small muted">
        SBI公式サイトで確認した内容を入力します。yfinanceで価格が取れても、SBIで取扱いがあるとは認定しません。
      </p>
      <label className="spaced">
        登録・編集する銘柄
        <select
          aria-label="登録・編集する銘柄"
          value={editing}
          onChange={(event) => {
            const id = event.target.value;
            setEditing(id);
            setMessage("");
            const stock = stocks.find((item) => item.symbol === id);
            if (stock) {
              setForm({
                ...stock,
                status: stock.status === "expired" ? "unverified" : stock.status,
              });
              setDate(localDate(stock.verified_at));
              setExpiry(localDate(stock.verification_expires_at));
            } else {
              setForm(empty);
              setDate("");
              setExpiry("");
            }
          }}
        >
          <option value="">新しい銘柄を登録</option>
          {stocks.map((stock) => (
            <option key={stock.symbol} value={stock.symbol}>
              {stock.symbol} · {stock.name}
            </option>
          ))}
        </select>
      </label>
      <form
        className="fields spaced"
        onSubmit={(event) => {
          event.preventDefault();
          if (pending) return;
          setPending(true);
          setMessage("");
          void run(async () => {
            await api("/stocks/import", [
              {
                ...form,
                verified_at: date ? new Date(date).toISOString() : null,
                verification_expires_at: expiry ? new Date(expiry).toISOString() : null,
                price_provider_symbol: form.price_provider_symbol?.trim() || null,
              },
            ]);
            await refresh();
            setEditing(form.symbol);
            setMessage("銘柄を保存しました。確認済みなら銘柄詳細から株価を取得できます。");
          }).finally(() => setPending(false));
        }}
      >
        <label>
          銘柄ID・ティッカー
          <input
            required
            maxLength={30}
            pattern="[A-Za-z0-9.^:_\u002d]+"
            placeholder="例：7203、AAPL"
            value={form.symbol}
            readOnly={!!editing}
            onChange={(event) => update("symbol", event.target.value)}
          />
        </label>
        <label>
          企業名
          <input
            required
            maxLength={200}
            value={form.name}
            onChange={(event) => update("name", event.target.value)}
          />
        </label>
        <label>
          市場
          <select
            aria-label="市場"
            value={form.market}
            disabled={!!editing}
            onChange={(event) => {
              const market = event.target.value as StockIn["market"];
              setForm({
                ...form,
                market,
                country: markets[market][0],
                currency: markets[market][1],
              });
            }}
          >
            {Object.entries(markets).map(([id, [name]]) => (
              <option key={id} value={id}>
                {name} / {id}
              </option>
            ))}
          </select>
        </label>
        <label>
          国・地域
          <input
            required
            maxLength={80}
            value={form.country}
            onChange={(event) => update("country", event.target.value)}
          />
        </label>
        <label>
          通貨
          <input
            required
            pattern="[A-Z]{3}"
            value={form.currency}
            readOnly={!!editing}
            onChange={(event) => update("currency", event.target.value)}
          />
        </label>
        <label>
          業種
          <input
            maxLength={100}
            value={form.sector || ""}
            onChange={(event) => update("sector", event.target.value)}
          />
        </label>
        <label>
          ベンチマークのティッカー
          <input
            required
            maxLength={30}
            placeholder="例：^N225、^GSPC（用途に合わせて選択）"
            value={form.benchmark}
            onChange={(event) => update("benchmark", event.target.value)}
          />
        </label>
        <label>
          Yahoo価格取得用ティッカー（任意）
          <input
            maxLength={30}
            placeholder="例：7203.T、AAPL、0700.HK"
            value={form.price_provider_symbol || ""}
            onChange={(event) => update("price_provider_symbol", event.target.value)}
          />
        </label>
        <label>
          SBI取扱確認状況
          <select
            aria-label="SBI取扱確認状況"
            value={form.status}
            onChange={(event) => update("status", event.target.value as StockIn["status"])}
          >
            <option value="unverified">未確認（分析対象外）</option>
            <option value="confirmed">公式情報で取扱確認済み</option>
            <option value="unavailable">取扱なし</option>
          </select>
        </label>
        <label>
          確認元URL・資料名
          <input
            required={form.status === "confirmed"}
            maxLength={2000}
            value={form.verification_source || ""}
            onChange={(event) => update("verification_source", event.target.value)}
          />
        </label>
        <label>
          確認日時（この端末の時刻）
          <input
            required={form.status === "confirmed"}
            type="datetime-local"
            value={date}
            onChange={(event) => setDate(event.target.value)}
          />
        </label>
        <label>
          確認の有効期限（任意・この端末の時刻）
          <input
            type="datetime-local"
            value={expiry}
            onChange={(event) => setExpiry(event.target.value)}
          />
        </label>
        <p className="small muted wide">
          日本株の4桁コードは自動で「.T」を補います。その他はYahooのティッカーを確認してください。ベンチマークは同じ市場・通貨・調整方針で選びます。例の銘柄や指数は入力書式の説明で、SBI取扱い・取得成功・適切性を保証しません。確認済みには実際の確認元と日時が必要です。
        </p>
        <div className="actions wide">
          <button className="btn primary" disabled={pending}>
            {pending ? "保存中…" : "銘柄の設定を保存"}
          </button>
          <Btn
            disabled={pending}
            onClick={() => {
              setDate(localDate(new Date().toISOString()));
            }}
          >
            確認日時を現在にする
          </Btn>
        </div>
      </form>
      {message && (
        <p className="small up spaced" role="status">
          {message}
        </p>
      )}
    </div>
  );
}
